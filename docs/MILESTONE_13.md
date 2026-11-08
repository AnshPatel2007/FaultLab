# Milestone 13: real-browser rehearsal

November 8, 2026. Creator: Ansh Patel, solo entry.

## Result and scope

All **13 automated browser checks passed** in Chrome 156.0.8078.79, with
Playwright Core 1.64.0 and the existing local workbench. This used an isolated
headless browser and real saved QNX evidence. It did not alter the user's open
browser, launch experiments, delete guest files, or publish anything.

Thirteen screenshots and HTML/JSON/JUnit downloads are preserved under
`artifacts/browser-review-20261108/final/`, with `report.json` recording the
checks, run IDs, source hashes, browser version, viewport and remaining items.
The desktop, narrow, comparison, CPU, normal, stopped and kernel-report captures
were inspected for readability. The browser reported no page or console errors.

The UI change fixes stray question marks in two conveyor captions and uses
consistent unmeasured placeholders. No native process, contract, measurement,
motion logic or CSS layout changed. All **70 existing frontend tests passed**
after the HTML change. The earlier 175 host-test pass remains recorded in
Milestone 12; it was not rerun for this display-only change.

## What the browser exercised

- A healthy run moves one parcel through the fixed 7.5 m reference journey.
  The final frame retains its measured 0.50 m/s; completion does not invent a brake.
- Replay advances, pauses, and responds to keyboard seeking. Before/after stalls
  hold the measured parcel position while highlighting the corresponding request
  or reply path. Seeking backward removes the future fault/recovery state.
- Crash recovery keeps the parcel stationary with generation 2 until recorded
  rearm. CPU pressure activates worker cards while its passing conveyor keeps moving.
- The temperature defect retains exactly two failed reply checks. Each case
  filter shows three iterations, and HTML/JSON/JUnit downloads succeed.
- The matching comparison preserves baseline FAIL and hardened PASS, with the
  historical 206.1 ms and 10.4 ms braking values. Slow comparison play/pause works;
  incompatible selection explains the mismatch. Diagnostic/service runs are excluded.
- The kernel pages open and identify SEND versus REPLY blocking and diagnostic scope.
- At 390 px, page content stays within the viewport and service tables scroll
  within their panels. At 960 px, desktop content reflows without page overflow.
  This half-width check is **not** a claim that actual 200% browser zoom was tested.
- Reduced-motion preference selects recorded positions. Tab navigation reaches
  checked form/replay controls and exposes the 3 px focus outline.
- The low-storage launch gate stays disabled. All browser POST requests are
  intercepted and refused by the test harness. The workbench stays idle.
- Served UI files match the recorded checkout hashes, so the browser check does
  not accidentally validate stale files from a different server directory.

The eight pinned demo runs in `demo-catalog.json` were used, plus CPU run
`web-20261107T152911Z-86a1bcf1`. The original evidence was not changed.

## Repeat the automated review

`tests/browser-review.cjs` is optional development tooling, outside the regular
dependency-free host/UI test suites. It requires an already installed Playwright
Core module, Chrome, a running local workbench, the eight catalogued evidence runs
and a completed CPU-pressure PASS run. A source-only checkout without these
historical records cannot repeat this particular saved-evidence rehearsal.

Example from the project root, with paths adjusted to your installed tools:

```powershell
node tests/browser-review.cjs `
  --playwright C:\Tools\faultlab-browser\node_modules\playwright-core `
  --browser 'C:\Program Files\Google\Chrome\Application\chrome.exe' `
  --output artifacts\browser-review-new
```

The output directory must be new. The tool accepts only a loopback HTTP origin,
requires the dashboard to be idle, and closes its own browser. It adds no runtime
npm requirement to FaultLab. Its checks do not claim native timing qualification.

Two earlier harness attempts are retained as `baseline/` and `verified/`. They
exposed an incorrect expected history state and comparison-message/wait assumptions
in the new browser test. Those assumptions were corrected against the actual API
and UI. The final run passes; those harness failures were not native QNX failures.

## Recording readiness

A **56.04-second, 1920×1080 silent rehearsal** was captured from the functioning
dashboard: normal travel, matched comparison, crash/rearm and the deliberate
temperature defect. Open
`artifacts/browser-review-20261108/rehearsal/WATCH.html`. The exported WebM and
its SHA-256, run IDs and scene offsets are recorded in `capture.json`. This is
saved-evidence screen capture; the app's replay and slow-playback labels remain
visible. It is a review aid, not the finished submission video.

The interactive Windows Computer Use pipe remains unavailable. The isolated
browser provides a workable saved-evidence rehearsal path, but it does not finish
the full human checklist. Actual live controls, host-connection recovery and
200% browser zoom still need their own browser review.

The QNX target reported **6.89 MiB free**, below the 8 MiB launch threshold,
during this review. The dashboard correctly prevents a new run. The fresh live
shot cannot proceed until sufficient space is available. No storage threshold
was relaxed and no cleanup was performed in this milestone.

The fresh live segment, Ansh's narration, exported-video review, independent-machine
reproduction and public repository/video/submission remain outstanding.
