#include "conveyor.h"

#include <errno.h>
#include <sys/neutrino.h>
#include <unistd.h>

static void latch(struct cv_context *ctx, enum cv_state *state, unsigned *valid,
                  enum cv_reason reason, int error)
{
    *valid = 0;
    if (*state != CV_STOP_LATCHED) {
        *state = CV_STOP_LATCHED;
        cv_emit(ctx, CV_FAULT_DETECTED, reason, error, 0, 0);
        cv_emit(ctx, CV_STATE, *state, reason, 0, 0);
    }
}

int main(void)
{
    struct cv_context ctx;
    if (cv_init(&ctx, CV_CONTROLLER, 40) == -1) { return 2; }
    int sensor = ConnectAttach(0, ctx.boot.sensor.pid, ctx.boot.sensor.chid, _NTO_SIDE_CHANNEL, 0);
    const int plant = ConnectAttach(0, ctx.boot.plant.pid, ctx.boot.plant.chid, _NTO_SIDE_CHANNEL, 0);
    if (sensor == -1 || plant == -1) { return 2; }
    cv_emit(&ctx, CV_READY, getpid(), -1, ctx.priority, 0);
    enum cv_state state = CV_DISARMED;
    unsigned valid = 0;
    uint32_t validated_generation = 0;
    uint32_t epoch = 0;
    uint64_t sequence = 0;
    uint64_t previous_tick = cv_now();
    uint64_t next_tick = previous_tick;
    int initial_arm = 0;
    int result = 0;
    cv_emit(&ctx, CV_STATE, state, CV_REASON_INITIAL, 0, 0);

    while (!cv_stopping) {
        int rearm = 0;
        struct cv_command_record command;
        for (int i = 0; i < 8 && cv_command_read(&command) == 1; ++i) {
            if (command.kind == CV_SHUTDOWN) { cv_stopping = 1; }
            else if (command.kind == CV_ARM && state == CV_DISARMED) { initial_arm = 1; }
            else if (command.kind == CV_REARM) { rearm = 1; }
            else if (command.kind == CV_SENSOR_DOWN || command.kind == CV_SENSOR_UP) {
                const struct cv_endpoint endpoint = command.endpoint;
                const int down = command.kind == CV_SENSOR_DOWN;
                if (endpoint.pid <= 0 || endpoint.chid < 0 ||
                    (down && (endpoint.generation != ctx.boot.sensor.generation || endpoint.pid != ctx.boot.sensor.pid)) ||
                    (!down && endpoint.generation <= ctx.boot.sensor.generation)) {
                    cv_emit(&ctx, CV_ENDPOINT_REJECTED, endpoint.pid, endpoint.chid, endpoint.generation, command.kind);
                    continue;
                }
                latch(&ctx, &state, &valid, CV_REASON_STALE, 0);
                if (sensor != -1) { (void)ConnectDetach(sensor); sensor = -1; }
                if (down) {
                    cv_emit(&ctx, CV_SENSOR_DISCONNECTED, endpoint.pid, endpoint.chid, endpoint.generation, 0);
                } else {
                    ctx.boot.sensor = endpoint;
                    sensor = ConnectAttach(0, endpoint.pid, endpoint.chid, _NTO_SIDE_CHANNEL, 0);
                    if (sensor == -1) { cv_emit(&ctx, CV_SENSOR_CONNECT_FAILED, endpoint.pid, endpoint.chid, endpoint.generation, errno); }
                    else { cv_emit(&ctx, CV_SENSOR_CONNECTED, endpoint.pid, endpoint.chid, endpoint.generation, 0); }
                }
            }
            else { cv_emit(&ctx, CV_ERROR, EINVAL, command.kind, 0, 0); }
        }
        if (cv_stopping) { break; }
        const uint64_t start = cv_now();
        const uint64_t gap = start - previous_tick;
        previous_tick = start;
        cv_emit(&ctx, CV_TICK, (int64_t)gap, state, valid, 0);
        if (gap > CV_CYCLE_LIMIT) { latch(&ctx, &state, &valid, CV_REASON_GAP, 0); }

        struct cv_message request = cv_request(&ctx, CV_READ_SENSOR, ++sequence, ctx.boot.sensor.generation);
        struct cv_message reply;
        if (sensor == -1) { errno = ESRCH; }
        const int status = sensor == -1 ? -1 : cv_rpc(sensor, &request, &reply, (int)ctx.boot.hardened);
        const int rpc_error = status == -1 ? errno : 0;
        const uint64_t now = cv_now();
        const int fresh = status == 0 &&
            cv_valid(&reply, &ctx.boot, CV_SENSOR_REPLY, ctx.boot.sensor.generation) &&
            reply.sequence == request.sequence && reply.value == 1 &&
            reply.time_ns <= now && now - reply.time_ns <= CV_FRESHNESS;
        if (!fresh) {
            latch(&ctx, &state, &valid, status == -1 ? CV_REASON_TIMEOUT : CV_REASON_STALE, rpc_error);
        } else if (now - start > CV_CYCLE_LIMIT) {
            latch(&ctx, &state, &valid, CV_REASON_GAP, 0);
        } else {
            if (valid < CV_VALID_SAMPLES) { ++valid; }
            if (valid >= CV_VALID_SAMPLES && validated_generation != ctx.boot.sensor.generation) {
                validated_generation = ctx.boot.sensor.generation;
                cv_emit(&ctx, CV_SENSOR_VALIDATED, validated_generation, ctx.boot.sensor.pid, valid, 0);
            }
            if (state == CV_STOP_LATCHED && valid >= CV_VALID_SAMPLES) {
                state = CV_RECOVERING;
                cv_emit(&ctx, CV_STATE, state, CV_REASON_INITIAL, valid, 0);
            }
        }

        if ((initial_arm && state == CV_DISARMED && valid >= CV_VALID_SAMPLES) ||
            (rearm && state == CV_RECOVERING && valid >= CV_VALID_SAMPLES && fresh)) {
            state = CV_RUNNING;
            ++epoch;
            cv_emit(&ctx, CV_ARMED, epoch, initial_arm ? CV_REASON_INITIAL : CV_REASON_USER, valid, ctx.boot.sensor.generation);
            cv_emit(&ctx, CV_STATE, state, CV_REASON_COMMAND, epoch, 0);
            initial_arm = 0;
        } else if (rearm) {
            cv_emit(&ctx, CV_REARM_REJECTED, state, valid, 0, 0);
        }

        request = cv_request(&ctx, CV_DRIVE, sequence, ctx.boot.plant.generation);
        request.value = state == CV_RUNNING ? CV_SPEED : 0;
        request.epoch = epoch;
        /* Plant commands are bounded in BOTH profiles. */
        if (cv_rpc(plant, &request, &reply, 1) == -1) {
            latch(&ctx, &state, &valid, CV_REASON_PLANT, errno);
        } else if (!cv_valid(&reply, &ctx.boot, CV_PLANT_REPLY, ctx.boot.plant.generation) ||
                   reply.sequence != request.sequence) {
            latch(&ctx, &state, &valid, CV_REASON_PLANT, EPROTO);
        }
        next_tick += CV_PERIOD;
        const uint64_t finish = cv_now();
        if (next_tick <= finish) { next_tick += ((finish - next_tick) / CV_PERIOD + 1) * CV_PERIOD; }
        const int sleep_result = cv_sleep_until(next_tick);
        if (sleep_result != 0 && sleep_result != EINTR) { result = 2; break; }
    }
    struct cv_message stop = cv_request(&ctx, CV_DRIVE, ++sequence, ctx.boot.plant.generation);
    struct cv_message reply;
    stop.epoch = epoch;
    if (cv_rpc(plant, &stop, &reply, 1) == -1) { result = 2; }
    if (sensor != -1) { (void)ConnectDetach(sensor); }
    (void)ConnectDetach(plant);
    cv_finish(&ctx, result);
    return result;
}
