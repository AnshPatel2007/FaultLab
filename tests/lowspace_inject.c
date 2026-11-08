/* Test-only filesystem API fault injection. Never linked into production binaries.
 * LD_PRELOAD is scoped to the explicitly tested native invocation. No disk fill.
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/statvfs.h>

int statvfs(const char *path, struct statvfs *buffer)
{
    const char *mode = getenv("FAULTLAB_TEST_STATVFS");
    if ((strcmp(path, "/data/home/root/faultlab") != 0 &&
         strcmp(path, "/data/home/root/faultlab/runs") != 0) || !mode) {
        fprintf(stderr, "FAULTLAB_TEST unexpected statvfs request\n");
        errno = EIO;
        return -1;
    }
    if (strcmp(mode, "error") == 0) {
        fprintf(stderr, "FAULTLAB_TEST statvfs EIO injected\n");
        errno = EIO;
        return -1;
    }
    if (strcmp(mode, "3mib") != 0) { errno = EINVAL; return -1; }
    memset(buffer, 0, sizeof(*buffer));
    buffer->f_bsize = buffer->f_frsize = 1024;
    buffer->f_blocks = 64 * 1024;
    buffer->f_bfree = buffer->f_bavail = 3 * 1024;
    fprintf(stderr, "FAULTLAB_TEST statvfs 3 MiB injected\n");
    return 0;
}
