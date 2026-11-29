/* Freestanding X11 core client for the JNOX native socket SDK. */
#include <arpa/inet.h>
#include <errno.h>
#include <jnox/display.h>
#include <jnox/native_abi.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#ifdef MOSAIC_INPUT_DIAGNOSTICS
#include <unistd.h>
#define INPUT_MARKER(text) ((void)write(2, (text), sizeof(text) - 1))
#endif
#include "xauthority.h"
#if defined(JNOX_CALL_UNAME) && __has_include(<jnox/boot_resource.h>)
#include <jnox/boot_resource.h>
#include <signal.h>
#include <unistd.h>
#include <jnox/ipc.h>
#include "../../sdk/native-aarch64/graphics/os/sys/utsname.h"
#define MOSAIC_LOCAL_AUTH 1
#endif

typedef unsigned char byte;
enum { WIDTH = 240, HEIGHT = 160, IPV4_BROKER = 1, UNIX_BROKER = 3, SOCKET_CHUNK = 64, STRIP_ROWS = 32 };
enum { LEFT = (JNOX_DISPLAY_WIDTH - WIDTH) / 2, TOP = (JNOX_DISPLAY_HEIGHT - HEIGHT) / 2 };
_Static_assert(HEIGHT % STRIP_ROWS == 0, "GetImage strips must cover the window");
enum { CREATE_WINDOW = 1, DESTROY_WINDOW = 4, MAP_WINDOW = 8, GET_GEOMETRY = 14, CHANGE_PROPERTY = 18,
       CREATE_GC = 55, CHANGE_GC = 56, POLY_FILL_RECTANGLE = 70, GET_IMAGE = 73 };
enum { BUTTON_PRESS = 4, EXPOSE = 12, DESTROY_NOTIFY = 17 };

struct display {
    int fd;
    uint32_t root, window, gc, visual;
    uint32_t red, green, blue;
    unsigned depth, generation;
    unsigned scanout, sequence, bytes_per_pixel, stride, msb_first;
    unsigned strips_left, reply_sequence, redraw_pending;
};

static unsigned u16(const byte *p)
{
    return p[0] | (unsigned)p[1] << 8;
}

static uint32_t u32(const byte *p)
{
    return u16(p) | (uint32_t)u16(p + 2) << 16;
}

static void put16(byte *p, unsigned v)
{
    p[0] = (byte)v;
    p[1] = (byte)(v >> 8);
}

static void put32(byte *p, uint32_t v)
{
    put16(p, v);
    put16(p + 2, v >> 16);
}

static unsigned port_number(const char *text)
{
    unsigned port = 0;
    for (; *text; ++text) {
        if (*text < '0' || *text > '9') return 0;
        port = 10 * port + (unsigned)(*text - '0');
        if (port > 65535) return 0;
    }
    return port >= 1024 ? port : 0;
}

static int nibble(char ch)
{
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

static int equals(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static int hex_cookie(const char *text, byte cookie[MOSAIC_COOKIE_SIZE])
{
    for (unsigned i = 0; i < MOSAIC_COOKIE_SIZE; ++i) {
        int hi = nibble(*text++);
        if (hi < 0) return 0;
        int lo = nibble(*text++);
        if (lo < 0) return 0;
        cookie[i] = (byte)(hi * 16 + lo);
    }
    return !*text;
}

static void wipe(void *buffer, unsigned size)
{
    volatile byte *p = buffer;
    while (size--) *p++ = 0;
}

static int read_local_cookie(byte cookie[MOSAIC_COOKIE_SIZE])
{
#ifdef MOSAIC_LOCAL_AUTH
    struct utsname identity;
    if (jnox_ipc_trap(JNOX_CALL_UNAME, (uintptr_t)&identity, sizeof(identity), 0).status)
        return 115;
    unsigned length = 0;
    while (length < sizeof(identity.nodename) && identity.nodename[length]) ++length;
    if (!length || length == sizeof(identity.nodename)) return 115;
    static byte authority[JNOX_XAUTHORITY_MAX];
    long size = jnox_xauthority_size();
    int found = size > 0 && size <= (long)sizeof(authority) &&
                jnox_xauthority_read(authority, size) == size &&
                local_auth_cookie(authority, size, identity.nodename, length, cookie);
    wipe(authority, sizeof(authority));
    return found ? 0 : 116;
#else
    (void)cookie;
    return 115;  /* Older SDKs can still build the original IPv4 profiles. */
#endif
}

static int send_all(int fd, const byte *data, unsigned size)
{
    while (size) {
        unsigned take = size < SOCKET_CHUNK ? size : SOCKET_CHUNK;
        ssize_t n = send(fd, data, take, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0 || (unsigned)n > take) return 0;
        data += n;
        size -= (unsigned)n;
    }
    return 1;
}

enum read_result { READ_FAILED, READ_COMPLETE, READ_EOF };

static enum read_result read_exact(int fd, byte *data, unsigned size)
{
    unsigned original = size;
    while (size) {
        unsigned take = size < SOCKET_CHUNK ? size : SOCKET_CHUNK;
        ssize_t n = recv(fd, data, take, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n == 0 && size == original) return READ_EOF;
        if (n <= 0 || (unsigned)n > take) return READ_FAILED;
        data += n;
        size -= (unsigned)n;
    }
    return READ_COMPLETE;
}

static int read_all(int fd, byte *data, unsigned size)
{
    return read_exact(fd, data, size) == READ_COMPLETE;
}

/* X uses the low 16 bits of the request sequence in replies. A rectangle
 * sends two requests together. Connection setup has no sequence number. */
static int requests(struct display *d, const byte *data, unsigned size, unsigned count)
{
    if (!send_all(d->fd, data, size)) return 0;
    d->sequence = (d->sequence + count) & 65535;
    return 1;
}

static int send_setup(int fd, const byte cookie[MOSAIC_COOKIE_SIZE])
{
    static const char name[] = MOSAIC_AUTH_PROTOCOL;
    byte request[48] = {'l', 0, 11, 0, 0, 0, sizeof(name) - 1, 0, 16};
    for (unsigned i = 0; i < sizeof(name) - 1; ++i) request[12 + i] = name[i];
    for (unsigned i = 0; i < MOSAIC_COOKIE_SIZE; ++i) request[32 + i] = cookie[i];
    int sent = send_all(fd, request, sizeof(request));
    wipe(request, sizeof(request));
    return sent;
}

struct cursor {
    const byte *data;
    unsigned remaining;
};

static const byte *take(struct cursor *c, unsigned length)
{
    if (length > c->remaining) return 0;
    const byte *p = c->data;
    c->data += length;
    c->remaining -= length;
    return p;
}

static int valid_channel(uint32_t mask)
{
    if (!mask) return 0;
    mask >>= __builtin_ctz(mask);
    return !(mask & (mask + 1));
}

static int select_visual(struct display *d, const byte *v)
{
    d->red = u32(v + 8);
    d->green = u32(v + 12);
    d->blue = u32(v + 16);
    uint32_t rgb = d->red | d->green | d->blue;
    return v[4] == 4 /* TrueColor */ && valid_channel(d->red) &&
           valid_channel(d->green) && valid_channel(d->blue) &&
           !(d->red & d->green) && !(d->red & d->blue) && !(d->blue & d->green) &&
           (d->depth == 32 || !(rgb >> d->depth));
}

static int read_setup(struct display *d, int local)
{
    /* Keep the variable-length setup off the user stack. No dynamic allocation. */
    static byte payload[65536];
    byte header[8];
    if (!read_all(d->fd, header, sizeof(header)) ||
        u16(header + 2) != 11 || u16(header + 4) != 0) return 0;
    unsigned size = u16(header + 6) * 4;
    if (header[0] == 0) {
        /* Xwayland 24.1.6 os/mitauth.c supplies this reason to SendConnSetup. */
        static const char bad_key[] = "Invalid MIT-MAGIC-COOKIE-1 key";
        if (!local || header[1] != sizeof(bad_key) - 1 ||
            size != ((header[1] + 3u) & ~3u) || !read_all(d->fd, payload, size) ||
            !auth_matches((struct auth_field){payload, header[1]}, bad_key, sizeof(bad_key) - 1))
            return 0;
        return -1;
    }
    if (header[0] != 1) return 0;
    if (size > sizeof(payload) || !read_all(d->fd, payload, size)) return 0;
    struct cursor c = {payload, size};
    const byte *setup = take(&c, 32);
    if (!setup || !setup[20] || !setup[21] || u16(setup + 18) < 10) return 0;
    uint32_t base = u32(setup + 4), mask = u32(setup + 8);
    uint32_t first_bit = mask & -mask;
    uint32_t rest = mask & ~first_bit;
    if ((base & mask) || !rest) return 0;
    d->window = base | first_bit;
    d->gc = base | (rest & -rest);
    if (!take(&c, (u16(setup + 16) + 3u) & ~3u)) return 0; /* Padded vendor string. */
    const byte *formats = take(&c, 8u * setup[21]);
    if (!formats) return 0;
    for (unsigned s = 0; s < setup[20]; ++s) {
        const byte *screen = take(&c, 40);
        if (!screen) return 0;
        if (s == 0) {
            d->root = u32(screen);
            d->visual = u32(screen + 32);
            d->depth = screen[38];
            if (!d->root || !d->visual || d->depth == 0 || d->depth > 32) return 0;
            unsigned f = 0;
            while (f < setup[21] && formats[8*f] != d->depth) ++f;
            if (f == setup[21]) return 0;
            const byte *fmt = formats + 8*f;
            if (fmt[1] < d->depth || fmt[1] > 32 ||
                (fmt[2] != 8 && fmt[2] != 16 && fmt[2] != 32)) return 0;
            if (d->scanout) {
                if (setup[22] > 1 || fmt[1] < 8 || fmt[1] % 8) return 0;
                d->msb_first = setup[22];
                d->bytes_per_pixel = fmt[1] / 8;
                d->stride = ((WIDTH * fmt[1] + fmt[2] - 1) / fmt[2]) * (fmt[2] / 8);
                if (d->stride > WIDTH * 4) return 0;
            }
        }
        for (unsigned i = 0; i < screen[39]; ++i) {
            const byte *depth = take(&c, 8);
            if (!depth) return 0;
            unsigned count = u16(depth + 2);
            const byte *visuals = take(&c, 24u * count);
            if (!visuals) return 0;
            if (s == 0 && depth[0] == d->depth) {
                for (unsigned j = 0; j < count; ++j) {
                    const byte *v = visuals + 24*j;
                    if (u32(v) == d->visual && !select_visual(d, v)) return 0;
                }
            }
        }
    }
    return !c.remaining && d->red;
}

static uint32_t channel(unsigned value, uint32_t mask)
{
    unsigned shift = (unsigned)__builtin_ctz(mask);
    uint64_t scaled = ((uint64_t)value * (mask >> shift) + 127) / 255;
    return (uint32_t)scaled << shift;
}

static uint32_t pixel(const struct display *d, unsigned rgb)
{
    return channel(rgb >> 16, d->red) | channel((rgb >> 8) & 255, d->green) |
           channel(rgb & 255, d->blue);
}

static int window_request(struct display *d, byte opcode)
{
    byte req[8] = {opcode, 0, 2};
    put32(req + 4, d->window);
    return requests(d, req, sizeof(req), 1);
}

static int open_window(struct display *d)
{
    byte win[40] = {CREATE_WINDOW, 0, 10};
    put32(win + 4, d->window);
    put32(win + 8, d->root);
    put16(win + 12, 32);
    put16(win + 14, 32);
    put16(win + 16, WIDTH);
    put16(win + 18, HEIGHT);
    put16(win + 22, 1);  /* InputOutput, inherit the root depth and visual. */
    put32(win + 28, (1u << 1) | (1u << 11));  /* background-pixel, event-mask */
    put32(win + 32, pixel(d, 0x182840));
    put32(win + 36, (1u << 2) | (1u << 15) | (1u << 17)); /* ButtonPress, Exposure, StructureNotify */
    static const char title[] = "JNOX X11 Mosaic";
    byte name[24 + ((sizeof(title) - 1 + 3) & ~3u)] = {CHANGE_PROPERTY, 0};
    put16(name + 2, sizeof(name) / 4);
    put32(name + 4, d->window);
    put32(name + 8, 39);  /* predefined atom WM_NAME */
    put32(name + 12, 31); /* predefined atom STRING */
    name[16] = 8;
    put32(name + 20, sizeof(title) - 1);
    for (unsigned i = 0; i < sizeof(title) - 1; ++i) name[24 + i] = title[i];
    byte gc[16] = {CREATE_GC, 0, 4};
    put32(gc + 4, d->gc);
    put32(gc + 8, d->window);
    return requests(d, win, sizeof(win), 1) && requests(d, name, sizeof(name), 1) &&
           requests(d, gc, sizeof(gc), 1) && window_request(d, MAP_WINDOW);
}

static int rectangle(struct display *d, unsigned rgb, unsigned x, unsigned y,
                     unsigned width, unsigned height)
{
    /* Two complete, unbuffered X requests. The GC foreground applies to this rectangle. */
    byte req[36] = {CHANGE_GC, 0, 4};
    put32(req + 4, d->gc);
    put32(req + 8, 1u << 2);
    put32(req + 12, pixel(d, rgb));
    req[16] = POLY_FILL_RECTANGLE;
    put16(req + 18, 5);
    put32(req + 20, d->window);
    put32(req + 24, d->gc);
    put16(req + 28, x);
    put16(req + 30, y);
    put16(req + 32, width);
    put16(req + 34, height);
    return requests(d, req, sizeof(req), 2);
}

/* Queue all five reads before another input handler can change the drawable.
 * Each reply is consumed one wire row at a time by the regular event loop. */
static int request_frame(struct display *d)
{
    if (!d->scanout) return 1;
    if (d->strips_left) {
        d->redraw_pending = 1;
        return 1;
    }
    byte req[20] = {GET_IMAGE, 2, 5}; /* ZPixmap, full plane mask */
    put32(req + 4, d->window);
    put16(req + 12, WIDTH);
    put16(req + 14, STRIP_ROWS);
    put32(req + 16, 0xffffffffu);
    d->reply_sequence = (d->sequence + 1) & 65535;
    d->strips_left = HEIGHT / STRIP_ROWS;
    d->redraw_pending = 0;
    for (unsigned y = 0; y < HEIGHT; y += STRIP_ROWS) {
        put16(req + 10, y);
        if (!requests(d, req, sizeof(req), 1)) return 0;
    }
    return 1;
}

static unsigned unpack_channel(uint32_t raw, uint32_t mask)
{
    unsigned shift = (unsigned)__builtin_ctz(mask);
    unsigned maximum = mask >> shift;
    unsigned component = (raw & mask) >> shift;
    return (unsigned)(((uint64_t)component * 255 + maximum / 2) / maximum);
}

static void decode_row(const struct display *d, const byte *wire, uint32_t *pixels)
{
    if (d->bytes_per_pixel == 4 && !d->msb_first &&
        d->red == 0xff0000 && d->green == 0xff00 && d->blue == 0xff) {
        for (unsigned x = 0; x < WIDTH; ++x) pixels[x] = u32(wire + 4*x) & 0xffffff;
        return;
    }
    for (unsigned x = 0; x < WIDTH; ++x, wire += d->bytes_per_pixel) {
        uint32_t raw = 0;
        for (unsigned j = 0; j < d->bytes_per_pixel; ++j) {
            unsigned at = d->msb_first ? j : d->bytes_per_pixel - 1 - j;
            raw = (raw << 8) | wire[at];
        }
        pixels[x] = (unpack_channel(raw, d->red) << 16) |
                    (unpack_channel(raw, d->green) << 8) | unpack_channel(raw, d->blue);
    }
}

static int init_scanout(void)
{
    static const uint32_t black[JNOX_DISPLAY_WIDTH];
    if (jnox_display_init() < 0) return 0;
    for (unsigned y = 0; y < JNOX_DISPLAY_HEIGHT; ++y)
        if (jnox_display_write_row(y, black) < 0) return 0;
    return 1;
}

static int present_strip(struct display *d, const byte *reply)
{
    if (!d->strips_left || u16(reply + 2) != d->reply_sequence ||
        reply[1] != d->depth || u32(reply + 8) != d->visual ||
        u32(reply + 4) != (d->stride * STRIP_ROWS) / 4) return 0;
    unsigned y = TOP + HEIGHT - d->strips_left * STRIP_ROWS;
    byte wire[WIDTH * 4];
    static uint32_t pixels[JNOX_DISPLAY_WIDTH]; /* Both horizontal margins stay black. */
    for (unsigned i = 0; i < STRIP_ROWS; ++i) {
        if (!read_all(d->fd, wire, d->stride)) return 0;
        decode_row(d, wire, pixels + LEFT);
        if (jnox_display_write_row(y + i, pixels) < 0) return 0;
    }
    d->reply_sequence = (d->reply_sequence + 1) & 65535;
    --d->strips_left;
    return 1;
}

/* Each GetGeometry reply confirms that this server processed the preceding
 * draw requests on this connection, even when both servers allocate equal XIDs. */
#ifdef MOSAIC_LOCAL_AUTH
#define SESSION_MARKER(instance, first, second) do { \
    if ((instance) == 1) (void)write(2, first, sizeof(first)-1); \
    if ((instance) == 2) (void)write(2, second, sizeof(second)-1); \
} while (0)
#else
#define SESSION_MARKER(instance, first, second) ((void)0)
#endif

static int draw(struct display *d, unsigned clicks)
{
    return rectangle(d, d->generation == 2 ? 0x995bd6 : 0x20b8a0, 16, 16, 64, 128) &&
           rectangle(d, 0xf4b644, 96, 16, 128, 48) &&
           rectangle(d, clicks ? 0x498cf0 : 0xe85c50, 96, 80, 128, 64) &&
           request_frame(d);
}

static int event_loop(struct display *d, int await_peer_eof)
{
    unsigned clicks = 0;
    unsigned phase = 0, geometry_sequence = 0;
#ifdef MOSAIC_INPUT_DIAGNOSTICS
    int saw_button = 0;
#endif
    for (;;) {
        byte event[32];
        enum read_result result = read_exact(d->fd, event, sizeof(event));
        if (await_peer_eof && phase == 4 && clicks == 1 && result == READ_EOF) {
#ifdef MOSAIC_LOCAL_AUTH
            static const char marker[] = "JNOX MOSAIC GEN1_EOF\n";
            (void)write(2, marker, sizeof(marker) - 1);
#endif
            return 0;
        }
        if (result != READ_COMPLETE) return 106;
        if (event[0] == 0 || (event[0] & 127) == 35) return 107;
        if (event[0] == 1) {
            if (d->generation) {
                if ((phase != 1 && phase != 3) || u16(event + 2) != geometry_sequence ||
                    u32(event + 4) || event[1] != d->depth || u32(event + 8) != d->root ||
                    u16(event + 16) != WIDTH || u16(event + 18) != HEIGHT) return 107;
                if (phase == 1)
                    SESSION_MARKER(d->generation, "JNOX MOSAIC GEN1_WINDOW\n", "JNOX MOSAIC GEN2_WINDOW\n");
                else {
#ifdef MOSAIC_LOCAL_AUTH
                    if (await_peer_eof && jnox_ipc_trap(204, 4, 1, 5).status) return 117;
#endif
                    SESSION_MARKER(d->generation, "JNOX MOSAIC GEN1_INPUT\n", "JNOX MOSAIC GEN2_INPUT\n");
                }
                ++phase;
                continue;
            }
            if (!d->scanout || !d->strips_left) return 107;
            if (!present_strip(d, event)) return 113;
            if (!d->strips_left && d->redraw_pending && clicks < 2 && !request_frame(d))
                return 108;
            continue;
        }
        if (event[0] == EXPOSE && u32(event + 4) == d->window &&
            u16(event + 16) == 0 && clicks < 2) {
            if (!draw(d, clicks)) return 108;
            if (d->generation && phase == 0) {
                if (!window_request(d, GET_GEOMETRY)) return 108;
                geometry_sequence = d->sequence;
                phase = 1;
            }
        }
#ifdef MOSAIC_INPUT_DIAGNOSTICS
        if (event[0] == BUTTON_PRESS && !saw_button) {
            saw_button = 1;
            INPUT_MARKER("JNOX INPUT MOSAIC_BUTTON\n");
        }
#endif
        if (event[0] == BUTTON_PRESS && event[1] == 1 && u32(event + 8) == d->root &&
            u32(event + 12) == d->window && event[30] && u16(event + 24) < WIDTH &&
            u16(event + 26) < HEIGHT && clicks < 2) {
            if (d->generation && phase != (clicks ? 4u : 2u)) continue;
            ++clicks; /* Exact event type excludes SendEvent's high bit. */
            if (clicks == 1) {
#ifdef MOSAIC_INPUT_DIAGNOSTICS
                INPUT_MARKER("JNOX INPUT MOSAIC_ACCEPTED\n");
#endif
                if (!draw(d, clicks)) return 108;
                if (d->generation) {
                    if (!window_request(d, GET_GEOMETRY)) return 108;
                    geometry_sequence = d->sequence;
                    phase = 3;
                }
#ifdef MOSAIC_INPUT_DIAGNOSTICS
                INPUT_MARKER("JNOX INPUT MOSAIC_DRAW_SENT\n");
#endif
            }
            if (clicks == 2) {
                if (await_peer_eof) return 119;
#ifdef MOSAIC_LOCAL_AUTH
                if (d->generation == 1 && jnox_ipc_trap(204, 4, 1, 5).status) return 117;
#endif
                if (!window_request(d, DESTROY_WINDOW)) return 109;
            }
        }
        if (event[0] == DESTROY_NOTIFY && u32(event + 8) == d->window) {
            if (await_peer_eof && phase == 4 && clicks == 1) continue;
            return clicks == 2 ? 0 : 110;
        }
    }
}

static int connect_unix(int *fd)
{
    static const struct sockaddr_un server = { .sun_family = AF_UNIX, .sun_path = "/tmp/.X11-unix/X0" };
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) return 102;
    time_t deadline = now.tv_sec + 60;
    for (;;) {
        *fd = socket(AF_UNIX, SOCK_STREAM, 0);
        if (*fd < 0) return 101;
        if (connect(*fd, (const struct sockaddr *)&server, sizeof(server)) == 0) return 0;
        int error = errno;
        if (close(*fd) < 0 || (error != ENOENT && error != ECONNREFUSED)) return 102;
        /* The independently scheduled Xwayland process can still be creating its listener. */
        if (clock_gettime(CLOCK_MONOTONIC, &now) < 0 || now.tv_sec >= deadline) return 102;
        now.tv_nsec += 50000000;
        if (now.tv_nsec >= 1000000000) { now.tv_nsec -= 1000000000; ++now.tv_sec; }
        int rc;
        do rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &now, NULL); while (rc == EINTR);
        if (rc) return 102;
    }
}

static int connect_ipv4(unsigned port, int *fd)
{
    *fd = socket(AF_INET, SOCK_STREAM, 0);
    if (*fd < 0) return 101;
    struct sockaddr_in host = {0};
    host.sin_family = AF_INET;
    host.sin_addr.s_addr = htonl(0x0a000202u);
    host.sin_port = htons((in_port_t)port);
    if (connect(*fd, (struct sockaddr *)&host, sizeof(host)) == 0) return 0;
    (void)close(*fd);
    return 102;
}

#ifdef MOSAIC_LOCAL_AUTH
static int wait_for_successor(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return 118;
    time_t deadline = now.tv_sec + 60;
    for (;;) {
        int primary = kill(1, 0);
        int primary_error = errno;
        int standby = kill(5, 0);
        int standby_error = errno;
        if (primary == -1 && primary_error == ESRCH && standby == -1 && standby_error == EPERM) {
            static const char marker[] = "JNOX MOSAIC RETIRED\n";
            (void)write(2, marker, sizeof(marker) - 1);
            return 0;
        }
        if ((primary < 0 && primary_error != ESRCH && primary_error != EPERM) ||
            (standby < 0 && standby_error != ESRCH && standby_error != EPERM)) return 118;
        if (clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec >= deadline) return 118;
        now.tv_nsec += 50000000;
        if (now.tv_nsec >= 1000000000) { now.tv_nsec -= 1000000000; ++now.tv_sec; }
        int rc;
        do rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &now, NULL); while (rc == EINTR);
        if (rc) return 118;
    }
}
#endif

int main(int argc, char **argv)
{
    static struct display d;
    if (argc < 2 || !argv || !argv[1]) return 100;
    int reconnect = 0, peer_eof = 0;
#ifdef MOSAIC_LOCAL_AUTH
    peer_eof = equals(argv[1], "unix-peer-eof");
    reconnect = peer_eof || equals(argv[1], "unix-reconnect");
#endif
    int local = reconnect || equals(argv[1], "unix");
    unsigned port = 0;
    byte cookie[MOSAIC_COOKIE_SIZE];
    if (local) {
        if (argc != 2) return 100;
    } else {
        if ((argc != 3 && argc != 4) || !argv[2]) return 100;
        if (argc == 4) {
            if (!argv[3] || !equals(argv[3], "scanout")) return 100;
            d.scanout = 1;
        }
        port = port_number(argv[1]);
        if (!port) return 100;
    }
    for (unsigned instance = 1; ; ++instance) {
        if (local) {
            int status = read_local_cookie(cookie);
            if (status) return status;
        }
        d.generation = reconnect ? instance : 0;
        int status = 100;
        if (jnox_socket_broker(local ? UNIX_BROKER : IPV4_BROKER) == 0)
            status = local ? connect_unix(&d.fd) : connect_ipv4(port, &d.fd);
        if (status) {
            wipe(cookie, sizeof(cookie));
            return status;
        }
        if ((!local && !hex_cookie(argv[2], cookie)) || !send_setup(d.fd, cookie)) status = 103;
        wipe(cookie, sizeof(cookie));
        if (!status) {
            int setup = read_setup(&d, local);
            if (setup != 1) status = local && setup == -1 ? 114 : 104;
            else if (d.scanout && !init_scanout()) status = 112;
            else {
                SESSION_MARKER(d.generation, "JNOX MOSAIC GEN1_SETUP\n", "JNOX MOSAIC GEN2_SETUP\n");
                status = open_window(&d) ? event_loop(&d, peer_eof && instance == 1) : 105;
            }
        }
        if (close(d.fd) < 0 && !status) return 111;
        if (status || !reconnect || instance == 2) return status;
#ifdef MOSAIC_LOCAL_AUTH
        status = wait_for_successor();
        if (status) return status;
#endif
        d = (struct display){0};
    }
}
