# Devpost submission text: FaultLab for QNX

Paste each section into the matching Devpost field. Category: **Developer Tooling & Host Tools**.
Also opt in to the bonus prizes **Best use of QNX-specific Technologies** and **Best Codelab / Tutorial**
(put the codelab URL in the form's codelab field).

**Tagline (short description):** Inject a failure at an exact QNX message-passing boundary, measure
the response on the target's clock, and keep the proof, including when the platform was to blame.

---

## Inspiration

On QNX, a client that sends to a server waits as long as the server takes. A server that stops
receiving, or receives and never replies, can hold a control loop forever. Every team building a
vehicle, robot or medical device on QNX has to answer the same question: *what does my system do
when a service it depends on stops answering, and how fast?* Today that is usually tested by hand
with `kill` and a stopwatch, once, on a good day. We wanted the question to be cheap to ask on a
laptop, on every change, with evidence a reviewer can check.

**Who needs it.** QNX runs the software people bet their lives on: vehicles, medical devices, robots
and factory equipment. Those teams must show that when something their software depends on fails,
the system reaches a safe state within its fault-tolerant time interval, and functional-safety
standards such as ISO 26262 list fault injection among the methods for verifying software. FaultLab
turns that into a repeatable test on a laptop and in CI: every run is a measured, reviewable result,
JUnit for the pipeline and an HTML report for the reviewer.

**Why QNX.** In a message-passing microkernel, a failing service shows up as a client blocked in a
precise kernel state: SEND-blocked or REPLY-blocked. QNX lets FaultLab put a fault exactly there,
bound the wait with `TimerTimeout`, run the control loop at a fixed, verified priority, restart a
crashed process in isolation, and prove the blocking state from the kernel's own trace. Those
guarantees are what make a deadline something you can measure rather than hope for.

## What it does

FaultLab injects deterministic faults into real QNX 8 processes at exact IPC boundaries: a sensor
stopped before `MsgReceive` (the client is SEND-blocked), after it but before `MsgReply`
(REPLY-blocked), a crash with supervised bounded restart, slow replies, and CPU pressure. It measures
the consequence on the target's monotonic clock and turns every run into a PASS / FAIL /
INCONCLUSIVE report you can replay, compare side by side, and export to HTML, JSON and JUnit.

- **The headline result:** same binaries, same stalled sensor. With `TimerTimeout` on `MsgSend`
  the conveyor brakes in **11.6 ms**; without it, **206.6 ms**, four times past its 50 ms deadline.
  The FAIL stays on the record.
- **Test your own service in two files:** one C function and one JSON contract. FaultLab wraps it in
  a native QNX server and runs five IPC fault cases. A deliberate off-by-one at 80 °C is caught in
  exactly two cases.
- **It tells your code's failures from the platform's.** A probe thread on every CPU at FIFO 60
  measures whether the target delivered real-time service. When we froze the VM from Windows
  mid-run, FaultLab reported INCONCLUSIVE (testbed) with the measured 594 ms stall instead of
  blaming the controller, while a real 200 ms brake miss still fails.
- **Control a live run from any QNX shell:** `cat /dev/faultlab/status`, `echo rearm >
  /dev/faultlab/control`, through a real resource manager.
- **Kernel confirmation:** `tracelogger` captures show the controller REPLY-blocked in one stall and
  SEND-blocked in the other, joined to application events by exact identity.
- **No install needed to see it:** the hosted replay serves 21 recorded QNX runs in the real UI,
  with four guided steps, a one-sentence result for every run and a shareable link for every view.

## How we built it

- **Target (C17, QNX 8):** native message passing (`MsgSend`/`MsgReceive`/`MsgReply`/`MsgError`),
  `TimerTimeout` on the SEND and REPLY states, fixed-priority channels, `SCHED_FIFO` priorities that
  every process verifies, runmask-pinned workers and probe threads, `SIGSTOP` + `waitpid(WUNTRACED)`
  to confirm each fault, a resource manager for `/dev/faultlab`, `TraceEvent` markers, and a
  watchdog that owns the process group.
- **Host (Python standard library + plain JavaScript):** an evaluator that turns sequence-numbered
  events into contract verdicts, the testbed attribution rule, a loopback-only workbench, a static
  exporter for the hosted replay, and tools that qualify a build and re-evaluate every saved report.
- **Build:** QNX SDP 8.0 `qcc` with CMake and Ninja, warnings as errors, for x86_64 (every result
  here) and aarch64le (Raspberry Pi 4/5; build-tested only).
- **Tested:** host and UI suites in CI on every push; native qualification on a QNX 8 VM.
- **Build and run:** QNX SDP 8.0 (QNX 8.0.0 runtime) on an x86_64 VMware Workstation VM built with
  `mkqnximage`; toolchain `qcc` (GCC 12.2.0) with CMake 4.4.5 and Ninja 1.13.2 on Windows 11. Every step
  is in `docs/FRESH_SETUP.md`.
- **When:** created for this hackathon. The first commit is November 8, 2026, inside the Submission
  Period.

## Evidence of QNX use

FaultLab is native QNX 8 code plus a host tool that builds, deploys, tests and evaluates it. It uses
four of the capabilities the Best use of QNX-specific Technologies prize names: native message
passing, a resource manager, the microkernel's process isolation and real-time services. Where to
verify the QNX connection:

- `MsgSend` bounded by `TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, ...)`: `cv_rpc()` in `src/conveyor_common.c`.
- Servers on `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)` channels with `MsgReceive` / `MsgReply`: `src/sensor.c`, `src/plant.c`, `cv_receive()` in `src/conveyor_common.c`.
- Faults at exact IPC states: the sensor raises `SIGSTOP` before `MsgReceive` (client SEND-blocked) or between `MsgReceive` and `MsgReply` (REPLY-blocked); the runner confirms it with `waitpid(WUNTRACED)` and releases it with `SIGCONT`: `src/sensor.c`, `drain()` in `src/runner.c`.
- A resource manager serving `/dev/faultlab/status` and `/dev/faultlab/control`: `fl_resmgr_start()` in `src/runner_resmgr.c`.
- Process isolation with a supervised restart: the runner `SIGKILL`s the sensor mid-request and starts a new process with bounded backoff (100/250/500 ms, at most three attempts): `queue_restart()` and `restart_tick()` in `src/runner.c`. The controller accepts only the newer generation's endpoint and reconnects with `ConnectAttach(..., _NTO_SIDE_CHANNEL)`: `src/controller.c`.
- Testbed probe: one `SCHED_FIFO` 60 thread per CPU, pinned with `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`, waking on absolute `clock_nanosleep`: `measure()` in `src/probe.c`.
- Kernel trace markers with `TraceEvent`, joined to `tracelogger` output: `cv_trace_event()` in `src/conveyor_trace.c`, `host/trace_correlate.py`.
- Your service in a native QNX server, driven through five IPC fault cases: `src/ipc_server.c`, `src/ipc_check.c`, `cmake/faultlab_services.cmake`.
- Cross-compilation with QNX SDP 8.0 `qcc` for x86_64 and aarch64le: `cmake/qnx-x86_64.cmake`, `cmake/qnx-aarch64le.cmake`, `scripts/build.ps1`.
- Output from the target: every run in `evidence/featured/` keeps `target.txt` (the target's own `uname`: QNX 8.0.0 x86_64) and `manifest.json` (SHA-256 of each deployed binary).
- Qualification records: the batch reports for all 175 runs on the final build, the fetched VM-freeze run and the re-evaluation of every saved run: `evidence/qualification/`.
- Demonstration: in the video, a live run on the QNX 8 VM (0:29) and `pidin` on the target showing the controller REPLY-blocked on the stopped sensor (1:15); 21 recorded QNX runs in the hosted replay.

## Challenges we ran into

- **Our own no-fault runs sometimes stopped.** The evidence showed a 2 ms bounded call timing out
  while the sensor's virtual CPU did not run for about 4 ms. VMware was running under Hyper-V. Rather
  than loosen a contract, we built the testbed probe so every run measures its platform, and a
  failure is attributed only when measured stalls cover the whole violation.
- **Keeping three things apart:** an application fault, lost evidence, and a slow display. A stalled
  display must not invent motion, a recovery must not erase a missed deadline, and partial evidence
  must never pass.
- **A complete reinstall of the development PC** two weeks before the deadline. We rebuilt the QNX VM
  from our own setup guide, improved the guide (the SSH key is now built into the image), and
  re-qualified everything on the fresh machine.

## Accomplishments that we're proud of

- **91 of 91 expected outcomes in one uninterrupted 32-minute session** (seven repeats of the
  13-scenario matrix), and **174 of 175 runs** across all five sessions on one build; the exception is
  a VM freeze caused by heavy work on the host, which FaultLab refused as INCONCLUSIVE. The batch
  reports are in `evidence/qualification/`.
- **30,013 bounded calls in 20 no-fault runs with zero false stops**, with every platform stall still
  measured.
- **Faults that cannot be faked:** a baseline counts as an expected failure only when exactly its
  intended checks fail; a dropped record, abort or watchdog kill can never pass.
- **A codelab** that teaches bounded QNX message passing from scratch, with every output captured on QNX.

## What we learned

- On QNX, bounding the SEND and REPLY states with `TimerTimeout` is a one-line change that decides
  whether a control loop meets its deadline.
- Verify the fault before measuring the response: `waitpid(WUNTRACED)` turns "we sent a signal" into
  "the process is stopped".
- A timing result needs the platform's own evidence next to it. Measuring the testbed is cheaper than
  arguing about it.

## What's next for FaultLab

- A Linux host path and a QEMU target, alongside the Windows/VMware path.
- Structured, variable-length service messages in the two-file adapter.
- Running the same matrix on a Raspberry Pi 5 to compare bare-metal and virtualized timing.
- Fault plans for multi-service chains.

## AI in FaultLab

FaultLab has an optional AI explainer for a saved run, designed so the model cannot misstate the
evidence. It never writes a number or a verdict: it writes placeholders, FaultLab fills them from the
run's report, and any reply containing its own digits, number words or verdict words is rejected. It
cannot change a result. It is off by default, sends nothing without consent, and needs your own
Anthropic API key, so we have tested it only with a stand-in client; no reported result uses it.

Codex and Claude Code helped build FaultLab; the README lists who did what. Both tools' terms assign
their output to the user, so FaultLab is wholly owned by its author and MIT licensed. Claude Code also
produced the demo video: it recorded the real workbench in a scripted browser, synthesized the
narration offline with Kokoro TTS and assembled the video with Remotion. Every number in the video
comes from a recorded QNX run, and AI plays no part in the runtime controller, its timing or any
verdict.

## Built with

`c` · `qnx` · `qnx-neutrino` · `python` · `javascript` · `cmake` · `ninja` · `powershell` · `vmware` ·
`github-actions` · `github-pages`

## Try it out

- Recorded replay (no install): *GitHub Pages URL*
- Source, setup and evidence: *GitHub repository URL*
- Video: *YouTube URL*
- Codelab: *pull request or file URL*
