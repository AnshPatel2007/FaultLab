#include "ipc_protocol.h"
#include "service_vectors.h"

#include <ctype.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/statvfs.h>
#include <sys/wait.h>

#define RPC_TIMEOUT_NS UINT64_C(50000000)
#define MAX_ELAPSED_NS UINT64_C(250000000)
static volatile sig_atomic_t owned_server = -1;
static volatile sig_atomic_t supervisor_stopping = 0;

static void abort_run(int signo)
{
    if (owned_server > 0) { (void)kill((pid_t)owned_server, SIGKILL); }
    _exit(signo == SIGALRM ? 124 : 128 + signo);
}

static void stop_supervisor(int signo) { (void)signo; supervisor_stopping = 1; }

static int read_event(int fd, pid_t pid, uint32_t kind, struct fl_event *event)
{
    struct pollfd wait_fd = {.fd = fd, .events = POLLIN};
    int result;
    do { result = poll(&wait_fd, 1, 2000); } while (result == -1 && errno == EINTR);
    if (result <= 0 || !(wait_fd.revents & POLLIN) ||
        read(fd, event, sizeof(*event)) != (ssize_t)sizeof(*event) ||
        event->magic != FL_MAGIC || event->version != FL_VERSION ||
        event->kind != kind || event->pid != pid || event->priority != 30) {
        fprintf(stderr, "Missing or invalid service event %u\n", kind);
        return -1;
    }
    return 0;
}

static int expect_stopped(pid_t pid, int *reaped, int *observed_signal)
{
    int status;
    const pid_t result = waitpid(pid, &status, WUNTRACED);
    if (result == pid && (WIFEXITED(status) || WIFSIGNALED(status))) {
        *reaped = 1; owned_server = -1;
    }
    if (result != pid || !WIFSTOPPED(status)) { return -1; }
    *observed_signal = WSTOPSIG(status);
    return *observed_signal == SIGSTOP ? 0 : -1;
}

static int run_case(const char *server_path, const char *mode, const char *label,
                    unsigned iteration, unsigned ordinal, const char *run_id,
                    const struct fl_service_vector *vector)
{
    int pipe_fd[2];
    if (pipe(pipe_fd) == -1) { perror("pipe"); return -1; }
    const pid_t child = fork();
    if (child == -1) { close(pipe_fd[0]); close(pipe_fd[1]); return -1; }
    if (child == 0) {
        close(pipe_fd[0]);
        if (dup2(pipe_fd[1], STDOUT_FILENO) == -1) { _exit(126); }
        close(pipe_fd[1]);
        execl(server_path, server_path, mode, (char *)NULL);
        _exit(127);
    }
    owned_server = child;
    close(pipe_fd[1]);
    alarm(10);
    int connection = -1, passed = 0, reaped = 0, status = 0;
    int ready = 0, received = 0, done = 0, stopped = 0, rpc_error = 0, rpc_result = -2;
    int reply_valid = 0, done_error = -1, done_app = -1, chid = -1, ready_priority = -1;
    int exit_code = -1, exit_signal = 0, clean_wait = 0;
    uint64_t start = 0, finish = 0, elapsed = 0;
    struct fl_message reply = {0};
    struct fl_event event = {0};
    const int send_stall = strcmp(mode, "send_stall") == 0;
    const int reply_stall = strcmp(mode, "reply_stall") == 0;
    const int crash = strcmp(mode, "crash") == 0;
    /* Normal and fresh-endpoint cases expect the application's answer: a reply, or the
     * contract's errno when the vector specifies a rejection. */
    const int expected_error = send_stall || reply_stall ? ETIMEDOUT : crash ? ESRCH : vector->error;

    if (read_event(pipe_fd[0], child, FL_READY, &event) == -1) { goto cleanup; }
    ready = 1; chid = event.chid; ready_priority = event.priority;
    if (send_stall && expect_stopped(child, &reaped, &stopped) == -1) { goto cleanup; }
    connection = ConnectAttach(0, child, chid, _NTO_SIDE_CHANNEL, 0);
    if (connection == -1) { goto cleanup; }
    const struct fl_message request = {FL_MAGIC, FL_VERSION, sizeof(request), FL_REQUEST, 1, vector->request};
    const uint64_t timeout = RPC_TIMEOUT_NS;
    start = fl_now_ns();
    if (start == 0) { goto cleanup; }
    /* These calls must remain adjacent: no logging or clock reads between them. */
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY,
                     NULL, &timeout, NULL) == -1) { goto cleanup; }
    rpc_result = MsgSend(connection, &request, sizeof(request), &reply, sizeof(reply));
    rpc_error = rpc_result == -1 ? errno : 0;
    finish = fl_now_ns();
    if (finish == 0 || finish < start) { goto cleanup; }
    elapsed = finish - start;
    reply_valid = rpc_result == 0 && reply.magic == FL_MAGIC && reply.version == FL_VERSION &&
                  reply.bytes == sizeof(reply) && reply.kind == FL_REPLY && reply.sequence == 1 && reply.value == vector->reply;
    if (send_stall) {
        if (kill(child, SIGKILL) == -1) { goto cleanup; }
    } else {
        if (read_event(pipe_fd[0], child, FL_RECEIVED, &event) == -1) { goto cleanup; }
        received = 1;
        if (reply_stall && (expect_stopped(child, &reaped, &stopped) == -1 || kill(child, SIGCONT) == -1)) { goto cleanup; }
        if (!crash) {
            if (read_event(pipe_fd[0], child, FL_DONE, &event) == -1) { goto cleanup; }
            done = 1; done_error = event.error; done_app = event.reserved;
        }
    }
    if (waitpid(child, &status, 0) != child) { goto cleanup; }
    reaped = 1; clean_wait = 1; owned_server = -1;
    exit_code = WIFEXITED(status) ? WEXITSTATUS(status) : -1;
    exit_signal = WIFSIGNALED(status) ? WTERMSIG(status) : 0;
    passed = rpc_error == expected_error && rpc_result == (expected_error ? -1 : 0) &&
             elapsed <= MAX_ELAPSED_NS && (!(send_stall || reply_stall) || elapsed >= RPC_TIMEOUT_NS) &&
             ((send_stall || crash) ? exit_signal == SIGKILL : exit_code == 0) &&
             ((send_stall || reply_stall || crash || vector->error) || reply_valid) &&
             (!done || done_error == (reply_stall ? ESRCH : 0)) &&
             /* The application's answer matters where it is delivered, not after a timeout. */
             (!done || reply_stall || done_app == vector->error);
cleanup:
    if (connection != -1) { (void)ConnectDetach(connection); }
    if (!reaped) {
        (void)kill(child, SIGKILL);
        if (waitpid(child, &status, 0) == child) { reaped = 1; }
    }
    owned_server = -1; alarm(0); close(pipe_fd[0]);
    printf("{\"schema_version\":2,\"run_id\":\"%s\",\"type\":\"case\",\"ordinal\":%u,"
           "\"case\":\"%s\",\"iteration\":%u,\"verdict\":\"%s\",\"server_pid\":%ld,"
           "\"chid\":%d,\"ready\":%d,\"received\":%d,\"done\":%d,\"stop_signal\":%d,"
           "\"done_errno\":%d,\"errno\":%d,\"rpc_result\":%d,\"reply_valid\":%d,"
           "\"reply_magic\":%u,\"reply_version\":%u,\"reply_bytes\":%u,\"reply_kind\":%u,"
           "\"reply_sequence\":\"%" PRIu64 "\",\"reply_value\":\"%" PRIu64 "\","
           "\"request_value\":\"%" PRIu64 "\","
           "\"start_ns\":\"%" PRIu64 "\",\"finish_ns\":\"%" PRIu64 "\",\"elapsed_ns\":\"%" PRIu64 "\","
           "\"timeout_ns\":\"%" PRIu64 "\",\"max_elapsed_ns\":\"%" PRIu64 "\","
           "\"client_priority\":40,\"server_priority\":%d,\"reaped\":%d,\"clean_wait\":%d,"
           "\"exit_code\":%d,\"exit_signal\":%d,\"vector_errno\":%d,\"app_errno\":%d}\n",
           run_id, ordinal, label, iteration, passed ? "PASS" : "FAIL", (long)child, chid,
           ready, received, done, stopped, done_error, rpc_error, rpc_result, reply_valid,
           reply.magic, reply.version, reply.bytes, reply.kind, reply.sequence, reply.value, vector->request,
           start, finish, elapsed, RPC_TIMEOUT_NS, MAX_ELAPSED_NS, ready_priority, reaped,
           clean_wait, exit_code, exit_signal, vector->error, done_app);
    fflush(stdout);
    return passed ? 0 : -1;
}

static int run_checks(const char *server_path, unsigned iterations, const char *run_id,
                      const struct fl_service_contract *service)
{
    struct sigaction action = {0};
    action.sa_handler = abort_run; sigemptyset(&action.sa_mask);
    if (sigaction(SIGALRM, &action, NULL) == -1 || sigaction(SIGINT, &action, NULL) == -1 ||
        sigaction(SIGTERM, &action, NULL) == -1 || sigaction(SIGHUP, &action, NULL) == -1) { return 2; }
    const struct sched_param requested = {.sched_priority = 40};
    struct sched_param actual;
    if (sched_setscheduler(0, SCHED_FIFO, &requested) == -1 || sched_getparam(0, &actual) == -1 ||
        actual.sched_priority != 40 || sched_getscheduler(0) != SCHED_FIFO) { return 2; }
    printf("{\"schema_version\":2,\"type\":\"start\",\"fixture\":\"ipc-service-v1\",\"run_id\":\"%s\","
           "\"client_pid\":%ld,\"iterations\":%u,\"clock\":\"CLOCK_MONOTONIC\",\"service_id\":\"%s\","
           "\"timeout_errno\":%d,\"dead_errno\":%d,\"stop_signal\":%d,\"kill_signal\":%d}\n",
           run_id, (long)getpid(), iterations, service->id, ETIMEDOUT, ESRCH, SIGSTOP, SIGKILL);
    fflush(stdout);
    const char *modes[] = {"normal", "send_stall", "reply_stall", "crash", "normal"};
    const char *labels[] = {"normal_reply", "send_blocked_timeout", "reply_blocked_timeout",
                            "server_crash", "fresh_server_after_crash"};
    unsigned failures = 0;
    for (unsigned iteration = 1; iteration <= iterations; ++iteration) {
        for (unsigned i = 0; i < 5; ++i) {
            if (run_case(server_path, modes[i], labels[i], iteration, (iteration-1)*5+i+1, run_id,
                         &service->vectors[(iteration-1) % service->count]) != 0) { ++failures; }
        }
    }
    printf("{\"schema_version\":2,\"run_id\":\"%s\",\"type\":\"summary\",\"verdict\":\"%s\","
           "\"cases\":%u,\"failures\":%u}\n", run_id, failures ? "FAIL" : "PASS", iterations*5, failures);
    return failures ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc < 2 || argc > 5 || argv[1][0] != '/') {
        fprintf(stderr, "Usage: faultlab_ipc_check /absolute/server [1..100 iterations [run-id [service-id]]]\n"); return 2;
    }
    unsigned iterations = 5;
    if (argc >= 3) {
        char *end; errno = 0;
        const unsigned long value = strtoul(argv[2], &end, 10);
        if (errno || end == argv[2] || *end || value < 1 || value > 100) { return 2; }
        iterations = (unsigned)value;
    }
    const struct fl_service_contract *service = fl_service_find(argc == 5 ? argv[4] : "increment-v1");
    if (!service || iterations < service->count) {
        fprintf(stderr, "Select a supported service and enough iterations to cover every vector\n"); return 2;
    }
    const char *run_id = argc >= 4 ? argv[3] : "preflight";
    if (!*run_id || strlen(run_id) > 80) { return 2; }
    for (const char *p = run_id; *p; ++p) {
        if (!isalnum((unsigned char)*p) && *p != '-' && *p != '_') { return 2; }
    }
    /* Share the same exclusive lock as conveyor experiments and retention. */
    const int lock = open("/data/home/root/faultlab/active.lock", O_RDWR | O_CREAT, 0600);
    struct flock ownership = {.l_type=F_WRLCK, .l_whence=SEEK_SET, .l_start=0, .l_len=0};
    if (lock == -1 || fcntl(lock, F_SETLK, &ownership) == -1) {
        fprintf(stderr, "Another FaultLab experiment or retention owns the target\n"); return 2;
    }
    struct statvfs storage;
    if (statvfs("/data/home/root/faultlab", &storage) != 0 ||
        (uint64_t)storage.f_bavail * storage.f_frsize < 4 * UINT64_C(1024) * 1024 ||
        storage.f_favail < 16) {
        fprintf(stderr, "At least 4 MiB guest space required; archive completed evidence first"
                        " (also requires 16 free file entries)\n");
        close(lock); return 2;
    }
    struct sigaction action = {0};
    action.sa_handler = stop_supervisor; sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) == -1 || sigaction(SIGTERM, &action, NULL) == -1 ||
        sigaction(SIGHUP, &action, NULL) == -1) { close(lock); return 2; }
    fflush(NULL);
    const pid_t worker = fork();
    if (worker == -1) { close(lock); return 2; }
    if (worker == 0) {
        close(lock);
        if (setpgid(0, 0) == -1) { _exit(2); }
        const int code = run_checks(argv[1], iterations, run_id, service);
        fflush(stdout); _exit(code);
    }
    if (setpgid(worker, worker) == -1 && errno != EACCES) {
        (void)kill(worker, SIGKILL); (void)waitpid(worker, NULL, 0); close(lock); return 2;
    }
    const uint64_t deadline = fl_now_ns() + (2 + iterations*2) * UINT64_C(1000000000);
    int expired = 0;
    for (;;) {
        siginfo_t info = {0};
        if (waitid(P_PID, (id_t)worker, &info, WEXITED | WNOHANG | WNOWAIT) == -1) {
            if (errno == EINTR) { continue; }
            expired = 1; break;
        }
        if (info.si_pid == worker) { break; }
        if (supervisor_stopping || fl_now_ns() >= deadline) { expired = 1; break; }
        const struct timespec pause = {0, 10000000};
        (void)nanosleep(&pause, NULL);
    }
    /* Keep the group leader unreaped until all remaining owned group members are killed. */
    const int killed = kill(-worker, SIGKILL);
    const int group_cleaned = killed == 0 || errno == ESRCH;
    int status = 0;
    const int reaped = waitpid(worker, &status, 0) == worker;
    const int code = expired || !reaped || !WIFEXITED(status) || !group_cleaned ? 2 : WEXITSTATUS(status);
    printf("{\"schema_version\":2,\"run_id\":\"%s\",\"type\":\"supervisor\",\"worker_pid\":%ld,"
           "\"exit_code\":%d,\"expired\":%d,\"reaped\":%d,\"group_cleaned\":%d}\n",
           run_id, (long)worker, code, expired, reaped, group_cleaned);
    close(lock);
    return code;
}
