#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "jnox/ipc.h"

#define CHECK(e, code) do { if (!(e)) return code; } while (0)
static const struct sockaddr_un x11 = {AF_UNIX, "/tmp/.X11-unix/X0"};
static const struct sockaddr_un control = {AF_UNIX, "/handoff-control"};
static const char marker[] = "/tmp/retained";
static int stream(void) { return socket(AF_UNIX, SOCK_STREAM, 0); }
static int create(const char *path) { return open(path, O_CREAT | O_EXCL | O_RDWR, 0600); }

static int primary(void)
{
    char byte;
    int x = stream();
    CHECK(x >= 0 && bind(x, (const struct sockaddr *)&x11, sizeof(x11)) == 0 && listen(x, 1) == 0, 101);
    int file = create(marker);
    CHECK(file >= 0 && write(file, "P", 1) == 1, 102);
    CHECK(create("/tmp/unlinked") >= 0 && unlink("/tmp/unlinked") == 0, 103);
    int sync = stream();
    CHECK(sync >= 0 && connect(sync, (const struct sockaddr *)&control, sizeof(control)) == 0, 104);
    CHECK(recv(sync, &byte, 1, 0) == 1 && byte == 'Q', 105);
    return 91; // Leave the listener, its unread SCM_RIGHTS and both files open.
}

static int queue_right(int peer)
{
    union { struct cmsghdr align; unsigned char bytes[CMSG_SPACE(sizeof(int))]; } ancillary = {0};
    char byte = 'R';
    struct iovec iov = {&byte, 1};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = ancillary.bytes,
                         .msg_controllen = sizeof(ancillary.bytes)};
    struct cmsghdr *cmsg = CMSG_FIRSTHDR(&msg);
    int fd = memfd_create("queued", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0 || !cmsg) return 0;
    cmsg->cmsg_level = SOL_SOCKET;
    cmsg->cmsg_type = SCM_RIGHTS;
    cmsg->cmsg_len = CMSG_LEN(sizeof(fd));
    memcpy(CMSG_DATA(cmsg), &fd, sizeof(fd));
    return sendmsg(peer, &msg, 0) == 1 && close(fd) == 0;
}

static int successor(void)
{
    char byte;
    int x = stream();
    CHECK(x >= 0 && bind(x, (const struct sockaddr *)&x11, sizeof(x11)) == -1 && errno == EACCES, 111);
    CHECK(open(marker, O_RDONLY) == -1 && errno == EACCES, 112);
    CHECK(jnox_ipc_trap(204, 3, 1, 0).status == -EACCES, 113);
    int ready = stream();
    CHECK(ready >= 0 && bind(ready, (const struct sockaddr *)&control, sizeof(control)) == 0 &&
          listen(ready, 1) == 0, 114);
    int sync = accept(ready, NULL, NULL);
    CHECK(sync >= 0 && close(ready) == 0, 115);
    CHECK(connect(x, (const struct sockaddr *)&x11, sizeof(x11)) == 0 && queue_right(x), 116);
    CHECK(send(sync, "Q", 1, 0) == 1 && recv(sync, &byte, 1, 0) == 0, 117);
    CHECK(recv(x, &byte, 1, 0) == 0 && close(x) == 0, 118);
    x = stream();
    CHECK(x >= 0 && connect(x, (const struct sockaddr *)&x11, sizeof(x11)) == -1 && errno == ENOENT, 119);
    CHECK(bind(x, (const struct sockaddr *)&x11, sizeof(x11)) == 0 && listen(x, 1) == 0, 120);
    int file = open(marker, O_RDWR);
    CHECK(file >= 0 && read(file, &byte, 1) == 1 && byte == 'P' && write(file, "S", 1) == 1, 121);
    // Four total inodes including the preserved marker; the unlinked inode was reaped.
    CHECK(create("/tmp/a") >= 0 && create("/tmp/b") >= 0 && create("/tmp/c") >= 0, 122);
    // Allocate the entire backing pool simultaneously; a leaked escrow consumes one.
    for (int i = 0; i < 4; i++) CHECK(memfd_create("reclaimed", MFD_CLOEXEC | MFD_ALLOW_SEALING) >= 0, 123);
    return 92;
}

int main(int argc, char **argv)
{
    CHECK(argc == 2 && jnox_socket_broker(2) == 0, 124);
    if (strcmp(argv[1], "primary") == 0) return primary();
    if (strcmp(argv[1], "successor") == 0) return successor();
    return 125;
}
