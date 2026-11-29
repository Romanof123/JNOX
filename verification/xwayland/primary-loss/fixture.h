/* Compiled into os/utils.c only by the primary-loss diagnostic builder. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* ABI, role PID, old inode, old PID, kill errno, new inode, new PID, stage. */
volatile uint64_t jnox_xwl_lock_loss_witness[8];

static uint64_t
trial_fd_inode(int fd, const char record[12], const char expected[12])
{
    struct stat st;
    char tail;
    if (memcmp(record, expected, 11) || read(fd, &tail, 1) != 0 ||
        fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) ||
        (st.st_mode & 07777) != 0444 || st.st_nlink != 1 || st.st_size != 11)
        return 0;
    return st.st_ino;
}

static uint64_t
trial_named_inode(const char expected[12])
{
    char record[12];
    int fd = open("/tmp/.X0-lock", O_RDONLY | O_NOFOLLOW);
    if (fd < 0)
        return 0;
    uint64_t ino = read(fd, record, 11) == 11 ? trial_fd_inode(fd, record, expected) : 0;
    return close(fd) == 0 ? ino : 0;
}

static int
trial_temp_absent(void)
{
    int fd = open("/tmp/.tX0-lock", O_RDONLY | O_NOFOLLOW);
    if (fd < 0)
        return errno == ENOENT;
    close(fd);
    return 0;
}

void jnox_trial_primary_close(void);
void
jnox_trial_primary_close(void)
{
    if (getpid() != 1)
        return;
    uint64_t ino = trial_named_inode("         1\n");
    if (!ino || !trial_temp_absent())
        _exit(87);
    jnox_xwl_lock_loss_witness[0] = 1;
    jnox_xwl_lock_loss_witness[1] = 1;
    jnox_xwl_lock_loss_witness[2] = ino;
    jnox_xwl_lock_loss_witness[3] = 1;
    jnox_xwl_lock_loss_witness[7] = 1;
    _exit(86);
}

static void
trial_removed(uint64_t ino, int query_errno)
{
    jnox_xwl_lock_loss_witness[0] = 1;
    jnox_xwl_lock_loss_witness[1] = 5;
    jnox_xwl_lock_loss_witness[2] = ino;
    jnox_xwl_lock_loss_witness[3] = 1;
    jnox_xwl_lock_loss_witness[4] = query_errno;
    jnox_xwl_lock_loss_witness[7] = 2;
}

static void
trial_installed(void)
{
    if (jnox_xwl_lock_loss_witness[7] != 2)
        return;
    uint64_t ino = trial_named_inode("         5\n");
    if (ino && ino != jnox_xwl_lock_loss_witness[2] && trial_temp_absent()) {
        jnox_xwl_lock_loss_witness[5] = ino;
        jnox_xwl_lock_loss_witness[6] = 5;
        jnox_xwl_lock_loss_witness[7] = 3;
    }
}
