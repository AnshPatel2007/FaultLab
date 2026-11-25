#include "conveyor.h"

#include <errno.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include <time.h>
#include <unistd.h>

static uint64_t cpu_now(void)
{
    struct timespec time;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &time) != 0) { return UINT64_MAX; }
    return (uint64_t)time.tv_sec * UINT64_C(1000000000) + (uint64_t)time.tv_nsec;
}

static uint64_t cycles_to_ns(uint64_t cycles, uint64_t per_second)
{
    return cycles / per_second * UINT64_C(1000000000) + cycles % per_second * UINT64_C(1000000000) / per_second;
}

int main(int argc, char **argv)
{
    if (argc != 2 || argv[1][0] < '0' || argv[1][0] >= '0' + CV_MAX_CPUS || argv[1][1] != '\0') { return 3; }
    const unsigned cpu = (unsigned)(argv[1][0] - '0');
    struct cv_context ctx;
    if (cv_init(&ctx, (enum cv_role)(CV_LOAD0 + cpu), 5) != 0) { return 2; }
    unsigned mask = 1U << cpu;
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask) == -1) {
        cv_emit(&ctx, CV_ERROR, errno, cpu, 1, 0); return 2;
    }
    mask = 0;
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask) == -1 || mask != (1U << cpu) || cpu_now() == UINT64_MAX) {
        cv_emit(&ctx, CV_ERROR, errno, cpu, 2, mask); return 2;
    }
    cv_emit(&ctx, CV_READY, getpid(), cpu, ctx.priority, mask);
    const uint64_t outer_deadline = cv_now() + 23000 * CV_MS;
    uint64_t begin = 0, end = 0;
    int result = 0;
    while (!cv_stopping && cv_now() < outer_deadline) {
        struct cv_command_record command;
        const int got = cv_command_read(&command);
        if (got < 0) { result = 2; break; }
        if (got > 0) {
            if (command.kind == CV_SHUTDOWN) { cv_stopping = 1; break; }
            if (command.kind != CV_LOAD || begin || command.value <= 0) { result = 2; break; }
            begin = (uint64_t)command.value;
            end = begin + (CV_LOAD_END_MS - CV_FAULT_MS) * CV_MS;
            if (begin <= cv_now() || end >= outer_deadline) { result = 2; break; }
        }
        if (begin && cv_now() >= begin) { break; }
        (void)cv_sleep_until(cv_now() + CV_PERIOD);
    }
    if (!cv_stopping && begin && cv_now() >= begin && cv_now() < end) {
        const uint64_t wall_start = cv_now(), cpu_start = cpu_now();
        if (cpu_start == UINT64_MAX) { result = 2; }
        else {
            cv_emit(&ctx, CV_LOAD_BEGIN, cpu, (int64_t)cpu_start, (int64_t)end, mask);
            volatile uint64_t value = cpu + 1;
            uint64_t iterations = 0, next_sample = wall_start + 250 * CV_MS;
            uint64_t next_control = wall_start;
            int cancelled = 0;
            /* Execution continuity: a compute batch takes microseconds, so a jump of more than
             * 50 us between consecutive cycle-counter reads means this thread was not executing
             * (preempted in the guest, or its virtual CPU descheduled by a hypervisor). This is
             * independent of how the kernel accounts thread CPU time. */
            const uint64_t per_second = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
            const uint64_t gap_cycles = per_second / 20000U;
            uint64_t last_cycles = ClockCycles(), gap_total = 0, gaps = 0;
            while (!cv_stopping && cv_now() < end) {
                for (unsigned batch = 0; batch < 4096; ++batch) { value = value * UINT64_C(6364136223846793005) + 1; }
                iterations += 4096;
                const uint64_t cycles = ClockCycles();
                if (cycles - last_cycles > gap_cycles) { gap_total += cycles - last_cycles; ++gaps; }
                last_cycles = cycles;
                const uint64_t now = cv_now();
                /* Even an O_NONBLOCK pipe read uses resource-manager IPC on QNX.
                 * Poll at the control cadence so this remains CPU pressure, rather
                 * than a tight IPC benchmark. Signals and the outer watchdog still
                 * bound cleanup; the time limit is checked on every compute batch. */
                if (now >= next_control) {
                    struct cv_command_record command;
                    const int got = cv_command_read(&command);
                    if (got < 0) { result = 2; cancelled = 1; break; }
                    if (got > 0) { cancelled = 1; if (command.kind != CV_SHUTDOWN) { result = 2; } break; }
                    next_control = now + CV_PERIOD;
                }
                if (now >= next_sample) {
                    const uint64_t used = cpu_now();
                    if (used == UINT64_MAX || used < cpu_start) { result = 2; break; }
                    cv_emit(&ctx, CV_LOAD_SAMPLE, cpu, (int64_t)(used-cpu_start), (int64_t)(now-wall_start), (int64_t)iterations);
                    cv_emit(&ctx, CV_LOAD_CONTINUITY, cpu, (int64_t)cycles_to_ns(gap_total, per_second),
                            (int64_t)(now-wall_start), (int64_t)gaps);
                    next_sample = now + 250 * CV_MS;
                }
            }
            const uint64_t used = cpu_now();
            if (used == UINT64_MAX || used < cpu_start) { result = 2; }
            cv_emit(&ctx, CV_LOAD_CONTINUITY, cpu, (int64_t)cycles_to_ns(gap_total, per_second),
                    (int64_t)(cv_now()-wall_start), (int64_t)gaps);
            cv_emit(&ctx, CV_LOAD_END, cpu, result ? 0 : (int64_t)(used-cpu_start),
                    (int64_t)(cv_now()-wall_start), cancelled || cv_stopping || result);
        }
    } else if (!cv_stopping && cv_now() >= outer_deadline) { result = 2; }
    cv_finish(&ctx, result);
    return result;
}
