#include "ipc_protocol.h"
#include "service_adapter.h"

#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "normal") != 0 &&
                      strcmp(argv[1], "send_stall") != 0 &&
                      strcmp(argv[1], "reply_stall") != 0 &&
                      strcmp(argv[1], "crash") != 0)) {
        fprintf(stderr, "This fixture is launched by faultlab_ipc_check.\n");
        return 2;
    }
    const struct sched_param requested = {.sched_priority = 30};
    struct sched_param actual;
    if (sched_setscheduler(0, SCHED_FIFO, &requested) == -1 ||
        sched_getparam(0, &actual) == -1 || actual.sched_priority != 30 ||
        sched_getscheduler(0) != SCHED_FIFO) {
        perror("server scheduling");
        return 2;
    }

    /* Deliberately omit _NTO_CHF_UNBLOCK: a stopped receiver cannot
       acknowledge an unblock pulse. Fixed priority prevents inheritance. */
    const int chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY);
    if (chid == -1 || fl_emit(FL_READY, chid, 0, actual.sched_priority) == -1) {
        perror("server startup");
        return 2;
    }
    if (strcmp(argv[1], "send_stall") == 0 && raise(SIGSTOP) != 0) {
        return 2;
    }

    struct fl_message request = {0};
    struct _msg_info info;
    const int rcvid = MsgReceive(chid, &request, sizeof(request), &info);
    if (rcvid <= 0) {
        perror("MsgReceive");
        return 2;
    }
    if (info.msglen != sizeof(request) || info.srcmsglen != sizeof(request) ||
        request.magic != FL_MAGIC || request.version != FL_VERSION ||
        request.bytes != sizeof(request) || request.kind != FL_REQUEST ||
        request.sequence != 1) {
        (void)MsgError(rcvid, EINVAL);
        return 2;
    }
    if (fl_emit(FL_RECEIVED, chid, 0, actual.sched_priority) == -1) {
        return 2;
    }
    if (strcmp(argv[1], "crash") == 0) {
        (void)raise(SIGKILL);
        return 2;
    }
    if (strcmp(argv[1], "reply_stall") == 0 && raise(SIGSTOP) != 0) {
        return 2;
    }

    uint64_t value = 0;
    const int application_error = faultlab_service_handle(request.value, &value);
    int result;
    if (application_error != 0) {
        /* The application rejected the request: deliver its errno as the QNX error reply. */
        result = MsgError(rcvid, application_error);
    } else {
        const struct fl_message reply = {
            FL_MAGIC, FL_VERSION, sizeof(reply), FL_REPLY, request.sequence, value
        };
        result = MsgReply(rcvid, 0, &reply, sizeof(reply));
    }
    /* error: how the response was delivered (0, or ESRCH for a client that already
     * timed out). detail: what the application answered (0 = a reply, else its errno). */
    const int error = result == -1 ? errno : 0;
    if (fl_emit_detail(FL_DONE, chid, error, actual.sched_priority, application_error) == -1 ||
        ChannelDestroy(chid) == -1) {
        return 2;
    }
    /* After the timed-out client resumes us, its old receive ID is invalid. */
    return error == (strcmp(argv[1], "reply_stall") == 0 ? ESRCH : 0) ? 0 : 2;
}
