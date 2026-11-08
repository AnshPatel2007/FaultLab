# Milestone 3: sensor crash and bounded recovery

Implemented and exercised on November 5, 2026 (America/Chicago). Artifact IDs
use UTC. The native crash/restart feature is implemented. The full recovery
batch has a retained timing failure; this is not release repeatability approval.

## How to run

Start the QNX VM and wait for its shell/startup-complete screen. In PowerShell:

```powershell
cd "$env:USERPROFILE\QNXProjects\FaultLab"
.\scripts\run-conveyor.ps1 -Hook crash
.\scripts\run-conveyor.ps1 -Hook crash -RearmAtMs 11000
```

The first run crashes and recovers the sensor while motion stays stopped. The
second explicitly authorizes rearm at 11 seconds and verifies resumed motion.
These commands show text results and save evidence; the browser workbench is
still a later milestone.

## Native implementation

The crash hook pauses the sensor immediately after a valid request is received.
The runner observes that its owned child is stopped, sends SIGKILL, and records
the actual exit before attempting a replacement. Fault deadlines start at the
recorded guest `fault_requested` timestamp, including hook/kill dispatch time.
The bounded controller can detect the timeout before kill, or receive ESRCH
when the killed server disappears; either path latches stopped motion.

Sensor generations start at 1. Every replacement increments the generation and
has its own registered PID, readiness channel, event sequence, and event pipe.
The old child is reaped and its event pipe drained to EOF before the slot is
reused. A newer endpoint is published only after readiness. The controller
detaches its old side-channel connection, rejects older/equal generation updates,
attaches the new endpoint, and requires ten fresh valid responses. Native
requests/replies validate the generation. Its arm event records which sensor
generation authorized the decision.

QNX provides the native connection operations used here:
[ConnectAttach](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/connectattach.html)
and [ConnectDetach](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/connectdetach.html).
Run tokens and generations are FaultLab's application-level identity checks.

The unchanged `qnx-vm-v2` timing profile still declares 10 ms cycles, a 40 ms
cycle-gap budget, 2 ms bounded RPC, 50 ms braking, and 250 ms stationary deadlines.
Recovery adds these explicit limits:

| Contract | Limit |
| --- | --- |
| Replacement attempts per run | Three |
| Backoff after preceding observed exit | 100, 250, then 500 ms |
| Readiness per replacement | 250 ms |
| Fault request to new connection plus ten valid samples | 2 seconds |
| Outer experiment watchdog | 23 seconds, unchanged |

Recovery success permits RECOVERING, which still commands zero motion. Only
an explicit rearm after the fresh-sample gate permits RUNNING. Exhaustion stops
further attempts and leaves the controller/plant running with zero motion.
Unexpected attach failure invalidates the candidate and is observed by the
supervisor; automatic reconnect never grants motion authority.

The wire protocol is version 2 because boot/command records now carry generation
and endpoint data. JSON event schema remains version 1 with additional event
types. Host deployment uploads all four executables together. The evaluator
continues to accept the prior milestone's saved JSON artifacts.

## Recorded target results

Initial smoke run `m3-crash-first-20261105` passed: braking 5.051 ms, stationary
108.871 ms, recovery 232.295 ms, and no automatic rearm. Subsequent changes added
the blocked-start fixture and handling for a failed replacement connection.

Final-build batch: `recovery-20261105T143304972Z`. Append the case suffix below
to that ID to locate its individual run directory under `artifacts/`.

| Case suffix | Attempts | Brake (ms) | Stationary (ms) | Recovery (ms) | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `-hold` | 1 | 11.153 | 119.961 | 240.725 | FAIL: cycle gaps exceed 40 ms; recovery and stop checks PASS |
| `-rearm` | 1 | 8.220 | 111.370 | 235.050 | PASS, including explicit rearm |
| `-retry-early-rearm` | 3 | 7.294 | 109.630 | 1027.328 | PASS: two failed starts, third succeeds, early rearm rejected |
| `-exhaust-exit` | 3 | 8.291 | 111.849 | unavailable | Expected recovery FAIL; cap, stopped hold, and rearm rejection PASS |
| `-exhaust-hang` | 3 | 7.941 | 110.602 | unavailable | Expected recovery FAIL; readiness timeouts, cap, and stopped hold PASS |

All five runs have complete infrastructure evidence. Four cases meet their
expected outcomes; the batch's `recovery.json` correctly records acceptance
FAIL because the hold case exceeded its cycle budgets. The known failure is
not converted to a pass, removed, or tested against a relaxed threshold.

The hold run recovered at experiment time 5.241 seconds. At 12.108 seconds it
observed a controller gap of **47.541 ms** and a plant gap of **48.217 ms**. The
conveyor was already stopped. The controller re-entered STOP_LATCHED, then
RECOVERING after fresh samples, and did not rearm. These timestamps establish
when the delay occurred; they do not establish its cause. Timing repeatability
on the Windows-hosted VM remains open. No timing thresholds or VM/security
settings were changed in response.

The original stall comparison was also repeated on the new binaries in
`comparison-20261105T143735528Z`:

| Hook | Baseline brake / stationary (ms) | Hardened brake / stationary (ms) | Pair acceptance |
| --- | --- | --- | --- |
| Before receive | 196.924 / 307.118, expected FAIL | 8.634 / 108.920, PASS | PASS |
| After receive | 202.721 / 303.752, expected FAIL | 14.159 / 114.237; stopping PASS, cycle FAIL | FAIL |

The after-receive hardened run observed a **50.067 ms controller cycle gap**
at experiment time 6.913 seconds. This also remains a recorded failure against
the unchanged 40 ms budget. Both comparison pairs verified identical binaries
and configuration except sensor-timeout selection. The comparison batch is
FAIL; stopping behavior alone does not override a cycle-budget violation.

## Failed-start fixtures

`-RestartFailures N` declares that the first N replacements fail before readiness.
The default mode `exit` emits `start_failed` and exits with fixture code 75.
`-RestartFailureMode hang` emits `start_blocked` and waits; the supervisor must
kill that owned candidate after its 250 ms readiness deadline. No fixture is
enabled by default. These are controlled replacements failing to start, not a
claim that arbitrary failures were exhaustively tested.

The failure count is 0 through 3 and is accepted only for the crash scenario.
Unknown modes and invalid values are rejected. Exhaustion is a behavioral
recovery FAIL with complete observations, rather than an infrastructure error.
The same report can therefore show stopping PASS, retry policy PASS, recovery
FAIL, and no automatic rearm PASS.

## Lifecycle and host validation

`lifecycle-20261105T143547330Z` passed all four checks:

1. Reject an overlapping run while the original run continues.
2. Abort a baseline blocked on a deliberately stopped sensor and clean up.
3. Stop the runner itself; its independent watchdog removes the owned process
   group. Host-observed completion was 23,402 ms from launch, including transport
   and polling, against a 23,000 ms guest outer deadline.
4. Abort while replacement startup is blocked. No further attempts occur after
   abort; all registered original and replacement process IDs are absent afterward.

The C17 build passed with warnings treated as errors. **37 Python tests** pass,
covering the earlier evidence cases plus generation registration, expected
missing final records for killed sensors, required final records for live
replacements, wrong channels/old generations, ten-sample validation, explicit
and premature rearm, backoff, observed failure fixtures, recovery deadline,
retry cap, and readiness timeout fixtures. All nine PowerShell scripts parsed.

Read-only re-evaluation of all four saved milestone-2 comparison members
preserved their original verdicts. The actual lifecycle abort, watchdog, and
recovery-abort traces all evaluate INCONCLUSIVE. Their saved evidence was not
rewritten. A final guest inventory found no remaining FaultLab processes.

The VM remains running. Its small data partition has **10,560 KiB free** after
retaining all guest evidence; the fetched host copies remain in `artifacts/`.
Verified export/retention should be implemented before another large batch.
No guest run evidence was deleted to obtain these results.

The evaluator requires authoritative runner/controller/plant records throughout.
A killed sensor generation is allowed to lack a final record only when the
registered PID/generation and runner-observed exit corroborate its death. Its
unflushed terminal tail is not claimed complete. A live replacement requires
readiness, final records, and clean exit. Recovery must correlate registration,
readiness, publication, actual connection, and ten new-generation samples.

## Additional events

The existing event envelope is retained. In `child_exit`, `d` remains the cleanup
flag; the new `sensor_exit` supplies the sensor generation explicitly.

| Event | a | b | c | d |
| --- | --- | --- | --- | --- |
| hook_crash | receive ID | request sequence | 0 | 0 |
| crash_killed | PID | generation | signal | 0 |
| sensor_exit | PID | generation | exit code or negative signal | kill reason |
| restart_scheduled | attempt | generation | backoff ms | due time ns |
| restart_attempt | attempt | generation | PID | readiness deadline ns |
| restart_failed | attempt | generation | exit code or negative signal | kill reason |
| restart_exhausted | attempts used | latest generation | 1 cap / 2 deadline | 0 |
| sensor_endpoint | PID | channel | generation | attempt |
| sensor_connected / sensor_disconnected | PID | channel | generation | 0 |
| sensor_connect_failed | PID | channel | generation | QNX error number |
| sensor_validated | sensor generation | PID | valid sample count | 0 |
| start_failed | fixture exit code | 0 | 0 | 0 |
| start_blocked | 0 | 0 | 0 | 0 |
| endpoint_rejected | PID | channel | generation | command kind |
| armed | arm epoch | initial/user reason | valid sample count | sensor generation |

Kill reasons: 0 spontaneous/fixture exit, 1 deliberate initial crash, 3 readiness
timeout, 4 failed connection. Nanoseconds and payload integers remain decimal
strings. Every producer sequence is scoped to role plus generation.

## Next milestone

Add finite CPU-load workers and measured contention across the configured
vCPUs, preserving actual cycle/deadline failures. The current 40 ms budget's
repeatability needs characterization before freezing the demo environment.
Browser controls/replay, HTML/JUnit exports, generic fixture support, storage
retention, and the full release validation matrix remain later work.
