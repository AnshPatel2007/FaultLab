# Timing study: collection mode and repeatability

The November 6, 2026 comparison completed **24 of 24 accepted experiments**.
It did not reproduce the earlier 40 ms cycle-budget failures. This is a passing
diagnostic sample, not completion of Milestone 8's full reliability acceptance.
The original failed session remains unchanged. A subsequent complete 31.22-minute
matrix also passed under recorded mostly idle host conditions; see
[Milestone 8](history/MILESTONE_8.md) for that separate qualification and collector repair.

## Fixed comparison

The user confirmed a mostly idle Windows host for this comparison. The existing
workbench remained running. No browser rendering load was imposed, and no VM,
Windows, native executable, or timing-contract setting was changed by the study.

`host/timing_study.py` ran four rounds of three hardened scenarios: normal motion,
sensor stall after receive with explicit rearm, and CPU pressure. Each scenario
was paired across two modes of the same CLI collector:

- **Final-only:** ordinary status polling and final evidence retrieval.
- **Live-preview:** the same collector with its existing incremental event
  transfers enabled through `-LiveEvidence`.

The pair order alternated across rounds. Each scenario/mode combination therefore
has four attempts, with identical native configuration and binaries. Both modes
still communicate with the guest; this is not a no-SSH comparison. It does not
measure browser rendering overhead or the full workbench launch path.

The fixed contracts were the existing `qnx-vm-v2` limits: 10 ms update period,
2 ms sensor RPC timeout, 40 ms cycle gap, 50 ms fault-to-brake, and 250 ms
fault-to-stationary. Every observation remained 15 seconds, with the existing
independent watchdog. The study verifies those values, collection mode, and all
five executable hashes before accepting an attempt.

## Results

Evidence: `artifacts/timing-study-20261106T192018Z/report.json`, `report.html`,
and `verification.json`.

| Scenario | Collection | Accepted / attempts | Maximum controller gap | Maximum plant gap |
| --- | --- | ---: | ---: | ---: |
| Normal motion | Final-only | 4 / 4 | 12.974 ms | 12.189 ms |
| Normal motion | Live-preview | 4 / 4 | 12.603 ms | 11.915 ms |
| Stall after receive, explicit rearm | Final-only | 4 / 4 | 12.846 ms | 12.165 ms |
| Stall after receive, explicit rearm | Live-preview | 4 / 4 | 12.242 ms | 12.900 ms |
| CPU pressure | Final-only | 4 / 4 | 28.683 ms | 31.319 ms |
| CPU pressure | Live-preview | 4 / 4 | 12.882 ms | 11.950 ms |

All 24 native reports passed, all collectors exited successfully, and every
completed measurement window contained no gap over 40 ms. The largest gaps came
from the final CPU-pressure attempt, `timing-20261106T192018Z-24`; that result
remains included. Four attempts per group cannot establish a performance ranking
or a worst-case bound.

The session took **528.980 seconds (8 minutes 49 seconds)** of wall time. Its
native observation windows totalled **360.127 seconds (6 minutes)**. Deployment,
retrieval, and archival gaps are not native measurement time.

Each completed run was SHA-256 verified and archived before its duplicate guest
event/log files were retired. A separate final audit verified all 24 archives
against their receipts and original host copies: **33,013,916 bytes** across the
four evidence files per run. Every post-run process snapshot was clean. Source
fingerprints stayed unchanged throughout the study, and the original failed
reliability report's hash still matches.

## Interpretation and unresolved work

The data does not show a live-collection-induced contract failure under these
conditions. It also does not establish why the earlier failures occurred.
Historical evidence includes both nearly simultaneous large controller/plant
gaps and controller-only gaps. The study report preserves timestamp neighborhoods
for all 14 unexpected historical runs. Its proximity flag is a diagnostic
heuristic, not proof of host or guest scheduling causation.

The study's native executables matched the original long-session binaries.
At the start of the comparison, two files in that session's recorded source list
differed: `host/reliability.py` added interruption diagnostics, and
`host/workbench.py` included the run-lookup performance fix. The host-use condition
also differed. Consequently, comparing
this study with that earlier session cannot isolate the effect of the lookup
fix, host activity, or collection mode. No timing limit was raised.

After this diagnostic, the ten-case, at-least-30-minute reliability matrix needed
a separate run under recorded conditions. That run has since passed and is kept
alongside the earlier failure, not substituted for it. If failures recur, use
targeted native phase measurements or a bounded trace to distinguish delayed RPC return,
telemetry emission, wakeup, and scheduling before choosing a code change.

Storage preparation was needed before that longer run. The study's final guest
snapshot recorded **12,476 KiB free** and no FaultLab application processes. A read-only audit
found **37,905 KiB** in per-run executable deployments and **1,403 KiB** in run
directories. Existing log retention deliberately leaves those executables in
place. Repeated deployment still consumes space, so the longer session first
required verified archival/reuse of program copies without weakening the
8 MiB session guard or removing the failed evidence. No program copies were deleted
by this study. Subsequent [deployment archival](DEPLOYMENT_RETENTION.md) provided
the required space. At study completion, the dashboard was connected and idle
with no recoverable jobs.

## Reproduce the diagnostic

Keep the workbench running, leave live run/control buttons unused, and record the
actual host-use condition. From the project directory in PowerShell:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" .\host\timing_study.py --rounds 4 --host-condition "Describe actual host use here"
```

The harness checks space and process ownership before each attempt, retains
failures, and stops on operational or provenance problems. The printed directory
contains the complete JSON report and a standalone HTML summary. Target, SSH,
and workbench-port overrides are available through `--help`.

Five new unit tests passed for the paired plan, measurement-window boundaries,
timestamp neighborhoods, retention of failed maxima, and rejection of weakened
contracts or mismatched mode/binaries. These are additional to the prior 118
host tests; they do not replace the actual-target results above.
