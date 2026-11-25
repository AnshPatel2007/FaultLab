#ifndef FAULTLAB_CONVEYOR_H
#define FAULTLAB_CONVEYOR_H

#include <signal.h>
#include <stdint.h>
#include <sys/types.h>

#define CV_MAGIC UINT32_C(0x43564C42)
#define CV_VERSION 4U
#define CV_MS UINT64_C(1000000)
#define CV_PERIOD (10 * CV_MS)
#define CV_RPC_TIMEOUT (2 * CV_MS)
#define CV_FRESHNESS (50 * CV_MS)
#define CV_LEASE (200 * CV_MS)
#define CV_TIMING_PROFILE "qnx-vm-v2"
#define CV_CYCLE_LIMIT (40 * CV_MS)
#define CV_DISCONTINUITY (100 * CV_MS)
#define CV_SPEED 500000
#define CV_DECEL 5000000
#define CV_VALID_SAMPLES 10
#define CV_DURATION_MS 15000
/* Default fault plan; runs may choose another fault time and duration within these bounds. */
#define CV_FAULT_MS 5000
#define CV_RELEASE_MS 8000
#define CV_FAULT_MIN_MS 1000
#define CV_FAULT_MAX_MS 12000
#define CV_FAULT_MIN_DURATION_MS 100
#define CV_RELEASE_MAX_MS 14000
#define CV_DELAY_MIN_NS (1 * CV_MS)
#define CV_DELAY_MAX_NS (1000 * CV_MS)
#define CV_RESTART_LIMIT 3U
#define CV_RESTART_DEADLINE (2000 * CV_MS)
#define CV_RESTART_READY (250 * CV_MS)
#define CV_START_FAILURE 75
#define CV_LOAD_END_MS 10000
#define CV_MAX_CPUS 4
/* Testbed probe: one FIFO-60 thread per CPU wakes every millisecond; lateness at or
 * above CV_PROBE_STALL_NS is recorded as a stall with its scheduled time. */
#define CV_PROBE_PRIORITY 60
#define CV_PROBE_PERIOD_NS (1 * CV_MS)
#define CV_PROBE_STALL_NS (2 * CV_MS)
#define CV_PROBE_WINDOW_NS (250 * CV_MS)
#define CV_PROBE_BUCKETS 10U
#define CV_PROBE_PENDING 32U
#define CV_PROBE_STALL_EVENTS 256U

/* Role numbers appear in runner child_exit records; append, never renumber. */
enum cv_role { CV_RUNNER = 0, CV_SENSOR = 1, CV_CONTROLLER = 2, CV_PLANT = 3, CV_LOAD0 = 4,
               CV_PROBE = 8 };
#define CV_ROLE_COUNT (CV_PROBE + 1)
#define CV_IS_LOAD(role) ((unsigned)(role) >= CV_LOAD0 && (unsigned)(role) < CV_LOAD0 + CV_MAX_CPUS)
_Static_assert(CV_PROBE == CV_LOAD0 + CV_MAX_CPUS, "Probe follows the load roles");
enum cv_type {
    CV_READY = 1, CV_TICK, CV_SAMPLE, CV_STATE, CV_ARMED, CV_FAULT_DETECTED,
    CV_BRAKE_APPLIED, CV_STATIONARY, CV_PLANT_STATE, CV_LEASE_EXPIRED,
    CV_HOOK_BEFORE, CV_HOOK_AFTER, CV_FINAL, CV_ERROR, CV_DISCONTINUITY_EVENT,
    CV_RUN_START, CV_FAULT_REQUESTED, CV_FAULT_STOPPED, CV_FAULT_RELEASED,
    CV_REARM_REQUESTED, CV_REARM_REJECTED, CV_MEASUREMENT_END, CV_CHILD_EXIT,
    CV_CLEANUP, CV_RUN_END, CV_ABORTED, CV_HOOK_CRASH, CV_CRASH_KILLED,
    CV_SENSOR_EXIT, CV_RESTART_SCHEDULED, CV_RESTART_ATTEMPT, CV_RESTART_FAILED,
    CV_RESTART_EXHAUSTED, CV_SENSOR_ENDPOINT, CV_SENSOR_CONNECTED,
    CV_SENSOR_DISCONNECTED, CV_SENSOR_VALIDATED, CV_START_FAILED,
    CV_ENDPOINT_REJECTED, CV_START_BLOCKED, CV_SENSOR_CONNECT_FAILED,
    CV_LOAD_REQUESTED, CV_LOAD_BEGIN, CV_LOAD_SAMPLE, CV_LOAD_END,
    CV_HOOK_DELAY, CV_DELAY_END,  /* slow-reply fault: enabled (a=requested ns) / cleared (a=delayed replies) */
    /* Testbed probe (a=cpu): window b=max lateness c=samples d=stalls; stall b=scheduled ns c=lateness;
     * summary b=max lateness c=samples d=stalls; histogram b=bucket c=count d=upper bound ns or -1;
     * dropped b=stalls not published individually. */
    CV_PROBE_WINDOW, CV_PROBE_STALL, CV_PROBE_SUMMARY, CV_PROBE_HISTOGRAM, CV_PROBE_DROPPED,
    /* CPU worker execution continuity (a=cpu): b=time not executing ns c=wall ns d=gaps */
    CV_LOAD_CONTINUITY
};
#define CV_LAST_EVENT CV_LOAD_CONTINUITY
enum cv_state { CV_DISARMED = 0, CV_RUNNING, CV_STOP_LATCHED, CV_RECOVERING };
enum cv_command { CV_ARM = 1, CV_HOOK, CV_REARM, CV_SHUTDOWN, CV_SENSOR_DOWN, CV_SENSOR_UP, CV_LOAD,
    CV_DELAY /* value: reply delay in ns; 0 clears */ };
enum cv_reason { CV_REASON_INITIAL = 0, CV_REASON_TIMEOUT = 1, CV_REASON_STALE = 2,
    CV_REASON_GAP = 3, CV_REASON_PLANT = 4, CV_REASON_COMMAND = 5,
    CV_REASON_LEASE = 6, CV_REASON_USER = 7, CV_REASON_CLEANUP = 8 };
enum cv_message_kind { CV_READ_SENSOR = 1, CV_SENSOR_REPLY, CV_DRIVE, CV_PLANT_REPLY };

struct cv_endpoint { int32_t pid, chid; uint32_t generation, reserved; };
struct cv_boot {
    uint32_t magic, version, role, hardened;
    uint64_t token;
    uint32_t generation, fail_start;
    struct cv_endpoint sensor, plant;
};
struct cv_command_record {
    uint32_t magic, kind;
    int64_t value;
    struct cv_endpoint endpoint;
};
struct cv_message {
    uint32_t magic, version, bytes, kind;
    uint64_t token, sequence, time_ns;
    uint32_t generation, epoch;
    int64_t value;
};
struct cv_event {
    uint32_t magic, version, bytes, role, type, generation;
    uint64_t token, sequence, time_ns, dropped;
    int64_t a, b, c, d;
};
struct cv_context {
    struct cv_boot boot;
    uint64_t sequence, dropped;
    int priority;
};
_Static_assert(sizeof(struct cv_message) == 56, "Message layout");
_Static_assert(sizeof(struct cv_event) == 88, "Event layout");
_Static_assert(sizeof(struct cv_event) < 512, "Events must be below PIPE_BUF");
_Static_assert(sizeof(struct cv_command_record) == 32, "Command layout");

extern volatile sig_atomic_t cv_stopping;
#ifdef FAULTLAB_DIAGNOSTIC_TRACE
void cv_trace_event(const struct cv_event *event);
pid_t cv_trace_start(const char *directory);
void cv_trace_finish(const char *directory, pid_t logger);
#define CV_DIAGNOSTIC_JSON "true"
#else
#define cv_trace_event(event) ((void)0)
#define CV_DIAGNOSTIC_JSON "false"
#endif
uint64_t cv_now(void);
int cv_schedule(int priority);
int cv_nonblocking(int fd);
int cv_init(struct cv_context *ctx, enum cv_role role, int priority);
int cv_command_read(struct cv_command_record *command);
void cv_emit(struct cv_context *ctx, enum cv_type type,
             int64_t a, int64_t b, int64_t c, int64_t d);
void cv_finish(struct cv_context *ctx, int result);
int cv_receive(int chid, struct cv_message *message, uint64_t deadline, int *sender);
int cv_valid(const struct cv_message *message, const struct cv_boot *boot,
             uint32_t kind, uint32_t generation);
int cv_rpc(int connection, const struct cv_message *request,
           struct cv_message *reply, int bounded);
struct cv_message cv_request(const struct cv_context *ctx, uint32_t kind,
                             uint64_t sequence, uint32_t generation);
const char *cv_event_name(unsigned type);
const char *cv_role_name(unsigned role);
int cv_sleep_until(uint64_t deadline);
#endif
