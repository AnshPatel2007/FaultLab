/* Remove only bulky, completed-run evidence after a host SHA-256 acknowledgement.
 * No recursive deletion, shell interpolation, symlink traversal, or active runs. */
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define ROOT "/data/home/root/faultlab"
static const char *files[] = {"status.json", "config.json", "events.jsonl", "runner.log"};

static int directory(const char *path)
{
    struct stat st;
    return lstat(path, &st) == 0 && S_ISDIR(st.st_mode);
}

static int valid_id(const char *id)
{
    if (!*id || strlen(id) > 80) { return 0; }
    for (; *id; ++id) { if (!isalnum((unsigned char)*id) && *id != '-' && *id != '_') { return 0; } }
    return 1;
}

static int open_run(const char *id)
{
    char path[PATH_MAX];
    if (!valid_id(id) || snprintf(path, sizeof(path), ROOT "/runs/%s", id) < 0 || !directory(path)) { return -1; }
    return open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
}

static int open_file(int run, const char *name, struct stat *st)
{
    const int fd = openat(run, name, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) { return -1; }
    if (fstat(fd, st) != 0 || !S_ISREG(st->st_mode) || st->st_nlink != 1) { close(fd); return -1; }
    return fd;
}

static int terminal(int run)
{
    struct stat st;
    const int fd = open_file(run, files[0], &st);
    if (fd < 0) { return 0; }
    char data[512] = {0};
    const ssize_t count = read(fd, data, sizeof(data)-1);
    close(fd);
    return count > 0 && count == st.st_size &&
        (strstr(data, "\"state\":\"COMPLETE\"") || strstr(data, "\"state\":\"ERROR\""));
}

static int digest(int fd, char hash[65])
{
    int channel[2];
    if (pipe(channel) != 0) { return -1; }
    const pid_t pid = fork();
    if (pid < 0) { close(channel[0]); close(channel[1]); return -1; }
    if (!pid) {
        if (dup2(fd, STDIN_FILENO) < 0 || dup2(channel[1], STDOUT_FILENO) < 0) { _exit(126); }
        close(channel[0]); close(channel[1]);
        execl("/system/bin/openssl", "openssl", "dgst", "-sha256", (char *)NULL);
        _exit(127);
    }
    close(channel[1]);
    char result[256] = {0};
    size_t used = 0;
    ssize_t got;
    while (used < sizeof(result)-1 && (got = read(channel[0], result+used, sizeof(result)-1-used)) > 0) { used += (size_t)got; }
    close(channel[0]);
    int status;
    if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0) { return -1; }
    char *end = result + used;
    while (end > result && isspace((unsigned char)end[-1])) { --end; }
    if (end-result < 64) { return -1; }
    const char *begin = end - 64;
    for (unsigned i=0; i<64; ++i) {
        if (!isxdigit((unsigned char)begin[i])) { return -1; }
        hash[i] = (char)tolower((unsigned char)begin[i]);
    }
    hash[64] = '\0';
    return 0;
}

/* Conveyor deployments include faultlab_probe from protocol version 4; older ones hold the first five. */
static const char *conveyor_bins[] = {"faultlab_runner", "faultlab_sensor", "faultlab_controller", "faultlab_plant", "faultlab_load",
                                      "faultlab_probe"};
#define MAX_DEPLOYED 6U
static const char *service_bins[] = {"faultlab_ipc_check", "faultlab_ipc_server"};

/* Deployment retirement is separate from raw evidence retention. It requires a
 * terminal run whose raw evidence was already acknowledged by the host. */
static int deployment_open(const char *id, int *run, const char ***names, unsigned *count)
{
    *run = open_run(id);
    if (*run < 0 || !terminal(*run) || !directory(ROOT "/deploy")) { return -1; }
    struct stat st;
    int receipt = open_file(*run, "retention.json", &st);
    if (receipt < 0) { return -1; }
    char data[2048] = {0};
    ssize_t got = read(receipt, data, sizeof(data)-1);
    close(receipt);
    if (got <= 0 || got != st.st_size || !strstr(data, "\"host_verified\":true")) { return -1; }
    if (fstatat(*run, "deployment-retention.json", &st, AT_SYMLINK_NOFOLLOW) == 0 || errno != ENOENT) { return -1; }
    char path[PATH_MAX];
    if (snprintf(path, sizeof(path), ROOT "/deploy/%s", id) < 0 || !directory(path)) { return -1; }
    int deploy = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (deploy < 0) { return -1; }
    int service = fstatat(deploy, "faultlab_ipc_check", &st, AT_SYMLINK_NOFOLLOW) == 0;
    int probe = !service && fstatat(deploy, "faultlab_probe", &st, AT_SYMLINK_NOFOLLOW) == 0;
    *names = service ? service_bins : conveyor_bins;
    *count = service ? 2U : (probe ? 6U : 5U);
    DIR *entries = fdopendir(dup(deploy));
    if (!entries) { close(deploy); return -1; }
    unsigned seen = 0;
    int safe = 1;
    struct dirent *entry;
    while ((entry = readdir(entries))) {
        if (strcmp(entry->d_name, ".") == 0 || strcmp(entry->d_name, "..") == 0) { continue; }
        unsigned i;
        for (i=0; i<*count; ++i) { if (strcmp(entry->d_name, (*names)[i]) == 0) { break; } }
        if (i == *count) { safe = 0; break; }
        ++seen;
    }
    closedir(entries);
    if (!safe || seen != *count) { close(deploy); return -1; }
    for (unsigned i=0; i<*count; ++i) {
        int fd = open_file(deploy, (*names)[i], &st);
        if (fd < 0) { close(deploy); return -1; }
        close(fd);
    }
    return deploy;
}

static int deployments(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "list-deployments") == 0) {
        DIR *root = opendir(ROOT "/runs");
        if (!root) { return 2; }
        struct dirent *entry;
        while ((entry = readdir(root))) {
            int run = -1;
            const char **names;
            unsigned count;
            int deploy = deployment_open(entry->d_name, &run, &names, &count);
            if (deploy >= 0) { puts(entry->d_name); close(deploy); }
            if (run >= 0) { close(run); }
        }
        closedir(root);
        return 0;
    }
    const int retire = strcmp(argv[1], "retire-deployment") == 0;
    if (argc < 3 || (!retire && (argc != 3 || strcmp(argv[1], "inspect-deployment") != 0))) { return 3; }
    int run = -1;
    const char **names;
    unsigned count;
    int deploy = deployment_open(argv[2], &run, &names, &count);
    if (deploy < 0 || (retire && argc != (int)count+3)) { return 2; }
    char hashes[MAX_DEPLOYED][65];
    struct stat identities[MAX_DEPLOYED];
    for (unsigned i=0; i<count; ++i) {
        int fd = open_file(deploy, names[i], &identities[i]);
        if (fd < 0 || digest(fd, hashes[i]) != 0) { return 2; }
        close(fd);
        if (retire && strcmp(hashes[i], argv[i+3]) != 0) { fprintf(stderr, "Deployment hash mismatch; retained\n"); return 2; }
        if (!retire) { printf("%s %lld %s\n", names[i], (long long)identities[i].st_size, hashes[i]); }
    }
    if (!retire) { return 0; }
    /* Validate the whole set before writing a receipt or unlinking any file. */
    for (unsigned i=0; i<count; ++i) {
        struct stat now;
        if (fstatat(deploy, names[i], &now, AT_SYMLINK_NOFOLLOW) != 0 ||
            now.st_dev != identities[i].st_dev || now.st_ino != identities[i].st_ino ||
            now.st_size != identities[i].st_size || !S_ISREG(now.st_mode) || now.st_nlink != 1) { return 2; }
    }
    int receipt = openat(run, "deployment-retention.json", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (receipt < 0) { return 2; }
    FILE *out = fdopen(receipt, "w");
    if (!out) { close(receipt); return 2; }
    int failed = fprintf(out, "{\"schema_version\":1,\"host_verified\":true,\"files\":{") < 0;
    for (unsigned i=0; i<count; ++i) {
        if (fprintf(out, "%s\"%s\":\"%s\"", i ? "," : "", names[i], hashes[i]) < 0) { failed=1; }
    }
    if (fprintf(out, "}}\n") < 0 || fflush(out) != 0 || fsync(receipt) != 0) { failed=1; }
    if (fclose(out) != 0 || failed) { return 2; }
    for (unsigned i=0; i<count; ++i) { if (unlinkat(deploy, names[i], 0) != 0) { return 2; } }
    puts("DEPLOYMENT_RETIRED");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2 || !directory(ROOT) || !directory(ROOT "/runs")) { return 3; }
    const int lock = open(ROOT "/active.lock", O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    struct flock owner = {.l_type=F_WRLCK, .l_whence=SEEK_SET};
    if (lock < 0 || fcntl(lock, F_SETLK, &owner) != 0) { fprintf(stderr, "Run active; retention refused\n"); return 2; }
    (void)fcntl(lock, F_SETFD, FD_CLOEXEC);
    if (strcmp(argv[1], "list-deployments") == 0 || strcmp(argv[1], "inspect-deployment") == 0 ||
        strcmp(argv[1], "retire-deployment") == 0) { return deployments(argc, argv); }
    if (argc == 2 && strcmp(argv[1], "list") == 0) {
        DIR *root = opendir(ROOT "/runs");
        if (!root) { return 2; }
        struct dirent *entry;
        while ((entry = readdir(root))) {
            const int run = open_run(entry->d_name);
            if (run < 0) { continue; }
            struct stat st;
            if (terminal(run) && fstatat(run, "retention.json", &st, AT_SYMLINK_NOFOLLOW) != 0 && errno == ENOENT) {
                int all = 1;
                for (unsigned i=0; i<4; ++i) { int fd = open_file(run, files[i], &st); if (fd < 0) { all=0; } else { close(fd); } }
                if (all) { puts(entry->d_name); }
            }
            close(run);
        }
        closedir(root); return 0;
    }
    const int retire = argc == 7 && strcmp(argv[1], "retire") == 0;
    if (!retire && !(argc == 3 && strcmp(argv[1], "inspect") == 0)) { return 3; }
    const int run = open_run(argv[2]);
    if (run < 0 || !terminal(run)) { return 2; }
    char hashes[4][65];
    for (unsigned i=0; i<4; ++i) {
        struct stat st;
        const int fd = open_file(run, files[i], &st);
        if (fd < 0 || digest(fd, hashes[i]) != 0) { return 2; }
        close(fd);
        if (retire && strcmp(hashes[i], argv[i+3]) != 0) { fprintf(stderr, "Hash mismatch; retention refused\n"); return 2; }
        if (!retire) { printf("%s %lld %s\n", files[i], (long long)st.st_size, hashes[i]); }
    }
    if (!retire) { return 0; }
    /* Small status/config and receipt remain on target. Large evidence lives in the
     * verified host archive. Receipt first: interruptions never imply data loss. */
    const int receipt = openat(run, "retention.json", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (receipt < 0) { return 2; }
    FILE *out = fdopen(receipt, "w");
    if (!out) { close(receipt); return 2; }
    int failed = fprintf(out, "{\"schema_version\":1,\"host_verified\":true,\"sha256\":[\"%s\",\"%s\",\"%s\",\"%s\"]}\n",
                         hashes[0], hashes[1], hashes[2], hashes[3]) < 0;
    if (fflush(out) != 0 || fsync(receipt) != 0) { failed = 1; }
    if (fclose(out) != 0 || failed) { return 2; }
    if (unlinkat(run, "events.jsonl", 0) != 0 || unlinkat(run, "runner.log", 0) != 0) { return 2; }
    puts("RETIRED");
    return 0;
}
