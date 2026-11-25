# FaultLab architecture

FaultLab has two halves:

- **The QNX target owns everything time-critical.** It runs the experiment processes,
  injects faults, measures on `CLOCK_MONOTONIC` and enforces its own deadlines.
- **The Windows host owns everything else.** It builds, deploys, retrieves evidence,
  evaluates contracts, replays runs and exports reports. Losing the host or the SSH
  link cannot extend a run or turn missing evidence into a PASS.

## 1. System overview

```mermaid
flowchart LR
  subgraph Host["Windows host (no packages required)"]
    WB["Workbench<br/>host/workbench.py<br/>127.0.0.1:8765"]
    PS["Run scripts<br/>run-conveyor / run-service /<br/>compare-stall / control-conveyor"]
    EV["Evaluator<br/>host/evaluate.py"]
    RP["Reports<br/>JSON · HTML · JUnit · replay"]
    AI["Optional explainer<br/>host/explain.py"]
  end
  subgraph Guest["QNX 8 target"]
    WD["Watchdog<br/>faultlab_runner start<br/>target lock · 23 s deadline"]
    RN["Runner (FIFO 20)<br/>fault injection · evidence"]
    CV["Conveyor processes<br/>sensor · controller · plant · load"]
    PR["Testbed probe (FIFO 60)<br/>one thread per CPU"]
    DEV["/dev/faultlab<br/>status · control"]
  end
  WB --> PS
  PS -- "build: qcc via CMake<br/>deploy: SCP + SHA-256 manifest" --> WD
  WD -- "fork, own process group" --> RN
  RN -- "fork / exec, pipes" --> CV
  RN -- "starts first" --> PR
  RN -. "resource manager" .- DEV
  RN -- "events.jsonl, status.json" --> PS
  PS --> EV --> RP --> WB
  RP -. "facts only, on request" .-> AI
```

## 2. Processes, priorities and channels (conveyor fixture)

| Process | Priority (SCHED_FIFO) | Role | QNX IPC |
| --- | --- | --- | --- |
| Watchdog | 10 (shell default) | Holds `active.lock`, kills the whole group at 3 + 15 + 5 s | `fork`, `waitid`, `kill(-pgid)` |
| Runner | 20 | Launches children, injects faults, drains evidence, serves `/dev/faultlab` | pipes, `SIGSTOP`/`SIGKILL`, `waitpid(WUNTRACED)`, resource manager |
| Sensor | 30 | Answers sample requests | `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `MsgReceive`/`MsgReply` |
| Controller | 40 | 10 ms cycle: sample, decide, command | `MsgSend` to sensor (bounded by `TimerTimeout` when hardened) and to plant (always bounded) |
| Plant | 50 | Integrates motion; brakes on command or when its 200 ms command lease expires | `MsgReceive`/`MsgReply` |
| Load workers | 5 | CPU pressure, one per vCPU, runmask-pinned; also measure their own execution continuity with `ClockCycles()` | `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)` |
| Testbed probe | 60 | One pinned thread per CPU wakes every 1 ms and records how late; the evaluator weighs measured stalls against failed timing checks ([testbed](TESTBED.md)) | `clock_nanosleep(TIMER_ABSTIME)`, `ThreadCtl` runmask, pthreads at explicit `SCHED_FIFO` |

Each process verifies that it was actually granted its priority, and exits if not.
Every child writes fixed-size, sequence-numbered event records to a pipe that only the
runner reads.

## 3. A stall: baseline versus hardened

```mermaid
sequenceDiagram
  autonumber
  participant R as Runner (20)
  participant S as Sensor (30)
  participant C as Controller (40)
  participant P as Plant (50)
  Note over R: t = fault_ms (default 5 s)
  R->>S: SIGSTOP (before MsgReceive, or after it and before MsgReply)
  R->>R: waitpid(WUNTRACED) confirms the stop, then records fault_stopped
  C->>S: TimerTimeout(SEND|REPLY, 2 ms) + MsgSend
  alt hardened
    S--xC: ETIMEDOUT after the bound (SEND- or REPLY-blocked)
    C->>C: latch STOP_LATCHED, record fault_detected
    C->>P: MsgSend brake command (bounded)
    P-->>C: brake_applied (3.9–11.7 ms after the fault in recent runs)
  else baseline (no TimerTimeout)
    Note over C: blocked until the sensor resumes
    P->>P: 200 ms lease expires, plant brakes itself
    Note over P: brake about 195–206 ms after the fault: FAIL (limit 50 ms)
  end
  R->>S: SIGCONT at release_ms
  Note over C,P: Fresh samples allow RECOVERING. Motion needs an explicit, authorized rearm
```

A **slow reply** (`-Hook delay`) uses the same path without `SIGSTOP`. The sensor holds
each reply for the chosen time and records the measured hold, and the evaluator accepts
either a tolerated delay or a stop within the same brake contracts.

## 4. Crash and supervised recovery

```mermaid
sequenceDiagram
  autonumber
  participant R as Runner
  participant S1 as Sensor generation 1
  participant S2 as Sensor generation 2
  participant C as Controller
  R->>S1: SIGSTOP, confirmed, then SIGKILL (crash_killed)
  C->>C: next MsgSend times out or fails, latch STOP
  R->>R: restart attempt 1 after 100 ms backoff (250 / 500 ms next), at most 3 attempts
  R->>S2: fork / exec, new PID, channel and generation
  S2-->>R: READY with the new channel ID
  R->>C: new endpoint (pid, chid, generation) over the command pipe
  C->>S2: ConnectAttach, then 10 fresh validated samples
  Note over C: RECOVERING, motion still zero
  R->>C: rearm (scheduled, marker file or /dev/faultlab/control)
  C-->>R: armed, RUNNING
```

## 5. Evidence pipeline

```mermaid
flowchart LR
  E["cv_event records<br/>magic · version · role · token ·<br/>generation · sequence · dropped"] --> D["Runner drain<br/>rejects any malformed or<br/>out-of-sequence record"]
  D --> J["events.jsonl + status.json<br/>(guest)"]
  J -- "SCP after COMPLETE" --> T["transport.json<br/>complete flag"]
  T --> V["evaluate.py<br/>contracts.py"]
  V --> R1["report.json<br/>PASS / FAIL / INCONCLUSIVE"]
  R1 --> H["HTML · JUnit · workbench replay"]
  R1 --> K["Review packet<br/>hash-verified evidence"]
  J -. "verified copy" .-> RET["retain-evidence<br/>frees guest space"]
```

The rules the evaluator applies:

- Every check is computed only from guest timestamps.
- A missing final record, a sequence gap, a dropped event, an incomplete transfer, an
  abort or a watchdog kill makes the affected checks INCONCLUSIVE, never PASS.
- Measured violations stay FAIL even when other evidence is incomplete.
- Saved runs carry their own configuration and contract, so re-evaluating them is
  deterministic. After every change, all saved runs are re-evaluated and compared.

## 6. Bring your own service: two files, generated oracle

```mermaid
flowchart LR
  C1["contracts/services/name-v1.json<br/>vectors: request → reply or errno"] --> CM["cmake/faultlab_services.cmake<br/>string(JSON) codegen"]
  S1["examples/name/service.c<br/>one C function"] --> CM
  CM --> G["generated/faultlab_service_contracts.h"]
  CM --> X["faultlab_service_name<br/>= service + src/ipc_server.c"]
  X --> RS["run-service.ps1"]
  RS --> IC["faultlab_ipc_check<br/>normal · SEND timeout · REPLY timeout ·<br/>crash · fresh endpoint"]
  IC --> EV2["evaluate.py + host/service.py<br/>independent contract check"]
```

The contract is versioned (`-v1`, `-v2`). Saved runs embed the contract they were run
against, so editing a published contract is never needed.

## 7. `/dev/faultlab` resource manager

```mermaid
flowchart LR
  SH["Any QNX shell<br/>cat · echo"] -- "open/read" --> ST["/dev/faultlab/status (0444)"]
  SH -- "open/write: rearm or abort" --> CT["/dev/faultlab/control (0200)"]
  ST --> RM["Dispatch thread in the runner<br/>resmgr_attach · dispatch_block/handler<br/>iofunc_read_verify · iofunc_write_verify"]
  CT --> RM
  RM -- "snapshot under a mutex" --> LOOP["Runner loop"]
  RM -- "request flag" --> LOOP
  LOOP -- "rearm_requested a=3 · aborted a=1" --> EVD["Evidence"]
```

The paths live and die with the experiment process. Status reads inherit the reader's
priority, so a shell `cat` at priority 10 cannot preempt the runner or the conveyor.
See [Milestone 15](history/MILESTONE_15.md).

## 8. Optional AI explanation

```mermaid
flowchart LR
  REP["report.json + fault plan"] --> F["Facts table<br/>PIDs, addresses, paths removed"]
  F --> M["claude-opus-5-5<br/>strict JSON schema"]
  M --> TPL["Template with<br/>{{fact:…}} {{check:…}} {{verdict}}"]
  TPL --> VAL{"Any digit, recognized number word,<br/>verdict verb or unknown<br/>placeholder in model text?"}
  VAL -- yes --> REJ["Rejected: nothing shown or saved"]
  VAL -- no --> OUT["Rendered text<br/>FaultLab values highlighted"]
  REP --> BADGE["Verdict badge<br/>(never reads the explanation)"]
```

## 9. Invariants and where they are enforced

| Invariant | Enforced by |
| --- | --- |
| QNX owns timing: response intervals use guest monotonic time; CPU load uses guest thread CPU time | `src/conveyor_common.c`, `src/ipc_check.c`, `src/load.c`; browser time is not a native measurement |
| A fault is confirmed before the response is measured | `waitpid(WUNTRACED)` in `src/runner.c` and `src/ipc_check.c` |
| One experiment at a time, with a bounded lifetime | Shared target lock and owned process-group cleanup; conveyor watchdog: 23 s; service supervisor: `2 + 2 × iterations` seconds |
| Missing or damaged evidence is never a PASS | Sequence, token and generation checks in `drain()`; `evaluate.py` completeness checks |
| Recovery never restarts motion by itself | Controller state machine; `no_automatic_rearm` and `premature_rearm_rejected` contracts |
| A platform stall is never mistaken for a code failure, and never excuses one | `src/probe.c` measures every CPU at FIFO 60; `host/testbed.py` turns a FAIL into INCONCLUSIVE only when measured stalls cover the whole excess, and never produces a PASS |
| Saved results are reproducible | Self-contained run directories; `host/reevaluate.py` compares every saved report after each evaluator change |
| Deployed binaries are identifiable | SHA-256 of every binary and source in `manifest.json` |
| AI can never change a result | The verdict comes from deterministic evaluation of native evidence; `host/explain.py` supplies advisory prose only |
| The core needs no third-party packages | Python standard library and plain browser JavaScript; the `anthropic` SDK is optional and imported lazily |
