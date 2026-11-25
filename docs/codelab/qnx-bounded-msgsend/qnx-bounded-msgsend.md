id: qnx-bounded-msgsend
title: Bound QNX Message Passing with TimerTimeout
summary: Watch MsgSend block in the SEND and REPLY states with pidin, then make it fail fast with TimerTimeout, and handle late replies and crashed servers.
categories: QNX, IPC, real-time
tags: intermediate
difficulty: 2
status: published
authors: Ansh Patel
feedback_link: https://github.com/qnx/codelabs/issues


# Bound QNX Message Passing with TimerTimeout

## Overview
Duration: 2:00

On QNX, a client sends work to a server with `MsgSend`. By default, that call waits for as long as the server takes. A server that stops receiving, or receives and never replies, can therefore hold its clients forever. In a control loop, that wait is the failure.

In this codelab you build a tiny QNX server and client, make the server misbehave on purpose, and watch the client block with `pidin`. Then you bound the call with `TimerTimeout` and measure the result on the target's monotonic clock.

### What you'll learn
- How `MsgSend`, `MsgReceive` and `MsgReply` move a client through the **SEND-blocked** and **REPLY-blocked** states.
- How to see those states, and **priority inheritance**, with `pidin`.
- How to bound a call with `TimerTimeout(_NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY)`, and what `ETIMEDOUT`, a late `MsgReply` (`ESRCH`) and a crashed server (`ESRCH`) look like.
- Why a 50 ms timeout measures about 51 ms, and the other pitfalls.

### What you'll need
- QNX SDP 8.0 on your development host (for `qcc`).
- A QNX 8.0 target with a shell: a VM, QEMU, or a Raspberry Pi 4/5.
- A way to copy files to the target, for example `scp`.

All the output in this codelab is real. It was captured on a QNX 8.0.0 x86_64 VMware target with a 1 ms clock tick. Your PIDs and exact times will differ.

---

## How QNX message passing blocks
Duration: 3:00

QNX services are separate processes that talk through the kernel with synchronous messages:

1. The **server** creates a channel (`ChannelCreate`) and waits in `MsgReceive`.
2. The **client** connects to it (`ConnectAttach`) and calls `MsgSend`. The client stays blocked until it gets a reply.
3. The server handles the request and answers with `MsgReply` (or `MsgError`). The client then wakes up with the reply.

While the client waits, the kernel records *why* it waits:

| Client state | Meaning | Typical cause |
| --- | --- | --- |
| **SEND-blocked** | The server has not received the message yet | Server is busy, stuck, or not calling `MsgReceive` |
| **REPLY-blocked** | The server received the message but has not replied | Server is slow or stuck while handling it |

Neither state has a time limit by default. A robust client decides how long it is willing to wait, and that is what `TimerTimeout` is for.

---

## Write the server
Duration: 5:00

Create `server.c`. It answers each request with `value + 1`. Its first argument picks where it pauses, so you can force each blocking state:

```c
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
```

Points to notice:
- `MsgReceive` returns a **receive ID** (`rcvid`). The server must use it to reply. A return value of 0 means a pulse (a non-blocking notification), not a message.
- The server checks the message length and rejects anything malformed with `MsgError(rcvid, EINVAL)`. The client then receives `EINVAL` from `MsgSend`.
- `MsgReply` can fail. If the client stopped waiting, the reply has nowhere to go, and you get `ESRCH`.

---

## Write the client
Duration: 5:00

Create `client.c`. It sends three requests and times each call on `CLOCK_MONOTONIC`. With a third argument, it bounds each call with `TimerTimeout`:

```c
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
```

Points to notice:
- `ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0)` connects to the server's channel. `_NTO_SIDE_CHANNEL` keeps the connection ID out of the file-descriptor range.
- `TimerTimeout` takes the timeout in **nanoseconds** and the **blocking states** it should cover. Covering both SEND and REPLY means it does not matter where the server is stuck.
- `ClockPeriod` reports the kernel tick. You'll need it in the last step.

---

## Build, deploy and run
Duration: 5:00

On your development host, with the SDP environment loaded (`qnxsdp-env.sh` or `qnxsdp-env.bat`), build both programs for your target:

```bash
# x86_64 target (VM or QEMU)
qcc -Vgcc_ntox86_64 -Wall -Wextra -o server server.c
qcc -Vgcc_ntox86_64 -Wall -Wextra -o client client.c

# Raspberry Pi 4/5
qcc -Vgcc_ntoaarch64le -Wall -Wextra -o server server.c
qcc -Vgcc_ntoaarch64le -Wall -Wextra -o client client.c
```

Copy them to the target, then log in. Replace the address with your target's:

```bash
scp server client root@192.168.1.50:/data/home/root/
ssh root@192.168.1.50
cd /data/home/root && chmod +x server client
```

Start the server in the background. It prints its PID and channel ID, and the client needs both. Then run the client:

```console
$ ./server &
server: pid 1283383323 chid 1 mode normal
$ ./client 1283383323 1
client: clock tick 1.000 ms, unbounded
client: request 10 -> reply 11 after 0.203 ms
client: request 20 -> reply 21 after 0.157 ms
client: request 30 -> reply 31 after 0.083 ms
```

A healthy round trip takes a fraction of a millisecond. Stop the server with `kill %1` (or `slay server`) before each of the next steps.

---

## Watch a SEND-blocked client
Duration: 5:00

Start the server in `before` mode. It now waits 2 seconds before each `MsgReceive`. Run the client in the background, then ask the kernel what the client is doing:

```console
$ ./server before 2000 &
server: pid 1283465237 chid 1 mode before
$ ./client 1283465237 1 &
$ pidin -p client
     pid tid name                         prio STATE          Blocked
1283485720   1 ./client                      10r SEND           1283465237
```

The client is **SEND-blocked**, and the `Blocked` column names the server's PID. The server has not received the message yet. When the client finishes:

```console
client: clock tick 1.000 ms, unbounded
client: request 10 -> reply 11 after 953.710 ms
client: request 20 -> reply 21 after 2000.367 ms
client: request 30 -> reply 31 after 2000.803 ms
```

Every request waited for the server's pause. The first waited less only because the server was already partway through its first pause. Nothing in the client limited the wait.

---

## Watch a REPLY-blocked client and priority inheritance
Duration: 5:00

Now start the server in `after` mode: it receives at once, then waits 2 seconds before replying. This time, start the client at priority 25 with `on -p`:

```console
$ ./server after 2000 &
server: pid 1283579925 chid 1 mode after
$ on -p 25 ./client 1283579925 1 &
$ pidin -p client
     pid tid name                         prio STATE          Blocked
1283600408   1 ./client                      25r REPLY          1283579925
$ pidin -p server
     pid tid name                         prio STATE          Blocked
1283579925   1 ./server                      25r NANOSLEEP
```

Two things to see here:

- The client is now **REPLY-blocked**. The server holds the message and has not answered.
- The server was started at the default priority (10). While it handles the request it runs at **25**, the client's priority. This is **priority inheritance**: a channel created with `ChannelCreate(0)` makes the server work at the priority of the client it is serving. A low-priority server therefore cannot delay a high-priority client behind unrelated medium-priority work.

```console
client: request 10 -> reply 11 after 2001.619 ms
client: request 20 -> reply 21 after 2001.669 ms
client: request 30 -> reply 31 after 2001.454 ms
```

Positive
: To stop a server's priority from following its clients (a fixed-priority server), create the channel with `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`.

---

## Bound the call with TimerTimeout
Duration: 5:00

Run the same misbehaving server, but give the client a 50 ms budget:

```console
$ ./server after 2000 &
server: pid 1283706901 chid 1 mode after
$ ./client 1283706901 1 50
client: clock tick 1.000 ms, bounded by TimerTimeout
client: request 10 -> ETIMEDOUT after 51.373 ms
client: request 20 -> ETIMEDOUT after 51.717 ms
client: request 30 -> ETIMEDOUT after 51.686 ms
server: MsgReply for request 10 failed: ESRCH
```

Read this output carefully:

1. **Request 10** reached the server, and the client gave up while REPLY-blocked: `ETIMEDOUT` at about 51 ms instead of 2 s.
2. **Requests 20 and 30** could not even be received, because the server was still paused while holding request 10. They timed out while **SEND-blocked**, which `_NTO_TIMEOUT_SEND` covers.
3. Two seconds later the server finished request 10. Its `MsgReply` failed with **`ESRCH`**, because nobody was waiting any more.

The server can still have done the work after the client timed out. If a request has side effects, make it safe to repeat, or carry a sequence number so a late result can be recognized.

The SEND-blocked case is bounded on its own too:

```console
$ ./server before 2000 &
server: pid 1283764245 chid 1 mode before
$ ./client 1283764245 1 50
client: clock tick 1.000 ms, bounded by TimerTimeout
client: request 10 -> ETIMEDOUT after 50.922 ms
client: request 20 -> ETIMEDOUT after 51.840 ms
client: request 30 -> ETIMEDOUT after 51.625 ms
```

---

## When the server crashes
Duration: 3:00

A server can also die while holding a request. In `crash` mode, the server exits right after `MsgReceive`:

```console
$ ./server crash &
server: pid 1283813397 chid 1 mode crash
$ ./client 1283813397 1
client: clock tick 1.000 ms, unbounded
client: request 10 -> ESRCH after 0.455 ms
server: received 10, exiting without a reply
```

No timeout is needed here. When a server process dies, the kernel unblocks every client that is SEND- or REPLY-blocked on it, and `MsgSend` fails with `ESRCH` at once. The connection is now useless. A supervised system starts a replacement server, and the client must connect to the **new** PID and channel. A late message to the old one must never be mistaken for a fresh answer.

---

## Timeout granularity and other pitfalls
Duration: 5:00

### Timeouts expire on clock ticks

Here are timeouts of 5, 20 and 100 ms against a server that never replies in time:

```console
client: request 10 -> ETIMEDOUT after 6.181 ms
client: request 10 -> ETIMEDOUT after 20.874 ms
client: request 10 -> ETIMEDOUT after 101.690 ms
```

The kernel checks timers on its clock tick, 1 ms on this target (`ClockPeriod` reported it). Expiration includes tick granularity. These samples include both timeout processing and the time until the client executes again. Expiration makes the thread ready; scheduling and VM delays can postpone its actual return. One or two extra ticks are not a guaranteed end-to-end bound. Check the tick and measure response under the load your target will face.

### Nothing between `TimerTimeout` and `MsgSend`

`TimerTimeout` arms a timeout for the **next** kernel call the thread makes. If you put a `printf` (which may send a message to the console driver), a log call or anything else between them, that call can consume the timeout. Your `MsgSend` is then unbounded again, silently. Keep the two calls adjacent, and take your start timestamp *before* `TimerTimeout`.

### Cover both states

With only `_NTO_TIMEOUT_REPLY`, a client whose server never calls `MsgReceive` (step "Watch a SEND-blocked client") still waits forever. Use `_NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY` unless you have a reason not to.

### Know which error you got

| `MsgSend` result | What happened | What the client should do |
| --- | --- | --- |
| `ETIMEDOUT` | The budget ran out (SEND- or REPLY-blocked) | Fail safe now; the server may still finish the work |
| `ESRCH` | The server died, or its connection is gone | Reconnect to the replacement server's new PID and channel |
| The server's `MsgError` code (here, `EINVAL`) | The server rejected the request | Treat it as an answer, not a transport failure |

---

## Go further
Duration: 2:00

You built a QNX server and client, and watched the kernel block a client in the SEND and REPLY states. You saw priority inheritance at work. You then bounded every call with `TimerTimeout`, and measured what timeouts, late replies and crashes look like on a real target.

### Where to take this next
- **Test, don't assume.** Turn each of these experiments into an automated check: "a stalled server must make the client fail safe within *N* ms."
<!-- TODO before opening the PR: link the published FaultLab repository here. -->
- **FaultLab**, the QNX fault-injection workbench this codelab comes from, does exactly that. It stops real QNX processes with `SIGSTOP` before or after `MsgReceive`, confirms each fault has taken hold with `waitpid(WUNTRACED)`, and measures the response on the guest clock. Each run becomes a PASS / FAIL / INCONCLUSIVE report, and you can check your own two-file C service the same way.
- **Read more** in the QNX 8.0 documentation for `MsgSend`, `MsgReceive`, `MsgReply`, `MsgError`, `TimerTimeout`, `ChannelCreate` and `pidin`.

Congratulations, your clients now decide how long they wait!
