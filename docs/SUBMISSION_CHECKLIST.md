# Submission checklist: Ansh Patel, solo

A preparation record, not a claim that the entry has been submitted or that personal eligibility
is verified. Recheck the [official rules](https://qnx.devpost.com/rules) before submitting.

## Official requirements

From the hackathon page (qnx.devpost.com), saved on November 25, 2026. Deadline **December 15, 2026,
1:00 pm CST**; target: submit by **December 12**. Category: **Developer Tooling & Host Tools** ("tools
that make building for QNX easier, on the host or the target"). Bonus prizes: **Best use of
QNX-specific Technologies** and **Best Codelab / Tutorial**.

| Requirement (Devpost wording, shortened) | How FaultLab meets it |
| --- | --- |
| Runs on or targets QNX 8.0: software running on QNX 8.0, or a host tool that builds, tests or analyzes software for it | Both: native QNX 8 processes in `src/`, and a Windows host tool that builds, deploys, tests and evaluates them |
| Public GitHub, GitLab or Bitbucket repository with all source, assets, and build and run instructions, showing that it genuinely builds for or runs on QNX 8.0 | All source and build files; each run in `evidence/featured/` keeps the target's own `uname` (QNX 8.0.0) in `target.txt` and the deployed binaries' SHA-256 in `manifest.json` |
| Open-source license file detectable in the repository's About section | `LICENSE`, standard MIT text, at the root |
| Text description of features and functionality | [DEVPOST.md](DEVPOST.md) |
| Video under three minutes showing the project working on its device; on YouTube, public; no third-party trademarks or copyrighted music without permission | `faultlab-demo-final.mp4`, 2:35: a live run on the QNX 8 VM and `pidin` on the target; no music; no third-party logos (Windows is named only as the host platform) |
| Build and run instructions naming the QNX version, the target and the toolchain | The "Build and run" table in the README and [FRESH_SETUP.md](FRESH_SETUP.md): QNX SDP 8.0 / QNX 8.0.0, an x86_64 VMware VM built with `mkqnximage`, `qcc` (GCC 12.2.0) with CMake and Ninja |
| One category, chosen on the submission form | Developer Tooling & Host Tools |
| For Best Codelab / Tutorial: the codelab URL in its form field | [codelab](codelab/qnx-bounded-msgsend/qnx-bounded-msgsend.md) (its public URL once the repository is published) |
| Evidence of QNX use, naming the files, functions, output or demonstration | "Evidence of QNX use" in [DEVPOST.md](DEVPOST.md); "How it uses QNX" in the README |

Judging criteria: **Technological Implementation**, **Design**, **Potential Impact**, **Innovation & AI
Creativity**. Judges are not required to watch beyond three minutes. The project must stay accessible
through judging (January 15–29, 2027).

Yours to confirm: you are above the legal age of majority in your country of residence, and your
country or territory is not excluded (the list is in the full rules at qnx.devpost.com/rules, which
also deserve one read before submitting).

## Ready (November 25, 2026)

- [x] Source with MIT license, build files, [fresh setup](FRESH_SETUP.md) re-run end to end after a
  full reinstall.
- [x] Final qualification on one build: 91/91 in one 31.5-minute session, 39/39 matrix outcomes, 20/20
  no-fault runs, 11/11 service checks, kernel diagnostics, `/dev/faultlab` control, testbed attribution.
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
   settings → **Pages** → Source: **GitHub Actions**. Wait for both workflows to go green.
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
   add the repository, video and tutorial URLs, upload the gallery images, preview, **submit**.
9. [ ] Keep the confirmation email and note the submission time here.

Repository URL: unset. Pages URL: unset. Video URL: unset. Tutorial URL: unset.
Submitted: not yet.
