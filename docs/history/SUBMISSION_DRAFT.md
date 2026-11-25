# FaultLab for QNX

Creator: **Ansh Patel**, solo entry.

Category: **Developer Tooling & Host Tools**.

Tagline: **Inject a failure. Measure the response. Keep the proof.**

This is draft text for the submission form. The repository, video and tutorial links are
not set yet.

## In one paragraph

FaultLab is a fault-injection workbench for QNX 8. It stalls, slows, crashes and starves
real QNX processes at exact message-passing boundaries. It measures the consequence on
the target's monotonic clock, and turns every run into a PASS / FAIL / INCONCLUSIVE report
that you can replay, compare side by side, explain, and export to CI.

The headline result comes from a matched pair with the same binaries and the same fault,
where the only difference is a `TimerTimeout` on `MsgSend`. The unbounded controller
brakes at **206 ms** (FAIL against a 50 ms contract). The bounded one brakes at **10.4 ms** (PASS).

## For the judges: the four criteria

### Technological implementation

Everything time-critical runs as native QNX processes. The host only builds, deploys and
evaluates.

| QNX technology | Where (file / function) | What it proves on the target |
| --- | --- | --- |
| `MsgSend` / `MsgReceive` / `MsgReply` / `MsgError` | `src/conveyor_common.c`, `src/sensor.c`, `src/plant.c`, `src/ipc_server.c` | All control traffic is synchronous native IPC |
| `TimerTimeout(_NTO_TIMEOUT_SEND \| _NTO_TIMEOUT_REPLY)` adjacent to `MsgSend` | `src/conveyor_common.c`, `src/ipc_check.c` | Bounded versus unbounded IPC is the experiment's variable |
| `SIGSTOP` / `SIGKILL` + `waitpid(WUNTRACED)` | `src/runner.c` `drain()`, `src/ipc_check.c` | A fault is confirmed in place before anything is measured |
| `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `ConnectAttach(_NTO_SIDE_CHANNEL)`, `SCHED_FIFO` 5–50 | sensor, plant, controller, service server | Verified priorities; generation-checked reconnection after a crash |
| Resource manager: `resmgr_attach`, `dispatch_block`/`dispatch_handler`, `iofunc_*_verify`, `resmgr_msgget` | `src/runner_resmgr.c` | The live run is `/dev/faultlab/status` and `/dev/faultlab/control` from any QNX shell |
| `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)` | `src/load.c` | CPU-pressure workers are pinned one per vCPU, and the pinning is verified |
| `TraceEvent`, `tracelogger`, `traceprinter` | `src/conveyor_trace.c`, `host/trace_correlate.py` | The kernel confirms SEND- versus REPLY-blocked states for each stall |

Proof that it runs on QNX:

- Every run directory holds the guest event log, `status.json`, and a manifest with
  SHA-256 hashes of the deployed binaries and sources.
- The review packet verifies its copied source and evidence hashes and records the
  original deployment manifests; it does not fetch and rehash every deployed executable.
- Build: `scripts/build.ps1` with QNX SDP 8.0 (`qcc`, `gcc_ntox86_64`), CMake 4.4.5 and
  Ninja.
- Target: a QNX 8.0.0 x86_64 VMware guest. The same tree also compiles for `aarch64le`
  (Raspberry Pi 4/5) with `-Architecture aarch64le`. Only x86_64 has been run-tested.

### Design: a complete product, not a proof of concept

- **One workflow, three surfaces.** The browser workbench, the PowerShell CLI and CI exports
  (JUnit) all use the same evaluator, so a result means the same thing everywhere.
- **Bring your own service in two files.** A C function plus a versioned JSON contract.
  CMake generates the oracle, and five IPC fault cases run automatically. The contract
  can demand a specific QNX errno (`ERANGE`). `python host/new_service.py <name>`
  scaffolds both files.
  The workbench replays every recorded call, slowed but showing the recorded times: SEND-blocked, REPLY-blocked,
  the late `MsgReply` failing with `ESRCH`, or a crash. It also shows each contract input's expected answer
  next to the one the service returned.
- **Live control from the target itself.** `cat /dev/faultlab/status` and
  `echo rearm > /dev/faultlab/control`. Every request is recorded as evidence with its source.
- **Honest replay.** Saved runs replay offline, labelled REPLAY. The conveyor scene
  shows a parcel on the belt and a legend for each state of the QNX sensor process
  (answering, paused, lost, replacement generation). The matched comparison shows both
  responses to the same fault side by side.
- **Operational care.** Conveyor runs have a 23 s guest watchdog; the service supervisor
  uses a deadline of 2 + 2 × iterations seconds. Only
  one experiment runs at a time. Guest storage retention removes only evidence verified
  on the host. A source-package builder and a review-packet builder are included, along
  with 233 Python and 99 browser-model tests that run in CI.
- **Documentation** for each audience:
  - a [judge guide](../JUDGE_GUIDE.md);
  - [architecture with diagrams](../ARCHITECTURE.md);
  - an [operator guide](../OPERATOR_GUIDE.md);
  - a [service tutorial](../SERVICE_INTEGRATION.md);
  - a [QNX codelab](../codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md).

### Potential impact

**Who needs this.** Teams building software-defined vehicles, robots, industrial
controllers and medical devices on QNX all face the same question: *what does the
system do when a service it depends on stops answering?*
- A missed IPC deadline can stop a control loop even when each service passes its
  ordinary functional tests. Developers need repeatable fault cases and recorded
  response times before connecting their software to physical equipment.

**What FaultLab changes.** FaultLab makes the question cheap to ask on a laptop, on every
change:
- the exact fault, at the exact IPC boundary;
- a contract with a deadline;
- a FAIL that stays a FAIL, and a report that drops into CI.

**Why a real-time foundation matters here.** The result depends on QNX semantics:
- A server that stops replying leaves its client SEND- or REPLY-blocked, with no time
  limit by default.
- `TimerTimeout` is what bounds that wait.
- Priority inheritance decides who runs while a server holds a request.

The 206 ms versus 10.4 ms values belong to the recorded QNX VM pair; they are not
portable timing guarantees. FaultLab makes the effect of QNX blocking and timeout
semantics measurable on the developer's target.

**Honest scope.** The conveyor is a simulation. The timings are observations on a 2-vCPU
VM, not worst-case bounds or a certification. Physical I/O, multi-message services and
independent-machine reproduction are next.

### Innovation and AI creativity

- **Faults at kernel-defined boundaries, not random chaos.** FaultLab stops a process
  *before* or *after* `MsgReceive`, confirms the stop, and can prove with a kernel trace
  which blocking state the client was in. General-purpose chaos tools typically kill
  containers or add network latency. FaultLab works one level lower, where QNX actually schedules.
- **An AI explanation that cannot change a result.** In the workbench, **Explain with
  Claude** sends one report's facts to `claude-opus-5-5`.
  - Claude writes the prose, but it must cite every value through placeholders
    (`{{fact:…}}`, `{{check:…}}`, `{{verdict}}`).
  - FaultLab substitutes the measured values and highlights them on screen.
  - Any digit, recognized number word or verdict verb in Claude's own text rejects the whole
    answer.
  - The verdict badge never reads the explanation.

  This feature is optional, sends nothing until the button is pressed, and strips PIDs,
  addresses and paths.
- **A codelab for the community.** "Bound QNX Message Passing with TimerTimeout" teaches the
  core idea from scratch. It uses a small standalone server and client, and every output
  in it was captured on QNX. The outputs include `pidin` showing SEND/REPLY blocking and a
  priority-10 server running at its client's priority 25.

## What it does

FaultLab runs finite experiments on a real QNX 8 target from a Windows host. It injects:
- deterministic stalls before message receipt, or before the reply;
- slow replies, which answer late instead of never;
- sensor crashes with a supervised, bounded restart;
- bounded CPU pressure.

Each run declares its own fault plan: when the fault starts and how long it lasts.
Separate QNX processes simulate the sensor, controller and conveyor plant. The guest
controls fault timing, stopping, bounded restart, explicit rearm and cleanup, even if the
browser closes.

## Results we can demonstrate

- A matched reply-stall pair started braking at **206.083 ms** in the unbounded baseline
  and at **10.402 ms** in the hardened profile. The baseline's independent plant lease
  eventually brakes it, but the baseline still fails its controller-cycle, brake and
  stationary contracts.
- One **31.22-minute, mostly idle host session** produced all **90 expected outcomes**:
  - 72 hardened passes;
  - nine intentional baseline failures;
  - nine service passes covering 900 IPC cases.

  This qualifies that historical finite session and its recorded binaries.
- **Current audit limits:** the November 10 native matrix met 9 of 13 expected outcomes.
  Subsequent no-fault motion and CPU-load checks still failed; worker activity improved
  to about 40%/43% but remains below the 50% requirement. These are unresolved reliability
  findings, documented in the [final audit](FINAL_AUDIT.md). On November 13 the VM could
  not restart after a VMware graphics crash, blocking remaining live browser checks.
- **Slow replies.**
  - At 60 ms per reply, the unbounded baseline overruns its 40 ms control cycle (71.8 ms)
    and brakes at **71.5 ms**, past the limit. The hardened timeout stops in **11.6 ms**.
  - At 5 ms, the trade-off flips. The baseline tolerates the delay, while the strict
    timeout stops the line in 8.2 ms.
- A deliberate temperature-alarm bug produces exactly two incorrect-reply failures at 80 C.
  The correct implementation passes the v2 contract 20/20, including the required
  `ERANGE` rejection at 151 C.
- **`/dev/faultlab`.**
  - A crash run was rearmed with `echo rearm > /dev/faultlab/control`. The controller
    armed 1.98 ms after the request (PASS).
  - `echo abort` produced an INCONCLUSIVE run.
  - The path disappears when the run ends.
- Kernel traces confirm the controller is REPLY-blocked for one stall and SEND-blocked for
  the other.
- **History is retained and re-checked.** The November 9 final audit compared 404 saved
  reports without changing their verdicts or checks; see [the audit](FINAL_AUDIT.md).

## How it is built

- **Target programs:** C17 on QNX native message passing, including the resource-manager
  framework. Fixed-priority processes, monotonic clocks, generation-tagged endpoints and
  an independent watchdog make every experiment bounded and attributable.
- **Host:** Windows PowerShell builds and deploys through the QNX SDP 8.0 toolchain,
  CMake, Ninja and OpenSSH. Python (standard library only) evaluates the evidence and
  serves a loopback-only workbench. Plain JavaScript renders the replay.
- **Tested environment:** SDP 8.0.5 with a QNX 8.0.0 x86_64 VMware guest (2 vCPUs, 1 GiB
  RAM, 1 ms tick).
- **Optional:** the `anthropic` Python SDK, only for the explainer.

FaultLab's own source is MIT-licensed. The QNX SDK and VM image are obtained separately
under their own terms, and are not included.

## Challenges and what I learned

The hard part was keeping three things apart: an application fault, lost evidence, and a
slow display. A stalled display must not invent plant motion. A successful recovery must
not erase a missed deadline. Aborted or partial evidence must never pass.

Development also hit several real problems, and their records stay in the milestones:
- timing violations under different host load;
- guest storage pressure;
- a Windows file-locking failure;
- QNX build-path restrictions.

I learned to verify the fault boundary before measuring, and to keep failed results.

## Built during the hackathon

Development began November 4, 2026, with 17 recorded milestones through November 9
and a subsequent final audit (UTC evidence timestamps).

## AI assistance

- **Codex** assisted with architecture proposals, implementation, testing, debugging and
  documentation.
- **Claude Code** reviewed the project, restructured the README and this write-up, and
  implemented the resource manager and codelab, validated on QNX, plus the
  host-side explainer and architecture documentation:
  - the `/dev/faultlab` resource manager;
  - the optional explainer;
  - the codelab;
  - the architecture document.
- **My role.** I chose the direction, installed and operated the QNX environment, reviewed
  the behaviour and shaped the visualization through feedback.

Every reported result comes from a recorded QNX execution. AI plays no part in the
runtime controller, its timing decisions or any verdict.

## Where to inspect the QNX connection

| Reviewer question | Source or evidence |
| --- | --- |
| Are the IPC calls native? | `src/conveyor_common.c`, `src/ipc_check.c`, `src/ipc_server.c` |
| Who owns fault timing and cleanup? | `src/runner.c` (`watchdog()`, `run_experiment()`), final status and events |
| Is it a real resource manager? | `src/runner_resmgr.c`; `ls -l /dev/faultlab` and `pidin` output in [Milestone 15](MILESTONE_15.md) |
| Is a restart a new sensor? | `src/controller.c`: generation and endpoint checks |
| Does it build for QNX? | `cmake/qnx-x86_64.cmake`, `cmake/qnx-aarch64le.cmake`, `scripts/build.ps1` |
| Can a real defect fail? | `tests/fixtures/temperature-boundary-bug.c`, with the unchanged service contract |
| Are the kernel observations genuine? | `src/conveyor_trace.c`, the `.kev` capture, decoded trace and correlation hashes |
| Can I repeat it? | [Fresh setup](../FRESH_SETUP.md), [judge guide](../JUDGE_GUIDE.md), [architecture](../ARCHITECTURE.md) |

Tutorial entry: the [QNX codelab](../codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md) (pull
request to `qnx/codelabs` pending).

Public repository URL: not published yet.

Public video URL: not recorded yet.
