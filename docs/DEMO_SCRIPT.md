# FaultLab demonstration: 2:35

Creator: **Ansh Patel**, solo entry. Message: **make service failures repeatable, then measure
whether the response meets its contract, and know when the platform was to blame.**

This is the script of the produced video (`QNXProjects\faultlab-video\out\faultlab-demo-final.mp4`;
its edit list is `src/full/timeline.ts` in that folder). Every number on screen comes from a recorded
QNX run, and every screen recording is labelled: live, recorded replay or recorded evidence, with any
speed-up shown. Run IDs of the featured runs are in [`demo-catalog.json`](demo-catalog.json).

| Time | Section | Screen | Source |
| --- | --- | --- | --- |
| 0:00–0:13 | Same fault, one timeout | Animated brake race: bounded 11.6 ms against unbounded 206.6 ms, 50 ms deadline | `qual-20261125T011246Z-02-after-*` |
| 0:13–0:29 | How FaultLab works | Animated architecture: Windows host, native QNX 8 processes and their priorities | |
| 0:29–0:54 | A live run on QNX 8 | Workbench: **Stall · reply withheld**, **Hardened**, **Run on QNX** → LIVE → brake at +12.6 ms → PASS | fresh live run `web-20261125T173843Z-75b26103` |
| 0:54–1:23 | Bounded vs unbounded | Matched pair replayed at 1/10 speed ("17.8× sooner"), then `pidin` on the target: sensor STOPPED, controller REPLY-blocked on its PID | `qual-20261125T011246Z-02-after-baseline` / `-hardened`; `pidin` captured in baseline run `web-20261125T180609Z-ce3706d3` |
| 1:23–1:47 | Your service in two files | The real `service.c` and contract, the `>=` → `>` defect, then the failing 80 °C case | `adapter-boundary-bug-20261125T012715Z` |
| 1:47–2:17 | Platform or code? | Testbed animation; VM-freeze run with the stall band over the 603 ms gap and the testbed-tagged checks; kernel trace evidence | `stress-vmpause-20261125T010343Z`, `trace-before-20261125T012829Z` |
| 2:17–2:35 | Try it | Hosted replay, **Start here** step 1, then the end card | the static export of `evidence/featured` |

## Narration (as spoken; burned-in captions use the same words)

**Same fault, one timeout.** Same QNX binaries. Same frozen sensor. One controller brakes in under
twelve milliseconds. The other takes 207, and fails. The only difference is one timeout. This is
FaultLab.

**How FaultLab works.** FaultLab runs real QNX processes: a plant, a controller and a sensor, talking
through native message passing. QNX owns the experiment. The host builds it, deploys it, and turns
the evidence into a verdict.

**A live run on QNX 8.** Here is a live run on the QNX virtual machine. I pick a fault: the sensor
receives a request, then freezes before it replies. FaultLab injects it at an exact QNX blocking
state. The controller's MsgSend is bounded by TimerTimeout, so the call times out, and the belt
brakes 12.6 ms after the fault. The evaluator reads the evidence: PASS.

**Bounded vs unbounded.** Now the same fault, recorded twice on the same build. Only the timeout
differs. Without it, the controller is stuck for three seconds, and the belt brakes only when the
plant's own lease runs out: 207 ms after the fault. FaultLab keeps that FAIL. With the timeout, it
brakes almost eighteen times sooner. On the target itself, pidin shows why the baseline failed: the
sensor is STOPPED, and the controller is REPLY-blocked on it.

**Your service in two files.** Your own service plugs in with two files: a C function and a JSON
contract. Here I planted an off-by-one at 80 °C. FaultLab runs it through five native fault cases,
from a frozen request to a crash and a fresh endpoint. It catches the bug in exactly two cases,
while every timeout and crash case still passes.

**Platform or code?** On a virtual machine, the hypervisor can take the CPU away, and that looks
exactly like a bug. So every run carries a probe: one thread per CPU, above every process in the
experiment, measuring how late it wakes. Here I froze the whole VM from Windows. FaultLab measured a
stall of almost 600 ms, and blamed the platform, not the code. It never turns a failure into a pass.
And a kernel trace confirms each fault at the exact blocking state.

**Try it.** FaultLab is open source. Open the recorded replay in your browser, with nothing to
install, or run it on your own QNX target. Inject a failure. Measure the response. Keep the proof.

## Rules the video follows

- Under 3:00 (2:35), with the measured result in the first 13 seconds.
- Every screen recording carries a label: "LIVE · QNX 8 VM", "RECORDED REPLAY · SHOWN AT 1/10
  SPEED", "RECORDED QNX EVIDENCE", "KERNEL TRACE · DIAGNOSTIC RUN" or "HOSTED REPLAY · NO INSTALL",
  plus the speed when footage is sped up or slowed.
- The live run's own numbers are spoken (12.6 ms), not the featured pair's. No contract was changed
  for filming; the live and `pidin` runs are kept as evidence.
- No music; no third-party logos. The narration is synthesized offline (Kokoro TTS) and disclosed in
  the README and the Devpost text.
- Keep the host idle while recording a live run (see [fresh setup](FRESH_SETUP.md)).
