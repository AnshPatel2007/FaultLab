/* Compiled only into the separate diagnostic build. */
#include "conveyor.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <sys/trace.h>
#include <sys/wait.h>
#include <unistd.h>

void cv_trace_event(const struct cv_event *event)
{
    /* No per-cycle instrumentation; retain only fault-response boundaries.
       Never called between TimerTimeout and its blocking operation. */
    switch (event->type) {
        case CV_FAULT_REQUESTED: case CV_HOOK_BEFORE: case CV_HOOK_AFTER:
        case CV_HOOK_CRASH: case CV_FAULT_STOPPED: case CV_FAULT_DETECTED:
        case CV_BRAKE_APPLIED: case CV_STATIONARY: break;
        default: return;
    }
    const int saved_errno = errno;
    char marker[256];
    const int length = snprintf(marker, sizeof(marker),
        "FL1|%s|%u|%" PRIu64 "|%" PRIu64 "|%s|%ld|%" PRIu64,
        cv_role_name(event->role), event->generation, event->sequence,
        event->time_ns, cv_event_name(event->type), (long)getpid(), event->token);
    if (length > 0 && (size_t)length < sizeof(marker)) {
        (void)TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 777, marker);
    }
    /* Missing markers fail correlation; they never alter the recorded error. */
    errno = saved_errno;
}

pid_t cv_trace_start(const char *directory)
{
    const pid_t logger = fork();
    if (logger != 0) { return logger; }
    char path[PATH_MAX], log_path[PATH_MAX];
    if (snprintf(path, sizeof(path), "%s/diagnostic.kev", directory) >= (int)sizeof(path) ||
        snprintf(log_path, sizeof(log_path), "%s/trace.log", directory) >= (int)sizeof(log_path)) { _exit(126); }
    const int log = open(log_path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (log == -1 || dup2(log, STDOUT_FILENO) == -1 || dup2(log, STDERR_FILENO) == -1) { _exit(126); }
    close(log);
    /* Own child/group only. tracelogger owns the exclusive kernel logger slot.
       Keep thread (including SEND/REPLY) and process/user events. */
    execlp("tracelogger", "tracelogger", "-s", "3", "-S", "1M", "-n", "0",
           "-F", "1", "-F", "2", "-F", "6", "-F", "7", "-f", path, (char *)NULL);
    _exit(127);
}

void cv_trace_finish(const char *directory, pid_t logger)
{
    int status = 0, forced = 0, code = -1;
    if (logger > 0) {
        pid_t result;
        do { result = waitpid(logger, &status, WNOHANG); } while (result == -1 && errno == EINTR);
        if (result == 0) {
            /* Unreaped child: PID cannot have been reused. Watchdog also owns
               this process group if the runner itself is lost. */
            forced = 1;
            (void)kill(logger, SIGKILL);
            do { result = waitpid(logger, &status, 0); } while (result == -1 && errno == EINTR);
        }
        if (result == logger && WIFEXITED(status)) { code = WEXITSTATUS(status); }
    }
    char path[PATH_MAX];
    if (snprintf(path, sizeof(path), "%s/trace.json", directory) >= (int)sizeof(path)) { return; }
    FILE *file = fopen(path, "w");
    if (file == NULL) { return; }
    (void)fprintf(file, "{\"schema_version\":1,\"diagnostic_only\":true,\"logger_pid\":%ld,"
        "\"logger_exit_code\":%d,\"forced_cleanup\":%s,\"seconds_limit\":3,\"bytes_limit\":1048576}\n",
        (long)logger, code, forced ? "true" : "false");
    (void)fclose(file);
}
