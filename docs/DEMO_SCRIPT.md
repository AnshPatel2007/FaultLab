# FaultLab demonstration: 2:40

Creator: **Ansh Patel**, solo entry. Message: **make service failures repeatable, then measure
whether the response meets its contract, and know when the platform was to blame.**

Every number on screen comes from a recorded QNX run. Replays are labelled as replays; the live
segment is a fresh run whose real values are read as shown. Run IDs are in
[`demo-catalog.json`](demo-catalog.json).

| Time | Act | Screen | Source |
| --- | --- | --- | --- |
| 0:00–0:12 | Hook | Animated brake race (bounded 11.6 ms vs unbounded 206.6 ms, 50 ms deadline) | `qual-20261125T011246Z-02-after-*` |
| 0:12–0:50 | It runs on QNX | Workbench: **Stall · reply withheld**, **Hardened**, **Run on QNX** → LIVE → brake → PASS | fresh live run |
| 0:50–1:20 | Same fault, two designs | **Compare runs**: the featured pair loads and plays at 1/10 speed (replay with **Play fault window**) | `qual-20261125T011246Z-02-after-baseline` / `-hardened` |
| 1:20–1:50 | Test your service | `examples/temperature-alarm/service.c` and its contract; the 80 °C defect: exactly two failed replies | `adapter-boundary-bug-20261125T012715Z` |
| 1:50–2:25 | Trust the evidence | Testbed animation → VM-freeze run: the violet stall band over the 603 ms gap, INCONCLUSIVE · testbed; `/dev/faultlab` in a QNX shell; kernel trace | `stress-vmpause-20261125T010343Z`, `resmgr-rearm-20261125T012756Z`, `trace-before-20261125T012829Z` |
| 2:25–2:40 | Try it | Hosted replay in a fresh browser window, **Start here** step 1 → end card | GitHub Pages |

## Narration

**Hook.** Same QNX binaries. Same frozen sensor. With a bounded message-passing call, the conveyor
brakes in 12 milliseconds. Without one, it takes 207, four times its deadline. I'm Ansh Patel,
and FaultLab is how you find that out before your hardware does.

**It runs on QNX.** FaultLab injects faults inside real QNX 8 processes. Here, a sensor receives a
request and never replies. QNX owns the timing: the runner stops the sensor at exactly five seconds,
the controller's `MsgSend` times out after two milliseconds, and the plant brakes. Every deadline is
measured on the target's own clock, and every run ends as PASS, FAIL or INCONCLUSIVE.

**Same fault, two designs.** Here's the same fault twice: same binaries, same plan, and only the timeout
differs. The unbounded controller waits, and the conveyor stops only when the plant's own lease
expires, 207 milliseconds later. That FAIL stays on the record. The bounded one stops in 12.

**Test your service.** You can test your own service with two files: one C function and one JSON
contract. FaultLab wraps it in a QNX server and runs five IPC fault cases. This alarm has an
off-by-one at exactly 80 degrees, and FaultLab catches it in exactly two cases.

**Trust the evidence.** Timing tests are only as honest as the machine they run on, so every run
includes a priority-60 probe on each CPU. I froze this VM from Windows. FaultLab didn't blame the
controller: it measured the stall on both CPUs and marked the run INCONCLUSIVE, testbed, while a
real 200-millisecond miss still fails. It's QNX all the way down: native message passing,
priorities, a resource manager you can drive from any shell, and kernel traces that confirm the
blocking state.

**Try it.** FaultLab is open source. Open the recorded replay in your browser, with nothing to
install, and learn the core idea in the codelab. Inject a failure. Measure the response. Keep the proof.

## Rules for the recording

- Keep the final video under 3:00 and the first 12 seconds on the measured result.
- Label "LIVE · QNX 8 VM", "Recorded replay · 1/10 speed", "Kernel trace (diagnostic run)" and
  "VM paused from Windows on purpose" where they apply.
- If the live run's numbers differ from the featured pair, read the live numbers. Never change a
  contract to make filming pass; keep any failed or inconclusive take as evidence.
- Keep the host idle while recording a live run (see [fresh setup](FRESH_SETUP.md)).
