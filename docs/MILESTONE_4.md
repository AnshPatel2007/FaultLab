# Milestone 4: CPU pressure, timing diagnostics, and verified retention

Implemented on November 5, 2026 (America/Chicago). Run IDs use UTC. This milestone
adds the third native scenario. The interface remains PowerShell plus saved JSON;
the local browser workbench is next. Release repeatability is still unproven.

## Run it

Start the existing QNX VM and wait for its shell/startup-complete screen:

```powershell
cd "$env:USERPROFILE\QNXProjects\FaultLab"
.\scripts\run-conveyor.ps1 -Hook cpu
.\scripts\compare-cpu.ps1
```

The first command runs one 15-second experiment. The comparison runs unloaded,
loaded, then unloaded again. It verifies matching executable hashes and all
configuration fields except `hook` and `load_workers`. It reports FAIL if any
individual run fails; it never promotes a failed run into a successful comparison.

## CPU workload and bounds

The runner launches one separate worker per online CPU. This implementation
supports 1–4; this VM has two. Workers verify SCHED_FIFO priority 5 and a runmask
containing only their assigned CPU. Affinity failure stops the experiment.
The controller, sensor, and plant retain priorities 40, 30, and 50.

Each worker waits for the same absolute guest-monotonic schedule, performs a
busy arithmetic loop from experiment seconds 5–10, and exits itself. It reads
shutdown commands without blocking and reports cumulative progress every 250 ms.
An independent 23-second worker deadline bounds startup/waiting; the existing
outside-process-group watchdog still bounds the entire experiment. The runner
tracks and reaps every worker on normal completion and abort.

The pressure check requires a unique worker identity on every configured CPU,
verified affinity/priority, complete samples and final records, a clean owned
exit, and at least **2.5 seconds of measured thread CPU time per worker**.
The start/end schedule permits 100 ms at each boundary and requires at least
4.9 seconds of observed duration. These limits were declared before the first
CPU run. Insufficient load is a failed scenario; missing load proof is
inconclusive. Thread CPU time is guest accounting, not host utilization or
proof of 100% CPU saturation.

QNX documents the APIs used to set/read affinity and measure running CPU time:
[ThreadCtl runmasks](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/threadctl.html)
and [clock_gettime CPU clocks](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_gettime.html).
No host or VM scheduling/security settings were changed.

The internal wire version is 3. Deployment uploads runner, sensor, controller,
plant, and load executables together. JSON schema stays at 1 with additive event
types. Old stall/crash evidence remains readable.

## Timing statistics

Each controller/plant report now includes sample count, p50/p95/p99 using nearest
rank, maximum observed gap, and `missed_periods`. The latter is a conservative
gap-based count: sum `max(0, floor(gap / period) - 1)`. It counts whole additional
10 ms periods in a gap; it is not a count of precisely identified scheduler
deadline misses. Empty phases are unmeasured, not zero.

Statistics cover the full observation and nominal 0–5 s, 5–10 s, and 10–15 s
windows. Gaps crossing a boundary have their own `boundary` bucket, preventing
them from being silently attributed to one side. These are guest-monotonic
observations. The original **40 ms** maximum-cycle contract is unchanged.

## Recorded comparison

`cpu-20261105T151103806Z`: all three runs PASS with the same binaries and
configuration except load. The table gives the nominal 5–10 s window:

| Run suffix | Process | p99 (ms) | Maximum (ms) | Additional whole periods |
| --- | --- | ---: | ---: | ---: |
| `-unloaded-before` | Controller | 11.091 | 29.696 | 2 |
| `-unloaded-before` | Plant | 11.372 | 32.140 | 3 |
| `-loaded` | Controller | 10.719 | 23.131 | 1 |
| `-loaded` | Plant | 10.704 | 25.954 | 1 |
| `-unloaded-after` | Controller | 11.355 | 22.405 | 1 |
| `-unloaded-after` | Plant | 11.393 | 15.960 | 0 |

The loaded run stayed moving throughout. CPU 0 recorded 2.979 s CPU time over
4.992 s wall time (59.68%); CPU 1 recorded 2.970 s over 4.999 s (59.40%). Their
busy intervals began 8.663 ms and 0.783 ms after the scheduled start, and ended
0.233 ms and 0.006 ms after the scheduled end.

These three observations do not show that load improves timing. They do not
establish causation, worst-case bounds, or repeatability. The earlier observed
50.1 ms overrun and failed M3 batches remain open evidence. Ten consecutive
accepted cases and a 30-minute soak are still required later.

The initial run, `m4-cpu-first-20261105`, is retained as FAIL. Both CPUs did work
and cycle budgets passed, but the scheduler and recorded experiment start used
separate clock reads, differing by 210 ns. The runner now schedules from the
exact timestamp written in `run_start`; the evaluator's exact schedule check
was preserved. A regression test covers this mismatch.

## Verified evidence retention

Before this work, `/data` had 8,956 KiB free. Thirty-six completed runs were
archived under `artifacts/retained/<run-id>` and their bulky guest copies retired,
reclaiming **44,226,307 bytes** (about 42.2 MiB). All 144 copied files were
rechecked against their recorded SHA-256 hashes after retirement.

```powershell
.\scripts\build.ps1
.\scripts\retain-evidence.ps1          # Preview eligible complete/error runs
.\scripts\retain-evidence.ps1 -Apply   # Verify and retire bulky guest copies
```

The native storage helper acquires the same exclusive lock used by the run
watchdog. It accepts only allowlisted run IDs under the fixed FaultLab run root,
terminal status, regular non-symlink files, and exact acknowledged hashes for
`status.json`, `config.json`, `events.jsonl`, and `runner.log`. Hashing uses the
guest's installed OpenSSL SHA-256 command over open file descriptors, without
shell interpolation.

The host copies files into a separate archive, flushes and hashes them, and
saves a verification receipt before requesting retirement. The helper rehashes
all four files under the lock, writes a receipt, and unlinks only `events.jsonl`
and `runner.log`. Small status/configuration/receipt files remain. Original host
reports, successful and failed traces, and binary deployments are preserved.
A deliberately wrong hash was rejected without changing the guest evidence.

Interrupted retirement can leave both copies, or a receipt with one remaining
guest log. Such runs are not automatically retried. Review the verified receipt
before any later cleanup. Host archives and old deployments have no automatic
quota/expiration yet. The runner checks for at least 4 MiB guest free space before
creating a new experiment; a full disk or incomplete transfer cannot produce PASS.

## Validation and remaining work

The QNX build passes strict C17 warnings as errors. All 52 host tests pass,
including missing worker/clock/schedule/exit evidence, wrong affinity, insufficient
CPU time, early termination, observed overruns with incomplete evidence, exact
schedule timestamps, percentile arithmetic, and corrupted/incomplete archives.
The final evaluator was also checked against the saved three-run comparison;
all verdicts remain PASS without rewriting historical reports.

`lifecycle-20261105T152041879Z` passes all seven target checks: overlap rejection,
abort of a stalled baseline, stopped-runner watchdog cleanup under CPU load,
abort during sensor recovery, abort before load, active-run retention refusal,
and abort during load. The watchdog completed in 23.474 seconds as observed by
the host, with a 23-second guest deadline. Every recorded owned PID was absent
after cleanup. All five aborted/watchdog traces independently evaluate
INCONCLUSIVE, as required; lifecycle success does not turn incomplete experiments
into behavioral passes. All 11 PowerShell scripts parse successfully.

Earlier lifecycle attempts are retained as failed harness runs:
`lifecycle-20261105T151321102Z` sent its recovery abort after full-log parsing
delayed it beyond retry exhaustion; `lifecycle-20261105T151544726Z` exposed
PowerShell/SSH quote stripping in the new filtered poll; and
`lifecycle-20261105T151802269Z` treated the expected retention-refusal stderr as a
PowerShell exception. The harness now polls only readiness/trigger records and
checks the expected guest exit code remotely. Native deadlines were unchanged.

The final shared-runner regressions also passed:

- `comparison-20261105T152347856Z`: the after-receive baseline retains its expected
  FAIL (brake 209.015 ms, stationary 318.716 ms), while the hardened run passes
  (brake 13.989 ms, stationary 116.884 ms). The pair verifies matching binaries
  and configuration except the bounded sensor RPC.
- `m4-regression-crash-20261105`: PASS, with braking at 7.273 ms, stationary at
  112.456 ms, validated sensor recovery at 234.526 ms, no automatic rearm, and
  successful explicit rearm at the scheduled 11 seconds.

The two harness-interrupted traces that had not been fetched were subsequently
hash-verified into `artifacts/retained/`, bringing this milestone's archive total
to 38 runs and 47,055,011 retired guest bytes. Final target inspection found no
remaining FaultLab processes and 31,696 KiB free on `/data` (about 31 MiB).

The next product milestone is the local browser workbench, followed by report
exports and the broader validation matrix. Storage fault injection, host/target
disconnect combinations, trace correlation, and long repeatability are pending.
