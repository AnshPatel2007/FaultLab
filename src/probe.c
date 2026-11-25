/* Testbed probe: measures whether the QNX target itself delivered real-time service.
 *
 * One thread per CPU, pinned with a verified runmask, runs at SCHED_FIFO 60 (above every
 * conveyor process) and asks to wake every 1 ms with an absolute timer. Its lateness is
 * the time the CPU was not available to the highest-priority work in the experiment.
 * A hypervisor that deschedules a virtual CPU shows up here as a stall.
 *
 * The measuring threads never do IPC or logging; they only update counters under a
 * mutex. The main thread publishes windows, stalls and a final histogram as events.
 * Nothing here alters the experiment: the evaluator uses this evidence only to decide
 * whether a failed timing check can be attributed to the testbed rather than the code. */
#include "conveyor.h"

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <string.h>
#include <sys/neutrino.h>
#include <time.h>
#include <unistd.h>

static const uint64_t bucket_limit_ns[CV_PROBE_BUCKETS - 1] = {
    100000, 250000, 500000, 1000000, 1500000, 2000000, 5000000, 10000000, 20000000
};

struct probe_cpu {
    pthread_t thread;
    pthread_mutex_t lock;
    unsigned cpu;
    int started, ready, failed;
    uint64_t window_max, window_samples, window_stalls;
    uint64_t max, samples, stalls, dropped;
    uint64_t histogram[CV_PROBE_BUCKETS];
    unsigned pending;
    uint64_t pending_scheduled[CV_PROBE_PENDING], pending_lateness[CV_PROBE_PENDING];
};

static struct probe_cpu cpus[CV_MAX_CPUS];
static volatile sig_atomic_t finished = 0;

static unsigned bucket(uint64_t lateness)
{
    unsigned index = 0;
    while (index < CV_PROBE_BUCKETS - 1 && lateness >= bucket_limit_ns[index]) { ++index; }
    return index;
}

static void *measure(void *argument)
{
    struct probe_cpu *probe = argument;
    unsigned mask = 1U << probe->cpu;
    int policy = 0;
    struct sched_param parameter = {0};
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask) == -1) { probe->failed = 1; return NULL; }
    mask = 0;
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask) == -1 || mask != (1U << probe->cpu) ||
        pthread_getschedparam(pthread_self(), &policy, &parameter) != 0 ||
        policy != SCHED_FIFO || parameter.sched_priority != CV_PROBE_PRIORITY) {
        probe->failed = 1;
        return NULL;
    }
    (void)pthread_mutex_lock(&probe->lock);
    probe->ready = 1;
    (void)pthread_mutex_unlock(&probe->lock);
    uint64_t next = cv_now() + CV_PROBE_PERIOD_NS;
    while (!finished && !cv_stopping) {
        const struct timespec when = {(time_t)(next / UINT64_C(1000000000)), (long)(next % UINT64_C(1000000000))};
        const int slept = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &when, NULL);
        if (slept != 0 && slept != EINTR) { probe->failed = 1; break; }
        const uint64_t woke = cv_now();
        if (woke < next) { continue; }
        const uint64_t lateness = woke - next;
        (void)pthread_mutex_lock(&probe->lock);
        ++probe->samples;
        ++probe->window_samples;
        ++probe->histogram[bucket(lateness)];
        if (lateness > probe->max) { probe->max = lateness; }
        if (lateness > probe->window_max) { probe->window_max = lateness; }
        if (lateness >= CV_PROBE_STALL_NS) {
            ++probe->stalls;
            ++probe->window_stalls;
            if (probe->pending < CV_PROBE_PENDING) {
                probe->pending_scheduled[probe->pending] = next;
                probe->pending_lateness[probe->pending] = lateness;
                ++probe->pending;
            } else {
                ++probe->dropped;
            }
        }
        (void)pthread_mutex_unlock(&probe->lock);
        next += CV_PROBE_PERIOD_NS;
        if (next <= woke) { next += ((woke - next) / CV_PROBE_PERIOD_NS + 1) * CV_PROBE_PERIOD_NS; }
    }
    return NULL;
}

/* Publish everything measured since the last call; events are emitted outside the lock. */
static void publish(struct cv_context *ctx, unsigned count, int windows, uint64_t *published_stalls)
{
    for (unsigned index = 0; index < count; ++index) {
        struct probe_cpu *probe = &cpus[index];
        uint64_t scheduled[CV_PROBE_PENDING], lateness[CV_PROBE_PENDING];
        (void)pthread_mutex_lock(&probe->lock);
        const unsigned pending = probe->pending;
        memcpy(scheduled, probe->pending_scheduled, sizeof(scheduled[0]) * pending);
        memcpy(lateness, probe->pending_lateness, sizeof(lateness[0]) * pending);
        probe->pending = 0;
        const uint64_t window_max = probe->window_max, window_samples = probe->window_samples,
                       window_stalls = probe->window_stalls;
        if (windows) { probe->window_max = probe->window_samples = probe->window_stalls = 0; }
        (void)pthread_mutex_unlock(&probe->lock);
        for (unsigned stall = 0; stall < pending; ++stall) {
            if (*published_stalls < CV_PROBE_STALL_EVENTS) {
                cv_emit(ctx, CV_PROBE_STALL, probe->cpu, (int64_t)scheduled[stall], (int64_t)lateness[stall], 0);
                ++*published_stalls;
            } else {
                (void)pthread_mutex_lock(&probe->lock);
                ++probe->dropped;
                (void)pthread_mutex_unlock(&probe->lock);
            }
        }
        if (windows) {
            cv_emit(ctx, CV_PROBE_WINDOW, probe->cpu, (int64_t)window_max, (int64_t)window_samples, (int64_t)window_stalls);
        }
    }
}

int main(void)
{
    struct cv_context ctx;
    if (cv_init(&ctx, CV_PROBE, CV_PROBE_PRIORITY) == -1) { return 2; }
    const long online = sysconf(_SC_NPROCESSORS_ONLN);
    if (online < 1 || online > CV_MAX_CPUS) { return 2; }
    const unsigned count = (unsigned)online;
    int result = 0;
    pthread_attr_t attributes;
    struct sched_param parameter = {.sched_priority = CV_PROBE_PRIORITY};
    if (pthread_attr_init(&attributes) != 0 ||
        pthread_attr_setinheritsched(&attributes, PTHREAD_EXPLICIT_SCHED) != 0 ||
        pthread_attr_setschedpolicy(&attributes, SCHED_FIFO) != 0 ||
        pthread_attr_setschedparam(&attributes, &parameter) != 0) { return 2; }
    for (unsigned index = 0; index < count; ++index) {
        cpus[index].cpu = index;
        if (pthread_mutex_init(&cpus[index].lock, NULL) != 0 ||
            pthread_create(&cpus[index].thread, &attributes, measure, &cpus[index]) != 0) {
            cv_emit(&ctx, CV_ERROR, errno, (int64_t)index, 1, 0);
            result = 2;
            break;
        }
        cpus[index].started = 1;
    }
    (void)pthread_attr_destroy(&attributes);
    const uint64_t ready_deadline = cv_now() + 500 * CV_MS;
    unsigned ready = 0;
    while (result == 0 && ready < count && cv_now() < ready_deadline) {
        ready = 0;
        for (unsigned index = 0; index < count; ++index) {
            (void)pthread_mutex_lock(&cpus[index].lock);
            ready += cpus[index].ready;
            if (cpus[index].failed) { result = 2; }
            (void)pthread_mutex_unlock(&cpus[index].lock);
        }
        if (ready < count) { (void)cv_sleep_until(cv_now() + CV_MS); }
    }
    if (result == 0 && ready != count) { result = 2; }
    if (result == 0) {
        cv_emit(&ctx, CV_READY, getpid(), (int64_t)count, ctx.priority, (int64_t)CV_PROBE_PERIOD_NS);
    } else {
        cv_emit(&ctx, CV_ERROR, ETIMEDOUT, (int64_t)ready, 2, 0);
    }
    uint64_t published_stalls = 0;
    const uint64_t outer_deadline = cv_now() + 23000 * CV_MS;
    uint64_t next_window = cv_now() + CV_PROBE_WINDOW_NS;
    while (result == 0 && !cv_stopping && cv_now() < outer_deadline) {
        struct cv_command_record command;
        int got;
        while ((got = cv_command_read(&command)) == 1) {
            if (command.kind != CV_SHUTDOWN) { result = 2; }
            cv_stopping = 1;
        }
        if (got < 0) { result = 2; break; }
        for (unsigned index = 0; index < count; ++index) {
            if (cpus[index].failed) { result = 2; }
        }
        const uint64_t now = cv_now();
        const int window_due = now >= next_window;
        publish(&ctx, count, window_due, &published_stalls);
        if (window_due) { next_window += CV_PROBE_WINDOW_NS; }
        if (!cv_stopping) {
            const uint64_t wake = now + CV_PERIOD < next_window ? now + CV_PERIOD : next_window;
            (void)cv_sleep_until(wake);
        }
    }
    if (result == 0 && !cv_stopping) { result = 2; }  /* Never shut down by the runner: lifetime exceeded. */
    finished = 1;
    for (unsigned index = 0; index < count; ++index) {
        if (cpus[index].started && pthread_join(cpus[index].thread, NULL) != 0) { result = 2; }
        if (cpus[index].failed) { result = 2; }
    }
    publish(&ctx, count, 1, &published_stalls);
    for (unsigned index = 0; index < count && cpus[index].started; ++index) {
        const struct probe_cpu *probe = &cpus[index];
        cv_emit(&ctx, CV_PROBE_SUMMARY, probe->cpu, (int64_t)probe->max, (int64_t)probe->samples,
                (int64_t)probe->stalls);
        for (unsigned slot = 0; slot < CV_PROBE_BUCKETS; ++slot) {
            cv_emit(&ctx, CV_PROBE_HISTOGRAM, probe->cpu, slot, (int64_t)probe->histogram[slot],
                    slot < CV_PROBE_BUCKETS - 1 ? (int64_t)bucket_limit_ns[slot] : -1);
        }
        if (probe->dropped) { cv_emit(&ctx, CV_PROBE_DROPPED, probe->cpu, (int64_t)probe->dropped, 0, 0); }
    }
    cv_finish(&ctx, result);
    return result;
}
