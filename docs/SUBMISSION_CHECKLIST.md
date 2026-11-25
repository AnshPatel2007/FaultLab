# Submission checklist: Ansh Patel, solo

A preparation record, not a claim that the entry has been submitted. Checked line by line against the
[official rules](https://qnx.devpost.com/rules) on November 25, 2026.

## Dates

- Submission Period: November 2, 2026, 11:00 am ET to **December 15, 2026, 2:00 pm ET** (1:00 pm CST).
  Target: submit by **December 12**. Drafts can be saved on Devpost before then.
- After the deadline the entry cannot be changed. Judging and community voting run January 15–29,
  2027; winners are announced around February 4, 2027.

## Official requirements

| Rule (shortened) | How FaultLab meets it |
| --- | --- |
| A working project that runs on QNX 8.0 (any target QNX supports, including QEMU) or a Windows, macOS or Linux host tool that builds, tests or analyzes software for it | Both: native QNX 8 processes in `src/`, and a Windows host tool that builds, deploys, tests and evaluates them |
| One category | Developer Tooling & Host Tools ("tools that make building for QNX easier, on the host or on the target") |
| Installs, runs consistently, and works as the video and text show | [Fresh setup](FRESH_SETUP.md) re-run end to end after a full reinstall; 174 of 175 qualification runs on one build met their expected outcome ([records](../evidence/qualification/README.md)); aarch64le is described as build-tested only |
| New, or significantly updated, between November 2 and December 15, 2026 | New: the first commit is November 8, 2026 |
| Third-party SDKs, APIs and data used as their terms allow | QNX SDP 8.0 under the free QNX Everywhere non-commercial license, not redistributed; the host uses only the Python standard library and plain JavaScript; the optional explainer needs the user's own Anthropic key |
| Public GitHub, GitLab or Bitbucket repository with all source, assets and instructions, and an open-source license detectable in the About section | `LICENSE` (standard MIT text, copyright Ansh Patel) at the root; source, build files, tests, docs and evidence are all tracked |
| The repository shows the project genuinely builds for or runs on QNX 8.0 | Every run in `evidence/featured/` keeps the target's own `uname` (QNX 8.0.0) in `target.txt` and the deployed binaries' SHA-256 in `manifest.json`; the qualification batch reports are in `evidence/qualification/` |
| Build and run instructions naming the QNX version, the target and the toolchain | The "Build and run" table in the README and [FRESH_SETUP.md](FRESH_SETUP.md): QNX SDP 8.0 / QNX 8.0.0; an x86_64 VM image built with the SDP's `mkqnximage --type=vmware`; `qcc` (GCC 12.2.0) with CMake and Ninja |
| A text description of features and functionality | [DEVPOST.md](DEVPOST.md) |
| A video under three minutes showing the project working on its device; public on YouTube; no third-party trademarks, copyrighted music or other material without permission | `faultlab-demo-final.mp4`, 2:35: a live run on the QNX 8 VM (0:29) and `pidin` captured on the target (1:15). No music and no logos; Windows is named only as the host. Narration by Kokoro-82M (Apache-2.0), footage recorded with Playwright (Apache-2.0), assembled with Remotion (free for individuals) |
| Evidence of QNX use, naming files, functions, output or demonstration | "Evidence of QNX use" in [DEVPOST.md](DEVPOST.md), every file and function checked to exist; "How it uses QNX" in the README |
| Best Codelab / Tutorial: written during the Submission Period, teaches a task on or for QNX 8.0, URL in its form field | [Codelab](codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md), added November 8, 2026: bounded `MsgSend` with `TimerTimeout`, every output captured on QNX 8.0 |
| Best Use of QNX-specific Technologies | Native message passing, a resource manager, process isolation with a supervised restart, and real-time services; see "Evidence of QNX use" |
| English | Every document, the video and its captions |
| Original work, solely owned, infringing no one's rights | No third-party code, assets or QNX files in the repository; AI assistance is disclosed in the README, and both tools' terms assign their output to the user |
| Free, unrestricted access for judging until judging ends | The repository, hosted replay and video stay public until at least January 29, 2027 |

Judging: Stage One is pass/fail (fits the theme and uses the QNX SDK). Stage Two weighs four criteria
equally: **Technological Implementation**, **Design**, **Potential Impact** and **Innovation & AI
Creativity**; ties go to the higher Technological Implementation score. Judges may score from the text,
images and video alone, need not watch past three minutes, and may use automated AI-driven analysis.
One project can win at most one Overall prize, one Bonus prize and the Community Choice prize.

## Eligibility

- [x] At least 18 years old (confirmed November 25, 2026).
- [ ] Not a resident of a country or territory where U.S. or local law forbids taking part or receiving
  a prize, including Brazil, Russia, Crimea, Cuba, Iran, North Korea and other countries under
  comprehensive OFAC sanctions.
- [ ] Not an employee, agent, or immediate family or household member of BlackBerry/QNX, Devpost, a
  judge or anyone running the hackathon.
- [ ] No funding, contract or commercial license from BlackBerry/QNX or Devpost for this project (the
  free QNX Everywhere license is not a commercial license).

## Ready (November 25, 2026)

- [x] Source with MIT license, build files, [fresh setup](FRESH_SETUP.md) re-run end to end after a
  full reinstall.
- [x] Final qualification on one build: 91/91 in one 32-minute session, 39/39 matrix outcomes, 20/20
  no-fault runs, 11/11 service checks, kernel diagnostics, `/dev/faultlab` control, testbed attribution;
  batch reports in [evidence/qualification](../evidence/qualification/README.md).
- [x] [Featured evidence](../evidence/featured/README.md) (21 runs) and [catalog](demo-catalog.json).
- [x] Hosted replay: `host/export_static.py` + `.github/workflows/pages.yml`, browser-checked (11/11: guided steps, shared links, phone layout).
- [x] Text for every Devpost field: [DEVPOST.md](DEVPOST.md).
- [x] Shot list and narration: [DEMO_SCRIPT.md](DEMO_SCRIPT.md); step-by-step recording guide kept
  outside the repository (`QNXProjects\hackathon\VIDEO_GUIDE.md`).
- [x] **The complete video**: `QNXProjects\faultlab-video\out\faultlab-demo-final.mp4` (2:35, captioned),
  with its YouTube title, description and chapters in `out\youtube-description.txt`, the thumbnail
  and the Devpost gallery images.
- [x] Codelab in the QNX claat format: [codelab](codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md).

## Your steps, in order

1. [ ] **Create the GitHub repository** (public, named `faultlab`), push `main`, then in the repository
   settings → **Pages** → Source: **GitHub Actions**. Wait for both workflows to go green. In the
   **About** panel add a one-line description and the Pages URL, and check that it shows **MIT license**.
2. [ ] Open the Pages URL **signed out**; follow the four **Start here** steps and open a `?run=` link.
3. [ ] Replace the placeholder links at the top of `README.md` and in "Try it" with the Pages URL
   (and the video URL after step 6). Put the repository URL in the codelab's "Go further" section.
4. [ ] **Codelab pull request:** fork `github.com/qnx/codelabs`, add
   `markdown/qnx-bounded-msgsend/qnx-bounded-msgsend.md`, open the pull request. Keep its URL.
5. [ ] Put the real URLs in `QNXProjects\faultlab-video\src\content.ts` and render the end card,
   thumbnail and gallery images (commands in that folder's README).
6. [ ] **Watch, then upload the video** (`faultlab-demo-final.mp4`) with the text in
   `out\youtube-description.txt`. Visibility: **Public**. Check it plays signed out.
7. [ ] Create a GitHub **release** and attach the review packet ZIP
   (`python host\prepare_submission.py`), which includes raw kernel captures.
8. [ ] **Devpost:** paste [DEVPOST.md](DEVPOST.md), choose the category, opt into both bonus prizes,
   add the repository, video and tutorial URLs, upload the gallery images (`out\gallery-title.png`,
   `out\gallery-testbed.png`: 3:2, under 5 MB), preview, **submit**.
9. [ ] Keep the confirmation email and note the submission time here.
10. [ ] Tag what you submitted: `git tag devpost-submission`, then `git push origin devpost-submission`.
    Leave `main`, the replay and the video unchanged until judging ends on January 29, 2027.

## After submitting

- Keep the repository, the hosted replay and the video public until at least January 29, 2027.
- Community voting (January 15–29): share the links; never vote from extra accounts, automate votes
  or reward voters. Devpost disqualifies all of these.
- A potential winner's identity and role in the work are verified, and the winner forms are due within
  10 business days, including a W-9 (U.S. residents) or W-8BEN (elsewhere).

Repository URL: unset. Pages URL: unset. Video URL: unset. Tutorial URL: unset.
Submitted: not yet.
