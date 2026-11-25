# Submission checklist: Ansh Patel, solo

A preparation record, not a claim that the entry has been submitted or that personal eligibility
is verified. Recheck the [official rules](https://qnx.devpost.com/rules) before submitting.

## Official requirements

Deadline: **December 15, 2026, 1:00 pm America/Chicago** (2:00 pm Eastern). Target: submit by
**December 12**. Category: **Developer Tooling & Host Tools**. Bonus prizes to opt into: **Best use
of QNX-specific Technologies** and **Best Codelab/Tutorial**.

The entry needs: a project that builds for or runs on QNX 8.0; a public GitHub/GitLab/Bitbucket
repository with an open-source license and build/run instructions; a text description; and a
**public** YouTube video under three minutes, in English. A tutorial-bonus entry also needs its
public tutorial URL. The project must stay accessible through judging (January 15–29, 2027).

## Ready (November 25, 2026)

- [x] Source with MIT license, build files, [fresh setup](FRESH_SETUP.md) re-run end to end after a
  full reinstall.
- [x] Final qualification on one build: 39/39 matrix outcomes, 20/20 no-fault runs, 11/11 service
  checks, kernel diagnostics, `/dev/faultlab` control, testbed attribution on real evidence.
- [x] [Featured evidence](../evidence/featured/README.md) (19 runs) and [catalog](demo-catalog.json).
- [x] Hosted replay: `host/export_static.py` + `.github/workflows/pages.yml`, browser-checked (11/11: guided steps, shared links, phone layout).
- [x] Text for every Devpost field: [DEVPOST.md](DEVPOST.md).
- [x] Shot list and narration: [DEMO_SCRIPT.md](DEMO_SCRIPT.md); step-by-step recording guide kept
  outside the repository (`QNXProjects\hackathon\VIDEO_GUIDE.md`).
- [x] Animated video segments, YouTube thumbnail and Devpost gallery images
  (`QNXProjects\faultlab-video`).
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
6. [ ] **Record, edit and upload the video** following the video guide. Visibility: **Public**.
   Check it plays signed out and is under 3:00.
7. [ ] Create a GitHub **release** and attach the review packet ZIP
   (`python host\prepare_submission.py`), which includes raw kernel captures.
8. [ ] **Devpost:** paste [DEVPOST.md](DEVPOST.md), choose the category, opt into both bonus prizes,
   add the repository, video and tutorial URLs, upload the gallery images, preview, **submit**.
9. [ ] Keep the confirmation email and note the submission time here.

Repository URL: unset. Pages URL: unset. Video URL: unset. Tutorial URL: unset.
Submitted: not yet.
