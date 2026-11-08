# Milestone 5: local browser workbench and portable reports

Implemented November 5, 2026. The local workbench runs actual QNX experiments
through the existing PowerShell/native pipeline and evaluates the same raw
evidence as the CLI. It adds no database, hosted service, runtime package, or
replacement simulator. Native timing contracts and VM settings are unchanged.

**Verification boundary:** real QNX integration through HTTP, host tests, and
frontend calculation/binding checks passed. Browser automation was unavailable:
the in-app browser was not present, and the computer-use inventory returned no
browsers/apps plus an unavailable native pipe. No rendered screenshot or actual
browser interaction test was possible. Visual, responsive, and assistive-device
review must still be completed before declaring the UI release-ready.

## Start and use

1. Start `vmware-qnx800-x86_64` and wait for its QNX shell/startup-complete screen.
2. Open PowerShell and run:

   ```powershell
   cd "$env:USERPROFILE\QNXProjects\FaultLab"
   .\scripts\start-workbench.ps1
   ```

3. Open **http://127.0.0.1:8765** in your browser. Keep PowerShell running.
4. Begin with **Sensor stall · after receive**, **Hardened**, and **Run on QNX**.
   The measured plant moves before the 5-second fault, stops, and stays stopped
   after sensor recovery. The observation lasts 15 seconds; deployment and final
   retrieval add a few seconds. Final verdicts appear only after evidence arrives.
5. Optionally request **rearm** once recovery is recorded. It is an explicit
   request; the controller may reject an early request. The event timeline is
   authoritative about acceptance. The checkbox separately schedules a request
   at 11 seconds. Neither reconnect nor opening a page automatically rearms.
6. Run the **Baseline** version with the same scenario, then choose both runs in
   **Compare runs**. Matching requires identical executable hashes and native
   configuration except profile. The baseline's intentional FAIL stays FAIL.
7. Try **Sensor crash & recovery** or **CPU pressure**. Abort during an experiment
   to test cleanup; its incomplete observation must remain INCONCLUSIVE.
8. Select saved evidence for replay and move the guest-time slider or press
   **Replay**. Downloads include a standalone HTML report, JSON, and JUnit XML.

The default target is `192.168.209.128`. Override it with `-TargetAddress` after
a DHCP change; `-Port`, `-KeyPath`, `-KnownHostsPath`, and `-PythonPath` are also
available. `-NoBuild` skips the startup build when binaries are already current.
The server binds only to `127.0.0.1`; it is not a public/LAN deployment.

Closing the tab leaves the detached guest experiment running. Reload the page
to inspect the active run. Ctrl+C stops the host server; restarting it marks an
unfinished host job **FETCH NEEDED** and offers **Fetch final evidence**. The
guest's 23-second watchdog remains independent. Only one workbench process may
own this project, and only one experiment/fetch may be active through its API.

## What the display means

- **LIVE QNX TELEMETRY:** incremental records received from the guest. It is a
  polled display, not a real-time control interface. The final verdict is withheld.
- **WAITING / delayed / connection lost:** no synthetic movement fills a data gap.
  The visual stays at its last measured position. A stale target connection does
  not prove the guest or its processes stopped.
- **SAVED RUN · REPLAY:** local evidence. Position, velocity, process generations,
  and timeline state come from recorded events. Replay does not contact the guest
  or transmit motion commands. Process exit after observation is shown separately
  from the final measured plant state; cleanup timeline entries are labeled.
- **Contract results:** the shared Python evaluator, with the same PASS / FAIL /
  INCONCLUSIVE meanings and unchanged deadlines. Browser host time never becomes
  a guest timing measurement. Nanosecond subtraction uses JavaScript BigInt.
- **Comparison:** whether two existing stall runs constitute a controlled pair,
  plus their individual measured results. A matching pair is not itself a claim
  that every contract passed.

The nominal cycle chart includes both controller and plant and the 40 ms limit.
It preserves large baseline gaps instead of clipping them. The metrics and
percentiles use saved evaluator results, and missing values remain unmeasured.

## Host/API implementation

`host/workbench.py` uses Python's standard-library threaded HTTP server with
fixed routes. Static assets are `ui/index.html`, `style.css`, `model.js`, and
`app.js`. An OS file lock prevents a second workbench from changing persisted
job state while another instance owns the project.

The existing `run-conveyor.ps1` accepts `-LiveEvidence`. At approximately its
existing 800 ms polling cadence (plus SSH/host overhead), it fetches bounded
line ranges into `live-events.jsonl` and updates `live-status.json`. An incomplete
last line is retried. Those files are display-only. Final SCP retrieval and the
existing evaluator validate authoritative `events.jsonl`, configuration, status,
and transport completeness. `manifest.json` records whether live polling was
enabled. Live polling can affect measured VM timing; it is not a zero-overhead
instrumentation claim.

`web-job.json` persists host job identity, state, selected parameters, and, for
new runs, six workbench source hashes. `workbench.log` retains deployment/retrieval
diagnostics. Unknown requests and overlapping runs are rejected before launch.
The native run lock remains a second guard when the CLI is used separately.

GET routes: `/api/health`, `/api/target`, `/api/scenarios`, `/api/runs`,
`/api/runs/{id}`, `/api/runs/{id}/events?after=N`, `/api/runs/{id}/report`,
`/api/runs/{id}/report.html`, `/api/runs/{id}/junit.xml`, and `/api/compare`.
POST routes: `/api/runs`, and `/api/runs/{id}/abort`, `/rearm`, `/fetch`.

Mutation requests require the loopback Host, same Origin, JSON, and an ephemeral
session token. Requests select allowlisted scenarios/profiles rather than shell
commands or executables. The existing SSH key and strict known-hosts checks stay
outside browser data. Artifact lookup is restricted to validated run IDs under
the project artifact root. There is no upload, arbitrary filesystem, arbitrary
command, or browser-triggered evidence deletion endpoint.

## Portable exports

HTML is self-contained, escaped, and labeled as saved/offline evidence. It includes
checks, measured values/limits, significant events, target identity when present,
statistics, and a reproduction command. Malformed evidence cannot become a
passing export. JUnit maps FAIL to `<failure>` and INCONCLUSIVE to `<error>`;
missing required evidence must not look like a successful CI run.

Export without starting the workbench:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" host\report.py artifacts\<run-id>
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" host\report.py artifacts\<run-id> --format junit
```

The export CLI returns the evaluator's 0 / 1 / 2 code. Original JSON reports are
not rewritten by browsing or export. The API evaluates saved raw data in memory.

## Recorded verification

`artifacts/workbench-20261105T205854Z/report.json` records seven passing integration
checks: overlapping API start rejection, five scenario/control cases, and matched
stall comparison. Every scenario delivered incremental live records, contiguous
final evidence, and downloadable exports. Rearm after completion was rejected.
The client closed its HTTP connection after the baseline launch and reconnected
later while the guest continued its experiment.

| Case / run ID | Native verdict | Brake (ms) | Stationary (ms) | Other measured result |
| --- | --- | ---: | ---: | --- |
| Baseline `web-20261105T205854Z-4bde2de7` | Expected FAIL | 206.072 | 306.371 | Controller gap 3000.432 ms |
| Hardened `web-20261105T205914Z-c9b2e6e1` | PASS | 8.011 | 108.210 | Controller gap 10.992 ms |
| Crash `web-20261105T205933Z-ec855380` | PASS | 8.956 | 111.935 | Recovery 225.766 ms; manual rearm observed |
| CPU `web-20261105T205952Z-bd6cfc8f` | PASS | — | — | Controller/plant maximum 10.815 / 11.314 ms |
| Abort under CPU load `web-20261105T210012Z-b44b75a8` | Expected INCONCLUSIVE | — | — | Explicit abort and cleanup recorded |

The earlier integration attempt `workbench-20261105T205547Z` is retained as FAIL.
Its native runs passed their expected outcomes, but the test hit a transition
assertion. Inspection identified an unsynchronized API mode/report read: a worker
could finish between these reads. The API now takes one lifecycle snapshot under
the host lock. The subsequent complete matrix passed with explicit diagnostics.

After a server restart, fetching the completed hardened run succeeded. The final
abort JUnit export was checked for error entries and zero skipped checks, saved
alongside `final-api-checks.json` in the integration directory. An additional
no-fault API run, `web-20261105T210455Z-0c879441`, passed and recorded six source
hashes. This is a smoke check, not release repeatability approval.

Host coverage totals 68 tests: the 52 prior evaluator/retention tests plus 16 workbench
request validation, missing/corrupt raw data, partial live lines, path/control
rejection, host restart state, overlap handling, matching provenance, escaped
exports, and HTTP Host/Origin/token restrictions. Five Node tests cover precise
timestamp subtraction, measured replay, sensor generations, chart observation
bounds, and unmeasured values. Static checks verify 61 unique HTML IDs and their
bindings; all 12 PowerShell scripts parse. Final startup/HTTP serving and rejection
of a second workbench on a different port were exercised. The owned QA servers
were stopped afterward. Final target inspection found no FaultLab processes and
19,720 KiB free on `/data` (about 19.3 MiB).

## Remaining work

Browser visual and interaction QA remains the immediate gap: desktop/mobile
layout, keyboard navigation, replay controls, charts, downloads, and stale-state
display in an actual browser. No screenshot or browser end-to-end pass is claimed.
Next implement the second small fixture and reusable scenario contracts, then
complete repeatability/soak, broader disconnect/storage faults, trace correlation,
and clean-machine reproduction. Earlier intermittent timing failures remain
retained; the latest passing samples do not erase them or establish worst-case
bounds.
