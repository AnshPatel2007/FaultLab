# Milestone 2: native conveyor and deterministic stall comparison

Implemented and tested November 4, 2026, America/Chicago. Artifact IDs use UTC
November 5. This completes the native conveyor/stall milestone, not the complete
hackathon product.

This is the historical conveyor/stall record. The subsequent sensor recovery
implementation is recorded in [Milestone 3](MILESTONE_3.md).

## Implemented behavior

Four C17 programs run on the actual QNX 8.0.5 x86_64 VM: runner, sensor,
controller, and independent plant simulation. They verify FIFO scheduling at
priorities 20, 30, 40, and 50 respectively. Sensor and plant channels use fixed
priority; request/reply messages carry a version, size, run token, generation,
sequence, and monotonic timestamp. Bounded sends arm SEND and REPLY timeouts
immediately before `MsgSend`.

The runner establishes readiness, requires 100 ms of measured motion, starts a
15-second observation, requests a sensor stall at 5 seconds, and releases it at
8 seconds. The sensor stops itself at a deterministic receive boundary. The
runner confirms its owned child's stopped status with `waitpid(WUNTRACED)`.

The hardened controller bounds sensor RPC to 2 ms. The baseline deliberately
omits only that timeout. Both bound plant RPC. The independent plant has a
200 ms command lease and a simulated 5 m/s² deceleration from 0.5 m/s. A new arm
epoch is required after an expired lease or commanded stop, preventing an old
motion command from restarting it.

The controller states are `DISARMED → RUNNING → STOP_LATCHED → RECOVERING`.
Recovery requires ten fresh valid samples; it still commands zero velocity.
An explicit rearm is required to return to `RUNNING`. A premature request is
rejected, not saved for later. The default run never schedules a rearm.

The launch SSH session ends immediately. A separate guest watchdog holds the
exclusive run lock and supervises the runner's owned process group. Normal and
abort cleanup resume a deliberately stopped sensor, stop the controller, stop
the other children, and reap them. A 23-second outer deadline handles a stopped
or stuck runner. Group cleanup happens while the watchdog still holds its child
unreaped, avoiding a recycled process identity.

## Declared profile and results

The named profile is **qnx-vm-v2**: 10 ms updates, 40 ms cycle-gap limit,
2 ms bounded RPC, 50 ms sample freshness, 200 ms plant lease, 50 ms braking
deadline, and 250 ms stationary deadline. The earlier 30 ms profile produced
two real timing overruns; those results remain intact. The new profile was
declared before collecting the following comparison. See
[TIMING_CALIBRATION.md](../TIMING_CALIBRATION.md) for the observations and rationale.

Comparison ID: `comparison-20261105T043836170Z`.

| Hook | Profile | Brake after fault (ms) | Stationary after fault (ms) | Run verdict |
| --- | --- | ---: | ---: | --- |
| Before receive | Baseline | 202.148 | 311.908 | FAIL, expected |
| Before receive | Hardened | 11.485 | 113.118 | PASS |
| After receive | Baseline | 200.935 | 310.701 | FAIL, expected |
| After receive | Hardened | 12.709 | 116.769 | PASS |

Run IDs append `-before-baseline`, `-before-hardened`, `-after-baseline`, and
`-after-hardened` to that comparison ID. Both pairs passed comparison acceptance:
same executable hashes, same configuration except sensor timeout selection,
complete evidence, baseline violations of both stopping deadlines, and all
hardened checks passing. Baseline controller gaps of about three seconds are
also retained as failures. Neither hardened run automatically rearmed.

Additional v2 runs:

| Run ID | Result |
| --- | --- |
| `m2-v2-normal-20261105` | PASS: normal motion throughout 15 seconds; maximum controller/plant gaps 17.380/19.713 ms. |
| `m2-v2-rearm-20261105` | PASS: stall, measured stop, hold through recovery, explicit request at 11 seconds, measured resumed motion. Brake 8.770 ms; stationary 108.802 ms. |
| `m2-v2-early-rearm-20261105` | PASS: request at 6 seconds rejected while sensor stalled; conveyor stayed stopped after release. Brake 12.181 ms; stationary 113.902 ms. |
| `m2-v2-control-abort-20261105` | User-facing PowerShell Abort worked; interrupted experiment correctly reported INCONCLUSIVE. |

All seven completed v2 measurement runs above (four comparison members and three
additional scenarios) had complete evidence. The two baseline failures are the
intended negative controls. These are individual measured runs, not a repeatability
or worst-case latency claim.

## Lifecycle verification

Evidence directory: `artifacts/lifecycle-20261105T044217387Z/`.

1. Start a baseline and wait for its sensor to stop after receiving a request.
2. Attempt an overlapping experiment: rejected with ERROR and no new runner;
   the original experiment stays running.
3. Abort the stalled baseline: all three children emit clean final records and
   exit cleanly; runner and child process IDs are absent afterward.
4. Start a fresh experiment, end its launch SSH session, and wait for readiness.
5. Send `SIGSTOP` only to the recorded runner. Its independent watchdog ends
   the run with ERROR and removes the entire owned group. Windows observed
   completion after **23,555 ms** from launch, consistent with the guest's
   23,000 ms outer deadline plus polling/transport. This is a host observation,
   not a guest fault-response measurement.

`tests/target-lifecycle.ps1` reproduces these checks and saves reports. A final
guest process inventory showed no remaining `faultlab_*` processes. The VM
remains running and reachable. Final data-partition free space was 32,872 KiB;
old evidence was retained.

## Evidence and evaluation

Each realtime producer emits a fixed 88-byte record through a nonblocking pipe,
below `PIPE_BUF`. It counts attempted sequence numbers and dropped records.
The runner validates and spools JSONL; it never makes the higher-priority
processes wait for disk formatting. The host evaluator requires complete
sequences, correct readiness priorities, final producer records, child exits,
measurement boundaries, and a clean infrastructure result.

Timestamps and integer payloads are decimal strings. The host uses only guest
monotonic time for deadlines. A guest COMPLETE status means infrastructure
completed, not that the behavioral contracts passed. Transfers, missing data,
aborts, and watchdog termination cannot turn into a PASS. An observed deadline
failure remains FAIL in its individual check even if the overall run is
INCONCLUSIVE. Missing measurements display as `unmeasured`, never 0 ms.

A plant integration gap over 100 ms creates a discontinuity event and freezes
integration across that interval. It does not invent an instantaneous stop or
classify the gap's cause. A discontinuity prevents a passing stationary claim.

The standard-library Python suite passes **19 tests**, including baseline
violations, both hardened boundaries, rearm authorization, rejected early
rearm, lost events, dropped records, truncated evidence, missing stop events,
nonmonotonic timestamps, malformed JSON shapes, discontinuities, a declared
cycle-limit violation, and preservation of raw evidence.

The native C17 build passed with `-Wall -Wextra -Wpedantic -Werror` using the
configured QNX compiler. All eight PowerShell scripts parsed successfully.
No global SSH, PATH, Windows virtualization, or security configuration changed.

## Event payload reference

All events have schema/run identity, role, generation, producer sequence,
receive sequence, `time_ns`, dropped count, and payloads `a` through `d`.
Unused payload fields are zero. Units: ns for time, µm for position, µm/s for
velocity. The generation is 1 in this milestone; automatic restart is not yet
implemented.

| Event | a | b | c | d |
| --- | --- | --- | --- | --- |
| ready | PID | channel ID (-1 for controller) | actual priority | 0 |
| tick | gap since previous cycle, ns | controller state, when applicable | valid sample count, when applicable | 0 |
| sample | request sequence | sensor sample timestamp, ns | path clear (1) | 0 |
| state | controller state | reason | valid count on recovery / epoch on arm | 0 |
| armed | arm epoch | initial/user reason | valid sample count | 0 |
| fault_detected | reason | QNX error number if applicable | 0 | 0 |
| brake_applied | reason | velocity | position | epoch |
| stationary | position | epoch | 0 | 0 |
| plant_state | velocity | position | braking flag | epoch |
| lease_expired | epoch | lease deadline, ns | 0 | 0 |
| hook_after | receive ID | request sequence | 0 | 0 |
| discontinuity | integration gap, ns | 0 | 0 | 0 |
| run_start | first stable-motion time | last confirming time | target velocity | 0 |
| fault_requested | hook (1 before, 2 after) | sensor PID | 0 | 0 |
| fault_stopped | child role | PID | stop signal | 0 |
| fault_released | sensor PID | 0 | 0 | 0 |
| rearm_requested | source (1 marker, 2 scheduled, 3 `/dev/faultlab`, Milestone 15) | 0 | 0 | 0 |
| rearm_rejected | controller state | valid sample count | 0 | 0 |
| final | process result | final dropped count | actual priority | 0 |
| child_exit | child role | PID | exit code or negative signal | cleanup flag |
| measurement_end / run_end | infrastructure-failed flag | aborted flag | 0 | 0 |

States: 0 DISARMED, 1 RUNNING, 2 STOP_LATCHED, 3 RECOVERING.
Reasons: 0 initial, 1 timeout, 2 stale/invalid sample, 3 cycle gap, 4 plant RPC,
5 command, 6 lease, 7 user rearm, 8 cleanup. QNX signal and error numbers are
recorded as observed, not interpreted using Windows/Linux numbering.

## Reproduce and continue

From the project folder (for example `C:\Work\FaultLab`), with the VM booted:

```powershell
.\scripts\compare-stall.ps1
.\scripts\run-conveyor.ps1 -Profile hardened -Hook after -RearmAtMs 11000
.\tests\target-lifecycle.ps1 -NoBuild
```

The next implementation is the sensor crash/restart scenario with bounded
restart attempts and fresh process/channel identity, preserving the stop latch.
CPU-load experiments, browser controls/replay, HTML/JUnit exports, trace-to-event
correlation, longer repeated trials, and automated guest storage retention are
still outstanding. Do not represent this milestone as the finished product.
