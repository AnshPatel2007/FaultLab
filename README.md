# FaultLab for QNX

**Inject a failure. Measure the response. Keep the proof.**

FaultLab is a fault-injection workbench for QNX 8 services. It stalls, slows and crashes real QNX
processes at exact message-passing boundaries, measures what happens on the target's own clock,
and turns every run into a PASS / FAIL / INCONCLUSIVE report you can replay, compare and export
to CI. A probe in every run measures the platform itself, so a hypervisor hiccup is never blamed
on your code.

<!-- PUBLISH: replace the two placeholder links below with the YouTube and GitHub Pages URLs. -->
**[▶ Watch the demo](https://www.youtube.com/)** · **[Open the recorded replay: no install](https://github.com/)** ·
[Five-minute judge guide](docs/JUDGE_GUIDE.md) · [Codelab: bound QNX message passing](docs/codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md)

Solo entry by **Ansh Patel** · **Developer Tooling & Host Tools** · MIT licensed

![Baseline and hardened runs replayed side by side from the same recorded fault](docs/images/matched-comparison.png)

## The result in 30 seconds

At 5 seconds a sensor service receives a request and stops replying. Both runs use the same QNX
binaries and configuration; the only difference is whether the controller bounds its `MsgSend`
with `TimerTimeout`.

| Measured on QNX 8 | Unbounded IPC (baseline) | Bounded at 2 ms (hardened) | Contract |
| --- | ---: | ---: | ---: |
| Fault → brake applied | 206.6 ms · FAIL | **11.6 ms · PASS** | ≤ 50 ms |
| Fault → conveyor stationary | 316.4 ms · FAIL | **111.8 ms · PASS** | ≤ 250 ms |
| Worst controller cycle gap | 2990.4 ms · FAIL | **11.4 ms · PASS** | ≤ 40 ms |

The baseline stops only because the plant's own 200 ms command lease expires. "It eventually
stopped" is not a pass: FaultLab keeps the FAIL. Across three repeats the bounded controller braked
in 6.3–13.8 ms and the unbounded one in 204.2–206.6 ms. Featured runs:
`qual-20261125T011246Z-02-after-baseline` and `qual-20261125T011246Z-02-after-hardened`.

## What it does

**Deterministic faults at QNX blocking states, not random chaos.** The runner stops the sensor
either before `MsgReceive` (the client is SEND-blocked) or after it, before `MsgReply`
(REPLY-blocked), and confirms with `waitpid(WUNTRACED)` that the fault has taken hold before
anything is measured. Each run declares its fault plan: when the fault starts (1–12 s) and how
long it lasts.

| Scenario | What FaultLab does on the target | What it checks |
| --- | --- | --- |
| Stall: request not received | Stops the sensor before `MsgReceive` | Brake ≤ 50 ms, stationary ≤ 250 ms, cycle gap ≤ 40 ms |
| Stall: reply withheld | Stops the sensor after receive, before `MsgReply` | Same contracts; recovery never re-enables motion |
| Sensor crash | `SIGKILL`s the sensor mid-request, then restarts it: at most 3 attempts, 100/250/500 ms backoff | New PID, channel and generation; ten fresh samples within 2 s; motion only after explicit rearm |
| Slow reply | Holds every sensor request for a chosen delay (1–1000 ms) | Either tolerated, or stopped within the same brake contracts |
| CPU pressure | One priority-5 worker per vCPU, pinned with a verified runmask | ≥ 2.5 s CPU per worker; the conveyor keeps its cycle budget |
| No-fault control | Same pipeline, nothing injected | Normal motion through the 15 s window |

**Test your own service: two files.** Write one C function in `examples/<name>/service.c` and its
expected answers in `contracts/services/<name>-v1.json`. CMake, the evaluator, the CLI and the
workbench all discover the pair. FaultLab wraps the function in a native QNX request/reply server
and runs five IPC fault cases: normal reply, SEND-blocked timeout, REPLY-blocked timeout, server
crash and a fresh endpoint. A contract can also require a **rejection**:
`{"request": "151000", "error": "ERANGE"}` must come back as that QNX errno.
`python host/new_service.py <name>` scaffolds both files.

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

**It catches real defects.** Change `>=` to `>` and FaultLab reports FAIL with exactly two failures,
both at 80 °C: the normal reply and the reply after a fresh endpoint. The timeout and crash cases
still pass, which isolates the bug to application logic rather than IPC handling.

**It knows when the platform failed.** A probe thread on every CPU, at `SCHED_FIFO` 60 above every
conveyor process, wakes every millisecond and records how late it ran. A failed timing check becomes
**INCONCLUSIVE (testbed)** only when measured stalls cover its whole excess; nothing ever becomes PASS.
When we froze the VM from Windows mid-run, three would-be FAILs became INCONCLUSIVE with the measured
594 ms stall on both CPUs, while every deliberately unbounded baseline still FAILs. See
[the testbed probe](docs/TESTBED.md).

<img src="docs/images/testbed-chart.png" width="80%" alt="Control-cycle chart of the VM-freeze run: a violet testbed-stall band covers the controller's 603 ms cycle gap, and the summary attributes normal motion and both cycle budgets to the testbed, not the code">


**Evidence you can trust.** Every process emits sequence-numbered, fixed-size records. A dropped
record, a missing final record, a transfer failure, an abort or a watchdog kill cannot produce a
PASS. Reports export to HTML, JSON and JUnit, and saved runs replay offline, labelled **REPLAY**.

**Control a live run from any QNX shell.** The runner serves the active run as a QNX resource
manager: `cat /dev/faultlab/status`, and `echo rearm > /dev/faultlab/control` (or `abort`) through
the same authorization path as the workbench. In the featured run the controller armed the
replacement sensor 7.1 ms after the request arrived through the device.

**Kernel-level confirmation.** A diagnostic build emits `TraceEvent` markers; FaultLab captures a
bounded `tracelogger` window, decodes it with `traceprinter`, and joins kernel thread states to
application events by exact identity: the controller is REPLY-blocked in one stall and SEND-blocked
in the other. Diagnostic runs are kept apart from timing qualification.

**Explain a run with Claude (optional).** **Explain with Claude** sends one saved report's checks and
metrics to `claude-opus-5-5`. FaultLab inserts every number and verdict word from the report;
answers that state numbers or verdicts of their own are rejected, and the verdict never changes.
Nothing is sent until you press the button.

<p>
<img src="docs/images/crash-recovery.png" width="49%" alt="Crash scenario: replacement sensor generation 2 validated, belt held stopped awaiting explicit rearm">
<img src="docs/images/temperature-bug.png" width="49%" alt="Deliberate temperature-alarm boundary bug caught: normal reply and fresh endpoint FAIL at 80 C">
</p>

## How it uses QNX

Every experiment runs as native QNX processes. The host only builds, deploys and evaluates.

| QNX capability | Where | Why it matters here |
| --- | --- | --- |
| `MsgSend` / `MsgReceive` / `MsgReply` / `MsgError` | `src/conveyor_common.c`, `src/sensor.c`, `src/plant.c`, `src/ipc_server.c` | All control traffic is synchronous native message passing |
| `TimerTimeout` on SEND + REPLY states, immediately before `MsgSend` | `src/conveyor_common.c`, `src/ipc_check.c` | Bounded vs unbounded IPC is the experiment's independent variable |
| `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `ConnectAttach(..., _NTO_SIDE_CHANNEL)` | sensor, plant, service server | Predictable priorities; generation-checked reconnection after a crash |
| `SCHED_FIFO` priorities 5 / 20 / 30 / 40 / 50 / 60, verified at startup | every target process | A process that is not granted its priority exits, and the run cannot pass |
| `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`, `ClockCycles()` | `src/load.c`, `src/probe.c` | CPU workers and probe threads are pinned per CPU; workers measure their own execution continuity |
| `SIGSTOP` + `waitpid(..., WUNTRACED)` | `src/runner.c`, `src/ipc_check.c` | Each fault is observed taking effect before FaultLab measures the response |
| Resource manager: `resmgr_attach`, `dispatch_*`, `iofunc_*_verify`, `resmgr_msgget` | `src/runner_resmgr.c` | `/dev/faultlab/status` and `/dev/faultlab/control`; status reads inherit the reader's priority |
| `clock_nanosleep(TIMER_ABSTIME)` at FIFO 60, one thread per CPU | `src/probe.c` | The platform's own real-time service is measured in every run |
| `TraceEvent`, `tracelogger`, `traceprinter` | `src/conveyor_trace.c`, `host/trace_correlate.py` | The kernel confirms which blocking state the controller was in |
| `CLOCK_MONOTONIC` | everywhere | Deadlines are measured on the guest clock, never the host |

```mermaid
flowchart LR
  subgraph Host["Windows host"]
    UI["Browser workbench (loopback only)"] <--> WB["host/workbench.py"]
    WB --> BUILD["scripts/*.ps1: qcc, CMake, Ninja"]
    WB --> EVAL["host/evaluate.py + testbed.py: contracts to verdicts"]
  end
  subgraph Target["QNX 8 target"]
    WD["watchdog: 23 s outer deadline"] --> RUN["runner FIFO 20: faults, restarts, cleanup"]
    RUN --> PROBE["testbed probe FIFO 60, one thread per CPU"]
    RUN --> SENSOR["sensor FIFO 30"]
    RUN --> CTRL["controller FIFO 40"]
    RUN --> PLANT["plant FIFO 50"]
    CTRL -- "MsgSend, 2 ms bound when hardened" --> SENSOR
    CTRL -- "MsgSend, always bounded" --> PLANT
  end
  BUILD -- "SCP deploy, SSH launch" --> WD
  RUN -- "events.jsonl retrieved over SCP" --> EVAL
```

The QNX side owns fault timing, supervision and cleanup. Closing the browser or losing SSH does not
extend a run: a separate watchdog owns the process group and enforces the outer deadline.

## Try it

**1. In your browser, no install.** The [recorded replay](https://github.com/) is the real workbench
UI serving 21 featured runs from [`evidence/featured`](evidence/featured), built by
`host/export_static.py` in CI. <!-- PUBLISH: Pages URL --> Four **Start here** steps walk through the
headline results; every run states what happened in one sentence built from its own report, and every
view has a link you can share (`?run=<run ID>`, `?compare=<baseline>,<hardened>`).

**2. Without a QNX setup.** The host and browser test suites need only Python 3.12+ and Node.js:

```powershell
python -m unittest discover -s tests       # evaluator, testbed, registry, packaging, workbench
node --test tests/ui-*.test.cjs            # replay, scenario, comparison and service views
python host/reevaluate.py --artifacts evidence/featured   # re-check the committed evidence
```

**3. On QNX 8.** Follow [fresh setup](docs/FRESH_SETUP.md) once (one `mkqnximage` command builds a VM
with your SSH key already authorized), then:

```powershell
.\scripts\start-workbench.ps1      # http://127.0.0.1:8765: choose a scenario, Run on QNX
.\scripts\compare-stall.ps1        # CLI: matched baseline/hardened pair, about one minute
.\scripts\run-service.ps1 -Service temperature-alarm-v2 -Iterations 4
python host\qualify.py --target <vm-address>   # all 13 scenarios against their expected outcomes
```

`.\scripts\build.ps1 -Architecture aarch64le` builds every target for a Raspberry Pi 4/5; the run
scripts are tested against the x86_64 VM.

| Build and run | Used for every result in this repository |
| --- | --- |
| QNX version | QNX SDP 8.0 (QNX Everywhere, non-commercial); target runtime QNX 8.0.0 |
| Target | x86_64 QNX 8.0 virtual machine on VMware Workstation, built with `mkqnximage --type=vmware` ([fresh setup](docs/FRESH_SETUP.md)); aarch64le (Raspberry Pi 4/5) is build-tested only |
| Toolchain | `qcc` (GCC 12.2.0) from QNX SDP 8.0 with CMake 4.4.5 and Ninja 1.13.2, driven by `scripts\build.ps1` on Windows 11 (PowerShell 5.1); host tools need Python 3.12+ |

## Qualification

All results below are on QNX 8.0.0 x86_64 in a 2-vCPU VMware guest, using one build, after the
development PC was completely reinstalled and the setup was redone from [the documentation](docs/FRESH_SETUP.md).
The batch reports behind every number are in [evidence/qualification](evidence/qualification/README.md).

- **91 of 91 expected outcomes in one uninterrupted 32-minute session**: seven repeats of the
  13-scenario matrix (`session-20261125T051736Z`). Every hardened scenario PASS (bounded brakes
  4.9–14.3 ms). The deliberately unbounded baselines FAIL exactly their intended checks after a stalled
  sensor (198.6–207.9 ms) or a 60 ms slow reply (63.3–70.2 ms), and pass with a 5 ms delay, as expected.
  The probe recorded 7,891 short platform stalls, the worst 16.2 ms; none affected a contract.
- **39 of 39** in an earlier three-repeat qualification (`qual-20261125T011246Z`, source of the featured matrix runs)
  and **20 no-fault runs, 30,013 bounded sensor calls, zero false stops** (`gate2-20261125T010419Z`).
  Across all five sessions on this one build, **174 of 175 runs** met their expected outcome; the exception
  is the host-induced VM freeze described below.
- **Services:** increment, temperature alarm v2 (20 cases including the `ERANGE` rejection) and the
  deliberate boundary defect, plus a workbench-launched run and native cleanup checks: 11 of 11.
- **Platform failures are attributed, not hidden.** A VM paused from Windows gave INCONCLUSIVE
  (testbed). In one attempted long session, heavy work on the host froze the VM for about 15 s;
  the controller stopped safely, the guest watchdog bounded the run, and its damaged evidence was
  refused as INCONCLUSIVE rather than counted ([details](docs/TESTBED.md)).
- **History is re-checked.** `host/reevaluate.py` re-evaluates every saved report after each evaluator
  change: 1,241 saved runs (622 with saved reports), zero verdict or check changes. Earlier failures stay in
  [docs/history](docs/history/README.md).

## Scope and limits

- The conveyor plant and sensor are software simulations; no physical hardware is attached.
- Timings are observations on one Windows 11 laptop's VMware guest (running under Hyper-V), not
  worst-case bounds or a safety certification. The testbed probe makes the platform's quality
  visible in every run; it cannot make a VM real-time.
- The host tooling is Windows PowerShell; the evaluator, exporter and UI are portable Python and
  JavaScript. A Linux host path is future work.
- The service adapter takes one unsigned 64-bit request per case and expects a reply value or a QNX
  errno, with up to 20 contract vectors per service.

## Documentation

| If you want to… | Read |
| --- | --- |
| Review the project in five minutes | [Judge guide](docs/JUDGE_GUIDE.md) |
| See how the pieces fit, with diagrams | [Architecture](docs/ARCHITECTURE.md) |
| Understand how platform stalls are measured and attributed | [Testbed probe](docs/TESTBED.md) |
| Set up a new Windows host and QNX VM | [Fresh setup](docs/FRESH_SETUP.md) |
| Test your own C service | [Service integration tutorial](docs/SERVICE_INTEGRATION.md) |
| Learn bounded QNX message passing from scratch | [Codelab](docs/codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md) |
| Use FaultLab in CI | [CI](docs/CI.md) |
| Run every scenario and read the evidence | [Operator guide](docs/OPERATOR_GUIDE.md) |
| See how it was built, including failures | [Development history](docs/history/README.md) |

<img src="docs/images/kernel-trace.png" width="70%" alt="Kernel trace report: application events joined to tracelogger records; controller observed in THREPLY state">

## AI assistance

Codex helped with architecture proposals, implementation, testing, debugging and documentation.
Claude Code reviewed the project, built the `/dev/faultlab` resource manager, the optional explainer,
the codelab, the testbed probe, the hosted replay and the qualification tools, rewrote the
documentation, and produced the demo video: it recorded the real workbench in a scripted browser,
synthesized the narration offline with Kokoro TTS and assembled the video with Remotion. Ansh chose the direction, installed and operated the QNX environment, reviewed the
behavior and shaped the visualization. Every reported result comes from a recorded QNX execution;
AI plays no part in the runtime controller, its timing or any verdict. Both tools' terms assign their
output to the user: FaultLab belongs to Ansh and is released under the MIT license.

## License

Original FaultLab source is [MIT licensed](LICENSE). The QNX SDK, QNX runtime images and third-party
build tools are obtained separately under their own licenses and are not included.
