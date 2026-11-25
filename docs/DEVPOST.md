# Devpost submission text: FaultLab for QNX

Paste each section into the matching Devpost field. Category: **Developer Tooling & Host Tools**.
Also opt in to: **Best use of QNX-specific Technologies** and **Best Codelab/Tutorial** (tutorial
URL: the codelab pull request or file).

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
- **No install needed to see it:** the hosted replay serves 19 recorded QNX runs in the real UI,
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
- **Build:** QNX SDP 8.0 `qcc` with CMake and Ninja, warnings as errors, for x86_64 and aarch64le
  (Raspberry Pi 4/5).
- **Tested:** host and UI suites in CI on every push; native qualification on a QNX 8 VM.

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

- **39 of 39 expected outcomes** in three repeats of a 13-scenario matrix, and **72 of 72** across
  three sessions on one identical build.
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

## AI assistance

Codex and Claude Code helped build FaultLab; the README lists who did what. Claude Code also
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
