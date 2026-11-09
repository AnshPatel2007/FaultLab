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

### 0:12–0:42 — A real QNX run

Screen: choose Conveyor, **Stall · reply withheld**, **Hardened · bounded IPC**,
rearm unchecked. Press **Run on QNX**. Show LIVE status, the measured stop, run
ID, then the actual final contract result. Allow the 15-second guest observation
and final retrieval to finish. Any cut over retrieval must be visibly labelled
“collection interval shortened”; do not alter displayed guest timing.
At the fault, briefly point at the legend beside the sensor: it switches to
**paused / slow reply**. The drawn sensor is a QNX process, not a photo-eye; the
parcel passing under it triggers nothing.

> This browser launches real processes in a QNX 8 virtual machine; QNX owns the
> fault timing and cleanup. At five seconds the sensor receives a request but
> withholds its reply. The bounded controller times out and the plant brakes.
> Recovery does not authorize motion: rearm is explicit.

### 0:42–1:12 — Show why the tool matters

Screen: **Compare runs**. Select baseline `web-20261107T013603Z-3f656828` and
hardened `web-20261107T013347Z-8bcad8ae`. Press **Compare**, then **Play fault window**.
Keep the matched-evidence notice, replay speed and both numerical results visible.

> Same binaries, same configuration, only the timeout policy differs. The
> unbounded baseline brakes after 206 milliseconds, when the plant's own lease
> expires; the hardened run brakes after 10. The baseline misses its 50 millisecond
> deadline, and that FAIL stays visible.

### 1:12–1:26 — Faults can be partial

Screen: still in **Compare runs**, select the 60 ms slow-reply pair
`comparison-20261109T001252742Z-delay-baseline` / `-delay-hardened`, press
**Compare**, drag to about +80 ms so both brake results show, then briefly switch
to the 5 ms pair (`comparison-20261109T001127197Z-…`) at +250 ms.

> Faults can be partial too. When the sensor answers 60 milliseconds late, the
> unbounded controller overruns its cycle and brakes at 71 milliseconds, too late.
> At 5 milliseconds the trade-off flips: the strict timeout stops a line that could
> have kept running.

### 1:26–1:46 — Recovery is a policy

Screen: select `conveyor-resmgr-rearm-20261109T014603Z` and Replay at 1×. Show the
sensor crash at 5 seconds, the replacement generation and the stopped interval. Cut for
two seconds to a QNX terminal running `cat /dev/faultlab/status`, showing
`controller RECOVERING` and `sensor_generation 2`. Then run `echo rearm >
/dev/faultlab/control`, and show the resumed travel with the detail line "rearm request
written to /dev/faultlab/control". Record the terminal during a live crash run without
a scheduled rearm (OPERATOR_GUIDE, `/dev/faultlab`), or show the captured Milestone 15
output, labelled as recorded.

> A crash is different from a stall. FaultLab tracks the replacement sensor
> generation, validates fresh samples and holds the conveyor stopped. Only an
> explicit rearm restarts it, here written from a QNX shell to FaultLab's own
> resource manager.

### 1:46–2:06 — A reusable application test

Screen: select `adapter-boundary-bug-20261108T020606Z`, show its deliberate-bug
label, filter to Normal reply, then show the two failed reply checks in Contract
results. Briefly switch to `service-20261109T002838659Z-24005734` (temperature v2)
and show the passing `rejection` rows for 151 C.

> It also tests your own services: one C function and one contract file. The
> deliberately wrong temperature alarm misses exactly 80 degrees, and FaultLab
> catches both incorrect replies. The correct one passes, including rejecting
> 151 degrees with the required QNX error.

### 2:06–2:26 — QNX-specific evidence

Screen: select `trace-before-20261108T1601Z`, open **Kernel trace** and show the
controller-blocking-state check. Switch to the after-receive report. Show its
diagnostic-only label; do not present diagnostic timings as the uninstrumented pair.

> The kernel diagnostic distinguishes SEND blocking from REPLY blocking and joins
> those observations to the fault, brake and stationary records. Markers match exact
> event identities. Missing evidence stays inconclusive. Tracing adds overhead, so
> these diagnostic runs are separated from normal timing qualification.

### 2:26–2:45 — Evidence, scope and next use

Screen: the packet's qualification summary. If you generated an explanation with your
own Anthropic key, show the **AI explanation** panel for two seconds, with its
highlighted values. Otherwise skip that shot and its sentence. End on the actual public
repository URL only after it exists.

> One mostly idle host session accepted all 90 expected outcomes, including nine
> intentional baseline failures. An optional Claude summary explains a run, but every
> number in it is inserted by FaultLab, and it cannot change a verdict. This is a
> simulated plant and measured VM timing, not a safety guarantee.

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
