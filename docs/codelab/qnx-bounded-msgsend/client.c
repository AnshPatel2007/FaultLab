/* Codelab client: sends three requests and measures each call on CLOCK_MONOTONIC.
 *   ./client PID CHID               unbounded: MsgSend waits as long as the server makes it
 *   ./client PID CHID TIMEOUT_MS    bounded: TimerTimeout covers the SEND and REPLY states
 * Build: qcc -Vgcc_ntox86_64 -Wall -o client client.c   (Raspberry Pi: -Vgcc_ntoaarch64le) */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/neutrino.h>

struct request { uint32_t value; };
struct reply { uint32_t value; };

static uint64_t now_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

static const char *name(int error)
{
    switch (error) {
    case ETIMEDOUT: return "ETIMEDOUT";
    case ESRCH: return "ESRCH";
    case EBADF: return "EBADF";
    case EINTR: return "EINTR";
    default: return strerror(error);
    }
}

int main(int argc, char **argv)
{
    if (argc < 3) { fprintf(stderr, "usage: %s PID CHID [TIMEOUT_MS]\n", argv[0]); return 2; }
    const pid_t pid = (pid_t)strtol(argv[1], NULL, 10);
    const int chid = (int)strtol(argv[2], NULL, 10);
    const long timeout_ms = argc > 3 ? strtol(argv[3], NULL, 10) : 0;

    struct _clockperiod tick;
    if (ClockPeriod(CLOCK_REALTIME, NULL, &tick, 0) == 0) {
        printf("client: clock tick %.3f ms, %s\n", tick.nsec / 1e6,
               timeout_ms > 0 ? "bounded by TimerTimeout" : "unbounded");
    }
    const int coid = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) { perror("ConnectAttach"); return 1; }

    for (uint32_t i = 1; i <= 3; ++i) {
        const struct request request = {i * 10};
        struct reply reply = {0};
        uint64_t timeout = (uint64_t)timeout_ms * 1000000u;
        const uint64_t start = now_ns();
        /* TimerTimeout arms the NEXT blocking kernel call only: nothing may run in between. */
        if (timeout_ms > 0 &&
            TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &timeout, NULL) == -1) {
            perror("TimerTimeout");
            return 1;
        }
        const long status = MsgSend(coid, &request, sizeof(request), &reply, sizeof(reply));
        const int error = status == -1 ? errno : 0;
        const double elapsed_ms = (double)(now_ns() - start) / 1e6;
        if (status == -1) {
            printf("client: request %u -> %s after %.3f ms\n", request.value, name(error), elapsed_ms);
        } else {
            printf("client: request %u -> reply %u after %.3f ms\n", request.value, reply.value, elapsed_ms);
        }
        fflush(stdout);
        if (status == -1 && error != ETIMEDOUT) { break; }   /* the server is gone */
    }
    ConnectDetach(coid);
    return 0;
}
