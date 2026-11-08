# Milestone 7: both native fixtures in the workbench

Implemented November 5, 2026 (America/Chicago; run IDs use November 6 UTC).

The local workbench now runs and inspects both the conveyor and the native IPC
service. Application-specific views share history, authoritative evaluation,
HTML/JSON/JUnit downloads, and persisted host jobs. Native binaries, timing
contracts, QNX scheduling priorities, and VM settings are unchanged.

## Start and use

1. Start `vmware-qnx800-x86_64` and wait for its QNX shell.
2. Open PowerShell:

   ```powershell
   cd "$env:USERPROFILE\QNXProjects\FaultLab"
   .\scripts\start-workbench.ps1
   ```

3. Open **http://127.0.0.1:8765**. Keep PowerShell running.
4. In **Application**, choose **IPC request/reply service**. Start with five
   iterations, which runs 25 actual QNX cases, then select **Run on QNX**.
5. The view first says **COLLECTING**. After final retrieval, inspect the five
   case summaries, minimum/median/maximum RPC durations, individual service
   PIDs, reply/error values, observed exits, and evaluated contract results.
6. Use the case selector to focus on a particular IPC failure. The case table
   and full contract table scroll independently. The timeline lists recorded
   completion times relative to the first measured call.
7. Download HTML, JSON, or JUnit, or select a saved service run from history.
   Saved evidence works while the VM is offline. Searching history for `service`
   finds service runs; IDs and conveyor scenario/profile terms also work.
8. Choose **Conveyor** to use the existing simulation, live telemetry, replay,
   explicit rearm/abort, and matched baseline/hardened stall comparison.

The configured target defaults to `192.168.209.128`; the startup script still
accepts `-TargetAddress` if DHCP changes it. `-NoBuild` is available when native
binaries are current. Ctrl+C stops the host workbench.

## What the service view means

Each iteration contains normal reply, SEND-blocked timeout, REPLY-blocked
timeout, server crash, and a fresh endpoint. Each case launches its own service
process. The protocol diagram explains the request/reply path; it does not
animate or invent live target activity.

Service measurements are displayed after collection, with a final verdict from
the same raw-evidence evaluator used by the CLI. An in-progress service job does
not advertise live case telemetry or a final PASS. Missing measurements show as
unmeasured. The configured 50 ms timeout floor and 250 ms upper bound remain
distinct from the conveyor's timing contracts.

Per-case and grouped verdicts come from evaluated checks, not native PASS labels.
Incomplete evidence cannot become a passing row. An observed failing check stays
visible even when the overall run is INCONCLUSIVE. The supervisor field reports
cleanup confirmation, watchdog expiration, or incomplete/unmeasured evidence.

Service runs have no conveyor rearm or motion controls. The browser accepts 1
through 20 iterations: up to 100 cases, with an independent native outer deadline
of at most 42 seconds. The default five iterations have a 12-second outer guard;
normal measured execution is much shorter. The separate CLI retains its 1 to
100 iteration range. Deployment and retrieval add host time outside guest RPC
measurements.

Closing the page leaves the host job running. Reopening it shows the active run
or saved result. If the host workbench restarts, unfinished job metadata becomes
**FETCH NEEDED**. Select that run and use **Fetch final evidence**. Fetch selects
the correct fixture's script and does not relaunch the native experiment.
Incomplete transfer remains recoverable; a fully retrieved native watchdog
failure remains a final INCONCLUSIVE result.

## Integration boundaries

- `/api/fixtures` exposes both application types. The existing conveyor scenario
  catalog remains available through `/api/scenarios`.
- `POST /api/runs` accepts either the existing conveyor request, optionally with
  `fixture: "conveyor"`, or `{ "fixture": "ipc-service-v1", "iterations": 5 }`.
  Unknown fields, invalid counts, and conveyor controls on service requests are
  rejected before launching a process.
- Both fixtures share the host active-run slot and the existing native target
  lock. Outstanding recoverable jobs must be fetched before another launch.
- The service adapter launches `run-service.ps1 -WorkbenchOwned`; conveyor
  execution retains its existing script and live telemetry path. A precreated
  workbench directory is accepted only when it contains the expected metadata
  and log files, preserving run-ID overwrite protection.
- Event responses contain their own fixture and lifecycle mode. The UI discards
  a stale page and reloads from cursor zero when an experiment completes between
  requests. Explicit fetch also invalidates pending display requests.
- Service display records receive a separate cursor in a copied object; raw
  `events.jsonl` stays byte-for-byte unchanged. Malformed display measurements
  are withheld, while the evaluator still reads the original evidence.
- Native-service evidence is excluded from conveyor comparisons by both the UI
  and API. Its process records never enter the conveyor motion renderer.
- Loopback binding, same-origin/token validation, fixed routes, strict SSH host
  verification, and source/binary provenance remain in place. No new dependency,
  cloud service, upload, publication, or global setting was introduced.

## Recorded verification

`artifacts/workbench-service-20261106T030346Z/report.json` records **11 passing
integration checks** against the actual QNX VM. These cover fixture discovery,
request bounds, two service matrices, their raw/HTML/JUnit exports, comparison
rejection, host restart and fetch recovery, preserved incomplete evidence, a
conveyor regression, and mixed history with an idle final state.

| Run | Result | Observed cases |
| --- | --- | ---: |
| `web-service-20261106T030347Z-5be5f777` | PASS | 25 |
| `web-service-20261106T030355Z-f59ee4fd` | PASS | 100 |
| `web-service-20261106T030405Z-1a24c3d2` | PASS after host restart and fetch | 100 |
| `web-20261106T030417Z-6ffcb7c9` | Hardened conveyor PASS | 15-second observation |

All 225 service cases in the passing batch also passed the frontend projection
checks using their actual raw data and evaluated reports. The conveyor regression
measured braking in 10.271 ms, stationary state in 110.475 ms, and maximum
controller/plant gaps of 30.538 / 31.348 ms, within unchanged contracts. These
samples do not establish longer-run repeatability or worst-case bounds.

The first integration attempt, `workbench-service-20261106T030051Z`, is retained
as FAIL. Its test compared separate detail/event responses across completion and
assumed both represented the same instant. Event responses now include an atomic
lifecycle mode, the UI handles that transition, and the full follow-up matrix
passed. Original native evidence and the failed integration report were kept.

Final checks passed **99 Python tests** and **17 Node tests**, covering both
fixtures, request validation, fixture routing, cached display identity, missing
or corrupt evidence, exports, restart/fetch recovery, and timestamp precision.
HTML structure/binding checks found 80 unique IDs and valid nesting; JavaScript
syntax checks and all 11 launch-script parse checks passed. The integration's
raw-download check confirmed the display cursor never modifies original records.

The owned QA servers were stopped. Final QNX inspection found no FaultLab
processes and 15,276 KiB free on `/data`.

## Verification still outstanding

Subsequent work is recorded in [Milestone 8](MILESTONE_8.md): the user confirmed
initial dashboard rendering, repeated-run validation exposed intermittent timing
violations, and storage startup guards plus collector-loss recovery were tested.
The limitations below describe the state at this milestone's original completion.

Browser discovery returned no browser and an unavailable native Computer Use
pipe. Therefore actual rendering, clicks, keyboard navigation, and responsive
layout remain unverified. API/native integration, frontend calculations, and
HTML structure checks do not substitute for that browser review.

Next complete browser review, the planned conveyor repeatability matrix and
30-minute soak with verified evidence retention, trace/application correlation,
broader disconnect/storage faults, and clean-machine reproduction.
