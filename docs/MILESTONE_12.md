# Milestone 12: demonstration and submission preparation

Prepared November 8, 2026. Creator **Ansh Patel**, solo entry, confirmed by the
creator. Category: **Developer Tooling & Host Tools**.

This milestone prepares a reviewable local packet. It does not claim the video,
public repository or Devpost submission is finished.

## Included

- `DEMO_SCRIPT.md`: seven scenes, a 2:45 target, exact controls/run IDs, and
  326 narrated words. Replay, cuts, native measurement time and trace overhead
  stay distinguishable. The fresh live segment still needs recording.
- `SUBMISSION_DRAFT.md`: project description, results, QNX implementation,
  practical use, limitations, future work and AI-assistance statement in Ansh's name.
- `SUBMISSION_CHECKLIST.md`: current rules reference, known readiness, unset
  public URLs, personal confirmations and recording/publishing steps.
- `JUDGE_GUIDE.md`: offline evidence review, fresh setup and saved replay.
- `demo-catalog.json`: eight pinned run IDs and their exact expected verdicts,
  including the intentional baseline and application failures.
- `host/prepare_submission.py`: validates and packages source, measured evidence,
  standalone reports, an offline index and file hashes without altering the originals.

The complete packet contains unpacked source and a separate source-only ZIP.
`START_HERE.html` is its entry point. `evidence/runs/` contains the eight selected
raw runs with original reports/manifests, current re-evaluations and HTML/JUnit
exports. The two diagnostic runs also include `.kev`, decoded text and correlation
reports. The qualification summary and two earlier failed/interrupted session
summaries remain accessible. This is not an archive of all 90 qualification runs.

## Evidence selection

| View | Result required during packaging |
| --- | --- |
| Latest normal control | PASS; tracing disabled |
| Matched baseline reply stall | FAIL; exactly controller-cycle, brake and stationary contracts |
| Matched hardened reply stall | PASS; identical recorded binaries/configuration except profile |
| Crash with scheduled rearm | PASS; restart and rearm evidence |
| Correct temperature adapter | PASS; 15 native cases |
| Deliberate temperature boundary defect | FAIL; exactly two incorrect 80 C replies |
| Before-receive kernel diagnostic | PASS application and SEND-blocking correlation |
| After-receive kernel diagnostic | PASS application and REPLY-blocking correlation |

The historical qualification summary records 90 accepted expected outcomes:
81 actual PASS reports and nine intentional FAIL reports, with 900 service cases.
Its recorded binaries and mostly idle host condition delimit that claim.
Later sources are not retroactively qualified by that session.

## Packaging checks

The builder reads only named source roots and selected evidence files. It rejects
links/path escapes, missing required evidence, changed snapshots, wrong identities,
unexpected failures, invalid comparison pairs and stale trace-input hashes.
Every selected raw run is re-evaluated. The ZIP manifest detects missing,
altered, duplicate or extra files. Existing packets are never overwritten.
Checksums prove copy integrity; they are not independent performance certification.

The packet excludes the QNX SDK/image, SSH private keys, local server state and
compiled applications. Evidence manifests retain target addresses, process IDs
and timestamps, so the checklist still calls for a content review before publication.

## Validation

- All **175 host tests passed**, including eight new packet tests.
- The preview's **15 HTML pages** had no missing local links.
- All eight native evidence snapshots re-evaluated to their declared result.
  The two FAILs were preserved, not converted to PASS.
- Both kernel inputs matched their recorded hashes and passed fresh correlation.
- A fresh source extraction imported the eight saved runs. **12 isolated replay
  checks passed**, covering history/results, matched comparison, six served assets
  and two kernel-report pages. The temporary HTTP server was closed afterward.
- The final packet is independently verified using its manifest and the existing
  source-archive verifier. No new QNX experiment or guest cleanup is needed here.

Validation artifacts are in `artifacts/submission-validation-20261108/`.
The final packet is `artifacts/submission-20261108/`, with a sibling ZIP and SHA-256
file. A preview packet is also retained; use the final packet for review.

## Regenerate or verify

On the development checkout, where the catalogued original evidence is present:

```powershell
python host/prepare_submission.py
python host/prepare_submission.py --verify artifacts/submission-20261108.zip
```

The default output name is timestamped. An explicit `--output` must name a new
directory. This command does not fetch missing guest evidence or fill in public
URLs. A source-only checkout has enough code to run fresh experiments, but it
cannot recreate historical evidence without the corresponding archives.

## Still to do

Complete the human browser review, rehearse and record the fresh live shot,
record narration, export and review the finished video, then publish the approved
source/video and complete the entry. Eligibility and registration are personal
confirmations, not facts inferred by the packet generator. Independent-machine
reproduction remains useful validation. Public URLs and submission confirmation
remain unset until those actions occur.
