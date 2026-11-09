#include "conveyor.h"

#include <errno.h>
#include <signal.h>
#include <sys/neutrino.h>
#include <unistd.h>

int main(void)
{
    struct cv_context ctx;
    if (cv_init(&ctx, CV_SENSOR, 30) == -1) { return 2; }
    if (ctx.boot.fail_start == 2) {
        cv_emit(&ctx, CV_START_BLOCKED, 0, 0, 0, 0);
        while (!cv_stopping) { pause(); }
        return CV_START_FAILURE;
    }
    if (ctx.boot.fail_start) {
        cv_emit(&ctx, CV_START_FAILED, CV_START_FAILURE, 0, 0, 0);
        return CV_START_FAILURE; /* Declared fault-injection fixture: replacement cannot start. */
    }
    const int chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY);
    if (chid == -1) { return 2; }
    cv_emit(&ctx, CV_READY, getpid(), chid, ctx.priority, 0);
    int hook = 0;
    int result = 0;
    int64_t delay_ns = 0;   /* slow-reply fault: active delay before each reply */
    int64_t delayed = 0;    /* replies delayed while the fault was active */
    while (!cv_stopping) {
        struct cv_command_record command;
        for (int i = 0; i < 8 && cv_command_read(&command) == 1; ++i) {
            if (command.kind == CV_SHUTDOWN) { cv_stopping = 1; }
            else if (command.kind == CV_HOOK && command.value >= 1 && command.value <= 3) {
                hook = (int)command.value;
            } else if (command.kind == CV_DELAY && delay_ns == 0 &&
                       command.value >= (int64_t)CV_DELAY_MIN_NS && command.value <= (int64_t)CV_DELAY_MAX_NS) {
                delay_ns = command.value;
                delayed = 0;
                cv_emit(&ctx, CV_HOOK_DELAY, delay_ns, 0, 0, 0);
            } else if (command.kind == CV_DELAY && delay_ns > 0 && command.value == 0) {
                delay_ns = 0;
                cv_emit(&ctx, CV_DELAY_END, delayed, 0, 0, 0);
            } else { cv_emit(&ctx, CV_ERROR, EINVAL, command.kind, command.value, 0); }
        }
        if (cv_stopping) { break; }
        if (hook == 1) {
            hook = 0;
            cv_emit(&ctx, CV_HOOK_BEFORE, 0, 0, 0, 0);
            if (raise(SIGSTOP) != 0) { result = 2; break; }
        }
        struct cv_message request;
        const int rcvid = cv_receive(chid, &request, cv_now() + 2 * CV_MS, NULL);
        if (rcvid <= 0) {
            if (rcvid == -1 && errno != ETIMEDOUT && errno != EINTR && errno != EINVAL) {
                cv_emit(&ctx, CV_ERROR, errno, 1, 0, 0); result = 2; break;
            }
            continue;
        }
        if (!cv_valid(&request, &ctx.boot, CV_READ_SENSOR, ctx.boot.generation)) {
            (void)MsgError(rcvid, EINVAL);
            cv_emit(&ctx, CV_ERROR, EINVAL, 2, 0, 0);
            continue;
        }
        /* Slow reply: hold the received request, then build a freshly timestamped reply.
         * The measured hold time is recorded; sleeps round up to the kernel clock tick. */
        int64_t applied = 0;
        if (delay_ns > 0) {
            const uint64_t begin = cv_now(), until = begin + (uint64_t)delay_ns;
            while (!cv_stopping && cv_now() < until) { (void)cv_sleep_until(until); }
            applied = (int64_t)(cv_now() - begin);
            ++delayed;
        }
        struct cv_message reply = cv_request(&ctx, CV_SENSOR_REPLY, request.sequence, ctx.boot.generation);
        reply.value = 1; /* Synthetic sensor says the conveyor path is clear. */
        if (hook == 2 || hook == 3) {
            cv_emit(&ctx, hook == 3 ? CV_HOOK_CRASH : CV_HOOK_AFTER, rcvid, (int64_t)request.sequence, 0, 0);
            hook = 0;
            if (raise(SIGSTOP) != 0) { result = 2; break; }
        }
        if (MsgReply(rcvid, 0, &reply, sizeof(reply)) == -1 && errno != ESRCH) {
            cv_emit(&ctx, CV_ERROR, errno, 3, 0, 0); result = 2; break;
        }
        cv_emit(&ctx, CV_SAMPLE, (int64_t)request.sequence, (int64_t)reply.time_ns, 1, applied);
    }
    (void)ChannelDestroy(chid);
    cv_finish(&ctx, result);
    return result;
}
