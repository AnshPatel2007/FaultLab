# FaultLab: 2 minute 45 second demonstration

Creator: **Ansh Patel**. Solo entry. Working title: **FaultLab for QNX**.

Message: **Make service failures repeatable, then measure whether recovery meets the contract.**

The video is not recorded yet. This is the recording script, with a 15-second
margin below three minutes. Show the functioning product throughout; no synthetic
footage or animated substitutes for QNX evidence are needed.

## Prepare the desktop

1. Boot the QNX VM and wait for SSH. Start the workbench with
   `scripts/start-workbench.ps1`; open `http://127.0.0.1:8765` and refresh Ctrl+F5.
2. Check the target is connected, there is no active/recoverable job, and the
   storage gate permits a run. Keep the computer otherwise idle. Do not start
   another capture or test batch while filming.
3. Use a 1920 by 1080 capture if available. Select the run first, then press
   **F** (or **Focus view** in the header) to hide the sidebar and enlarge the
   conveyor, metrics and comparison for video; press F again to pick another run.
   Labels and millisecond values must remain readable in the finished video. Close
   notifications and unrelated tabs. Record your own narration; omit music.
4. Rehearse the saved selections below and the browser checks in
   `BROWSER_CHECKLIST.md`. Keep the mode badge visible: saved motion is replay,
   and **Inspect fault** intentionally slows playback. Never label it live.
5. Open the generated review packet's `START_HERE.html` in another tab. It has
   the corresponding reports and exact IDs; these are recorded evidence.
6. Record the fresh live segment separately, including its run ID and final
   verdict. If the experiment fails or is inconclusive, investigate before
   recording a passing claim. Do not change limits to make filming pass.

## Shot list and narration

The narration below is a draft for Ansh to read in his own voice. Timing includes
clicks and pauses; rehearse once and trim wording rather than speeding the voice.

### 0:00–0:12 — The hook

Screen: open directly on **Compare runs** with the matched pair already loaded
(baseline `web-20261107T013603Z-3f656828`, hardened `web-20261107T013347Z-8bcad8ae`),
both FAIL/PASS cards and brake times visible. Hold about four seconds, then cut to
the Experiment tab with the scenario controls visible. Judges decide in the first
ten seconds whether to keep watching; lead with the measured result, not the setup.

> Same QNX binaries, same stalled sensor. With a bounded IPC timeout, the conveyor
> brakes in 10 milliseconds. Without one, it takes 206: four times its deadline.
> I'm Ansh Patel. FaultLab is how you find that out before your hardware does.

### 0:12–0:45 — A real QNX run

Screen: choose Conveyor, **Stall · reply withheld**, **Hardened · bounded IPC**,
rearm unchecked. Press **Run on QNX**. Show LIVE status, the measured stop, run
ID, then the actual final contract result. Allow the 15-second guest observation
and final retrieval to finish. Any cut over retrieval must be visibly labelled
“collection interval shortened”; do not alter displayed guest timing.

> This browser launches real processes in a QNX 8 virtual machine. QNX owns the
> fault timing and cleanup. At five seconds, the sensor receives a request but
> withholds its reply. The bounded controller detects the timeout and asks the
> simulated plant to brake. Recovery does not authorize motion: rearm is explicit.

### 0:45–1:20 — Show why the tool matters

Screen: **Compare runs**. Select baseline `web-20261107T013603Z-3f656828` and
hardened `web-20261107T013347Z-8bcad8ae`. Press **Compare**, then **Play fault window**.
Keep the matched-evidence notice, replay speed and both numerical results visible.

> Here is a recorded comparison with identical binaries and configuration except
> the sensor timeout policy. The unbounded baseline starts braking after about
> 206 milliseconds, when the independent plant lease expires. The hardened run
> starts after about 10 milliseconds. Both eventually stop, but the baseline
> misses the contract. Its FAIL stays visible. These are observations from this pair.

### 1:20–1:45 — Recovery is a policy

Screen: select `web-20261107T013516Z-d458af47` and Replay at 1×. Show the sensor
crash around 5 seconds, replacement generation, stopped interval, then the recorded
rearm at 11 seconds and resumed travel. This is a scheduled request in saved evidence.

> A crash is different from a stalled reply. FaultLab tracks the lost sensor and
> replacement generation, validates fresh samples, and holds the conveyor stopped.
> Only the explicit rearm request restarts it. Parcel movement visualizes measured
> plant displacement; crossing the drawn sensor does not trigger these software faults.

### 1:45–2:07 — A reusable application test

Screen: select `adapter-boundary-bug-20261108T020606Z`, show its deliberate-bug
label, filter to Normal reply, then show the two failed reply checks in Contract
results. Briefly switch to `adapter-temperature-20261108T020606Z` for the correct result.

> This is also a service-testing tool. A small C adapter tests a temperature alarm
> at 79, 80 and 81 degrees. The deliberately wrong implementation misses exactly
> 80 degrees. FaultLab catches both incorrect replies, including after a fresh
> endpoint starts, while the correct implementation passes the same contract.

### 2:07–2:27 — QNX-specific evidence

Screen: select `trace-before-20261108T1601Z`, open **Kernel trace** and show the
controller-blocking-state check. Switch to the after-receive report. Show its
diagnostic-only label; do not present diagnostic timings as the uninstrumented pair.

> The kernel diagnostic distinguishes SEND blocking from REPLY blocking and joins
> those observations to the fault, brake and stationary records. Markers match exact
> event identities. Missing evidence stays inconclusive. Tracing adds overhead, so
> these diagnostic runs are separated from normal timing qualification.

### 2:27–2:45 — Evidence, scope and next use

Screen: the packet's qualification summary, then service adapter signature and
fresh-setup guide. End on the actual public repository URL only after it exists.

> One mostly idle host session accepted all 90 expected outcomes, including nine
> intentional baseline failures. Earlier failures remain documented. This is a
> simulated plant and measured VM timing, not a safety guarantee. FaultLab gives
> developers a repeatable path from an injected failure to a reviewable result.

## Verify the finished recording

- Watch the exported file, not only the editor preview. Target 2:45; keep the
  final duration below 3:00. Confirm narration, text and cursor are legible.
- The fresh-run ID and metrics must be the ones actually recorded. Leave the
  saved-pair numbers above attached only to that pair.
- Label replay, slowed replay, cuts and kernel diagnostics accurately. Do not
  remove failed checks from the displayed reports.
- Check that the creator name is Ansh Patel, all narration is English, and no
  credentials, unrelated accounts or notifications appear.
- Record duration, resolution, file SHA-256 and the final YouTube URL in the
  submission checklist after recording/upload. None are filled in yet.

If live collection is unavailable, a clearly labelled saved-evidence walkthrough
is useful rehearsal footage, but it does not complete the planned fresh-run shot.
Do not call the video finished until the exported footage has been reviewed.
