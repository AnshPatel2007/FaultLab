#include "conveyor.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sched.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <time.h>
#include <unistd.h>

volatile sig_atomic_t cv_stopping = 0;
static void stop_handler(int signal_number) { (void)signal_number; cv_stopping = 1; }

uint64_t cv_now(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) == -1) { _exit(2); }
    return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

int cv_schedule(int priority)
{
    const struct sched_param requested = {.sched_priority = priority};
    struct sched_param actual;
    return sched_setscheduler(0, SCHED_FIFO, &requested) != -1 &&
        sched_getparam(0, &actual) != -1 && actual.sched_priority == priority &&
        sched_getscheduler(0) == SCHED_FIFO ? 0 : -1;
}

int cv_nonblocking(int fd)
{
    const int flags = fcntl(fd, F_GETFL);
    return flags == -1 ? -1 : fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}

int cv_init(struct cv_context *ctx, enum cv_role role, int priority)
{
    memset(ctx, 0, sizeof(*ctx));
    struct pollfd ready = {.fd = STDIN_FILENO, .events = POLLIN};
    if (poll(&ready, 1, 2000) <= 0 ||
        read(STDIN_FILENO, &ctx->boot, sizeof(ctx->boot)) != (ssize_t)sizeof(ctx->boot) ||
        ctx->boot.magic != CV_MAGIC || ctx->boot.version != CV_VERSION ||
        ctx->boot.role != (unsigned)role || ctx->boot.token == 0 || ctx->boot.generation == 0 ||
        cv_nonblocking(STDIN_FILENO) == -1 || cv_nonblocking(STDOUT_FILENO) == -1 ||
        cv_schedule(priority) == -1) {
        perror("conveyor startup");
        return -1;
    }
    ctx->priority = priority;
    struct sigaction action = {0};
    action.sa_handler = stop_handler;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGTERM, &action, NULL) == -1 || sigaction(SIGINT, &action, NULL) == -1 ||
        signal(SIGPIPE, SIG_IGN) == SIG_ERR) { return -1; }
    return 0;
}

int cv_command_read(struct cv_command_record *command)
{
    const ssize_t count = read(STDIN_FILENO, command, sizeof(*command));
    if (count == -1 && (errno == EAGAIN || errno == EINTR)) { return 0; }
    if (count != (ssize_t)sizeof(*command) || command->magic != CV_MAGIC) {
        cv_stopping = 1;
        return -1;
    }
    return 1;
}

void cv_emit(struct cv_context *ctx, enum cv_type type,
             int64_t a, int64_t b, int64_t c, int64_t d)
{
    const struct cv_event event = {
        CV_MAGIC, CV_VERSION, sizeof(event), ctx->boot.role, type, ctx->boot.generation,
        ctx->boot.token, ++ctx->sequence, cv_now(), ctx->dropped, a, b, c, d
    };
    cv_trace_event(&event);
    /* A single nonblocking write, below PIPE_BUF: no telemetry wait at RT priority. */
    if (write(STDOUT_FILENO, &event, sizeof(event)) != (ssize_t)sizeof(event)) {
        ++ctx->dropped;
        if (errno != EAGAIN && errno != EINTR) { cv_stopping = 1; }
    }
}

void cv_finish(struct cv_context *ctx, int result)
{
    cv_emit(ctx, CV_FINAL, result, (int64_t)ctx->dropped, ctx->priority, 0);
}

int cv_receive(int chid, struct cv_message *message, uint64_t deadline, int *sender)
{
    struct _msg_info info;
    memset(message, 0, sizeof(*message));
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE | TIMER_ABSTIME,
                     NULL, &deadline, NULL) == -1) { return -1; }
    const int rcvid = MsgReceive(chid, message, sizeof(*message), &info);
    if (rcvid > 0 && (info.msglen != sizeof(*message) || info.srcmsglen != sizeof(*message))) {
        (void)MsgError(rcvid, EINVAL);
        errno = EINVAL;
        return -1;
    }
    if (rcvid > 0 && sender != NULL) { *sender = info.pid; }
    return rcvid;
}

int cv_valid(const struct cv_message *message, const struct cv_boot *boot,
             uint32_t kind, uint32_t generation)
{
    return message->magic == CV_MAGIC && message->version == CV_VERSION &&
        message->bytes == sizeof(*message) && message->token == boot->token &&
        message->kind == kind && message->generation == generation && message->sequence > 0;
}

int cv_rpc(int connection, const struct cv_message *request,
           struct cv_message *reply, int bounded)
{
    const uint64_t timeout = CV_RPC_TIMEOUT;
    memset(reply, 0, sizeof(*reply));
    if (bounded && TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY,
                               NULL, &timeout, NULL) == -1) { return -1; }
    /* No clock, logging or other kernel call may be inserted here. */
    return MsgSend(connection, request, sizeof(*request), reply, sizeof(*reply));
}

struct cv_message cv_request(const struct cv_context *ctx, uint32_t kind,
                             uint64_t sequence, uint32_t generation)
{
    const struct cv_message message = {
        CV_MAGIC, CV_VERSION, sizeof(message), kind, ctx->boot.token,
        sequence, cv_now(), generation, 0, 0
    };
    return message;
}

int cv_sleep_until(uint64_t deadline)
{
    const struct timespec when = {(time_t)(deadline / UINT64_C(1000000000)),
                                 (long)(deadline % UINT64_C(1000000000))};
    return clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &when, NULL);
}

const char *cv_role_name(unsigned role)
{
    static const char *names[] = {"runner", "sensor", "controller", "plant", "load_0", "load_1", "load_2", "load_3",
                                  "probe"};
    _Static_assert(sizeof(names) / sizeof(names[0]) == CV_ROLE_COUNT, "Every role has a name");
    return role < sizeof(names) / sizeof(names[0]) ? names[role] : "invalid";
}

const char *cv_event_name(unsigned type)
{
    static const char *names[] = {"invalid", "ready", "tick", "sample", "state", "armed",
        "fault_detected", "brake_applied", "stationary", "plant_state", "lease_expired",
        "hook_before", "hook_after", "final", "error", "discontinuity", "run_start",
        "fault_requested", "fault_stopped", "fault_released", "rearm_requested",
        "rearm_rejected", "measurement_end", "child_exit", "cleanup", "run_end", "aborted",
        "hook_crash", "crash_killed", "sensor_exit", "restart_scheduled", "restart_attempt",
        "restart_failed", "restart_exhausted", "sensor_endpoint", "sensor_connected",
        "sensor_disconnected", "sensor_validated", "start_failed", "endpoint_rejected",
        "start_blocked", "sensor_connect_failed", "load_requested", "load_begin", "load_sample", "load_end",
        "hook_delay", "delay_end", "probe_window", "probe_stall", "probe_summary", "probe_histogram",
        "probe_dropped", "load_continuity"};
    _Static_assert(sizeof(names) / sizeof(names[0]) == CV_LAST_EVENT + 1, "Every event type has a name");
    return type < sizeof(names) / sizeof(names[0]) ? names[type] : "invalid";
}
