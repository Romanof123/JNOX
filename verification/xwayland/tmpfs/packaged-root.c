/* Copy bytes from the package into RAM using only public Picolibc descriptors. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define CHECK(expr, code) do { if (!(expr)) return code; } while (0)

static int directory_identity(const char *name, dev_t device)
{
    struct stat path, opened;
    int fd = open(name, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return 0;
    int ok = stat(name, &path) == 0 && fstat(fd, &opened) == 0 && S_ISDIR(path.st_mode) &&
             S_ISDIR(opened.st_mode) && path.st_dev == device && opened.st_dev == device &&
             path.st_ino == opened.st_ino;
    return close(fd) == 0 && ok;
}

int main(void)
{
    const char *image = "/sample.bin", *copy = "/tmp/sample.bin";
    struct stat path, opened, ram;
    unsigned char buf[96] = {0}, second;
    int src = open(image, O_RDONLY | O_NOFOLLOW);
    CHECK(src >= 0 && stat(image, &path) == 0 && fstat(src, &opened) == 0, 161);
    CHECK(path.st_dev == opened.st_dev && path.st_ino == opened.st_ino && S_ISREG(path.st_mode) &&
          (path.st_mode & 0777) == 0444 && path.st_uid == 0 && path.st_gid == 0 &&
          path.st_nlink == 1 && path.st_size >= 65 && path.st_size <= 1024 &&
          path.st_blocks == (path.st_size + 511) / 512, 162);
    CHECK(open(image, O_RDWR) == -1 && errno == EROFS, 163);
    CHECK(write(src, buf, 1) == -1 && errno == EBADF, 164);
    CHECK(fchmod(src, 0666) == -1 && errno == EROFS, 165);
    CHECK(unlink(image) == -1 && errno == EROFS, 166);
    CHECK(rename(image, copy) == -1 && errno == EXDEV, 167);
    CHECK(link(image, copy) == -1 && errno == EXDEV, 168);
    CHECK(open("/tmp/../sample.bin", O_RDONLY) == -1 && errno == EINVAL, 169);
    CHECK(open("/sample.bin/child", O_RDONLY) == -1 && errno == ENOTDIR, 170);
    int empty = open("/empty", O_RDONLY);
    CHECK(empty >= 0 && read(empty, buf, 1) == 0 && close(empty) == 0, 171);
    int alias = fcntl(src, F_DUPFD, 0), fresh = open(image, O_RDONLY);
    CHECK(alias >= 0 && fresh >= 0 && read(src, buf, 2) == 2, 172);
    CHECK(lseek(alias, 0, SEEK_CUR) == 2 && read(fresh, &second, 1) == 1 && second == buf[0], 173);
    CHECK(close(alias) == 0 && close(fresh) == 0 && lseek(src, 0, SEEK_SET) == 0, 174);
    int dst = open(copy, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    CHECK(dst >= 0 && fstat(dst, &ram) == 0 && ram.st_ino != path.st_ino && ram.st_blocks == 2, 175);
    struct stat named_ram;
    CHECK(path.st_dev == 2 && ram.st_dev == 1 && stat(copy, &named_ram) == 0 &&
          named_ram.st_dev == ram.st_dev && named_ram.st_ino == ram.st_ino, 184);
    CHECK(directory_identity("/", path.st_dev) && directory_identity("/tmp", ram.st_dev), 185);
    CHECK(rename(copy, image) == -1 && errno == EXDEV, 176);
    CHECK(link(copy, image) == -1 && errno == EXDEV, 177);
    ssize_t n;
    off_t total = 0;
    while ((n = read(src, buf, sizeof buf)) > 0) {
        CHECK(n <= 64 && write(dst, buf, n) == n, 178);
        total += n;
    }
    CHECK(n == 0 && total == path.st_size && close(src) == 0 && close(dst) == 0, 179);
    return 91;
}
