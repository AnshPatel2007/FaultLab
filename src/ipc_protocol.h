#ifndef FAULTLAB_IPC_PROTOCOL_H
#define FAULTLAB_IPC_PROTOCOL_H

#include <errno.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>

#define FL_MAGIC UINT32_C(0x464C4142)
#define FL_VERSION 1U
#define FL_REQUEST 1U
#define FL_REPLY 2U
#define FL_READY 1U
#define FL_RECEIVED 2U
#define FL_DONE 3U

/* Local, same-architecture IPC only; no pointers or variable-length payloads. */
struct fl_message {
    uint32_t magic;
    uint32_t version;
    uint32_t bytes;
    uint32_t kind;
    uint64_t sequence;
    uint64_t value;
};

struct fl_event {
    uint32_t magic;
    uint32_t version;
    uint32_t kind;
    int32_t pid;
    int32_t chid;
    int32_t error;
    int32_t priority;
    int32_t reserved;
};

_Static_assert(sizeof(struct fl_message) == 32, "Unexpected IPC layout");
_Static_assert(sizeof(struct fl_event) == 32, "Unexpected event layout");

static inline uint64_t fl_now_ns(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) == -1) {
        return 0;
    }
    return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

/* detail travels in the reserved field: for FL_DONE it is the application's errno
 * (0 when it answered), while error is the delivery result of MsgReply/MsgError. */
static inline int fl_emit_detail(uint32_t kind, int chid, int error, int priority, int detail)
{
    const struct fl_event event = {
        FL_MAGIC, FL_VERSION, kind, (int32_t)getpid(), chid, error, priority, detail
    };
    ssize_t count;
    do {
        count = write(STDOUT_FILENO, &event, sizeof(event));
    } while (count == -1 && errno == EINTR);
    return count == (ssize_t)sizeof(event) ? 0 : -1;
}

static inline int fl_emit(uint32_t kind, int chid, int error, int priority)
{
    return fl_emit_detail(kind, chid, error, priority, 0);
}
#endif
