# Browser verification checklist

November 13 status: **13 real-browser saved-evidence checks passed** in isolated
headless Chrome 157.0.8103.79, using Playwright Core 1.64.0. Desktop (1920 px),
narrow (390 px), and half-width desktop (960 px) captures were saved and inspected.
Coverage includes single-parcel replay, before/after IPC boundaries, crash/rearm,
CPU pressure, service filters and downloads, comparison, reduced motion, selected
keyboard controls and the current storage gate. See [Milestone 13](history/MILESTONE_13.md)
for reproduction. Latest evidence in the development checkout:
`artifacts/final-browser-audit-20261113-offline/report.json`; it lists exact run IDs,
asset hashes and screenshots. No native experiment was launched. The initial November 13
attempt passed 12 checks but its storage test incorrectly rejected the valid offline-VM
caption; that report is preserved separately. The corrected harness verifies both states.

The table distinguishes automated browser evidence from the remaining human and
live checks. Actual 200% browser zoom,
live rearm/abort/connection recovery and independent-machine testing remain open.
The interactive Computer Use connection is still unavailable, but the isolated
test browser works. HTTP/model tests alone are not visual verification.

Earlier confirmation: the user reported on November 5 that the dashboard opens
and looks correct.

November 6 update: the user confirmed smooth conveyor motion and reported repeated
freshness warnings. The follow-up fixes archive-scan overhead, event-page freshness
and preparation/final-collection status handling. All 118 host tests, 40 Node tests,
five preserved-run checks and one native live capture passed. Visual confirmation
of the corrected warning behavior and the remaining interactions is pending. See
[CONVEYOR_PLAYBACK.md](history/CONVEYOR_PLAYBACK.md) for scope and retained validation.

Open http://127.0.0.1:8765 on the Windows host. Keep the workbench running. During
an automated reliability session, inspect saved runs only; do not launch or
control experiments. Perform the live-control checks after that session finishes.

Record browser/version, viewport, run IDs, and a screenshot for each issue.

| Check | Expected observation | Status |
| --- | --- | --- |
| Initial load | Dashboard opens and looks correct on the user's computer | User-confirmed |
| Smooth conveyor motion | Animation moves smoothly between received measurements | User-confirmed |
| Single-parcel journey | Exactly one parcel and one sensor; START to FINISH uses fixed 7.5 m travel; healthy runs traverse in approximately 15 s, faults hold around one-third, rearm resumes without wrapping | Saved browser checks pass |
| Parcel stays visible at stops | The same whole parcel remains on the belt, including the three screenshot stopping positions | Saved browser checks and inspected captures pass |
| Storage refusal | Low guest space disables launches; confirmed preflight refusal shows NOT STARTED and offers no impossible fetch | Host/PS/native guard tests pass; November 9 browser storage gate and November 13 offline gate pass |
| Conveyor replay | Select a saved conveyor, seek and play/pause; positions interpolate between received samples, stops hold until rearm, and the same parcel resumes from its stopped position; completion marks the final frame without claiming another brake | Saved browser checks pass |
| Buffered live motion | After the initial buffer, movement is smooth between polls; caption identifies lag; completion finishes the buffered movement without jumping to the last frame | Pending |
| Lifecycle messages | Preparation and final collection have distinct labels; an active guest with stale telemetry still shows a warning | Follow-up implemented; visual confirmation pending |
| Stall explanations | Request not received / Reply withheld use a future test plan before injection, an observed suspended service at the hook, and recorded recovery/rearm afterward; seeking backward clears future claims | UI state tests and saved before/after browser checks pass |
| Display pause versus brake | Delayed live telemetry shows Display paused and LAST RECEIVED SPEED; the measured speed remains intact and the notice clears when fresh display data resumes | UI state tests pass; visual confirmation pending |
| Reduced motion | With the browser/system preference enabled, display discrete recorded positions instead of interpolated motion | Browser preference emulation passes |
| Timing chart | Controller and plant are identified; 40 ms budget and units remain legible; a failing sample remains visible | Inspected desktop/narrow captures; mobile labels are small |
| IPC service | Application selector shows iteration controls; saved service shows five case summaries and individual PID/error/duration rows | Saved browser check passes; fresh UI launch pending |
| Service controls | Conveyor rearm/abort controls are absent; the service view offers its own saved-case replay controls | Saved browser check passes |
| Case filter | Selecting each service case filters the recorded rows without changing its evaluated verdict | Saved browser check passes |
| Evidence | HTML, JSON, and JUnit links open/download the selected run and agree on contract results | Saved service browser exports pass |
| Comparison | A matching baseline/hardened stall pair is identified; incompatible pairs explain the mismatch; service runs are excluded | Featured matched pair passes browser check; mismatch logic covered by host/UI tests |
| Scenario boundaries | Replay before/after stalls; the request path versus reply path is held, and sensor pause/beam indicators agree with guest time | Saved browser checks pass |
| Crash identity | Inspect fault at one-tenth speed; lost sensor, restart PID/generation, replacement, and validation appear in recorded order | Saved browser check and captures pass |
| CPU pressure | Worker cards begin/end at recorded events; measured CPU time updates while successful conveyor motion remains smooth | Saved CPU runs replay; the current build passes its CPU scenario (workers at 0.87 to 0.94 of a CPU) |
| Recovery stages | Hold runs remain awaiting rearm; accepted rearm resumes measured motion; seeking backward removes future milestones | Saved browser check passes; live UI rearm pending |
| Slow comparison | Play a compatible saved pair; both clocks align at their own fault, use equal distance scales, and show different braking times; pause/seek work | Matched replay and model tests pass; complete human timing review pending |
| Long history | Search by run ID, scenario, and service; refresh finds new completed runs | Pending |
| Keyboard | Tab reaches labels, selectors, buttons, downloads, and scrollable tables; focus remains visible | Selected browser focus/seek checks pass; full traversal pending |
| Narrow layout | At about 390 px width, controls remain usable; wide tables scroll inside their panels; page text does not overlap | Browser overflow checks and inspected captures pass |
| Zoom | At 200% browser zoom, controls, verdicts, and text remain readable | Pending |
| Live completion | Start one run after automation is idle; collecting changes to final evidence; no stale PASS appears while running | Pending |
| Explicit rearm | In a live crash/stall experiment, rearm requires recovery; recorded events determine acceptance | Pending |
| Abort | Aborting ends the owned native run; incomplete experiment is not a behavioral PASS | Pending |
| Host connection loss | If the workbench stops, controls disable and the last evidence is marked stale; guest deadlines remain independent | Pending |
| Recovery | Restart workbench, select FETCH NEEDED, retrieve evidence, and inspect the final report | Pending |

Do not mark these checks passed from the API alone. A user's report that the page
looks correct is useful confirmation of initial rendering, but does not cover the
entire interaction checklist.

`tests/browser-live.cjs` now provides an opt-in live manual-rearm/abort regression
with retained samples and exports. It is syntax-checked but has not completed a
native run: the VM is offline following a VMware graphics crash. Do not mark its
planned checks passed. See [the final audit](history/FINAL_AUDIT.md).

## Service adapter follow-up (Milestone 9)

These checks require an actual browser; API and minimal-DOM tests do not complete them.

- Refresh with Ctrl+F5. Select **IPC request/reply service**, then **Temperature alarm**.
- Confirm the description explains the 80 C threshold and the minimum is 4 iterations.
- Run 4 iterations. Confirm 20 final cases appear with 79, 80, 81 and 151 C inputs and a PASS result.
- Filter to **Normal reply**; verify replies are 0, 1 and 1 for the first three inputs, and ERANGE for 151 C.
- Select the saved `adapter-boundary-bug-20261108T020606Z` run. Confirm the title identifies
  the deliberate bug and both 80 C normal/fresh-endpoint replies remain FAIL.
- Open the HTML and JUnit downloads and use the displayed reproduction instructions.
- Switch back to **Conveyor**; confirm the service controls are hidden and do not
  block its form. Check keyboard access and the service tables at a narrow window width.

