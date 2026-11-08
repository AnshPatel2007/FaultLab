# Browser verification checklist

November 8 status: **13 real-browser saved-evidence checks passed** in isolated
headless Chrome 156.0.8078.79, using Playwright Core 1.64.0. Desktop (1920 px),
narrow (390 px), and half-width desktop (960 px) captures were saved and inspected.
Coverage includes single-parcel replay, before/after IPC boundaries, crash/rearm,
CPU pressure, service filters and downloads, comparison, reduced motion, selected
keyboard controls and the current storage gate. See [Milestone 13](MILESTONE_13.md)
for exact coverage and reproduction. No native experiment was launched.

The table below remains the **human and live-interaction checklist**; its pending
items are not all satisfied by the automated review. Actual 200% browser zoom,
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
[CONVEYOR_PLAYBACK.md](CONVEYOR_PLAYBACK.md) for scope and retained validation.

Open http://127.0.0.1:8765 on the Windows host. Keep the workbench running. During
an automated reliability session, inspect saved runs only; do not launch or
control experiments. Perform the live-control checks after that session finishes.

Record browser/version, viewport, run IDs, and a screenshot for each issue.

| Check | Expected observation | Status |
| --- | --- | --- |
| Initial load | Dashboard opens and looks correct on the user's computer | User-confirmed |
| Smooth conveyor motion | Animation moves smoothly between received measurements | User-confirmed |
| Single-parcel journey | Exactly one parcel and one sensor; START to FINISH uses fixed 7.5 m travel; healthy runs traverse in approximately 15 s, faults hold around one-third, rearm resumes without wrapping | 64 UI tests and nine saved journey checks pass; browser confirmation pending |
| Parcel stays visible at stops | The same whole parcel remains on the belt, including the three screenshot stopping positions | Automated geometry checks pass; updated browser confirmation pending |
| Storage refusal | Low guest space disables launches; confirmed preflight refusal shows NOT STARTED and offers no impossible fetch | Host/UI tests and corrected screenshot attempt verified; browser confirmation pending |
| Conveyor replay | Select a saved conveyor, seek and play/pause; positions interpolate between received samples, stops hold until rearm, and the same parcel resumes from its stopped position; completion marks the final frame without claiming another brake | Automated application checks pass; browser confirmation pending |
| Buffered live motion | After the initial buffer, movement is smooth between polls; caption identifies lag; completion finishes the buffered movement without jumping to the last frame | Pending |
| Lifecycle messages | Preparation and final collection have distinct labels; an active guest with stale telemetry still shows a warning | Follow-up implemented; visual confirmation pending |
| Stall explanations | Request not received / Reply withheld use a future test plan before injection, an observed suspended service at the hook, and recorded recovery/rearm afterward; seeking backward clears future claims | UI state tests pass; visual confirmation pending |
| Display pause versus brake | Delayed live telemetry shows Display paused and LAST RECEIVED SPEED; the measured speed remains intact and the notice clears when fresh display data resumes | UI state tests pass; visual confirmation pending |
| Reduced motion | With the browser/system preference enabled, display discrete recorded positions instead of interpolated motion | Pending |
| Timing chart | Controller and plant are identified; 40 ms budget and units remain legible; a failing sample remains visible | Pending |
| IPC service | Application selector shows iteration controls; saved service shows five case summaries and individual PID/error/duration rows | Pending |
| Service controls | Conveyor rearm, abort, and replay controls are absent from the service view | Pending |
| Case filter | Selecting each service case filters the recorded rows without changing its evaluated verdict | Pending |
| Evidence | HTML, JSON, and JUnit links open/download the selected run and agree on contract results | Pending |
| Comparison | A matching baseline/hardened stall pair is identified; incompatible pairs explain the mismatch; service runs are excluded | Pending |
| Scenario boundaries | Replay before/after stalls; the request path versus reply path is held, and sensor pause/beam indicators agree with guest time | Implemented November 7; visual check pending |
| Crash identity | Inspect fault at one-tenth speed; lost sensor, restart PID/generation, replacement, and validation appear in recorded order | Implemented November 7; visual check pending |
| CPU pressure | Worker cards begin/end at recorded events; measured CPU time updates while successful conveyor motion remains smooth | Implemented November 7; visual check pending |
| Recovery stages | Hold runs remain awaiting rearm; accepted rearm resumes measured motion; seeking backward removes future milestones | Implemented November 7; visual check pending |
| Slow comparison | Play a compatible saved pair; both clocks align at their own fault, use equal distance scales, and show different braking times; pause/seek work | Implemented November 7; visual check pending |
| Long history | Search by run ID, scenario, and service; refresh finds new completed runs | Pending |
| Keyboard | Tab reaches labels, selectors, buttons, downloads, and scrollable tables; focus remains visible | Pending |
| Narrow layout | At about 390 px width, controls remain usable; wide tables scroll inside their panels; page text does not overlap | Pending |
| Zoom | At 200% browser zoom, controls, verdicts, and text remain readable | Pending |
| Live completion | Start one run after automation is idle; collecting changes to final evidence; no stale PASS appears while running | Pending |
| Explicit rearm | In a live crash/stall experiment, rearm requires recovery; recorded events determine acceptance | Pending |
| Abort | Aborting ends the owned native run; incomplete experiment is not a behavioral PASS | Pending |
| Host connection loss | If the workbench stops, controls disable and the last evidence is marked stale; guest deadlines remain independent | Pending |
| Recovery | Restart workbench, select FETCH NEEDED, retrieve evidence, and inspect the final report | Pending |

Do not mark these checks passed from the API alone. A user's report that the page
looks correct is useful confirmation of initial rendering, but does not cover the
entire interaction checklist.

## Service adapter follow-up (Milestone 9)

These checks require an actual browser; API and minimal-DOM tests do not complete them.

- Refresh with Ctrl+F5. Select **IPC request/reply service**, then **Temperature alarm**.
- Confirm the description explains the 80 C threshold and the minimum is 3 iterations.
- Run 3 iterations. Confirm 15 final cases appear with 79, 80 and 81 C inputs and a PASS result.
- Filter to **Normal reply**; verify replies are 0, 1 and 1 respectively.
- Select the saved `adapter-boundary-bug-20261108T020606Z` run. Confirm the title identifies
  the deliberate bug and both 80 C normal/fresh-endpoint replies remain FAIL.
- Open the HTML and JUnit downloads and use the displayed reproduction instructions.
- Switch back to **Conveyor**; confirm the service controls are hidden and do not
  block its form. Check keyboard access and the service tables at a narrow window width.

