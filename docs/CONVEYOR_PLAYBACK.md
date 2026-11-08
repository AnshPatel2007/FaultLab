# Conveyor playback update

November 7 follow-up: [Scenario visuals](SCENARIO_VISUALS.md) adds recorded IPC
boundaries, crash/replacement identity, CPU worker activity, recovery stages,
slow replay, and a synchronized baseline/hardened fault comparison.

Implemented November 6, 2026. The local dashboard now animates received plant
positions between browser polls. Refresh http://127.0.0.1:8765 with Ctrl+F5 to
load the updated scripts; the running host server serves them directly.

## Display behavior

- Live motion uses a two-second playback buffer and `requestAnimationFrame`.
  The caption reports the lag behind received evidence. Transport delay adds
  to the delay from the actual guest; this is not a zero-latency display.
- Only position is interpolated, between adjacent measured positions no more
  than 40 ms apart. Speed, controller state, sensor generation, events, and
  contract results remain measured facts. No future state takes effect early.
- Braking and stationary records supply their exact native positions. Stationary
  motion holds until a recorded rearm/drive change. Generation/epoch changes,
  discontinuities, and sample gaps are not smoothed across.
- If buffered evidence runs out, motion holds. During a running experiment,
  telemetry older than three seconds or a lost host connection holds the view
  and shows a warning. Repeated old samples do not renew freshness. Preparation
  and final evidence collection have separate statuses with a ten-second delay
  warning; an ended guest is not expected to keep sending telemetry. Returning
  to a hidden tab does not advance through a large wall-clock jump.
- Two clipped parcel copies enter and leave the belt at its edges. This is a
  historical implementation, followed by a four-copy visibility fix. The current
  November 7 design uses **one parcel**, a straight belt, and one sensor-service
  symbol. A fixed **7.5 m** reference journey represents 15 uninterrupted seconds
  at 0.5 m/s. Position is measured relative to guest time zero, with a bounded
  interpolation for the origin when necessary. There is no parcel wrapping or
  normalization to each run's final distance. A fault holds the same parcel;
  accepted rearm resumes its measured travel, often ending partway across.
  The belt pattern moves at the same distance scale. Missing start-position
  evidence leaves the journey unmeasured rather than inventing an origin.
- The parcel remains fully visible from START through FINISH. Travel and
  recorded milestones sit beside its controls. The last observation frame is
  explicitly labeled **Observation complete**, with **FINAL MEASURED SPEED**;
  freezing replay does not imply another native brake. A healthy final sample
  may land a fraction of a pixel short of the finish because sampling ends just
  before the observation boundary. It is not extrapolated or snapped forward.
- Saved replay supports the same interpolation, pause and seeking. Live
  completion loads the authoritative final transfer atomically, then finishes
  the remaining buffered movement. Cleanup positions are excluded from motion.
- The browser's reduced-motion preference uses discrete measured positions.
  Event indexing happens per received batch; process/timeline panels update at
  most ten times per second during animation, and chart rebuilds are limited to
  twice per second plus explicit refresh/seek operations.

No QNX code, polling frequency, fault schedule, contract limit, evaluator, or
past evidence was changed. Native timing failures remain failures. The follow-up
fix below changes host run lookup and supplies freshness alongside each event page.

## Verification

Latest single-parcel verification:
[`motion-ui-20261107T202209Z/report.json`](../artifacts/motion-ui-20261107T202209Z/report.json).
All **64 JavaScript tests**, **nine saved scenario journeys**, the three original
screenshot stopping positions, five previous motion cases, comparison/pagination,
and five HTTP assets passed. Healthy/CPU runs finish near the reference endpoint;
stall/crash hold runs remain around one-third; scheduled-rearm runs resume and
finish around 60%. Native evidence and verdicts remain unchanged. No new guest
run was required. Browser visual verification remains pending because the native
Computer Use connection is unavailable.

The automated report is
[`artifacts/motion-ui-20261106T142628Z/report.json`](../artifacts/motion-ui-20261106T142628Z/report.json).

- All 35 Node tests passed, including 18 new motion/application tests and the
  existing conveyor/service tests. Application tests use a minimal DOM double,
  not an actual browser renderer.
- Five preserved QNX runs passed playback checks: normal, stall/hold,
  stall/rearm, crash/rearm, and a failed timing run. Checks cover interpolated
  bounds, exact stationary positions, monotonic travel, end-of-measurement
  limits, and simulated delivery of actual records in one-second batches.
- All five HTTP assets returned 200, `Cache-Control: no-store`, and hashes
  matching local files. Saved JSONL hashes and the original failed reliability
  session report remained unchanged.
- No new native experiment was launched for this UI change.

Reproduce the host checks while the workbench is running:

```powershell
& 'C:\Program Files\nodejs\node.exe' .\tests\check-conveyor-motion.cjs
```

The user confirmed that the motion is smooth, then reported repeated freshness
warnings. Other browser interactions remain pending: Computer Use is unavailable.
Check a saved rearm run for accurate stops and resumption, and a live run for the
corrected phase labels. The complete interaction list remains in
[BROWSER_CHECKLIST.md](BROWSER_CHECKLIST.md).

## Follow-up: recurring freshness warnings

Repeated archive scans inside selected-run API calls took about 964 ms for run
detail and 859 ms for an event page in the observed pre-fix check. The browser
also aged a detail response while subsequently collecting newer event pages.
Finally, preparation and final collection incorrectly used the same stale-data
warning as a running guest.

The host now directly resolves standard run/retained paths and caches discovered
legacy grouped paths, rechecking identity, supported fixture and containment on
each lookup. Original evidence retains precedence over retained duplicates.
Each event response carries its own telemetry age. The browser uses that age
and distinguishes preparation, buffering, running, final collection, and loss
of telemetry. Repeated old measurements still cannot reset freshness.

Validation is recorded in
[`live-telemetry-20261106T190245Z/verification.json`](../artifacts/live-telemetry-20261106T190245Z/verification.json):

- All 118 Python host tests and 40 JavaScript tests passed. Five saved QNX runs
  passed the updated playback checks; all served assets matched local hashes.
- Warm selected-run calls measured roughly 6–10 ms after the fix. Initial reads
  measured about 48–58 ms. These are observations on this host, not timing bounds.
- Native run `web-20261106T190245Z-44230ffa` passed. Captured delivery during the
  running phase remained inside the three-second freshness window; the final
  target snapshot found no FaultLab application processes.
- The pre-fix capture and two low-space preflight stops remain recorded. Eight
  completed runs were archived and SHA-verified before retiring 10,850,100 bytes
  of duplicate guest event/log data. No run was launched by either low-space stop.
- The idle host server was restarted with the fix. Visual confirmation of the
  corrected status messages remains pending; smooth motion is user-confirmed.

Next investigate the previously measured QNX cycle-budget failures. This
display improvement does not satisfy that separate reliability requirement.
