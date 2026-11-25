#include "conveyor.h"
#include "runner_resmgr.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* Declared experiment: profile, fault kind and timing. Validated once in main(). */
struct plan {
    int hardened, hook, rearm_ms;   /* hook: 0 none, 1 before, 2 after, 3 crash, 4 cpu, 5 delay */
    unsigned restart_failures, restart_failure_mode, fault_ms, release_ms;
    int64_t delay_ns;
};
struct child {
    pid_t pid;
    int events, commands, ready, reaped, stopped, final, eof, kill_reason, load_ended;
    uint32_t generation;
    uint64_t sequence;
    struct cv_endpoint endpoint;
};
struct run {
    struct cv_context ctx;
    struct child children[CV_ROLE_COUNT];
    FILE *events;
    uint64_t received, moving_since, start, fault_time, restart_due, attempt_deadline;
    unsigned attempts, restart_failures, restart_failure_mode;
    int restart_pending, endpoint_sent, recovery_ok, restart_exhausted;
    int failed, controller_running, hook, rearm_ms, aborted;
    int controller_state, control_device;   /* latest controller state; /dev/faultlab attached */
    int64_t plant_speed;                     /* latest measured plant speed, um/s */
    unsigned load_count;
    const char *directory;
};

static int make_path(char *out, size_t size, const char *directory, const char *name)
{
    const int count = snprintf(out, size, "%s/%s", directory, name);
    return count < 0 || (size_t)count >= size ? -1 : 0;
}

static void store_event(struct run *run, const struct cv_event *event)
{
    if (fprintf(run->events,
        "{\"schema_version\":1,\"run_id\":\"%s\",\"receive_sequence\":%" PRIu64 ","
        "\"role\":\"%s\",\"generation\":%u,\"sequence\":%" PRIu64 ","
        "\"time_ns\":\"%" PRIu64 "\",\"event\":\"%s\",\"dropped\":%" PRIu64 ","
        "\"a\":\"%" PRId64 "\",\"b\":\"%" PRId64 "\",\"c\":\"%" PRId64 "\",\"d\":\"%" PRId64 "\"}\n",
        strrchr(run->directory, '/') + 1, ++run->received, cv_role_name(event->role),
        event->generation, event->sequence, event->time_ns, cv_event_name(event->type),
        event->dropped, event->a, event->b, event->c, event->d) < 0) {
        run->failed = 1;
    }
}

static uint64_t emit(struct run *run, enum cv_type type, int64_t a, int64_t b, int64_t c, int64_t d)
{
    const struct cv_event event = {CV_MAGIC, CV_VERSION, sizeof(event), CV_RUNNER, type, 1,
        run->ctx.boot.token, ++run->ctx.sequence, cv_now(), 0, a, b, c, d};
    cv_trace_event(&event);
    store_event(run, &event);
    return event.time_ns;
}

static int send_command(struct run *run, enum cv_role role, enum cv_command kind, int64_t value)
{
    struct child *child = &run->children[role];
    const struct cv_command_record command = {.magic=CV_MAGIC, .kind=kind, .value=value};
    if (child->pid <= 0 || child->reaped ||
        write(child->commands, &command, sizeof(command)) != (ssize_t)sizeof(command)) {
        run->failed = 1;
        emit(run, CV_ERROR, errno, role, kind, 0);
        return -1;
    }
    return 0;
}

static void send_endpoint(struct run *run, enum cv_command kind, struct cv_endpoint endpoint)
{
    struct child *controller = &run->children[CV_CONTROLLER];
    const struct cv_command_record command = {.magic=CV_MAGIC, .kind=kind, .endpoint=endpoint};
    if (controller->pid <= 0 || controller->reaped ||
        write(controller->commands, &command, sizeof(command)) != (ssize_t)sizeof(command)) {
        run->failed = 1; emit(run, CV_ERROR, errno, CV_CONTROLLER, kind, 0);
    }
}

static void exhaust_restarts(struct run *run, int reason)
{
    if (!run->restart_exhausted) {
        run->restart_exhausted = 1;
        run->restart_pending = 0;
        emit(run, CV_RESTART_EXHAUSTED, run->attempts, run->children[CV_SENSOR].generation, reason, 0);
    }
}

static void queue_restart(struct run *run)
{
    static const unsigned backoff_ms[CV_RESTART_LIMIT] = {100, 250, 500};
    if (run->attempts >= CV_RESTART_LIMIT) { exhaust_restarts(run, 1); return; }
    if (cv_now() >= run->fault_time + CV_RESTART_DEADLINE) { exhaust_restarts(run, 2); return; }
    const unsigned delay = backoff_ms[run->attempts];
    run->restart_due = cv_now() + delay * CV_MS;
    run->restart_pending = 1;
    emit(run, CV_RESTART_SCHEDULED, run->attempts + 1, run->children[CV_SENSOR].generation + 1,
         delay, (int64_t)run->restart_due);
}

static int launch(struct run *run, enum cv_role role)
{
    int events[2], commands[2];
    if (pipe(events) == -1) { return -1; }
    if (pipe(commands) == -1) { close(events[0]); close(events[1]); return -1; }
    for (unsigned i = 0; i < 2; ++i) {
        (void)fcntl(events[i], F_SETFD, FD_CLOEXEC);
        (void)fcntl(commands[i], F_SETFD, FD_CLOEXEC);
    }
    char executable[PATH_MAX];
    if (snprintf(executable, sizeof(executable), "./faultlab_%s", CV_IS_LOAD(role) ? "load" : cv_role_name(role)) < 0) { return -1; }
    const pid_t pid = fork();
    if (pid == -1) { close(events[0]); close(events[1]); close(commands[0]); close(commands[1]); return -1; }
    if (pid == 0) {
        if (dup2(events[1], STDOUT_FILENO) == -1 || dup2(commands[0], STDIN_FILENO) == -1) { _exit(126); }
        close(events[0]); close(events[1]); close(commands[0]); close(commands[1]);
        char cpu[2] = {(char)('0' + role - CV_LOAD0), '\0'};
        if (CV_IS_LOAD(role)) { execl(executable, executable, cpu, (char *)NULL); }
        else { execl(executable, executable, (char *)NULL); }
        _exit(127);
    }
    close(events[1]); close(commands[0]);
    struct child *child = &run->children[role];
    if (child->generation == 0) { child->generation = 1; }
    child->pid = pid;
    child->events = events[0];
    child->commands = commands[1];
    if (cv_nonblocking(child->events) == -1 || cv_nonblocking(child->commands) == -1) { return -1; }
    struct cv_boot boot = run->ctx.boot;
    boot.role = role;
    boot.generation = child->generation;
    boot.fail_start = role == CV_SENSOR && child->generation > 1 && run->attempts <= run->restart_failures
                      ? run->restart_failure_mode : 0;
    boot.sensor = run->children[CV_SENSOR].endpoint;
    boot.plant = run->children[CV_PLANT].endpoint;
    if (role == CV_SENSOR && child->generation > 1) {
        run->attempt_deadline = cv_now() + CV_RESTART_READY;
        emit(run, CV_RESTART_ATTEMPT, run->attempts, child->generation, pid, (int64_t)run->attempt_deadline);
    }
    return write(child->commands, &boot, sizeof(boot)) == (ssize_t)sizeof(boot) ? 0 : -1;
}

static void drain(struct run *run, int cleaning)
{
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        struct child *child = &run->children[role];
        if (child->pid <= 0) { continue; }
        for (unsigned count = 0; count < 128; ++count) {
            struct cv_event event;
            const ssize_t size = read(child->events, &event, sizeof(event));
            if (size == 0) { child->eof = 1; break; }
            if (size == -1 && (errno == EAGAIN || errno == EINTR)) { break; }
            if (size != (ssize_t)sizeof(event) || event.magic != CV_MAGIC || event.version != CV_VERSION ||
                event.bytes != sizeof(event) || event.role != role || event.token != run->ctx.boot.token ||
                event.generation != child->generation || event.type < CV_READY || event.type > CV_LAST_EVENT) {
                run->failed = 1; emit(run, CV_ERROR, EPROTO, role, 0, 0); break;
            }
            if (event.sequence != child->sequence + 1 || event.dropped != 0) { run->failed = 1; }
            child->sequence = event.sequence;
            store_event(run, &event);
            if (event.type == CV_READY) {
                const int expected = CV_IS_LOAD(role) ? 5 : role == CV_PROBE ? CV_PROBE_PRIORITY :
                                     (role == CV_PLANT ? 50 : (role == CV_CONTROLLER ? 40 : 30));
                if (child->ready || event.a != child->pid || event.c != expected) { run->failed = 1; }
                child->ready = 1;
                child->endpoint = (struct cv_endpoint){child->pid, (int32_t)event.b, child->generation, 0};
            } else if (event.type == CV_FINAL) {
                if (child->final || event.a != 0 || event.b != 0) { run->failed = 1; }
                child->final = 1;
            } else if (event.type == CV_LOAD_END && CV_IS_LOAD(role)) {
                child->load_ended = event.d == 0;
            } else if (event.type == CV_ERROR) { run->failed = 1; }
            else if (role == CV_CONTROLLER && event.type == CV_STATE) {
                run->controller_running = event.a == CV_RUNNING;
                run->controller_state = (int)event.a;
            }
            else if (role == CV_CONTROLLER && event.type == CV_SENSOR_CONNECT_FAILED) {
                struct child *sensor = &run->children[CV_SENSOR];
                if (sensor->pid == event.a && sensor->generation == event.c && !sensor->reaped && sensor->kill_reason == 0) {
                    if (kill(sensor->pid, SIGKILL) == -1) { run->failed = 1; }
                    else { sensor->kill_reason = 4; }
                }
            }
            else if (role == CV_CONTROLLER && event.type == CV_SENSOR_VALIDATED && event.a > 1 &&
                     event.a == run->children[CV_SENSOR].generation && event.b == run->children[CV_SENSOR].pid &&
                     event.c >= CV_VALID_SAMPLES && run->endpoint_sent) { run->recovery_ok = 1; }
            if (role == CV_PLANT && event.type == CV_PLANT_STATE) { run->plant_speed = event.a; }
            if (role == CV_PLANT && event.type == CV_PLANT_STATE && run->start == 0) {
                if (event.a == CV_SPEED && event.c == 0 && run->controller_running) {
                    if (run->moving_since == 0) { run->moving_since = event.time_ns; }
                    if (event.time_ns - run->moving_since >= 100 * CV_MS) {
                        run->start = emit(run, CV_RUN_START, (int64_t)run->moving_since, (int64_t)event.time_ns, CV_SPEED, 0);
                    }
                } else { run->moving_since = 0; }
            }
        }
        if (!child->reaped) {
            int status;
            const pid_t observed = waitpid(child->pid, &status, WNOHANG | WUNTRACED);
            if (observed == child->pid && WIFSTOPPED(status)) {
                child->stopped = 1;
                emit(run, CV_FAULT_STOPPED, role, child->pid, WSTOPSIG(status), 0);
                if (role != CV_SENSOR || WSTOPSIG(status) != SIGSTOP) { run->failed = 1; }
                else if (!cleaning && run->hook == 3 && run->fault_time != 0 && child->generation == 1) {
                    if (kill(child->pid, SIGKILL) == -1) { run->failed = 1; }
                    else {
                        child->kill_reason = 1;
                        child->stopped = 0;
                        emit(run, CV_CRASH_KILLED, child->pid, child->generation, SIGKILL, 0);
                    }
                }
            } else if (observed == child->pid) {
                child->reaped = 1;
                const int code = WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status);
                emit(run, CV_CHILD_EXIT, role, child->pid, code, cleaning);
                if (!cleaning && role == CV_SENSOR && run->hook == 3 && run->fault_time != 0 &&
                    ((child->generation == 1 && child->kill_reason == 1 && code == -SIGKILL) || child->generation > 1)) {
                    emit(run, CV_SENSOR_EXIT, child->pid, child->generation, code, child->kill_reason);
                    if (child->ready && (child->generation == 1 || run->endpoint_sent)) {
                        send_endpoint(run, CV_SENSOR_DOWN, child->endpoint);
                    }
                    if (child->generation > 1) {
                        emit(run, CV_RESTART_FAILED, run->attempts, child->generation, code, child->kill_reason);
                    }
                    run->endpoint_sent = 0;
                    run->recovery_ok = 0;
                    if (!run->restart_exhausted) { queue_restart(run); }
                } else if ((!cleaning && !(CV_IS_LOAD(role) && child->load_ended && child->final)) ||
                           !WIFEXITED(status) || code != 0) { run->failed = 1; }
            } else if (observed == -1) { run->failed = 1; }
        }
    }
    if (fflush(run->events) != 0) { run->failed = 1; }
}

static void restart_tick(struct run *run)
{
    if (run->hook != 3 || run->fault_time == 0 || run->restart_exhausted || run->failed) { return; }
    struct child *sensor = &run->children[CV_SENSOR];
    const uint64_t now = cv_now();
    if (!run->recovery_ok && now >= run->fault_time + CV_RESTART_DEADLINE) {
        exhaust_restarts(run, 2); return;
    }
    if (run->restart_pending && now >= run->restart_due && sensor->reaped && sensor->eof) {
        const uint32_t generation = sensor->generation + 1;
        close(sensor->events); close(sensor->commands);
        *sensor = (struct child){.generation=generation};
        run->restart_pending = 0;
        ++run->attempts;
        if (launch(run, CV_SENSOR) == -1) {
            emit(run, CV_ERROR, errno, CV_SENSOR, run->attempts, 0); run->failed = 1; return;
        }
    }
    if (sensor->generation > 1 && !sensor->reaped) {
        if (!run->endpoint_sent && sensor->kill_reason == 0 && now >= run->attempt_deadline) {
            if (kill(sensor->pid, SIGKILL) == -1) { run->failed = 1; }
            else { sensor->kill_reason = 3; }
        } else if (sensor->ready && !run->endpoint_sent && sensor->kill_reason == 0) {
            /* Publish only a validated ready endpoint from this owned generation. */
            emit(run, CV_SENSOR_ENDPOINT, sensor->pid, sensor->endpoint.chid, sensor->generation, run->attempts);
            send_endpoint(run, CV_SENSOR_UP, sensor->endpoint);
            run->endpoint_sent = 1;
        }
    }
}

static int all_reaped(const struct run *run)
{
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        if (run->children[role].pid > 0 && !run->children[role].reaped) { return 0; }
    }
    return 1;
}

static void cleanup(struct run *run)
{
    emit(run, CV_CLEANUP, 0, 0, 0, 0);
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        struct child *child = &run->children[role];
        if (child->pid > 0 && !child->reaped && child->stopped) {
            (void)kill(child->pid, SIGCONT); child->stopped = 0;
        }
    }
    if (run->children[CV_CONTROLLER].pid > 0 && !run->children[CV_CONTROLLER].reaped) {
        (void)send_command(run, CV_CONTROLLER, CV_SHUTDOWN, 0);
        const uint64_t deadline = cv_now() + 500 * CV_MS;
        while (!run->children[CV_CONTROLLER].reaped && cv_now() < deadline) {
            drain(run, 1); (void)cv_sleep_until(cv_now() + CV_PERIOD);
        }
    }
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        if (run->children[role].pid > 0 && !run->children[role].reaped) {
            (void)send_command(run, (enum cv_role)role, CV_SHUTDOWN, 0);
        }
    }
    const uint64_t deadline = cv_now() + 1000 * CV_MS;
    while (!all_reaped(run) && cv_now() < deadline) { drain(run, 1); (void)cv_sleep_until(cv_now() + CV_PERIOD); }
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        struct child *child = &run->children[role];
        if (child->pid > 0 && !child->reaped) {
            /* Only an unreaped child can be signalled: its PID cannot have been reused. */
            (void)kill(child->pid, SIGKILL);
            (void)waitpid(child->pid, NULL, 0);
            child->reaped = 1;
            run->failed = 1;
            emit(run, CV_CHILD_EXIT, role, child->pid, -SIGKILL, 1);
        }
    }
    drain(run, 1);
    for (unsigned role = CV_SENSOR; role < CV_ROLE_COUNT; ++role) {
        const struct child *child = &run->children[role];
        const int expected_dead_sensor = role == CV_SENSOR && run->hook == 3 && child->reaped &&
                                        (run->restart_pending || run->restart_exhausted);
        if (child->pid > 0 && !child->final && !expected_dead_sensor) { run->failed = 1; }
        if (run->children[role].pid > 0) { close(run->children[role].commands); close(run->children[role].events); }
    }
}

static int consume_marker(const char *directory, const char *name)
{
    char path[PATH_MAX];
    if (make_path(path, sizeof(path), directory, name) == -1) { return 0; }
    return unlink(path) == 0;
}

/* Text snapshot for `cat /dev/faultlab/status`; refreshed every runner cycle. */
static void publish_status(const struct run *run, const struct plan *plan, const char *phase, uint64_t elapsed)
{
    static const char *const states[] = {"DISARMED", "RUNNING", "STOP_LATCHED", "RECOVERING"};
    static const char *const hooks[] = {"none", "stall before MsgReceive", "stall after MsgReceive",
                                        "crash", "cpu pressure, no sensor fault", "slow reply"};
    char text[512];
    const int state = run->controller_state;
    char fault[96];
    if (plan->hook == 0 || plan->hook == 4) {   /* none / cpu: no sensor fault in the plan */
        (void)snprintf(fault, sizeof(fault), "%s", hooks[plan->hook]);
    } else if (plan->hook == 3) {               /* crash: no release, recovery is a new process */
        (void)snprintf(fault, sizeof(fault), "crash at %u ms", plan->fault_ms);
    } else {
        (void)snprintf(fault, sizeof(fault), "%s at %u ms until %u ms", hooks[plan->hook], plan->fault_ms, plan->release_ms);
        if (plan->hook == 5) {
            const size_t used = strlen(fault);
            (void)snprintf(fault + used, sizeof(fault) - used, ", %" PRId64 " ms per reply", plan->delay_ns / (int64_t)CV_MS);
        }
    }
    const int length = snprintf(text, sizeof(text),
        "run %s\nphase %s\nelapsed_ms %" PRIu64 "\nfault %s\ncontroller %s\nsensor_generation %u\n"
        "plant_speed_um_s %" PRId64 "\ncontrol: echo rearm|abort > /dev/faultlab/control\n",
        strrchr(run->directory, '/') + 1, phase, run->start ? elapsed / CV_MS : 0, fault,
        state >= 0 && state <= 3 ? states[state] : "UNKNOWN",
        run->children[CV_SENSOR].generation, run->plant_speed);
    if (length > 0) { fl_resmgr_publish(text, (size_t)length < sizeof(text) ? (size_t)length : sizeof(text) - 1); }
}

static int run_experiment(const char *directory, const struct plan *plan)
{
    const int hook = plan->hook, rearm_ms = plan->rearm_ms;
    struct run run = {.directory = directory, .hook = hook, .rearm_ms = rearm_ms,
                      .restart_failures=plan->restart_failures, .restart_failure_mode=plan->restart_failure_mode};
    run.ctx.boot = (struct cv_boot){.magic=CV_MAGIC, .version=CV_VERSION, .hardened=(unsigned)plan->hardened,
                                  .token=cv_now() ^ (uint64_t)getpid(), .generation=1};
    run.load_count = hook == 4 ? (unsigned)sysconf(_SC_NPROCESSORS_ONLN) : 0;
    if (run.load_count > CV_MAX_CPUS) { return 2; }
    char path[PATH_MAX];
    if (cv_schedule(20) == -1 || make_path(path, sizeof(path), directory, "events.jsonl") == -1 ||
        (run.events = fopen(path, "w")) == NULL) { return 2; }
    (void)fcntl(fileno(run.events), F_SETFD, FD_CLOEXEC);
    (void)signal(SIGPIPE, SIG_IGN);
    /* /dev/faultlab is an extra control path; marker-file controls keep working without it. */
    run.control_device = fl_resmgr_start() == 0;
    if (!run.control_device) {
        fprintf(stderr, "faultlab: /dev/faultlab unavailable (%s); marker-file controls still work\n", strerror(errno));
    }
    publish_status(&run, plan, "preparing", 0);
    const uint64_t ready_deadline = cv_now() + 3000 * CV_MS;
    /* The testbed probe starts first so it observes the platform for the whole experiment. */
    if (launch(&run, CV_PROBE) == -1) { run.failed = 1; }
    for (unsigned cpu = 0; cpu < run.load_count; ++cpu) {
        if (launch(&run, (enum cv_role)(CV_LOAD0 + cpu)) == -1) { run.failed = 1; }
    }
    if (launch(&run, CV_PLANT) == -1 || launch(&run, CV_SENSOR) == -1) { run.failed = 1; }
    while (!run.failed && (!run.children[CV_PLANT].ready || !run.children[CV_SENSOR].ready ||
                           !run.children[CV_PROBE].ready) && cv_now() < ready_deadline) {
        drain(&run, 0); (void)cv_sleep_until(cv_now() + CV_PERIOD);
    }
    if (run.failed || !run.children[CV_PLANT].ready || !run.children[CV_SENSOR].ready ||
        !run.children[CV_PROBE].ready || launch(&run, CV_CONTROLLER) == -1) { run.failed = 1; }
    while (!run.failed && !run.children[CV_CONTROLLER].ready && cv_now() < ready_deadline) {
        drain(&run, 0); (void)cv_sleep_until(cv_now() + CV_PERIOD);
    }
    if (!run.children[CV_CONTROLLER].ready) { run.failed = 1; }
    for (unsigned cpu = 0; cpu < run.load_count && !run.failed; ++cpu) {
        while (!run.children[CV_LOAD0+cpu].ready && !run.failed && cv_now() < ready_deadline) {
            drain(&run, 0); (void)cv_sleep_until(cv_now() + CV_PERIOD);
        }
        if (!run.children[CV_LOAD0+cpu].ready) { run.failed = 1; }
    }
    if (!run.failed) { (void)send_command(&run, CV_CONTROLLER, CV_ARM, 0); }
    while (!run.failed && run.start == 0 && cv_now() < ready_deadline) {
        drain(&run, 0); (void)cv_sleep_until(cv_now() + CV_PERIOD);
    }
    if (run.start == 0) { run.failed = 1; emit(&run, CV_ERROR, ETIMEDOUT, 0, 0, 0); }
    if (!run.failed && run.load_count) {
        const uint64_t begins = run.start + CV_FAULT_MS * CV_MS;
        emit(&run, CV_LOAD_REQUESTED, run.load_count, (int64_t)begins,
             (int64_t)(run.start + CV_LOAD_END_MS * CV_MS), 5);
        for (unsigned cpu = 0; cpu < run.load_count; ++cpu) {
            (void)send_command(&run, (enum cv_role)(CV_LOAD0+cpu), CV_LOAD, (int64_t)begins);
        }
    }
    int fault_sent = 0, released = 0, rearm_sent = 0;
#ifdef FAULTLAB_DIAGNOSTIC_TRACE
    pid_t trace_logger = -1;
    int trace_started = 0;
#endif
    while (!run.failed && cv_now() - run.start < CV_DURATION_MS * CV_MS) {
        drain(&run, 0);
        const uint64_t elapsed = cv_now() - run.start;
        publish_status(&run, plan, hook == 0 || hook == 4 ? "observing" :
                       elapsed < (uint64_t)plan->fault_ms * CV_MS ? "before-fault" :
                       (hook == 3 ? run.children[CV_SENSOR].generation > 1 :
                        elapsed >= (uint64_t)plan->release_ms * CV_MS) ? "after-fault" : "fault-active", elapsed);
        const enum fl_request device = run.control_device ? fl_resmgr_take_request() : FL_REQUEST_NONE;
#ifdef FAULTLAB_DIAGNOSTIC_TRACE
        if (!trace_started && elapsed >= (plan->fault_ms - 500) * CV_MS) {
            trace_logger = cv_trace_start(directory);
            trace_started = 1;
        }
#endif
        /* aborted a: 0 marker file, 1 /dev/faultlab. */
        if (device == FL_REQUEST_ABORT || consume_marker(directory, "abort.request")) {
            emit(&run, CV_ABORTED, device == FL_REQUEST_ABORT, 0, 0, 0); run.aborted = 1; run.failed = 1; break;
        }
        if ((hook == 1 || hook == 2 || hook == 3 || hook == 5) && !fault_sent && elapsed >= (uint64_t)plan->fault_ms * CV_MS) {
            run.fault_time = emit(&run, CV_FAULT_REQUESTED, hook, run.children[CV_SENSOR].pid, 0, 0);
            const int sent = hook == 5 ? send_command(&run, CV_SENSOR, CV_DELAY, plan->delay_ns)
                                       : send_command(&run, CV_SENSOR, CV_HOOK, hook);
            if (sent == -1) { break; }
            fault_sent = 1;
        }
        if ((hook == 1 || hook == 2 || hook == 5) && fault_sent && !released && elapsed >= (uint64_t)plan->release_ms * CV_MS) {
            struct child *sensor = &run.children[CV_SENSOR];
            if (hook == 5) {
                /* Slow reply ends: the sensor answers promptly again (it records delay_end). */
                if (send_command(&run, CV_SENSOR, CV_DELAY, 0) == -1) { run.failed = 1; break; }
            } else {
                if (!sensor->stopped || sensor->reaped || kill(sensor->pid, SIGCONT) == -1) { run.failed = 1; break; }
                sensor->stopped = 0;
            }
            emit(&run, CV_FAULT_RELEASED, sensor->pid, 0, 0, 0);
            released = 1;
        }
        restart_tick(&run);
        /* rearm_requested a: 1 marker file, 2 scheduled, 3 /dev/faultlab. */
        const int requested = device == FL_REQUEST_REARM ? 3 : consume_marker(directory, "rearm.request");
        if (requested || (rearm_ms > 0 && !rearm_sent && elapsed >= (uint64_t)rearm_ms * CV_MS)) {
            emit(&run, CV_REARM_REQUESTED, requested ? requested : 2, 0, 0, 0);
            (void)send_command(&run, CV_CONTROLLER, CV_REARM, 0);
            rearm_sent = 1;
        }
        (void)cv_sleep_until(cv_now() + CV_PERIOD);
    }
    if (run.control_device) { fl_resmgr_close_controls(); }   /* a late rearm now fails with EBUSY */
    emit(&run, CV_MEASUREMENT_END, run.failed, run.aborted, 0, 0);
    publish_status(&run, plan, run.aborted ? "aborted, cleaning up" : "cleanup", cv_now() - run.start);
    cleanup(&run);
#ifdef FAULTLAB_DIAGNOSTIC_TRACE
    cv_trace_finish(directory, trace_logger);
#endif
    emit(&run, CV_RUN_END, run.failed, run.aborted, 0, 0);
    int result = run.failed ? 2 : 0;
    if (fflush(run.events) != 0 || fsync(fileno(run.events)) != 0) { result = 2; }
    if (fclose(run.events) != 0) { result = 2; }
    return result;
}

static int write_status(const char *directory, const char *state, int code, pid_t runner)
{
    char temporary[PATH_MAX], final[PATH_MAX];
    if (make_path(temporary, sizeof(temporary), directory, "status.tmp") == -1 ||
        make_path(final, sizeof(final), directory, "status.json") == -1) { return -1; }
    FILE *file = fopen(temporary, "w");
    if (file == NULL) { return -1; }
    const int failed = fprintf(file, "{\"schema_version\":1,\"state\":\"%s\",\"exit_code\":%d,\"runner_pid\":%ld}\n",
                               state, code, (long)runner) < 0;
    if (fclose(file) != 0 || failed) { return -1; }
    return rename(temporary, final);
}

static int watchdog(const char *directory, const struct plan *plan)
{
    const int lock = open("/data/home/root/faultlab/active.lock", O_RDWR | O_CREAT, 0600);
    struct flock ownership = {.l_type=F_WRLCK, .l_whence=SEEK_SET, .l_start=0, .l_len=0};
    if (lock == -1 || fcntl(lock, F_SETLK, &ownership) == -1) {
        (void)write_status(directory, "ERROR", 2, 0); return 2;
    }
    (void)fcntl(lock, F_SETFD, FD_CLOEXEC);
    const pid_t runner = fork();
    if (runner == -1) { (void)write_status(directory, "ERROR", 2, 0); close(lock); return 2; }
    if (runner == 0) {
        close(lock);
        if (setpgid(0, 0) == -1) { _exit(2); }
        _exit(run_experiment(directory, plan));
    }
    if (setpgid(runner, runner) == -1 && errno != EACCES) {
        (void)kill(runner, SIGKILL); (void)waitpid(runner, NULL, 0);
        (void)write_status(directory, "ERROR", 2, runner); close(lock); return 2;
    }
    (void)write_status(directory, "RUNNING", -1, runner);
    const uint64_t deadline = cv_now() + (3000 + CV_DURATION_MS + 5000) * CV_MS;
    int expired = 0;
    for (;;) {
        siginfo_t info = {0};
        if (waitid(P_PID, (id_t)runner, &info, WEXITED | WNOHANG | WNOWAIT) == -1) { expired = 1; break; }
        if (info.si_pid == runner) { break; }
        if (cv_now() >= deadline) { expired = 1; break; }
        (void)cv_sleep_until(cv_now() + 50 * CV_MS);
    }
    /* Runner remains unreaped until its entire owned group is cleaned up. */
    (void)kill(-runner, SIGKILL);
    int status = 0;
    const pid_t reaped = waitpid(runner, &status, 0);
    const int code = expired || reaped != runner || !WIFEXITED(status) ? 2 : WEXITSTATUS(status);
    const int saved = write_status(directory, code == 0 ? "COMPLETE" : "ERROR", code, runner);
    close(lock);
    return saved == 0 ? code : 2;
}

static int valid_directory(const char *path)
{
    const char *prefix = "/data/home/root/faultlab/runs/";
    const size_t length = strlen(prefix);
    if (strncmp(path, prefix, length) != 0 || strlen(path) >= PATH_MAX - 64 || strlen(path + length) < 1 || strlen(path + length) > 80) { return 0; }
    for (const char *p = path + length; *p; ++p) {
        if (!isalnum((unsigned char)*p) && *p != '-' && *p != '_') { return 0; }
    }
    return 1;
}

static int write_config(const char *directory, const struct plan *plan)
{
    const int hardened = plan->hardened, hook = plan->hook, rearm_ms = plan->rearm_ms;
    const unsigned restart_failures = plan->restart_failures, restart_failure_mode = plan->restart_failure_mode;
    char path[PATH_MAX];
    if (make_path(path, sizeof(path), directory, "config.json") == -1) { return -1; }
    FILE *file = fopen(path, "w");
    if (file == NULL) { return -1; }
    const int failed = fprintf(file,
        "{\"schema_version\":1,\"diagnostic_trace\":" CV_DIAGNOSTIC_JSON ",\"timing_profile\":\"" CV_TIMING_PROFILE "\",\"profile\":\"%s\",\"hook\":\"%s\","
        "\"duration_ms\":%d,\"fault_ms\":%d,\"release_ms\":%d,\"rearm_ms\":%d,"
        "\"period_ns\":\"%" PRIu64 "\",\"rpc_timeout_ns\":\"%" PRIu64 "\","
        "\"freshness_ns\":\"%" PRIu64 "\",\"lease_ns\":\"%" PRIu64 "\","
        "\"cycle_limit_ns\":\"%" PRIu64 "\",\"discontinuity_ns\":\"%" PRIu64 "\","
        "\"speed_um_s\":%d,\"deceleration_um_s2\":%d,\"valid_samples\":%d,"
        "\"brake_limit_ns\":\"50000000\",\"stationary_limit_ns\":\"250000000\","
        "\"restart_limit\":%u,\"restart_deadline_ns\":\"%" PRIu64 "\",\"restart_ready_ns\":\"%" PRIu64 "\","
        "\"restart_backoff_ms\":[100,250,500],\"restart_failures\":%u,\"kill_signal\":%d,\"start_failure_code\":%d,"
        "\"restart_failure_mode\":\"%s\",\"configured_cpus\":%ld,\"load_workers\":%ld,"
        "\"load_start_ms\":%d,\"load_end_ms\":%d,\"load_priority\":5,\"load_min_cpu_ns\":\"2500000000\","
        "\"delay_ns\":\"%" PRId64 "\",\"platform_probe\":{\"priority\":%d,\"period_ns\":\"%" PRIu64 "\","
        "\"stall_ns\":\"%" PRIu64 "\",\"window_ns\":\"%" PRIu64 "\",\"buckets\":%u,\"stall_events\":%u}}\n",
        hardened ? "hardened" : "baseline",
        hook == 1 ? "before" : (hook == 2 ? "after" : (hook == 3 ? "crash" : (hook == 4 ? "cpu" : (hook == 5 ? "delay" : "none")))),
        CV_DURATION_MS, (int)plan->fault_ms, (int)plan->release_ms, rearm_ms, CV_PERIOD, CV_RPC_TIMEOUT,
        CV_FRESHNESS, CV_LEASE, CV_CYCLE_LIMIT, CV_DISCONTINUITY, CV_SPEED, CV_DECEL, CV_VALID_SAMPLES,
        CV_RESTART_LIMIT, CV_RESTART_DEADLINE, CV_RESTART_READY, restart_failures, SIGKILL, CV_START_FAILURE,
        restart_failure_mode == 2 ? "hang" : "exit", sysconf(_SC_NPROCESSORS_ONLN),
        hook == 4 ? sysconf(_SC_NPROCESSORS_ONLN) : 0L, CV_FAULT_MS, CV_LOAD_END_MS, plan->delay_ns,
        CV_PROBE_PRIORITY, CV_PROBE_PERIOD_NS, CV_PROBE_STALL_NS, CV_PROBE_WINDOW_NS, CV_PROBE_BUCKETS,
        CV_PROBE_STALL_EVENTS) < 0;
    return fclose(file) != 0 || failed ? -1 : 0;
}

/* Strict decimal parse within [min, max]; -1 on any malformed or out-of-range input. */
static int parse_bounded(const char *text, long long min, long long max, long long *out)
{
    char *end;
    errno = 0;
    const long long value = strtoll(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0' || value < min || value > max) { return -1; }
    *out = value;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 3 || !valid_directory(argv[2])) {
        fprintf(stderr, "Usage: faultlab_runner start RUN_DIR baseline|hardened before|after|none|crash|cpu|delay\n"
                        "         [rearm_ms [restart_failures [exit|hang [fault_ms [release_ms [delay_ns]]]]]]\n"
                        "       faultlab_runner rearm|abort RUN_DIR\n");
        return 3;
    }
    if (strcmp(argv[1], "rearm") == 0 || strcmp(argv[1], "abort") == 0) {
        if (argc != 3) { return 3; }
        char marker[PATH_MAX];
        if (make_path(marker, sizeof(marker), argv[2], strcmp(argv[1], "rearm") == 0 ? "rearm.request" : "abort.request") == -1) { return 3; }
        const int file = open(marker, O_WRONLY | O_CREAT | O_EXCL, 0600);
        if (file == -1) { return 2; }
        close(file); return 0;
    }
    if (strcmp(argv[1], "start") != 0 || argc < 5 || argc > 11) { return 3; }
    const int hardened = strcmp(argv[3], "hardened") == 0;
    if (!hardened && strcmp(argv[3], "baseline") != 0) { return 3; }
    const int hook = strcmp(argv[4], "before") == 0 ? 1 : (strcmp(argv[4], "after") == 0 ? 2 :
                    (strcmp(argv[4], "crash") == 0 ? 3 : (strcmp(argv[4], "cpu") == 0 ? 4 :
                    (strcmp(argv[4], "delay") == 0 ? 5 : 0))));
    if (hook == 0 && strcmp(argv[4], "none") != 0) { return 3; }
    int rearm_ms = 0;
    if (argc >= 6) {
        char *end;
        errno = 0;
        const long value = strtol(argv[5], &end, 10);
        if (errno != 0 || end == argv[5] || *end != '\0' || value < 0 || value >= CV_DURATION_MS) { return 3; }
        rearm_ms = (int)value;
    }
    unsigned restart_failures = 0;
    if (argc >= 7) {
        char *end;
        errno = 0;
        const long value = strtol(argv[6], &end, 10);
        if (errno != 0 || end == argv[6] || *end != '\0' || value < 0 || value > CV_RESTART_LIMIT ||
            (value != 0 && hook != 3)) { return 3; }
        restart_failures = (unsigned)value;
    }
    unsigned restart_failure_mode = 1;
    if (argc >= 8) {
        if (strcmp(argv[7], "hang") == 0) { restart_failure_mode = 2; }
        else if (strcmp(argv[7], "exit") != 0) { return 3; }
        if (restart_failure_mode == 2 && hook != 3) { return 3; }
    }
    /* Fault plan. Defaults reproduce the original 5 s fault and 8 s release. */
    long long fault_ms = CV_FAULT_MS, release_ms = CV_RELEASE_MS, delay_ns = 0;
    if ((argc >= 9 && parse_bounded(argv[8], CV_FAULT_MIN_MS, CV_FAULT_MAX_MS, &fault_ms) == -1) ||
        (argc >= 10 && parse_bounded(argv[9], fault_ms + CV_FAULT_MIN_DURATION_MS, CV_RELEASE_MAX_MS, &release_ms) == -1) ||
        (argc >= 11 && parse_bounded(argv[10], 0, (long long)CV_DELAY_MAX_NS, &delay_ns) == -1)) { return 3; }
    if (release_ms < fault_ms + CV_FAULT_MIN_DURATION_MS) { return 3; }
    if ((hook == 5) != (delay_ns != 0) || (hook == 5 && delay_ns < (long long)CV_DELAY_MIN_NS)) { return 3; }
    /* No-fault and CPU runs keep the fixed schedule their contracts are defined for. */
    if ((hook == 0 || hook == 4) && (fault_ms != CV_FAULT_MS || release_ms != CV_RELEASE_MS)) { return 3; }
    const struct plan plan = {.hardened=hardened, .hook=hook, .rearm_ms=rearm_ms, .restart_failures=restart_failures,
                              .restart_failure_mode=restart_failure_mode, .fault_ms=(unsigned)fault_ms,
                              .release_ms=(unsigned)release_ms, .delay_ns=(int64_t)delay_ns};
    (void)umask(077);
    const long cpus = sysconf(_SC_NPROCESSORS_ONLN);
    if (hook == 4 && (cpus < 1 || cpus > CV_MAX_CPUS || rearm_ms != 0)) { return 3; }
    struct statvfs storage;
    if (statvfs("/data/home/root/faultlab/runs", &storage) != 0 ||
        (uint64_t)storage.f_bavail * storage.f_frsize < 4 * UINT64_C(1024) * 1024 ||
        storage.f_favail < 16) {
        fprintf(stderr, "At least 4 MiB guest space required; archive completed evidence first"
                        " (also requires 16 free file entries)\n"); return 2;
    }
    if (mkdir(argv[2], 0700) == -1) { perror("run directory"); return 2; }
    if (write_config(argv[2], &plan) == -1) { return 2; }
    if (write_status(argv[2], "STARTING", -1, 0) == -1) { return 2; }
    const pid_t detached = fork();
    if (detached == -1) { return 2; }
    if (detached > 0) {
        printf("{\"state\":\"STARTING\",\"watchdog_pid\":%ld}\n", (long)detached);
        return 0;
    }
    if (setsid() == -1) { _exit(2); }
    (void)signal(SIGHUP, SIG_IGN);
    char logfile[PATH_MAX];
    if (make_path(logfile, sizeof(logfile), argv[2], "runner.log") == -1) { _exit(2); }
    const int input = open("/dev/null", O_RDONLY);
    const int output = open(logfile, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (input == -1 || output == -1 || dup2(input, STDIN_FILENO) == -1 ||
        dup2(output, STDOUT_FILENO) == -1 || dup2(output, STDERR_FILENO) == -1) { _exit(2); }
    if (input > STDERR_FILENO) { close(input); }
    if (output > STDERR_FILENO) { close(output); }
    _exit(watchdog(argv[2], &plan));
}
