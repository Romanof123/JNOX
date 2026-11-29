/* Two fixture roles. Only the normal Xwayland process executes LockServer. */
#define main mosaic_main
#include "../../../examples/native-x11/client.c"
#undef main
#include "../../../sdk/native-aarch64/tmpfs_native.c"

static const char permanent[] = "/tmp/.X0-lock";
static const char temporary[] = "/tmp/.tX0-lock";
static const char owner_record[] = "         2\n";
static const char server_record[] = "         1\n";
static const char temp_record[] = "old-temp\n";
_Static_assert(sizeof(owner_record) == 12 && sizeof(server_record) == 12, "X11 lock record length");

#define MARK(line) ((void)write(2, "JNOX LOCK " line "\n", sizeof("JNOX LOCK " line "\n") - 1))

static size_t text_length(const char *s)
{
    size_t n = 0;
    while (s[n]) ++n;
    return n;
}

static int open_file(const char *path, unsigned how)
{
    return (int)jnox_tmpfs_native_open((const byte *)path, text_length(path), how);
}

static int seed_file(const char *path, const char *record)
{
    int fd = open_file(path, 2); /* Exclusive create. */
    if (fd < 0) return 0;
    size_t size = text_length(record);
    return jnox_tmpfs_native_write(fd, record, size) == (long)size &&
           exchange(FCHMOD, fd, 0, 0444, NULL, 0, NULL, 0) == 0 &&
           jnox_tmpfs_native_close(fd) == 0;
}

/* Return a positive inode only for the exact contents, EOF, mode and link count. */
static uint32_t verify_file(int fd, const char *record, unsigned links)
{
    byte data[16], st[STAT_BYTES];
    size_t size = text_length(record);
    if (fd < 0 || size >= sizeof(data) ||
        exchange(FSTAT, fd, 0, 0, NULL, 0, st, sizeof(st)) != 0 ||
        (u16(st + 4) & 0177777) != 0100444 || u16(st + 6) != links ||
        u32(st + 8) != size || jnox_tmpfs_native_seek(fd, 0, 0) != 0 ||
        jnox_tmpfs_native_read(fd, data, sizeof(data)) != (long)size) return 0;
    for (size_t i = 0; i < size; ++i) if (data[i] != (byte)record[i]) return 0;
    return jnox_tmpfs_native_read(fd, data, 1) == 0 ? u32(st) : 0;
}

static int peer_state(pid_t pid)
{
    return kill(pid, 0) == -1 ? errno : 0;
}

static int wait_retirement(pid_t pid)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0;
    time_t deadline = now.tv_sec + 60;
    for (;;) {
        int state = peer_state(pid);
        if (state == ESRCH) return 1;
        if (state != EPERM || clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec >= deadline) return 0;
        now.tv_nsec += 50000000;
        if (now.tv_nsec >= 1000000000) { now.tv_nsec -= 1000000000; ++now.tv_sec; }
        int rc;
        do rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &now, NULL); while (rc == EINTR);
        if (rc) return 0;
    }
}

static int seed(int stale)
{
    if (getpid() != 2 || peer_state(4) != EPERM || !seed_file(permanent, owner_record)) return 121;
    if (stale) {
        if (!seed_file(temporary, temp_record)) return 122;
        MARK("SEEDED STALE");
    } else {
        MARK("SEEDED LIVE");
        if (!wait_retirement(4)) return 123;
    }
    return 90;
}

static int authenticated_client(void)
{
    struct display d = {0};
    byte cookie[MOSAIC_COOKIE_SIZE];
    if (read_local_cookie(cookie)) return -1;
    int ok = connect_unix(&d.fd) == 0 && send_setup(d.fd, cookie);
    wipe(cookie, sizeof(cookie));
    return ok && read_setup(&d, 1) == 1 ? d.fd : -1;
}

static int stale_owner(int held, uint32_t old_ino)
{
    int tmp = open_file(temporary, 0);
    uint32_t tmp_ino = verify_file(tmp, temp_record, 1);
    if (!tmp_ino || tmp_ino == old_ino || peer_state(2) != ESRCH) return 126;
    MARK("PRECHECK STALE");
    int client = authenticated_client();
    if (client < 0) return 127;
    int fd = open_file(permanent, 0);
    uint32_t new_ino = verify_file(fd, server_record, 1);
    if (!new_ino || new_ino == old_ino || new_ino == tmp_ino ||
        verify_file(held, owner_record, 0) != old_ino || verify_file(tmp, temp_record, 0) != tmp_ino ||
        open_file(temporary, 0) != -ENOENT) return 128;
    MARK("REPLACED STALE");
    if (close(client) != 0 || !wait_retirement(1)) return 129;
    if (open_file(permanent, 0) != -ENOENT || open_file(temporary, 0) != -ENOENT ||
        verify_file(fd, server_record, 0) != new_ino) return 130;
    if (jnox_tmpfs_native_close(fd) || jnox_tmpfs_native_close(tmp)) return 131;
    MARK("CLEAN STALE");
    return 0;
}

static int live_owner(int held, uint32_t old_ino)
{
    if (peer_state(2) != EPERM || open_file(temporary, 0) != -ENOENT) return 132;
    MARK("PRECHECK LIVE");
    if (!wait_retirement(1) || peer_state(2) != EPERM) return 133;
    int fd = open_file(permanent, 0);
    if (verify_file(fd, owner_record, 1) != old_ino || verify_file(held, owner_record, 1) != old_ino ||
        open_file(temporary, 0) != -ENOENT || jnox_tmpfs_native_close(fd)) return 134;
    static const struct sockaddr_un x11 = { .sun_family = AF_UNIX, .sun_path = "/tmp/.X11-unix/X0" };
    int socket_fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (socket_fd < 0 || connect(socket_fd, (const struct sockaddr *)&x11, sizeof(x11)) != -1 ||
        errno != ENOENT || close(socket_fd) != 0) return 135;
    MARK("PRESERVED LIVE");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || !argv || !argv[1]) return 120;
    int stale = equals(argv[1], "stale");
    if (!stale && !equals(argv[1], "live")) return 120;
    if (getpid() == 2) return seed(stale);
    if (getpid() != 4 || jnox_socket_broker(UNIX_BROKER) != 0) return 124;
    int held = open_file(permanent, 0);
    uint32_t ino = verify_file(held, owner_record, 1);
    if (!ino) return 125;
    int status = stale ? stale_owner(held, ino) : live_owner(held, ino);
    if (status) return status;
    return jnox_tmpfs_native_close(held) == 0 ? 91 : 136;
}
