/* Codelab server: replies to each request with value + 1.
 * The mode controls where it pauses, so you can watch a client block in each state:
 *   ./server                 reply at once
 *   ./server before MS       pause MS ms before each MsgReceive  -> clients are SEND-blocked
 *   ./server after MS        pause MS ms between receive and reply -> clients are REPLY-blocked
 *   ./server crash           exit after receiving, without replying
 * Build: qcc -Vgcc_ntox86_64 -Wall -o server server.c   (Raspberry Pi: -Vgcc_ntoaarch64le) */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>

struct request { uint32_t value; };
struct reply { uint32_t value; };

static void pause_ms(long ms)
{
    struct timespec left = {ms / 1000, (ms % 1000) * 1000000L};
    while (nanosleep(&left, &left) == -1 && errno == EINTR) {}
}

int main(int argc, char **argv)
{
    const char *mode = argc > 1 ? argv[1] : "normal";
    const long ms = argc > 2 ? strtol(argv[2], NULL, 10) : 0;
    const int chid = ChannelCreate(0);
    if (chid == -1) { perror("ChannelCreate"); return 1; }
    printf("server: pid %d chid %d mode %s\n", getpid(), chid, mode);
    fflush(stdout);
    for (;;) {
        if (strcmp(mode, "before") == 0) { pause_ms(ms); }
        struct request request;
        struct _msg_info info;
        const int rcvid = MsgReceive(chid, &request, sizeof(request), &info);
        if (rcvid == -1) { perror("MsgReceive"); return 1; }
        if (rcvid == 0) { continue; }                       /* a pulse, not a message */
        if (info.msglen != sizeof(request)) { MsgError(rcvid, EINVAL); continue; }
        if (strcmp(mode, "crash") == 0) {
            printf("server: received %u, exiting without a reply\n", request.value);
            fflush(stdout);
            _exit(3);
        }
        if (strcmp(mode, "after") == 0) { pause_ms(ms); }
        const struct reply reply = {request.value + 1};
        if (MsgReply(rcvid, EOK, &reply, sizeof(reply)) == -1) {
            /* ESRCH: the client is no longer waiting for this reply. */
            printf("server: MsgReply for request %u failed: %s\n", request.value,
                   errno == ESRCH ? "ESRCH" : strerror(errno));
            fflush(stdout);
        }
    }
}
