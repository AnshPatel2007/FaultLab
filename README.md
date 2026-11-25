# FaultLab for QNX

**Inject a failure. Measure the response. Keep the proof.**

FaultLab is a fault-injection workbench for QNX 8 services. It stalls and crashes
real QNX processes at exact IPC boundaries and applies measured CPU load. It measures the consequence on the
target's monotonic clock, and turns every run into a PASS / FAIL / INCONCLUSIVE report
you can replay, compare side by side, and export to CI.

Solo entry by **Ansh Patel** · Category: **Developer Tooling & Host Tools** · MIT licensed ·
Reviewers: start with the [five-minute judge guide](docs/JUDGE_GUIDE.md), then the
[architecture](docs/ARCHITECTURE.md). Also included: a QNX resource manager (`/dev/faultlab`), an
AI explainer that cannot change a result, and a [QNX codelab](docs/codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md).

**Current audit, November 13:** host and saved-replay checks pass, but live-demo reliability
is unresolved. The fresh native matrix achieved 9 of 13 expected outcomes; subsequent
normal-motion and CPU-load checks still failed. See the [final audit](docs/history/FINAL_AUDIT.md)
before interpreting the historical results below as current qualification.

![Baseline and hardened runs replayed side by side from the same recorded fault](docs/images/matched-comparison.png)

## The result in 30 seconds

At exactly 5 seconds, a sensor service receives a request and stops replying. Both runs
use identical binaries and configuration; the only difference is whether the controller
bounds its `MsgSend` with `TimerTimeout`.

| Measured on a QNX 8 target | Baseline: unbounded IPC | Hardened: 2 ms bound | Contract |
| --- | ---: | ---: | ---: |
| Fault → brake applied | 206.1 ms · FAIL | **10.4 ms · PASS** | ≤ 50 ms |
| Fault → conveyor stationary | 316.2 ms · FAIL | **114.3 ms · PASS** | ≤ 250 ms |
| Worst controller cycle gap | 3009.6 ms · FAIL | **30.1 ms · PASS** | ≤ 40 ms |

The baseline stops only because the plant's independent 200 ms command lease expires.
"It eventually stopped" is not a pass: FaultLab measures the miss, keeps the FAIL, and
lets you replay both responses at one-tenth speed. Run IDs:
`web-20261107T013603Z-3f656828` (baseline) and `web-20261107T013347Z-8bcad8ae` (hardened).

## What it does

**Deterministic faults, not random chaos.** Faults land at exact QNX blocking states.
FaultLab confirms each one has taken hold before it measures anything. It never relies on guessed sleeps.
Each run declares its own **fault plan**: when the fault starts (1–12 s) and how long it lasts.

| Scenario | What FaultLab does on the target | What it checks |
| --- | --- | --- |
| Stall: request not received | Stops the sensor before `MsgReceive`, so the client is SEND-blocked | Brake ≤ 50 ms, stationary ≤ 250 ms, cycle gap ≤ 40 ms |
| Stall: reply withheld | Stops the sensor after receive, before `MsgReply`, so the client is REPLY-blocked | Same contracts; recovery never re-enables motion |
| Sensor crash | `SIGKILL`s the sensor mid-request, then restarts it: at most 3 attempts, 100/250/500 ms backoff | New PID, channel and generation; ten fresh samples within 2 s; motion only after explicit rearm |
| Slow reply | Holds every sensor request for a chosen delay (1–1000 ms) before replying | Either tolerated (motion and cycle budget hold) or stopped within the same brake contracts; the measured hold of every reply is recorded |
| CPU pressure | One priority-5 worker per vCPU, each pinned with a verified runmask | ≥ 2.5 s guest-accounted CPU per worker; cycle-gap distribution before, during and after the load |
| No-fault control | Same pipeline, nothing injected | Normal motion through the 15 s window |

**Test your own service: two files.** Write one C function in `examples/<name>/service.c`
and its expected answers in `contracts/services/<name>-v1.json`. CMake, the evaluator, the CLI and the
workbench all discover the pair; there is nothing else to register. FaultLab wraps the
function in a native QNX request/reply server and runs it through five IPC fault cases:
normal reply, SEND-blocked timeout, REPLY-blocked timeout, server crash and a fresh endpoint.
Each case checks your answers against the independent, versioned contract. A contract can also
require a **rejection**: `{"request": "151000", "error": "ERANGE"}` must come back as that QNX errno.
`python host/new_service.py <name>` scaffolds both files.
In the workbench, each recorded call replays as an animation, slowed down but showing the recorded times. You see a
SEND-blocked request waiting at a frozen service, a REPLY-blocked one timing out, and the late `MsgReply` failing with `ESRCH`.
A table also lists every contract input with the answer the contract requires next to the one the service returned.

```c
#include "service_adapter.h"

/* Temperature alarm: alarm at or above 80 C (input in milli-degrees). */
int faultlab_service_handle(uint64_t request, uint64_t *reply)
{
    if (request > UINT64_C(150000)) { return ERANGE; }
    *reply = request >= UINT64_C(80000) ? 1 : 0;
    return 0;
}
```

**It catches real defects.** Change `>=` to `>` and FaultLab reports FAIL with exactly two
failures, both at 80 C: the normal reply and the reply after a fresh endpoint. The timeout and
crash cases still pass, which isolates the bug to application logic rather than IPC
handling. Follow the [service integration tutorial](docs/SERVICE_INTEGRATION.md).

**Kernel-level confirmation.** An optional diagnostic build emits `TraceEvent` markers.
FaultLab captures a bounded `tracelogger` window, decodes it with `traceprinter`, and joins
kernel thread states to application events by exact identity. The report shows the
controller is REPLY-blocked for one stall and SEND-blocked for the other. Diagnostic runs are kept apart from timing qualification.

**Evidence you can trust.** Every process emits sequence-numbered, fixed-size events.
A dropped record, missing final record, transfer failure, abort or watchdog kill
cannot produce a PASS. Reports export to HTML, JSON and JUnit, and saved runs replay
with the VM offline, clearly labelled **REPLAY**.

**Control a live run from any QNX shell.** While an experiment runs, the runner serves it as a
QNX resource manager. `cat /dev/faultlab/status` shows the phase, fault plan, controller
state and sensor generation. `echo rearm > /dev/faultlab/control` (or `abort`) goes through
the same authorization path as the workbench. Each request is recorded as evidence,
naming the device as its source ([Milestone 15](docs/history/MILESTONE_15.md)).

**Explain a run, without trusting the AI with numbers (optional).** In the workbench, **Explain
with Claude** sends one saved report to `claude-opus-5-5`: its checks, metrics and fault plan,
with no PIDs, addresses or paths. FaultLab fills validated fact placeholders from the
report and highlights them on screen. Digits, recognized number words and verdict
tokens outside placeholders are rejected; the prose still needs review for correctness.
The verdict badge never changes. This needs
`pip install anthropic` and an API key, and nothing is sent until you press the button
([operator guide](docs/OPERATOR_GUIDE.md#ai-explanation-optional)).

<p>
<img src="docs/images/crash-recovery.png" width="49%" alt="Crash scenario: replacement sensor generation 2 validated, belt held stopped awaiting explicit rearm">
<img src="docs/images/temperature-bug.png" width="49%" alt="Deliberate temperature-alarm boundary bug caught: normal reply and fresh endpoint FAIL at 80 C">
</p>

## How it uses QNX

Every experiment runs as native QNX processes. The Windows host only builds, deploys and evaluates.

| QNX capability | Where | Why it matters here |
| --- | --- | --- |
| `MsgSend` / `MsgReceive` / `MsgReply` / `MsgError` | `src/conveyor_common.c`, `src/sensor.c`, `src/plant.c`, `src/ipc_server.c` | All control traffic is synchronous native message passing |
| `TimerTimeout` on SEND + REPLY states, immediately before `MsgSend` | `src/conveyor_common.c`, `src/ipc_check.c` | Bounded vs unbounded IPC is the experiment's independent variable |
| `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `ConnectAttach(..., _NTO_SIDE_CHANNEL)` | sensor, plant, service server | Predictable priorities; generation-checked reconnection after a crash |
| `SCHED_FIFO` priorities 20 / 30 / 40 / 50 / 5, verified at startup | every target process | A process that is not granted its priority exits, and the run cannot pass |
| `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)` | `src/load.c` | CPU-pressure workers are pinned one per vCPU, and the pinning is verified |
| `SIGSTOP` + `waitpid(..., WUNTRACED)` | `src/runner.c`, `src/ipc_check.c` | Each fault is observed taking effect before FaultLab measures the response |
| Resource manager: `resmgr_attach`, `dispatch_block`/`dispatch_handler`, `iofunc_read_verify`/`iofunc_write_verify`, `resmgr_msgget` | `src/runner_resmgr.c` | The active run serves `/dev/faultlab/status` (`cat`) and `/dev/faultlab/control` (`echo rearm\|abort`). Status reads inherit the reader's priority and never preempt the conveyor |
| `TraceEvent`, `tracelogger`, `traceprinter` | `src/conveyor_trace.c`, `host/trace_correlate.py` | The kernel confirms which blocking state the controller was in |
| `CLOCK_MONOTONIC` | everywhere | Deadlines are measured on the guest clock, never the host |

```mermaid
flowchart LR
  subgraph Host["Windows host"]
    UI["Browser workbench (loopback only)"] <--> WB["host/workbench.py"]
    WB --> BUILD["scripts/*.ps1: qcc, CMake, Ninja"]
    WB --> EVAL["host/evaluate.py: contracts to verdicts"]
  end
  subgraph Target["QNX 8 target"]
    WD["watchdog: 23 s outer deadline"] --> RUN["runner FIFO 20: faults, restarts, cleanup"]
    RUN --> SENSOR["sensor FIFO 30"]
    RUN --> CTRL["controller FIFO 40"]
    RUN --> PLANT["plant FIFO 50"]
    CTRL -- "MsgSend, 2 ms bound when hardened" --> SENSOR
    CTRL -- "MsgSend, always bounded" --> PLANT
  end
  BUILD -- "SCP deploy, SSH launch" --> WD
  RUN -- "events.jsonl retrieved over SCP" --> EVAL
```

The QNX side owns fault timing, supervision and cleanup. Closing the browser or losing
SSH does not extend a run. A separate watchdog owns the process group and enforces the
outer deadline.

## Try it

**Without a QNX setup.** Run the host and browser test suites. They need only Python
3.13 and Node.js.

```powershell
python -m unittest discover -s tests       # 233 evaluator, registry, explainer, packaging, workbench tests
node --test tests/ui-*.test.cjs            # 99 replay, scenario, comparison and service-view tests
```

The [judge guide](docs/JUDGE_GUIDE.md) explains how to browse the recorded evidence
packet offline and how to serve saved runs in the workbench without a target.

**With QNX SDP 8 and a QNX 8 VM.** Follow [fresh setup](docs/FRESH_SETUP.md) once, then:

```powershell
.\scripts\start-workbench.ps1      # open http://127.0.0.1:8765, choose a scenario, Run on QNX
.\scripts\compare-stall.ps1        # CLI: matched baseline/hardened pair, about one minute
.\scripts\run-service.ps1 -Service temperature-alarm-v2 -Iterations 4
.\scripts\compare-stall.ps1 -Hook delay -DelayMs 60   # slow-reply pair: late brake vs bounded timeout
```

To build for a Raspberry Pi 4/5 (aarch64le), run `.\scripts\build.ps1 -Architecture aarch64le`.
Every target compiles; the run scripts are tested only against the x86_64 VM.

Every command, option and evidence format is documented in the
[operator guide](docs/OPERATOR_GUIDE.md).

## Validation record

- **Historical: 90 of 90 expected outcomes** in a 31.22-minute repeated-run session: 72 hardened
  passes, 9 baselines failing exactly as intended, and 9 service runs covering 900 IPC
  cases. Worst hardened controller/plant gaps were 32.812 / 33.183 ms against the
  40 ms budget. This qualifies that session and its recorded binaries only. See [Milestone 8](docs/history/MILESTONE_8.md).
- **Earlier failures are kept, not hidden.** Under different host load, earlier sessions
  showed intermittent cycle-budget violations; those records stay FAIL, and their cause
  is documented as not yet isolated.
- **Clean-source rebuild.** A source ZIP extracted to a fresh path rebuilt and ran both
  fixtures ([Milestone 10](docs/history/MILESTONE_10.md)).
- **Browser rehearsal.** Thirteen saved-evidence checks passed in real Chrome, at desktop and narrow
  widths and with reduced motion ([Milestone 13](docs/history/MILESTONE_13.md)).
- **Slow reply and error paths on QNX.** A 60 ms slow reply makes the unbounded baseline overrun its
  cycle (71.8 ms) and brake late (71.5 ms, FAIL); the hardened timeout stops in 11.6 ms. At 5 ms the
  baseline tolerates the delay while the strict timeout stops the line. Temperature v2 passes 20/20,
  including its ERANGE rejection ([Milestone 14](docs/history/MILESTONE_14.md)). CPU-pressure runs currently fail
  on this host. The latest polling change improved activity to about 40% and 43% per worker,
  still below the unchanged 50% requirement; the cause remains unresolved.

## Scope and limits

- The conveyor plant and sensor are software simulations. No physical hardware is attached.
- Timings are observations on a 2-vCPU VMware guest. They are not worst-case bounds or a safety certification.
- The host tooling has been exercised on one Windows 11 + VMware machine. Reproduction on an independent machine is the next step.
- The service adapter takes one unsigned 64-bit request per case and expects a reply value or a named QNX errno, with up to 20 contract vectors per service ([tutorial](docs/SERVICE_INTEGRATION.md)). Multi-message sessions and variable-length payloads are future work.

## Documentation

| If you want to… | Read |
| --- | --- |
| Review the project in five minutes | [Judge guide](docs/JUDGE_GUIDE.md) |
| See how the pieces fit, with diagrams | [Architecture](docs/ARCHITECTURE.md) |
| Set up a new Windows host and QNX VM | [Fresh setup](docs/FRESH_SETUP.md) |
| Test your own C service | [Service integration tutorial](docs/SERVICE_INTEGRATION.md) |
| Learn bounded QNX message passing from scratch (codelab) | [Bound QNX Message Passing with TimerTimeout](docs/codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md) |
| Run every scenario and understand the evidence | [Operator guide](docs/OPERATOR_GUIDE.md) |
| Understand the replay and scenario visuals | [Scenario visuals](docs/SCENARIO_VISUALS.md), [conveyor playback](docs/CONVEYOR_PLAYBACK.md) |
| Inspect timing calibration and the long session | [Timing calibration](docs/TIMING_CALIBRATION.md), [timing study](docs/TIMING_STUDY.md), [Milestone 8](docs/history/MILESTONE_8.md) |
| Follow the development history | [Milestones 1–17](docs/history/MILESTONE_1.md), latest: [`/dev/faultlab`](docs/history/MILESTONE_15.md), [explainer, codelab, Arm build](docs/history/MILESTONE_16.md), [final verification](docs/history/MILESTONE_17.md) |

<img src="docs/images/kernel-trace.png" width="70%" alt="Kernel trace report: application events joined to tracelogger records; controller observed in THREPLY state">

## AI assistance

Codex helped with architecture proposals, implementation, testing, debugging and
documentation. Ansh chose the direction, installed and operated the QNX environment,
reviewed the behavior and shaped the visualization through feedback. Claude Code
reviewed the project before submission, restructured this README, and built the
`/dev/faultlab` resource manager and the optional explainer. Every reported result comes
from a recorded QNX execution. AI plays no part in the runtime controller, its timing
decisions or any verdict. The optional in-product explainer only writes prose around values
that FaultLab inserts. See the [submission draft](docs/SUBMISSION_DRAFT.md#ai-assistance).

## License

Original FaultLab source is [MIT licensed](LICENSE). The QNX SDK, QNX runtime images and
third-party build tools are obtained separately under their own licenses and are not
included.
