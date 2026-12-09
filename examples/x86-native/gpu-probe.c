/* x86 ring-3 client for the offscreen GPU test protocol. */
enum { TX = 0x120, RX = 0x121, TRACE = 0x122, END = 0x100 };
enum { MAX_POLL = 32 * 1024 * 1024, PIXELS = 8 * 8, BYTES = PIXELS * 4 };
static char reply[3 + BYTES * 2 + 1];
static unsigned serial_number, passed;

static long gate(unsigned long op, unsigned long arg) {
    __asm__ volatile("int $0x32" : "+a"(op) : "D"(arg) : "cc", "memory");
    return (long)op;
}

__attribute__((noreturn)) static void finish(unsigned status) {
    gate(END, status);
    __builtin_trap();
}

static long io(unsigned op, unsigned value) {
    for (unsigned retry = 0; retry < MAX_POLL; ++retry) {
        long result = gate(op, value);
        if (result != -11) {
            if (result < 0)
                finish(10);
            return result;
        }
        __asm__ volatile("pause");
    }
    finish(11);
}

static void emit(unsigned port, const char *str) {
    while (*str)
        io(port, (unsigned char)*str++);
}

static void rgb(unsigned color) {
    const char *hex = "0123456789abcdef";
    for (int shift = 20; shift >= 0; shift -= 4)
        io(TX, hex[(color >> shift) & 15]);
}

static int equal(const char *a, const char *b) {
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static unsigned nibble(char c) {
    if (c >= '0' && c <= '9') return (unsigned)(c - '0');
    if (c >= 'a' && c <= 'f') return (unsigned)(c - 'a' + 10);
    if (c >= 'A' && c <= 'F') return (unsigned)(c - 'A' + 10);
    return 256;
}

static int image_matches(unsigned left, unsigned right) {
    for (unsigned i = 0; i < BYTES; ++i) {
        unsigned pixel = i / 4;
        unsigned color = pixel % 8 < 4 ? left : right;
        unsigned channel = i % 4;
        unsigned expected = channel == 3 ? 255 : (color >> (16 - 8 * channel)) & 255;
        unsigned high = nibble(reply[3 + 2 * i]);
        unsigned low = nibble(reply[4 + 2 * i]);
        if (high > 15 || low > 15 || (high * 16 + low) != expected)
            return 0;
    }
    return 1;
}

static void version(unsigned port, const char *api, unsigned major, unsigned minor,
                    const char *profile) {
    emit(port, api);
    io(port, ' ');
    io(port, '0' + major);
    io(port, ' ');
    io(port, '0' + minor);
    io(port, ' ');
    emit(port, profile);
}

static void draw(const char *api, unsigned major, unsigned minor, const char *profile) {
    unsigned n = ++serial_number;
    unsigned left = ((n * 17u & 255u) << 16) | ((n * 3u & 255u) << 8) | (n * 7u & 255u);
    unsigned right = left ^ 0xffffff;
    emit(TX, "DRAW ");
    version(TX, api, major, minor, profile);
    io(TX, ' ');
    rgb(left);
    io(TX, ' ');
    rgb(right);
    io(TX, '\n');

    unsigned len = 0;
    for (;;) {
        long c = io(RX, 0);
        if (c == '\n')
            break;
        if (c < 32 || c > 126 || len >= sizeof(reply) - 1)
            finish(13);
        reply[len++] = (char)c;
    }
    reply[len] = 0;
    emit(TRACE, "GPU ");
    version(TRACE, api, major, minor, profile);
    if (equal(reply, "UNSUPPORTED")) {
        emit(TRACE, " UNSUPPORTED\n");
        return;
    }
    if (len != 3 + 2 * BYTES || reply[0] != 'O' || reply[1] != 'K' || reply[2] != ' ') {
        emit(TRACE, " ERROR\n");
        finish(14);
    }
    if (!image_matches(left, right)) {
        emit(TRACE, " MISMATCH\n");
        finish(15);
    }
    ++passed;
    emit(TRACE, " OK\n");
}

#ifdef JNOX_GPU_SCREEN
static void present(void) {
    enum { SCANOUT = 0x123, WIDTH = 768, HEIGHT = 432 };
    emit(TX, "SCENE gl 4 6 core 768 432\n");
    for (unsigned i = 0; i < WIDTH * HEIGHT; ++i) {
        unsigned rgb = 0;
        for (unsigned digit = 0; digit < 6; ++digit) {
            unsigned value = nibble((char)io(RX, 0));
            if (value > 15)
                finish(17);
            rgb = (rgb << 4) | value;
        }
        io(SCANOUT, rgb);
    }
    if (io(RX, 0) != '\n' || gate(SCANOUT, 0) != -22)
        finish(18);
    emit(TRACE, "GPU FRAME READY\n");
    emit(TX, "PRESENT\n");
    // Hold the exact framebuffer until the QMP capture has been compared.
    if (io(RX, 0) != 'Y')
        finish(19);
}
#endif

__attribute__((noreturn)) void _start(void) {
    const unsigned gl_last_minor[] = {0, 5, 1, 3, 6};
    for (unsigned major = 1; major <= 4; ++major) {
        for (unsigned minor = 0; minor <= gl_last_minor[major]; ++minor) {
            if (major < 3 || (major == 3 && minor < 2)) {
                draw("gl", major, minor, "default");
            } else {
                draw("gl", major, minor, "core");
                draw("gl", major, minor, "compat");
            }
        }
    }
    draw("gles", 1, 0, "default");
    draw("gles", 1, 1, "default");
    draw("gles", 2, 0, "default");
    for (unsigned minor = 0; minor <= 2; ++minor)
        draw("gles", 3, minor, "default");
    for (unsigned minor = 0; minor <= 4; ++minor)
        draw("vk", 1, minor, "default");
    if (!passed)
        finish(16);
#ifdef JNOX_GPU_SCREEN
    present();
#endif
    emit(TRACE, "GPU END\n");
    finish(0);
}
