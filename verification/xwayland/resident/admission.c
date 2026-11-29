/* Native six-role admission fixture. Primary and successor run the same ELF. */
#include <errno.h>
#include <jnox/boot_resource.h>
#include <jnox/ipc.h>
#include <sys/un.h>
#include <unistd.h>

static const struct sockaddr_un control = {AF_UNIX, "/admission"};
static const struct sockaddr_un compositor = {AF_UNIX, "/compositor"};
static const struct sockaddr_un tiles = {AF_UNIX, "/tiles"};
static const struct sockaddr_un x11 = {AF_UNIX, "/tmp/.X11-unix/X0"};
static volatile unsigned private_marker;
enum { HANDOFF_STALE = -116 }; /* SVC 204 arm result after the one-shot transfer. */

static int check_resource(int pid)
{
    unsigned char data[2] = {0};
    long size = jnox_xauthority_size();
    long copied = jnox_xauthority_read(data, sizeof(data));
    if (pid == 1 || pid == 5) return size == 1 && copied == 1 && data[0] == 'S' && !data[1];
    if (pid == 4) return size == 2 && copied == 2 && data[0] == 'C' && data[1] == 'C';
    return size == -EACCES && copied == -EACCES && !data[0] && !data[1];
}

static int endpoint(const struct sockaddr_un *addr, int listener)
{
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    const struct sockaddr *name = (const struct sockaddr *)addr;
    int rc = listener ? bind(fd, name, sizeof(*addr)) : connect(fd, name, sizeof(*addr));
    if (rc < 0 || (listener && listen(fd, 1) < 0)) return -1;
    return fd;
}

static int deliver(const struct sockaddr_un *addr, char value)
{
    int fd = endpoint(addr, 0);
    return fd >= 0 && send(fd, &value, 1, 0) == 1 && close(fd) == 0;
}

static int survivor(const struct sockaddr_un *addr, int code)
{
    int listener = endpoint(addr, 1);
    if (listener < 0) return 101;
    int peer = accept(listener, NULL, NULL);
    char byte;
    if (peer < 0 || recv(peer, &byte, 1, 0) != 1 || byte != 'S') return 102;
    return code;
}

static int client(char selection)
{
    int exhausted = selection == 'e';
    int armed = exhausted || selection == 'a';
    if (jnox_ipc_trap(209, 5, 0, 0).status != -ESRCH ||
        jnox_ipc_trap(209, 1, 0, 0).status != -EPERM) return 103;
    int listener = endpoint(&control, 1);
    if (listener < 0 || jnox_ipc_trap(204, 3, 1, 5).status != -EACCES) return 104;
    if (armed && jnox_ipc_trap(204, 4, 1, 5).status != 0) return 105;
    int peer = accept(listener, NULL, NULL);
    char byte;
    if (peer < 0 || recv(peer, &byte, 1, 0) != 1 || byte != 'P' ||
        recv(peer, &byte, 1, 0) != 0 || close(peer) < 0) return 106;
    if (jnox_ipc_trap(209, 1, 0, 0).status != -ESRCH) return 107;
    if (armed) {
        int replacement = accept(listener, NULL, NULL);
        if (replacement < 0 || recv(replacement, &byte, 1, 0) != 1 || byte != 'R') return 108;
        if (exhausted) {
            if (jnox_ipc_trap(209, 5, 0, 0).status != -EPERM ||
                send(replacement, "X", 1, 0) != 1) return 118;
            if (recv(replacement, &byte, 1, 0) != 0 ||
                jnox_ipc_trap(209, 5, 0, 0).status != -ESRCH) return 119;
            if (jnox_ipc_trap(204, 4, 1, 5).status != HANDOFF_STALE ||
                close(replacement) < 0) return 120;
        }
    } else if (jnox_ipc_trap(209, 5, 0, 0).status != -ESRCH) return 109;
    if (!deliver(&compositor, 'S') || !deliver(&tiles, 'S')) return 110;
    return exhausted ? 97 : 94;
}

int main(int argc, char **argv)
{
    if (jnox_socket_broker(3) < 0) return 111;
    int pid = getpid();
    if (!check_resource(pid)) return 117;
    switch (pid) {
    case 6: return survivor(&compositor, 90);
    case 2: return survivor(&tiles, 92);
    case 4: return client(argc == 2 ? argv[1][0] : 'u');
    case 1: {
        private_marker = 1;
        if (jnox_ipc_trap(204, 4, 1, 5).status != -EACCES || endpoint(&x11, 1) < 0) return 112;
        int peer = endpoint(&control, 0);
        if (peer < 0 || send(peer, "P", 1, 0) != 1) return 113;
        return 91; /* Leave both sockets open so broker cleanup provides EOF. */
    }
    case 5:
        if (private_marker || jnox_ipc_trap(204, 0, 0, 0).status != 3 ||
            jnox_ipc_trap(209, 1, 0, 0).status != -ESRCH || endpoint(&x11, 1) < 0) return 114;
        if (argc == 2 && argv[1][0] == 'e') {
            int peer = endpoint(&control, 0);
            char byte;
            if (peer < 0 || send(peer, "R", 1, 0) != 1 ||
                recv(peer, &byte, 1, 0) != 1 || byte != 'X') return 121;
            return 96; /* Both descriptors stay open until the process retires. */
        }
        return deliver(&control, 'R') ? 95 : 115;
    default: return 116;
    }
}
