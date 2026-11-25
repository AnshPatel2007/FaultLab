# Milestone 8: repeatability and operational boundaries

Validation performed November 5-6, 2026 (America/Chicago; artifact timestamps are
UTC, so the latest session directory is dated November 7). The latest full
repeatability session is **COMPLETE / PASS under the recorded mostly idle host
condition**: 90 experiments across 31.22 minutes, with all expected outcomes.
Earlier failed and interrupted sessions remain unchanged. The cause of earlier
timing failures under different host conditions is still unisolated.

## Scope and implementation

`host/reliability.py` drives the existing loopback API through ten fixed cases:
normal motion; before/after receive stalls with hold; before/after stalls with
explicit rearm; crash with hold; crash with explicit rearm; CPU pressure;
deliberately defective baseline; and 20 iterations of the IPC service (100 cases).

The default session runs for at least 30 wall-clock minutes and three full matrix
cycles. It completes the current cycle before stopping, with a hard 120-run cap.
Each conveyor experiment remains bounded to its existing 15-second observation;
the independent native watchdogs and all production contracts are unchanged.
This is a repeated-run session with deployment and retrieval gaps, **not one
process running continuously for 30 minutes**. The report records wall duration
and the sum of actual native measurement windows separately.

The acceptance rule is fixed before execution. All ordinary cases require an
evaluated PASS with complete evidence. The baseline requires complete evidence
and exactly three known FAIL checks: controller cycle budget, fault-to-brake,
and fault-to-stationary. An additional baseline failure is unexpected. Timing
failures are recorded and the matrix continues; connection, ownership, storage,
or retrieval problems interrupt the session instead of inventing a result.
Failures are never retried away or excluded from aggregates.

Before every run and after every archive, target snapshots record disk space
and check that no FaultLab application processes remain. A new run is refused
below 8 MiB free, providing margin above the native 4 MiB guard. Each completed
run is archived by the existing SHA-256 retention protocol before its duplicate
guest event/log files are retired. Original host evidence, reports, failed runs,
guest receipts, and deployed binaries remain. Source/binary hashes are checked
again at the end of the session.

`host/reliability_report.py` exports a standalone HTML report. It shows raw
verdicts separately from expected-outcome acceptance, includes maxima from failed
attempts, and never labels an unfinished session as a final PASS.

## Run it

Start the QNX VM and leave the workbench running in its own terminal. Do not
submit other runs or controls during the reliability session. Then, from the
project directory in a second PowerShell:

```powershell
.\scripts\retain-evidence.ps1 -Apply
.\scripts\run-reliability.ps1 -Minutes 30 -MinimumCycles 3
```

The first command archives eligible existing evidence. The session archives each
new run itself. A shorter diagnostic matrix is available with `-Minutes 0
-MinimumCycles 1`; that does not count as the 30-minute session.

After completion, use the printed session directory:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" .\host\reliability_report.py .\artifacts\reliability-<timestamp>
```

Open the generated `report.html` locally. `report.json` remains the complete
machine-readable record. An interrupted session is retained as INTERRUPTED/FAIL;
any unfinished workbench job must be fetched before another session can start.
Closing the harness does not cancel the native experiment's bounded watchdog.

## Boundary checks

Once the long session and all workbench jobs are idle:

```powershell
.\tests\target-boundaries.ps1
```

This builds a separate test-only shared library and uses scoped `LD_PRELOAD`
invocations to inject a 3 MiB `statvfs` result or an `EIO` result into each native
fixture's startup check. It verifies exit code, an explicit injection marker,
the guard diagnostic, absence of a launched experiment, and clean processes.
It does **not** fill the disk or validate physical ENOSPC during an active run.
QNX documents runtime preloading in its [linker environment variables](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/devel_Linker_envars.html)
and [symbol resolution](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/dll_SYMBOLNAME.html).

The collector-loss check starts its own live host collector, confirms the native
run is active, terminates only that owned host process, and verifies the same
guest runner continues and completes. A new fetch must recover complete evidence.
The recovered behavioral verdict is retained independently of recovery acceptance.
This does not simulate VM power loss, an offline network adapter, or filesystem
corruption. It does not stop the user's workbench server.

## Recorded results

Long session: `artifacts/reliability-20261106T033704Z/report.json` and `report.html`.
It ran for **1,904.846 seconds (31.75 minutes)** and completed **87 experiments**,
including eight full cycles and seven cases of the ninth. The sum of actual
native measurement windows was **1,204.294 seconds (20.07 minutes)**. Of those
experiments, **73 matched expectations and 14 did not**. All 800 IPC cases passed.

The next launch received HTTP 409. A separate workbench experiment,
`web-20261106T040849Z-ec5e4bd4`, was created 60 ms before the harness stopped and
finished afterward. This is consistent with the single-run ownership guard;
the original HTTP error body was not captured. The original report remains
INTERRUPTED/FAIL. `interruption-diagnosis.json` records the timestamps, and
`post-session-provenance.json` confirms every recorded source/binary hash still
matched before the later diagnostics change.

The harness now preserves the server's error body and journals the unstarted
case before requesting a launch. It does not retry rejected or ambiguous launches
automatically. `tests/target-reliability-followup.py` can finish an unambiguous
partial cycle in a separate record while keeping the original report unchanged.

Follow-up: `artifacts/reliability-followup-20261106T135952Z/report.json`. The three
remaining cases completed in **56.600 seconds**, with **32.318 seconds** of native
measurement windows. CPU pressure passed, the baseline produced its exact
expected failures, and all 100 additional IPC cases passed. The follow-up records
the original report's hash and the diagnostics-only harness change; production
sources and native binaries were unchanged. The intervening gap is not test time.

Across both records there are **90 experiments, 76 matched expectations, 14
unexpected outcomes, and 900 passing IPC cases**. The following counts include
every attempt, including the separate follow-up; they are not one uninterrupted
session:

| Scenario | Matched expectations / attempts |
| --- | ---: |
| No-fault control | 9 / 9 |
| Stall before receive, hold | 7 / 9 |
| Stall after receive, hold | 6 / 9 |
| Stall before receive, explicit rearm | 6 / 9 |
| Stall after receive, explicit rearm | 7 / 9 |
| Crash, hold | 9 / 9 |
| Crash, explicit rearm | 8 / 9 |
| CPU pressure | 7 / 9 |
| Defective baseline | 8 / 9 |
| IPC service, 100 cases per experiment | 9 / 9 |

Thirteen hardened conveyor experiments missed acceptance; one baseline was
inconclusive because additional timing problems invalidated its preconditions.
The eight accepted baseline experiments still have raw FAIL verdicts, as required.
The worst observed hardened controller/plant gaps were **52.556 / 51.647 ms**
against unchanged 40 ms budgets. These are observed maxima, not worst-case bounds.
The desktop was used for development during testing; these results do not isolate
the cause of scheduling variability or the effect of live telemetry overhead.

Before starting, 46 completed runs were archived and verified, retiring
37,595,030 bytes of duplicate guest logs. The initial native binaries and timing
contracts were preserved.

The first cycle exposed intermittent conveyor timing failures. In
`web-20261106T033729Z-e4838b86`, controller/plant gaps reached 50.022 / 42.138 ms
against the unchanged 40 ms limits. The controller latched stopped before the
planned fault. This makes later fault-response timing inconclusive, despite
complete evidence. The raw per-contract failures remain visible. A subsequent
cycle passing the same cases does not erase that result or establish causation.

All 90 session/follow-up archives were verified, totaling **111,084,909 bytes**
across the four retained evidence files per run. Every post-run process snapshot
was clean. Neither passing follow-ups nor archiving removed the failed evidence.

`artifacts/boundaries-20261106T140135Z/report.json` records **eight passing checks**:
four native storage API injections, confirmation that the disk was not filled,
survival after collector termination, independent guest completion, and successful
final evidence retrieval. Run `collector-loss-20261106T140135Z` retained the same
guest runner PID across loss of its host collector and independently evaluated
PASS after fetching. Final native inspection found no FaultLab application
processes and 17,708 KiB free on `/data`. The user's workbench remains running.

Host validation passed 112 tests after the diagnostics change; the final HTML
status change passed all four report tests, bringing the covered suite to 113.
All 15 PowerShell scripts parsed. The first attempt to capture the host test log
was interrupted because PowerShell treated unittest's normal stderr stream as an
error; the full run used subprocess log capture and passed. Both logs remain.

## Controlled timing follow-up

The separate [timing collection study](../TIMING_STUDY.md) completed 24 of 24
accepted experiments on a user-confirmed mostly idle host. Four rounds paired
normal motion, a stall after receive with explicit rearm, and CPU pressure across
final-only and live-preview CLI collection. The source hashes stayed fixed,
native binaries matched the original session, and all timing limits remained
unchanged. Maximum controller/plant gaps were **28.683 / 31.319 ms**, both in the
last final-only CPU-pressure run. All 24 archives were independently verified.

This 8-minute-49-second diagnostic has six minutes of native observation and
does not complete the full ten-case repeatability qualification. It establishes
no cause for the earlier failures. Host use and the workbench lookup code differ
from the original session. That session's report and all failed evidence remain
unchanged. At that point, full repeatability acceptance was still unresolved/FAIL;
the later full qualification is recorded below.

The guest had 12,476 KiB free after the study. Per-run program deployments occupied
37,905 KiB, despite event/log retention. Verified archival or reuse of those
program copies was needed before another long session; the free-space guards
remained in force. No deployment files were deleted by the study. The subsequent
verified executable archival step resolved that space prerequisite.

## Verified executable archival

The storage helper now supports separate inspection and retirement of completed
deployments. It holds the existing cross-fixture lock, requires terminal status
and a raw-evidence retention receipt, accepts only exact regular-file executable
sets, verifies every SHA-256 acknowledgement before deleting any file, and leaves
a guest receipt. Host archives must match both the guest inventory and original
run manifest. Failed runs receive the same preservation checks as passing runs.

Two batches archived **140 deployments / 27,709,624 executable bytes**:
`artifacts/deployment-retention-20261106T195530Z` and
`artifacts/deployment-retention-20261107T013203Z`. Each executable remains under
`artifacts/retained-deployments/<run-id>/`, alongside its host receipt. Raw event
archives and historical reports were not removed. This is explicit archival,
not an automatic expiration policy. See [deployment retention](../DEPLOYMENT_RETENTION.md).

The helper build changed only `faultlab_storage`; all seven measured application
executables retained their prior hashes. Native refusal checks verified an
incorrect final hash leaves the whole conveyor or service deployment untouched,
and a path-traversal ID is rejected. Three new host tests cover exact file sets,
corrupt/missing archives, and mismatched manifests.

## Collector interruption and repair

`artifacts/reliability-20261106T195806Z/report.json` remains **INTERRUPTED/FAIL**
after 324.309 seconds. Sixteen experiments matched expectations before the
seventeenth collector stopped. Its log records a Windows `Move-Item` failure
while replacing `live-status.json`; the precise holder of that file was not
captured. This was a host collection failure, not a measured native timing failure.

The same run, `web-20261106T200325Z-508405eb`, was fetched later without relaunching
the experiment. It evaluated PASS and was archived. `recovery.json` preserves
the original failed report's hash, recovered verdict, and collector change.
The recovery gap is not qualification time, and the failed report was not rewritten.

`scripts/common.ps1` now publishes the complete preview with bounded replacement
attempts. If local file access still prevents publication, the collector keeps
the previous preview and continues toward authoritative final retrieval. Final
SCP, evidence evaluation, and incomplete-evidence rules are unchanged. The shared
script is now included in the reliability harness's source fingerprints.
The implementation uses [.NET File.Replace](https://learn.microsoft.com/en-us/dotnet/api/system.io.file.replace)
with PowerShell's explicit null-string value for the optional backup path.

`tests/live-status-publication.ps1` passed five checks: initial publication,
replacement, bounded refusal while a reader holds the destination, successful
publication after reader release, and preservation of the published preview
while the temporary file is locked. Evidence is in
`artifacts/live-status-publication-20261107T013053053Z/report.json`.

## Fresh full qualification

`artifacts/reliability-20261107T013301Z/report.json`, `report.html`,
`session-context.json`, and `verification.json` record a separate complete run.
It used the original ten-case matrix and acceptance rules, fixed native binaries,
and unchanged timing contracts. The user confirmed mostly idle host use and later
requested continuation. No browser rendering load was imposed, and no VM or
Windows scheduling setting was changed.

The session completed **nine full cycles / 90 experiments in 1,872.986 seconds
(31.22 minutes)**. Actual native measurement windows totalled **1,236.825 seconds
(20.61 minutes)**. Each of the ten scenarios matched expectations in **9 of 9**
attempts: **72 hardened conveyor PASS reports, nine baseline FAIL reports with
exactly the expected three failures, and nine IPC service PASS reports covering
900 individual cases**. There were no unexpected outcomes or collection interruptions.

| Hardened measurement | Observed maximum | Existing limit |
| --- | ---: | ---: |
| Controller cycle gap | 32.812 ms | 40 ms |
| Plant cycle gap | 33.183 ms | 40 ms |
| Fault to braking | 14.959 ms | 50 ms |
| Fault to stationary | 119.386 ms | 250 ms |
| Sensor recovery | 251.050 ms | 2,000 ms |

The final audit verified all 90 raw archives against receipts and original host
copies: **111,459,000 bytes**. It also reverified all 140 executable archives,
run configurations, report hashes, source/binary fingerprints, cycle ordering,
and the unchanged hashes of both earlier failed session reports. No preview
contention warnings occurred during this full session; the separate locked-file
test establishes that failure-path behavior.

Every recorded post-run process check was clean. The session ended with no
FaultLab application processes and **17,920 KiB free** on the guest. A subsequent
verification probe briefly observed workbench activity after qualification ended;
it was not taken over or counted as part of the session. The later dashboard
health check was idle with no recoverable jobs. All **126 host regression tests**
passed after completion; their log is retained with the report.
All 16 PowerShell scripts parsed successfully, and the exported HTML labels
were checked for both the passing session and the interrupted failed session.

This establishes a passing finite repeatability session under the recorded host
condition. It does not explain the older timing violations, establish timing under
ordinary concurrent desktop load, or prove a worst-case real-time bound. The
Windows collector repair addresses the separately observed publication failure.

## Browser verification and remaining limits

Both browser discovery and the Windows Computer Use API reported an unavailable
native pipe. The user confirmed that the dashboard opens and looks correct on
their computer. Clicking through the full workflow, keyboard navigation, and
responsive layout remain unverified. See [the browser checklist](../BROWSER_CHECKLIST.md).
No API-only result substitutes for those remaining checks.

The full matrix now passes under the recorded mostly idle host condition.
Full browser review and bounded trace-to-contract correlation are the next
validation steps. If timing violations recur, targeted native phase measurements
or trace evidence are needed before attributing a cause or changing a limit.

Trace-to-contract correlation, actual mid-run storage exhaustion, physical
network/VM failure combinations, and clean-machine reproduction remain separate
work. No result here establishes a worst-case timing guarantee or a hackathon win.
