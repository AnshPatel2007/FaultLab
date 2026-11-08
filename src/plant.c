#include "conveyor.h"

#include <errno.h>
#include <sys/neutrino.h>
#include <unistd.h>

struct plant {
    struct cv_context ctx;
    double speed, position;
    uint64_t updated, lease_until, last_sequence;
    uint32_t epoch, expired_epoch;
    int braking;
};

static void brake(struct plant *plant, enum cv_reason reason)
{
    if (!plant->braking) {
        plant->braking = 1;
        plant->expired_epoch = plant->epoch;
        cv_emit(&plant->ctx, CV_BRAKE_APPLIED, reason, (int64_t)plant->speed,
                (int64_t)plant->position, plant->epoch);
    }
}

static void advance(struct plant *plant, uint64_t now)
{
    const uint64_t gap = now - plant->updated;
    plant->updated = now;
    if (gap > CV_DISCONTINUITY) {
        /* Freeze integration across an unobserved interval; never invent an instant stop. */
        cv_emit(&plant->ctx, CV_DISCONTINUITY_EVENT, (int64_t)gap, 0, 0, 0);
        brake(plant, CV_REASON_GAP);
        return;
    }
    const double dt = (double)gap / 1e9;
    const double previous = plant->speed;
    if (plant->braking) {
        const double stop_time = plant->speed / CV_DECEL;
        const double moving_time = dt < stop_time ? dt : stop_time;
        plant->position += plant->speed * moving_time - 0.5 * CV_DECEL * moving_time * moving_time;
        plant->speed -= CV_DECEL * moving_time;
        if (plant->speed < 0.001) { plant->speed = 0; }
    } else {
        plant->position += plant->speed * dt;
    }
    if (previous > 0 && plant->speed == 0) {
        cv_emit(&plant->ctx, CV_STATIONARY, (int64_t)plant->position, plant->epoch, 0, 0);
    }
    if (!plant->braking && now >= plant->lease_until) {
        plant->expired_epoch = plant->epoch;
        cv_emit(&plant->ctx, CV_LEASE_EXPIRED, plant->epoch, (int64_t)plant->lease_until, 0, 0);
        brake(plant, CV_REASON_LEASE);
    }
}

int main(void)
{
    struct plant plant = {.braking = 1};
    if (cv_init(&plant.ctx, CV_PLANT, 50) == -1) { return 2; }
    const int chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY);
    if (chid == -1) { return 2; }
    plant.updated = cv_now();
    uint64_t next_tick = plant.updated + CV_PERIOD;
    uint64_t previous_tick = plant.updated;
    cv_emit(&plant.ctx, CV_READY, getpid(), chid, plant.ctx.priority, 0);
    int result = 0;
    while (!cv_stopping) {
        struct cv_command_record command;
        for (int i = 0; i < 8 && cv_command_read(&command) == 1; ++i) {
            if (command.kind == CV_SHUTDOWN) { cv_stopping = 1; }
            else { cv_emit(&plant.ctx, CV_ERROR, EINVAL, command.kind, 0, 0); }
        }
        uint64_t now = cv_now();
        advance(&plant, now);
        if (now >= next_tick) {
            cv_emit(&plant.ctx, CV_TICK, (int64_t)(now - previous_tick), 0, 0, 0);
            cv_emit(&plant.ctx, CV_PLANT_STATE, (int64_t)plant.speed,
                    (int64_t)plant.position, plant.braking, plant.epoch);
            previous_tick = now;
            next_tick += ((now - next_tick) / CV_PERIOD + 1) * CV_PERIOD;
        }
        if (cv_stopping) { break; }
        struct cv_message request;
        const int rcvid = cv_receive(chid, &request, next_tick, NULL);
        if (rcvid <= 0) {
            if (rcvid == -1 && errno != ETIMEDOUT && errno != EINTR && errno != EINVAL) {
                cv_emit(&plant.ctx, CV_ERROR, errno, 1, 0, 0); result = 2; break;
            }
            continue;
        }
        now = cv_now();
        advance(&plant, now);
        if (!cv_valid(&request, &plant.ctx.boot, CV_DRIVE, 1) ||
            request.sequence <= plant.last_sequence ||
            request.time_ns > now || now - request.time_ns > CV_FRESHNESS ||
            (request.value != 0 && request.value != CV_SPEED) ||
            (request.value > 0 && (request.epoch == 0 || request.epoch <= plant.expired_epoch ||
                                   request.epoch < plant.epoch))) {
            (void)MsgError(rcvid, EINVAL);
            brake(&plant, CV_REASON_PLANT);
            continue;
        }
        plant.last_sequence = request.sequence;
        if (request.value == 0) {
            brake(&plant, CV_REASON_COMMAND);
        } else {
            plant.epoch = request.epoch;
            plant.lease_until = now + CV_LEASE;
            plant.braking = 0;
            plant.speed = CV_SPEED;
        }
        struct cv_message reply = cv_request(&plant.ctx, CV_PLANT_REPLY, request.sequence, 1);
        reply.value = (int64_t)plant.speed;
        reply.epoch = plant.epoch;
        if (MsgReply(rcvid, 0, &reply, sizeof(reply)) == -1 && errno != ESRCH) {
            cv_emit(&plant.ctx, CV_ERROR, errno, 2, 0, 0); result = 2; break;
        }
    }
    brake(&plant, CV_REASON_CLEANUP);
    const uint64_t cleanup_deadline = cv_now() + 200 * CV_MS;
    while (plant.speed > 0 && cv_now() < cleanup_deadline) {
        (void)cv_sleep_until(cv_now() + CV_PERIOD);
        advance(&plant, cv_now());
    }
    if (plant.speed > 0) { result = 2; }
    (void)ChannelDestroy(chid);
    cv_finish(&plant.ctx, result);
    return result;
}
