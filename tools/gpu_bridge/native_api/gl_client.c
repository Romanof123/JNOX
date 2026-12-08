/* Native ABI probe for EGL and a separately linked OpenGL / ES client. */
#include <stdio.h>
#include <EGL/egl.h>

#if defined(PROBE_ES1)
#include <GLES/gl.h>
#define API EGL_OPENGL_ES_API
#define RENDERABLE EGL_OPENGL_ES_BIT
#define CLIENT_VERSION 1
#elif defined(PROBE_ES2)
#include <GLES2/gl2.h>
#define API EGL_OPENGL_ES_API
#define RENDERABLE EGL_OPENGL_ES2_BIT
#define CLIENT_VERSION 2
#else
#include <GL/gl.h>
#define API EGL_OPENGL_API
#define RENDERABLE EGL_OPENGL_BIT
#endif

int main(void) {
    EGLDisplay dpy = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    EGLint major, minor;
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, &major, &minor) || !eglBindAPI(API)) {
        fprintf(stderr, "EGL setup failed (0x%x)\n", eglGetError());
        return 1;
    }
    const EGLint choose[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, RENDERABLE,
                             EGL_RED_SIZE, 8, EGL_NONE};
    EGLint count;
    EGLConfig cfg;
    if (!eglChooseConfig(dpy, choose, &cfg, 1, &count) || count != 1)
        return 2;
    const EGLint pbuf[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
    const EGLint context[] = {
#ifdef CLIENT_VERSION
        EGL_CONTEXT_CLIENT_VERSION, CLIENT_VERSION,
#ifdef PROBE_ES1
        EGL_CONTEXT_MINOR_VERSION, 1,
#endif
#endif
        EGL_NONE
    };
    EGLSurface surface = eglCreatePbufferSurface(dpy, cfg, pbuf);
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, context);
    if (surface == EGL_NO_SURFACE || ctx == EGL_NO_CONTEXT ||
        !eglMakeCurrent(dpy, surface, surface, ctx)) {
        fprintf(stderr, "EGL context or surface failed (0x%x)\n", eglGetError());
        return 3;
    }

    GLint v[4] = {0};
    glViewport(3, 2, 11, 7);
    glGetIntegerv(GL_VIEWPORT, v);
    glFinish();
    const GLubyte *version = glGetString(GL_VERSION);
    const GLubyte *renderer = glGetString(GL_RENDERER);
    if (!version || !renderer || glGetError() != GL_NO_ERROR ||
        v[0] != 3 || v[1] != 2 || v[2] != 11 || v[3] != 7)
        return 4;
    printf("EGL %d.%d | %s | %s | viewport 3 2 11 7\n",
           major, minor, version, renderer);
    eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(dpy, ctx);
    eglDestroySurface(dpy, surface);
    eglTerminate(dpy);
    return 0;
}
