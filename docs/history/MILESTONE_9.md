# Milestone 9: application service adapter

Completed on November 7, 2026 (America/Chicago); artifact timestamps below are
November 8 UTC. This milestone makes the existing QNX IPC fault harness reusable
for a small application function and supplies a worked temperature-alarm example.
The [integration tutorial](../SERVICE_INTEGRATION.md) covers setup, implementation,
contracts, evidence and the deliberately defective validation example.

## Working implementation

- A small C callback interface separates application logic from the common QNX
  server wrapper, native fault hooks, scheduling and lifecycle management.
- The original increment service and the temperature alarm are separately
  linked implementations. The alarm is tested below, at and above 80 C.
- Native vector selection and independent host expectations are versioned.
  Input coverage is required; wrong replies remain FAIL. A changed or unknown
  declared contract and missing input evidence stay INCONCLUSIVE.
- The browser and CLI select the implementation. Saved history, measured case
  rows, reproduction commands and offline reports identify the application.
- A separate validation-only implementation contains a real `>` versus `>=`
  threshold bug. It is excluded from the ordinary build and browser selections.
  Its saved evidence is labelled as a deliberate bug and retains its FAIL verdict.
- Wire version 1, raw evidence schema 2, the five IPC cases and their timing
  limits are preserved. New runs declare the application contract and record
  each input; legacy records keep their original fixed 41-to-42 interpretation.
- Deployed binary names stay compatible with the existing locked retention
  helpers. Manifests additionally record the source build filenames. This
  milestone did not delete or retire any guest or host evidence.

## Actual QNX validation

Session: `artifacts/service-adapter-validation-20261108T020606Z/report.json`.
All **11 integration checks passed**, using the installed SDP 8.0.5 toolchain
and QNX 8.0.0 VMware target at `192.168.209.128`.

| Run ID | Cases | Recorded result |
| --- | ---: | --- |
| `adapter-increment-20261108T020606Z` | 5 | PASS; 25 contract checks |
| `adapter-temperature-20261108T020606Z` | 15 | PASS; 73 contract checks |
| `adapter-boundary-bug-20261108T020606Z` | 15 | FAIL as intended; exactly two incorrect-reply checks |
| `web-service-20261108T020617Z-9b5d676c` | 15 | PASS; selected and launched through the dashboard API |

The defective implementation returned 0 for 80 C when the unchanged contract
requires 1. Both `iteration_2/normal_reply/reply` and
`iteration_2/fresh_server_after_crash/reply` failed. Its other 71 checks passed.
The JUnit export contains two failures and zero errors; the HTML report
identifies the intentional defect and reproduces the negative validation.

Across these four runs, the largest observed RPC was **51.615 ms**, below the
unchanged 250 ms upper bound. The timeout cases also met their unchanged 50 ms
lower bound. These are finite VM observations, not worst-case bounds.

The validation re-evaluated **33 earlier service runs** without changing any
saved verdict or report file. It also verified saved negative results through
the API, implementation identity in history, and absence of leftover owned
service processes after the matrix. The target remained connected and eligible
for new runs, with 13,332 KiB free at the final host verification check.

The earlier session `service-adapter-validation-20261108T020434Z` remains
recorded as FAIL: its three native runs and negative-report checks passed, but
the test client's API POST omitted the required Origin header and received
HTTP 403. The client was corrected; the server's existing same-origin checks
were retained. The later complete session above is the final acceptance run.

## Host and frontend checks

QNX compilation uses `-Wall -Wextra -Wpedantic -Werror`. The validation-only
target is built explicitly by `build.ps1 -IncludeTestFixtures`.

The final host suite covers application contract identity and coverage,
independent wrong-reply detection, exports, legacy evidence and the existing
conveyor/workbench/retention paths. Frontend tests cover implementation selection,
minimum input coverage, saved negative labels and recorded inputs alongside the
existing conveyor animation and replay logic. All **144 host tests** and
**68 frontend tests** passed. Final counts and five HTTP asset checks
are recorded in `artifacts/service-adapter-host-verification-20261108/report.json`.

Browser discovery was retried. It returned no browsers or apps and an unavailable
native pipe. Frontend wiring was exercised with a minimal DOM double, not an
actual browser. Visual layout, mouse/keyboard interaction and responsive review
remain pending in the [browser checklist](../BROWSER_CHECKLIST.md).

## Scope and remaining work

This is a function adapter inside a controlled native service, with one fixed-size
unsigned-integer request per fresh process. It does not attach to arbitrary
existing daemons, preserve state between requests, exercise hardware, or prove
correctness for inputs outside the finite vectors. The fresh-endpoint test does
not establish restoration of application state. No safety certification or
worst-case real-time guarantee is claimed.

The next product-validation work is an independent developer following the
tutorial on a clean setup, full browser interaction review, and trace-to-contract
correlation. Submission work still includes the focused demo video and final
repository/reproduction package. These passing checks do not imply a hackathon win.
