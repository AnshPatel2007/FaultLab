# Submission checklist — Ansh Patel, solo

Rules checked November 13, 2026 (America/Chicago). This checklist is a preparation record, not a
claim that an entry has been submitted or that personal eligibility is verified.

## Official requirements

Deadline: **December 15, 2026, 1:00 pm America/Chicago** (2:00 pm Eastern).
Choose one category: **Developer Tooling & Host Tools**. The entry needs a
working QNX 8 project or supporting host tool, a public GitHub/GitLab/Bitbucket
repository with an open-source license, source/assets and versioned build/run
instructions, a feature description, and a publicly visible YouTube demonstration
under three minutes. Materials must be English or translated. Explain meaningful
QNX use. Keep the project accessible for judging. Entrant eligibility, ownership
and any third-party permissions must be confirmed personally. A tutorial-bonus
entry also needs its public tutorial URL.

Source: [official rules](https://qnx.devpost.com/rules). Recheck before submission.

## Ready locally

- [x] Creator name: Ansh Patel; solo entry, confirmed by the creator.
- [x] Working category and project description: `SUBMISSION_DRAFT.md`.
- [x] 2:45 recording plan and narration: `DEMO_SCRIPT.md`.
- [x] MIT license, source, build files and setup/service tutorial.
- [x] Native measured results, intentionally failed controls and kernel diagnostics.
- [x] Source-package creation and verification workflow.
- [x] Review-packet builder validates selected evidence and preserves its hashes.
- [x] Thirteen saved-evidence checks in real Chrome, with inspected desktop/narrow
  screenshots; all 99 frontend regression tests pass (see `FINAL_AUDIT.md`).
- [x] Silent saved-evidence rehearsal captured: 56.04 seconds at 1920×1080.
  See `artifacts/browser-review-20261108/rehearsal/WATCH.html` in the development
  checkout. This does not complete the narrated submission-video requirement.

## Before recording

- [ ] Resolve the nominal-motion and CPU-load failures in [the final audit](history/FINAL_AUDIT.md),
  restore the QNX VM, and complete the pending live controls on the final build.
- [ ] Complete the relevant human browser checks in `BROWSER_CHECKLIST.md`.
- [ ] Rehearse the matched comparison, crash/rearm, temperature defect and trace views.
- [ ] Capture a new live QNX run, with its actual run ID and final report visible.
- [ ] Review the full exported video for duration, readable metrics and accurate replay labels.
- [ ] Record video file name, duration, resolution and SHA-256 here.

## Before publishing or submitting

- [ ] Creator confirms hackathon registration, personal eligibility and ownership/permissions.
- [ ] Review the packet and AI-assistance statement; correct any wording that does not reflect your work.
- [ ] Review file contents before making them public. The source ZIP excludes SDK,
  image and credential directories. Evidence manifests contain local target addresses,
  PIDs and timestamps; no SSH private key is included.
- [ ] Create a public repository under the creator's chosen account and verify it while signed out.
- [ ] Upload reviewed source, license and instructions. Provide the evidence ZIP as a
  release asset or equivalent public download; link it from the repository README.
- [ ] Confirm the platform detects the MIT license and that all relative source links work.
- [ ] Publish the reviewed video on YouTube and verify public access while signed out.
- [ ] Fill Devpost fields, repository/video URLs, and optional tutorial URL; preview and submit.
- [ ] Retain the submission confirmation, exact source/evidence hashes and video URL.

### Codelab bonus (Best Codelab/Tutorial)

The codelab is ready at `docs/codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md`, in
the QNX claat format. Its outputs were captured on the VM on November 9, 2026. Its
`server.c` and `client.c` are built with `-Werror` in the normal CMake build.

- [ ] Publish the FaultLab repository, then replace the TODO comment in the codelab's
  "Go further" section with the repository link.
- [ ] Optional: preview it with QNX's claat fork
  (`claat export -f html -o docs ./markdown/qnx-bounded-msgsend/qnx-bounded-msgsend.md`).
- [ ] Fork `github.com/qnx/codelabs` and create the branch `qnx-bounded-msgsend`. Add only
  `markdown/qnx-bounded-msgsend/qnx-bounded-msgsend.md`; the code is embedded in it.
  Open the pull request.
- [ ] Put the codelab or pull-request URL in the Devpost tutorial field.

No repository, video or Devpost entry is published by the packet builder.

Repository URL: unset. Video URL: unset. Tutorial URL: unset.

Video file/duration/resolution/SHA-256: unset.

Submission confirmation/time: unset.

## Stronger validation still worth completing

An independent Windows/QNX setup and full browser interaction review would make
the reproducibility claim stronger. Broader VM/network failure testing and actual
mid-run storage exhaustion remain beyond the completed finite experiments.
Do not describe those as completed in the video or form.

The four judging dimensions are technical implementation, design, potential
impact, and innovation/AI creativity. The packet maps each claim to working
behavior and evidence; it does not promise a prize.
