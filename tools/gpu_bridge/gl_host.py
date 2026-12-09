"""Draw an offscreen image through a requested Windows GPU context."""
import ctypes as C
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re

U = C.c_uint
I = C.c_int
F = C.c_float
P = C.c_void_p
B = C.c_ubyte
S = C.c_char_p
OUT = C.POINTER

DESKTOP = {(1, i) for i in range(6)} | {(2, 0), (2, 1)} | {
    (3, i) for i in range(4)} | {(4, i) for i in range(7)}
EMBEDDED = {(1, 0), (1, 1), (2, 0), (3, 0), (3, 1), (3, 2)}


class Unsupported(RuntimeError):
    """The driver cannot create the requested API, version or profile."""


def _symbol(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


class _GL:
    def __init__(self, lib, lookup):
        self.lib = lib
        self.lookup = lookup

    def fn(self, name, result, *args):
        addr = self.lookup(name.encode('ascii'))
        if addr not in (None, 0, 1, 2, 3, P(-1).value):
            return C.WINFUNCTYPE(result, *args)(addr)
        try:
            return _symbol(self.lib, name, result, *args)
        except AttributeError as exc:
            raise RuntimeError(f"driver entrypoint unavailable: {name}") from exc


@contextmanager
def _wgl(api, version, profile):
    """Use an unshown window for the WGL drawable. Rendering uses a private FBO."""
    gl = C.WinDLL('opengl32')
    gdi = C.WinDLL('gdi32')
    user = C.WinDLL('user32')
    get_proc = _symbol(gl, 'wglGetProcAddress', P, S)
    funcs = _GL(gl, get_proc)
    win = _symbol(user, 'CreateWindowExW', P, U, C.c_wchar_p, C.c_wchar_p, U,
                  I, I, I, I, P, P, P, P)
    make = _symbol(gl, 'wglMakeCurrent', I, P, P)
    delete = _symbol(gl, 'wglDeleteContext', I, P)
    with ExitStack() as cleanup:
        hwnd = win(0, 'STATIC', 'JNOX offscreen GPU', 0x80000000,
                   0, 0, 32, 32, None, None, None, None)
        if not hwnd:
            raise RuntimeError('CreateWindowExW failed')
        cleanup.callback(_symbol(user, 'DestroyWindow', I, P), hwnd)
        dc = _symbol(user, 'GetDC', P, P)(hwnd)
        if not dc:
            raise RuntimeError('GetDC failed')
        cleanup.callback(_symbol(user, 'ReleaseDC', I, P, P), hwnd, dc)
        # Win32 PIXELFORMATDESCRIPTOR. DWORD flags starts at +4, color
        # bits at +9. Double buffer + draw to window + support OpenGL.
        fmt = (B * 40)()
        fmt[0], fmt[2], fmt[4], fmt[9], fmt[16] = 40, 1, 0x25, 32, 8
        best = _symbol(gdi, 'ChoosePixelFormat', I, P, P)(dc, fmt)
        if not best or not _symbol(gdi, 'SetPixelFormat', I, P, I, P)(dc, best, fmt):
            raise RuntimeError('no WGL pixel format')
        bootstrap = _symbol(gl, 'wglCreateContext', P, P)(dc)
        if not bootstrap:
            raise RuntimeError('WGL bootstrap context failed')
        cleanup.callback(delete, bootstrap)
        cleanup.callback(make, None, None)
        if not make(dc, bootstrap):
            raise RuntimeError('WGL bootstrap could not be made current')
        if not get_proc(b'wglCreateContextAttribsARB'):
            raise Unsupported('WGL_ARB_create_context unavailable')
        create = funcs.fn('wglCreateContextAttribsARB', P, P, P, OUT(I))
        attrs = [0x2091, version[0], 0x2092, version[1]]
        if api == 'gles' or version >= (3, 2):
            mask = 4 if api == 'gles' else {'core': 1, 'compatibility': 2}[profile]
            attrs += [0x9126, mask]
        attrs.append(0)
        ctx = create(dc, None, (I * len(attrs))(*attrs))
        if not ctx:
            raise Unsupported(f"WGL rejected {api} {version[0]}.{version[1]} {profile}")
        cleanup.callback(delete, ctx)
        cleanup.callback(make, None, None)
        if not make(dc, ctx):
            raise RuntimeError('WGL requested context could not be made current')
        yield funcs


def _program(gl, api, core, scene=False):
    shader_source = gl.fn('glShaderSource', None, U, I, OUT(S), OUT(I))
    shaders = []
    if api == 'gles':
        prefix = '#version 100\n'
    elif core:
        prefix = '#version 150\n'
    else:
        prefix = '#version 110\n'
    vertex = ('in' if core else 'attribute') + ' vec2 pos;\nvoid main(){gl_Position=vec4(pos,0.,1.);}'
    fragment = 'precision mediump float;\n' if api == 'gles' else ''
    fragment += 'uniform vec4 paint;\n'
    if core:
        fragment += 'out vec4 pixel;\nvoid main(){pixel=paint;}'
    else:
        fragment += 'void main(){gl_FragColor=paint;}'
    if scene:
        fragment = Path(__file__).with_name('lake.frag').read_text(encoding='ascii')
    for kind, source in ((0x8b31, vertex), (0x8b30, fragment)):
        shader = gl.fn('glCreateShader', U, U)(kind)
        shaders.append(shader)
        shader_source(shader, 1, (S * 1)((prefix + source).encode()), None)
        gl.fn('glCompileShader', None, U)(shader)
        ok = I()
        gl.fn('glGetShaderiv', None, U, U, OUT(I))(shader, 0x8b81, C.byref(ok))
        if not ok.value:
            log = C.create_string_buffer(1024)
            gl.fn('glGetShaderInfoLog', None, U, I, OUT(I), P)(shader, 1024, None, log)
            raise RuntimeError(f'shader compile failed: {log.value!r}')
    prog = gl.fn('glCreateProgram', U)()
    for shader in shaders:
        gl.fn('glAttachShader', None, U, U)(prog, shader)
    gl.fn('glBindAttribLocation', None, U, U, S)(prog, 0, b'pos')
    gl.fn('glLinkProgram', None, U)(prog)
    linked = I()
    gl.fn('glGetProgramiv', None, U, U, OUT(I))(prog, 0x8b82, C.byref(linked))
    if not linked.value:
        raise RuntimeError('shader program failed to link')
    gl.fn('glUseProgram', None, U)(prog)
    color = gl.fn('glGetUniformLocation', I, U, S)(prog, b'paint')
    if color < 0:
        raise RuntimeError('missing paint uniform')
    return color


def _render(gl, api, version, profile, left, right, *, scene=False):
    width, height = (768, 432) if scene else (8, 8)
    get_string = gl.fn('glGetString', S, U)
    actual = (get_string(0x1f02) or b'').decode()
    renderer = (get_string(0x1f01) or b'').decode()
    match = re.match(r'^(?:OpenGL ES(?:-[A-Z]+)? )?(\d+)\.(\d+)', actual)
    if not match or actual.startswith('OpenGL ES') != (api == 'gles'):
        raise Unsupported(f'context family mismatch: {actual!r}')
    if tuple(map(int, match.groups())) < version:
        raise Unsupported(f'context version below request: {actual}')
    if not renderer or any(s in renderer.lower() for s in (
            'gdi generic', 'software', 'llvmpipe', 'softpipe', 'swiftshader', 'warp', 'basic render')):
        raise Unsupported(f'hardware renderer unavailable: {renderer}')
    core = profile == 'core'
    if api == 'gl' and version >= (3, 2):
        mask = I()
        gl.fn('glGetIntegerv', None, U, OUT(I))(0x9126, C.byref(mask))
        if not mask.value & (1 if core else 2):
            raise Unsupported(f'context profile mismatch: {mask.value:#x}')
    # OpenGL ES 1.x uses OES_framebuffer_object. Desktop versions prior
    # to 3.0 use EXT_framebuffer_object for the offscreen fixture.
    suffix = 'OES' if api == 'gles' and version < (2, 0) else (
        'EXT' if api == 'gl' and version < (3, 0) else '')
    fb = U()
    tex = U()
    gl.fn('glGenFramebuffers' + suffix, None, I, OUT(U))(1, C.byref(fb))
    gl.fn('glBindFramebuffer' + suffix, None, U, U)(0x8d40, fb)
    gl.fn('glGenTextures', None, I, OUT(U))(1, C.byref(tex))
    gl.fn('glBindTexture', None, U, U)(0x0de1, tex)
    gl.fn('glTexParameteri', None, U, U, I)(0x0de1, 0x2801, 0x2600)
    gl.fn('glTexImage2D', None, U, I, I, I, I, I, U, U, P)(
        0x0de1, 0, 0x1908, width, height, 0, 0x1908, 0x1401, None)
    gl.fn('glFramebufferTexture2D' + suffix, None, U, U, U, U, I)(
        0x8d40, 0x8ce0, 0x0de1, tex, 0)
    if gl.fn('glCheckFramebufferStatus' + suffix, U, U)(0x8d40) != 0x8cd5:
        raise RuntimeError('offscreen RGBA framebuffer incomplete')
    gl.fn('glViewport', None, I, I, I, I)(0, 0, width, height)
    gl.fn('glDisable', None, U)(0x0bd0)  # DITHER
    gl.fn('glClearColor', None, F, F, F, F)(0, 0, 1, 1)
    gl.fn('glClear', None, U)(0x4000)
    gl.fn('glEnable', None, U)(0x0c11)  # SCISSOR_TEST
    vertices = (F * 6)(-1, -1, 3, -1, -1, 3)
    if version >= (2, 0):
        slot = _program(gl, api, core, scene)
        if core:
            vao = U()
            gl.fn('glGenVertexArrays', None, I, OUT(U))(1, C.byref(vao))
            gl.fn('glBindVertexArray', None, U)(vao)
        vbo = U()
        gl.fn('glGenBuffers', None, I, OUT(U))(1, C.byref(vbo))
        gl.fn('glBindBuffer', None, U, U)(0x8892, vbo)
        gl.fn('glBufferData', None, U, C.c_ssize_t, P, U)(0x8892, C.sizeof(vertices), vertices, 0x88e4)
        gl.fn('glVertexAttribPointer', None, U, I, U, B, I, P)(0, 2, 0x1406, 0, 0, None)
        gl.fn('glEnableVertexAttribArray', None, U)(0)
    elif api == 'gles':
        gl.fn('glVertexPointer', None, I, U, I, P)(2, 0x1406, 0, vertices)
        gl.fn('glEnableClientState', None, U)(0x8074)
    regions = [(0, width, left)] if scene else [(0, 4, left), (4, 4, right)]
    for x, span, color in regions:
        gl.fn('glScissor', None, I, I, I, I)(x, 0, span, height)
        rgba = (*(n / 255 for n in color), 1)
        if version >= (2, 0):
            gl.fn('glUniform4f', None, I, F, F, F, F)(slot, *rgba)
        else:
            gl.fn('glColor4f', None, F, F, F, F)(*rgba)
        if api == 'gl' and version < (2, 0):
            begin = gl.fn('glBegin', None, U)
            vertex = gl.fn('glVertex2f', None, F, F)
            end = gl.fn('glEnd', None)
            begin(4)
            for i in (0, 2, 4):
                vertex(vertices[i], vertices[i+1])
            end()
        else:
            gl.fn('glDrawArrays', None, U, I, I)(4, 0, 3)
    pixels = (B * (width * height * 4))()
    gl.fn('glReadPixels', None, I, I, I, I, U, U, P)(0, 0, width, height, 0x1908, 0x1401, pixels)
    error = gl.fn('glGetError', U)()
    if error:
        raise RuntimeError(f'OpenGL readback failed: {error:#x}')
    return actual, renderer, bytes(pixels)


def draw_scene():
    """Return top-down RGB8. The scene shader uses row zero as the top edge."""
    with _wgl('gl', (4, 6), 'core') as context:
        version, renderer, rgba = _render(context, 'gl', (4, 6), 'core',
                                          (255, 239, 172), None, scene=True)
    rgb = bytearray(768 * 432 * 3)
    for channel in range(3):
        rgb[channel::3] = rgba[channel::4]
    return version, renderer, bytes(rgb)


def draw(api, major, minor, profile, left, right):
    """Return the actual GL version, renderer, and 64 RGBA8 pixels, bottom row first."""
    if os.name != 'nt':
        raise Unsupported('Windows WGL required')
    version = (major, minor)
    profile = {'compat': 'compatibility', 'default': ('es' if api == 'gles' else 'legacy')}.get(
        profile, profile)
    if api == 'gl':
        allowed = ('core', 'compatibility') if version >= (3, 2) else ('legacy',)
        valid = version in DESKTOP and profile in allowed
    else:
        valid = api == 'gles' and version in EMBEDDED and profile == 'es'
    if not valid:
        raise Unsupported(f'unknown graphics request: {api} {major}.{minor} {profile}')
    for rgb in (left, right):
        if len(rgb) != 3 or any(type(n) is not int or not 0 <= n <= 255 for n in rgb):
            raise ValueError('colors require three integer channels in [0, 255]')
    with _wgl(api, version, profile) as context:
        return _render(context, api, version, profile, left, right)
