/* The included functions come directly from the Xwayland tree under test. */
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int Bool;
enum { X_NOTIFY_READ = 1, X_NOTIFY_WRITE = 2, X_NOTIFY_ERROR = 4, DISPLAY_FD = 17 };

struct wl_display {
    int prepared, queued, buffered, blocked, interrupt_once;
    unsigned reads, dispatches, flushes;
};
struct xwl_screen {
    struct wl_display *display;
    int wayland_fd, prepare_read, wait_flush;
};
static struct wl_display display;
static struct xwl_screen screen = { &display, DISPLAY_FD, 0, 0 };
static int mask;
static unsigned registrations;
static void (*notify)(int, int, void *);

static Bool SetNotifyFd(int fd, void (*callback)(int, int, void *), int interest, void *closure)
{
    assert(fd == DISPLAY_FD && closure == &screen && callback);
    notify = callback;
    mask = interest;
    ++registrations;
    return 1;
}

static int wl_display_prepare_read(struct wl_display *d)
{
    assert(!d->prepared);
    if (d->queued) {
        errno = EAGAIN;
        return -1;
    }
    d->prepared = 1;
    return 0;
}

static int wl_display_dispatch_pending(struct wl_display *d)
{
    int queued = d->queued;
    d->queued = 0;
    ++d->dispatches;
    return queued;
}

static int wl_display_read_events(struct wl_display *d)
{
    assert(d->prepared);
    d->prepared = 0;
    ++d->reads;
    ++d->queued;
    return 0;
}

static int wl_display_flush(struct wl_display *d)
{
    ++d->flushes;
    if (d->interrupt_once) {
        d->interrupt_once = 0;
        errno = EINTR;
        return -1;
    }
    if (d->buffered && d->blocked) {
        errno = EAGAIN;
        return -1;
    }
    int sent = d->buffered;
    d->buffered = 0;
    return sent;
}

/* Also allow the original, read-only registration to run as a negative control. */
int wl_display_get_fd(struct wl_display *d) { return DISPLAY_FD; }
int xserver_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    assert(count == 1 && fds[0].fd == DISPLAY_FD && fds[0].events == POLLOUT);
    return display.blocked ? 0 : 1;
}
static void xwl_give_up(const char *message, ...)
{
    fputs(message, stderr);
    exit(EXIT_FAILURE);
}

#include "screen-dispatch.inc"

static void deliver(int ready)
{
    assert((ready & mask) == ready);
    notify(DISPLAY_FD, ready, &screen);
}

int main(void)
{
    /* Initial registration at xwl_screen_init. An empty output queue stays read-only. */
    SetNotifyFd(DISPLAY_FD, socket_handler, X_NOTIFY_READ, &screen);
    xwl_dispatch_events(&screen);
    assert(display.prepared && !screen.wait_flush && registrations == 1 && mask == X_NOTIFY_READ);

    /* A short transfer left bytes in the library. Further sends currently return EAGAIN. */
    display.buffered = 23;
    display.blocked = 1;
    xwl_dispatch_events(&screen);
    assert(screen.wait_flush && display.buffered == 23);
    assert(mask == (X_NOTIFY_READ | X_NOTIFY_WRITE) && registrations == 2);

    deliver(X_NOTIFY_READ);
    assert(display.reads == 1 && display.dispatches == 1 && !screen.prepare_read);
    assert(display.buffered == 23 && screen.wait_flush);
    xwl_dispatch_events(&screen);
    assert(display.prepared && screen.wait_flush && registrations == 2);

    /* No incoming event accompanies this writable wakeup. */
    display.blocked = 0;
    display.interrupt_once = 1;
    unsigned before = display.flushes;
    deliver(X_NOTIFY_WRITE);
    assert(display.flushes == before + 2 && !display.buffered && !screen.wait_flush);
    assert(mask == X_NOTIFY_READ && registrations == 3);
    assert(display.reads == 1 && display.prepared && screen.prepare_read);

    /* When both directions are ready, consume the prepared read and finish flushing. */
    display.blocked = 1;
    display.buffered = 11;
    xwl_dispatch_events(&screen);
    display.blocked = 0;
    deliver(X_NOTIFY_READ | X_NOTIFY_WRITE);
    assert(display.reads == 2 && !screen.prepare_read && !display.prepared);
    assert(!display.buffered && !screen.wait_flush && mask == X_NOTIFY_READ);

    /* An idle read notification without a prepared read must not touch the socket. */
    deliver(X_NOTIFY_READ);
    assert(display.reads == 2 && display.dispatches == 2);
    puts("PASS writable-only wake, readable backpressure, combined readiness and idle");
    return 0;
}
