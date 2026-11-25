# Review FaultLab in five minutes

By Ansh Patel, solo developer. FaultLab is a QNX fault-testing workbench; the
conveyor is a simulated plant that makes measured consequences visible.

Read the [November 13 final audit](history/FINAL_AUDIT.md) alongside the selected examples.
The fresh native matrix met 9 of 13 expected outcomes, and a later no-fault run and
CPU-load run still failed. Historical examples demonstrate implemented capabilities;
consistent current live-demo operation remains unresolved. Public submission is pending.

## Without a QNX setup

Extract the review packet and open **START_HERE.html**. It works offline. It
contains selected original QNX event records, deployment manifests, evaluated
reports and kernel captures. Every page is recorded evidence, not a live target.

1. Compare the baseline and hardened reply-stall reports. The original baseline
   remains FAIL; check the brake and stationary contracts in both.
2. Inspect the crash/rearm report: replacement generation and explicit rearm are
   separate steps. Recovery alone is not permission to restart.
3. Open the deliberate temperature-boundary defect. At 80 C, two returned answers
   disagree with the unchanged specification. Inspect the correct implementation
   report beside it.
4. Open a kernel diagnostic: exact event markers join the trace to application
   records. The before/after blocking checks identify SEND and REPLY respectively.
5. Compare the slow-reply pairs. At 60 ms the unbounded baseline overruns its
   cycle and brakes late (FAIL); the hardened timeout stops in time. At 5 ms the
   baseline tolerates the delay while the strict timeout stops the line.
6. Open the temperature v2 report: 20 cases, including the required `ERANGE`
   rejection of 151 C.
7. Read the qualification summary and limitations. The packet includes selected
   raw runs and aggregate qualification records, not all 90 raw experiments.

The packet also includes unpacked source beside this page; `FaultLab-source.zip`
provides the same source without evidence or local state. `REVIEW_MANIFEST.json`
lists SHA-256 checksums. These establish copy integrity,
not an independent attestation of performance. `verification.json` records which
selected runs were re-evaluated during packaging. The source ZIP is separate
from native evidence; the SDK and VM image are not redistributed.

## With QNX available

1. Extract `FaultLab-source.zip` into a path without spaces, such as `C:\Work\FaultLab`.
2. Follow [fresh setup](FRESH_SETUP.md), including your own SDK/VM installation and
   SSH key/known-host configuration. The recorded environment used QNX SDP 8.0.5,
   QNX 8.0.0 x86_64, Windows and VMware, not physical conveyor hardware.
3. Run a no-fault control and the matched stall comparison with the documented CLI.
4. Follow [service integration](SERVICE_INTEGRATION.md) to exercise the correct
   temperature adapter and the deliberately incorrect boundary fixture.
5. Run the bounded kernel diagnostic in [Milestone 11](history/MILESTONE_11.md) if desired.

For saved replay on a fresh host, copy the packet's **evidence/runs/** directories
into the extracted source's **artifacts/** directory, preserving each run ID.
With Python available, `python host/workbench.py --port 8765` serves these saved
runs. It may report the target offline; saved replay is still usable. Native
launches need the configured target and external toolchain.
If another workbench is already using port 8765, use port 8766 for this separate
review copy and open that port in the browser.

The existing development dashboard is `http://127.0.0.1:8765`. Search exact run
IDs from `docs/demo-catalog.json`.

For comparisons, open **Comparison**. The **Matched pair** list starts with the
pairs cited here, marked **Featured**. It opens on the headline pair, *Reply withheld
· fault 5–8 s … baseline FAIL vs hardened PASS* (`web-20261107T013603Z-3f656828` and
`web-20261107T013347Z-8bcad8ae`). The 60 ms and 5 ms slow-reply pairs come next.
- Only genuine matched pairs are listed: the same fault, the same fault plan and the
  same QNX binaries, with only the profile different.
- With **Run A / Run B** you can choose your own runs. Run B then offers only runs
  that match Run A.
- If you ask the API for a pair that doesn't match, it names every reason.

Press **F** for a larger focus view.

## Scope of the evidence

- A historical mostly idle host session had 90 accepted expected outcomes,
  including nine intentional baseline FAILs. Its binary fingerprints belong to
  that session; later releases are not automatically qualified by it.
- Earlier timing violations and a collection interruption are preserved in the
  qualification context. The original timing cause is not isolated.
- Kernel tracing adds overhead. Diagnostic results are not pooled with normal timing.
- Fresh-source reproduction was exercised on the development computer and VM.
  Independent-machine reproduction remains pending.
- Browser logic and HTTP routes were tested. Full human visual/interaction review
  and the recorded demonstration remain pending until the creator completes them.

The local source and packet can be reviewed now; public URLs and the finished
video are tracked separately in [the submission checklist](SUBMISSION_CHECKLIST.md).
