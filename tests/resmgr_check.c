/* Target-only resource-manager regression. Run only while FaultLab is idle.
 * Owns /dev/faultlab for its short process lifetime; starts no experiment. */
#include "runner_resmgr.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#define REQUIRE(condition) do { if (!(condition)) { \
    fprintf(stderr, "FAIL line %d: %s (errno %d)\n", __LINE__, #condition, errno); return 1; \
} } while (0)

static const char first[] = "phase before-fault\nelapsed_ms 1234\n";
static const char second[] = "phase after-fault\nelapsed_ms 56789\n";
static int command_fd, answer_fd;

static int command(char value)
{
    int answer = -1;
    if (write(command_fd, &value, 1) != 1 || read(answer_fd, &answer, sizeof(answer)) != sizeof(answer)) { return -1; }
    return answer;
}

static int check_client(void)
{
    REQUIRE(command('R') == 0);
    const int old = open("/dev/faultlab/status", O_RDONLY);
    REQUIRE(old >= 0);
    char text[1024] = {0};
    REQUIRE(read(old, text, 1) == 1);
    REQUIRE(command('P') == 0);
    for (size_t i = 1; i < sizeof(first) - 1; ++i) { REQUIRE(read(old, text + i, 1) == 1); }
    REQUIRE(memcmp(text, first, sizeof(first) - 1) == 0);
    REQUIRE(read(old, text, 1) == 0);
    REQUIRE(lseek(old, 1048576, SEEK_SET) == 1048576);
    REQUIRE(read(old, text, sizeof(text)) == 0);
    REQUIRE(lseek(old, 0, SEEK_SET) == 0);
    REQUIRE(read(old, text, sizeof(text)) == (ssize_t)sizeof(first) - 1);
    REQUIRE(memcmp(text, first, sizeof(first) - 1) == 0);
    REQUIRE(close(old) == 0);
    const int fresh = open("/dev/faultlab/status", O_RDONLY);
    REQUIRE(fresh >= 0);
    REQUIRE(read(fresh, text, sizeof(text)) == (ssize_t)sizeof(second) - 1);
    REQUIRE(memcmp(text, second, sizeof(second) - 1) == 0);
    REQUIRE(close(fresh) == 0);

    const int control = open("/dev/faultlab/control", O_WRONLY);
    REQUIRE(control >= 0);
    const char embedded_nul[] = "abort\0junk";
    REQUIRE(write(control, embedded_nul, sizeof(embedded_nul) - 1) == -1 && errno == EINVAL);
    REQUIRE(command('T') == FL_REQUEST_NONE);
    REQUIRE(write(control, "rearm\n", 6) == 6);
    REQUIRE(command('T') == FL_REQUEST_REARM);
    REQUIRE(write(control, "rearm\n", 6) == 6);
    REQUIRE(write(control, "abort\n", 6) == 6);
    REQUIRE(command('T') == FL_REQUEST_ABORT);
    REQUIRE(command('C') == 0);
    REQUIRE(write(control, "rearm\n", 6) == -1 && errno == EBUSY);
    REQUIRE(close(control) == 0);
    puts("PASS: immutable snapshots, small reads, seek/EOF, reopen, strict controls, abort precedence, closed controls");
    return 0;
}

int main(void)
{
    /* The client must be a separate process: production intentionally does not
     * register _RESMGR_FLAG_SELF. Fork before creating the dispatch thread. */
    const int owner = open("/data/home/root/faultlab/active.lock", O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    struct flock ownership = {.l_type=F_WRLCK, .l_whence=SEEK_SET};
    REQUIRE(owner >= 0 && fcntl(owner, F_SETLK, &ownership) == 0);
    int commands[2], answers[2];
    REQUIRE(pipe(commands) == 0 && pipe(answers) == 0);
    const pid_t child = fork();
    REQUIRE(child >= 0);
    alarm(10);
    if (child == 0) {
        close(commands[0]); close(answers[1]); close(owner);
        command_fd = commands[1]; answer_fd = answers[0];
        return check_client();
    }
    close(commands[1]); close(answers[0]);
    REQUIRE(fl_resmgr_start() == 0);
    fl_resmgr_publish(first, sizeof(first) - 1);
    char request;
    while (read(commands[0], &request, 1) == 1) {
        int answer = 0;
        if (request == 'P') { fl_resmgr_publish(second, sizeof(second) - 1); }
        else if (request == 'T') { answer = fl_resmgr_take_request(); }
        else if (request == 'C') { fl_resmgr_close_controls(); }
        else if (request != 'R') { answer = -1; }
        REQUIRE(write(answers[1], &answer, sizeof(answer)) == sizeof(answer));
    }
    int status;
    REQUIRE(waitpid(child, &status, 0) == child);
    REQUIRE(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    REQUIRE(close(owner) == 0);
    return 0;
}
