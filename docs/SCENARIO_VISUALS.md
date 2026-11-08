# Scenario visuals and synchronized fault comparison

Implemented November 7, 2026. Refresh <http://127.0.0.1:8765> with Ctrl+F5.
The server reads changed UI assets directly. The scenario catalog was reloaded
by restarting the workbench while idle for the clarification below.

## Single-parcel journey

The user's subsequent layout request replaces the repeating parcels with one
parcel on the same straight belt and one centered sensor-service symbol. START
and FINISH delimit a fixed 7.5 m reference journey: 15 uninterrupted seconds at
0.5 m/s. Motion uses the recorded displacement from guest time zero. Every
scenario uses the same scale, and the parcel never wraps or jumps to the finish.

Normal and successful CPU-pressure runs travel to the far end. Five-second
faults stop near one-third of the journey. Recovery alone keeps that position;
rearm at 11 seconds resumes travel and normally ends the observation near 60%.
Recorded response milestones now sit below the conveyor beside its controls.
The last frame is labeled Observation complete with the final measured speed.

This changes presentation only. Faults remain guest-time-triggered IPC tests;
the drawn sensor does not create a parcel-crossing event. Very small endpoint
shortfalls from the last received sample remain visible instead of extrapolated.
The initial origin must have bounded start evidence; otherwise travel is shown
as unmeasured. See [playback verification](CONVEYOR_PLAYBACK.md#verification).

## Clarifying the two stall tests

The user's follow-up identified explanatory text, rather than a failed contract.
The main panel incorrectly described the sensor as suspended at every playback
time, including before injection and after recovery. The text now follows the
recorded hook, recovery, and accepted rearm; seeking backward restores the test
plan instead of displaying a future fault.

The choices now read **Stall · request not received** (before `MsgReceive`) and
**Stall · reply withheld** (after receipt, before `MsgReply`). The selector explains
the 5-second injection and 8-second release. The drawn sensor is labeled
**SENSOR SERVICE**. Parcel positions illustrate measured belt travel; they do
not trigger these timed software faults.

The two runs supplied for this follow-up were inspected directly:

| Saved run | Fault to brake | Fault to stationary | Result |
| --- | ---: | ---: | --- |
| `web-20261107T151918Z-4935d9bf` (request not received) | 6.006 ms | 109.654 ms | PASS |
| `web-20261107T151941Z-91fd2ee7` (reply withheld) | 6.881 ms | 106.887 ms | PASS |

Both retain continuous 0.5 m/s measurements before injection and zero speed
after the measured stop, with no raw error events or plant sample gaps over
40 ms. Neither requested rearm. These records support the measured stops;
they do not establish that every live HTTP delivery arrived without delay.

Recorded QNX `ETIMEDOUT` (260) following a recorded stall is described as the
expected request timeout. Other errors keep their error code and are not
classified as expected. Live telemetry loss now has a separate **Display paused**
notice and **LAST RECEIVED SPEED** label without changing plant measurements.

Validation: **61 UI tests and 36 workbench tests passed**, plus the preserved-run
and HTTP checks. Inspection and hashes are in
[`stall-clarity-20261107T200331Z/verification.json`](../artifacts/stall-clarity-20261107T200331Z/verification.json);
UI integration results are in
[`motion-ui-20261107T200409Z/report.json`](../artifacts/motion-ui-20261107T200409Z/report.json).
No new native run was launched. Browser visual verification remains pending.

## Follow-up from the user's screenshots

The screenshots revealed that the original single repeating parcel could stop
almost completely clipped at the viewport edges. The first fix drew four copies
at a fixed 200 px pitch. The subsequent single-parcel journey above supersedes
that fix: the whole parcel remains visible at all measured stop positions.
Native stopping coordinates and scenario timing are unchanged.

The main conveyor panel now shows the current response, request/reply boundary,
and a scenario explanation alongside its motion. “Before/after receive” describes
the sensor's IPC request handling, not the box's position relative to the sensor
symbol. All three sensor faults are scheduled around 5 seconds and apply the
same braking response, so similar stopping distances are expected. Normal and
successful CPU-pressure runs should keep moving throughout observation.

The no-fault attempt `web-20261107T150356Z-8862721e` never started: the native
storage check refused launch with 3,628 KiB free. The old host incorrectly
classified it as a retrieval failure. After a remote absence check, it is now
`NOT_STARTED`; the original log and a copy of its old metadata remain preserved.
With explicit user approval, nine completed raw-evidence duplicates were retired
only after separate Windows archives were hash-verified: **12,259,788 bytes**.
Guest status/configuration, original host evidence/reports, and archives remain.

Workbench launches now require a freshly verified **8 MiB host preflight margin**
before deployment. This uses the existing session margin; the native 4 MiB guard
and all real-time limits remain unchanged. Idle target status shows free space,
and low space disables new launches with an explicit explanation. Failed
preflight creates a `NOT_STARTED` record without a fetch loop. An ambiguous
failure after deployment remains recoverable rather than being dismissed.

Fresh no-fault run **`web-20261107T151607Z-c4dd07ee` passed**, with all checks passing.
Host regression: **134 tests passed**. UI regression: **59 tests passed**, including
whole-parcel visibility at the three screenshot runs' exact stationary positions.
Diagnostics are in [the visibility follow-up](../artifacts/conveyor-visibility-20261107T151341Z/).
The workbench was restarted while idle to load the host fix. Browser interaction
verification still requires a live browser connection or user confirmation.

## What to try

1. Select a saved stall run and press **Replay**, or use **Inspect fault**.
   The latter starts 250 ms before the recorded fault, plays at one-tenth speed,
   and pauses 1 second after the fault. The speed selector and slider remain usable.
2. Compare **Request not received** and **Reply withheld**. The request path
   is held at the SEND boundary in the first; the second records a received
   request and a withheld reply. The sensor has a paused label, dashed outline,
   and inactive beam. The controller response changes only at recorded events.
3. Inspect a saved **Crash & recovery** run. The sensor becomes lost, then shows
   the restart attempt, new PID/generation, readiness, and validation. The
   replacement is visually distinct from releasing the original suspended PID.
4. Replay **CPU pressure**. Worker cards show measured CPU time while the
   conveyor continues to follow its actual positions. Bars use the 5-second
   pressure window as a reference; they are not utilization estimates.
5. Watch **Recovered · awaiting rearm**. Recovery alone does not restart the
   conveyor. A recorded accepted rearm enables the rearmed stage; a rejected
   request remains identified as rejected.
6. Open **Compare runs**, select a matching baseline/hardened stall pair, and
   press **Compare**, then **Play fault window**. Both tracks share relative
   time zero at their own fault request and use the same magnified distance scale.
   Seek or pause to inspect brake/stationary times. Incompatible pairs, live
   pages, and pairs missing final fault/position/end evidence do not enable
   synchronized playback.

A verified example pair, with the same binaries/configuration apart from profile:

- Baseline: `web-20261107T013603Z-3f656828`
- Hardened: `web-20261107T013347Z-8bcad8ae`

Both use stall-after with rearm disabled. Their recorded brake responses are
206.083 ms and 10.402 ms respectively. At +100 ms, the baseline has not recorded
a brake; the hardened plant is braking. The baseline's independent plant lease
eventually applies its brake. These are observations of those saved runs.

## Evidence rules

- The scenario diagram, milestones, sensor labels, and CPU cards follow the
  conveyor's buffered guest time in live mode and its selected time in replay.
  Future records stay hidden. Live telemetry loss holds the shared clock.
- A hook records where the sensor suspended; it is not a kernel trace of every
  request. The diagram does not invent packet movement or kernel thread states.
- Fault, brake, stationary, recovered, and rearmed milestones keep their actual
  event timestamps. Plant lease braking can precede the controller's response.
- Pre-run readiness identifies processes. Post-window cleanup is excluded from
  the scenario, so normal cleanup does not look like another crash.
- Normal and successful CPU-pressure experiments may have identical conveyor
  motion. Worker evidence supplies the visible distinction. Unexpected plant
  braking, abort, missing load completion, and exhausted recovery remain visible.
- Slow playback affects saved views only. QNX schedules, timing limits,
  evaluator outcomes, live polling, and the native programs are unchanged.
- Reduced-motion preference uses discrete measured positions. Comparison travel
  is relative to each run's fault position, not a comparison of absolute origins.

## Verification

Final automated result: **PASS**, saved in
[`motion-ui-20261107T144638Z/report.json`](../artifacts/motion-ui-20261107T144638Z/report.json).
All **56 JavaScript tests**, **nine scenario checks**, **five prior motion cases**,
the matched comparison/pagination check, and **five served asset checks** passed.

Run the checks while the local server is available:

```powershell
& 'C:\Program Files\nodejs\node.exe' .\tests\check-conveyor-motion.cjs
```

This checks the JavaScript models and application controls, nine preserved
conveyor scenarios from the completed qualification, exact native metric
agreement, a compatible comparison and its paginated final event retrieval,
five existing motion cases, and all five HTTP assets. Raw event and original
qualification report hashes must remain unchanged. No new native experiment
is launched. The application tests use a minimal DOM double, not a browser.

Browser visual verification remains pending: both browser discovery and native
Computer Use reported no available connection. Review the scenarios, responsive
layout, and keyboard controls using [BROWSER_CHECKLIST.md](BROWSER_CHECKLIST.md).
