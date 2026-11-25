# FaultLab final project audit

> **Historical record.** This audit describes FaultLab on November 13, 2026, on the original
> VM. Its open reliability findings were traced on November 24–25 to the test platform (a
> virtual CPU stalled inside a 2 ms bounded call); see the [development history](README.md)
> and the current results in the [README](../../README.md).

Reviewed through **November 13, 2026 (America/Chicago)**. Native evidence below uses UTC run IDs.

**Overall project rating: 8.2/10. Current live-demo readiness: unresolved. Submission: incomplete.**

FaultLab is a substantial QNX developer tool with native experiments, independent evaluation,
recorded replay, service contracts, kernel correlation and a useful tutorial. Its strongest
feature is the connection between an injected IPC fault, a measured consequence and inspectable
evidence. The review found and repaired real defects. It also found current native failures that
prevent a claim of consistently smooth operation. No finite review can prove that every future
execution will be error-free.

The most recent full native scenario matrix met **9 of 13 expected outcomes**. A subsequent CPU
change improved measured load but did not satisfy the existing contract, and another no-fault
run stopped unexpectedly. On November 13, VMware could not restart the guest after a recorded
graphics-process crash. Host and saved-replay checks passed with the guest offline.

## Scope and evidence

The review covered first-party native C and headers, CMake/toolchains, contracts and examples,
all host modules, deployment scripts, UI HTML/CSS/JavaScript/SVG, tests, documentation, four
documentation images, repository metadata and CI. The final inventory records each eligible
source file's size and SHA-256. SDK binaries, VM disks, dependencies, generated build products
and every historical duplicate archive are outside that source-review scope. The final inventory
contains **157 files**: 156 source-package files plus the separately reviewed CI workflow.
It is saved at `artifacts/final-source-audit-20261113/inventory.json`; Python/JSON syntax,
simple relative Markdown links and text checks reported no issues. This includes only a
private-key-marker check, not a comprehensive secret-scanner certification.

Review methods included source inspection, strict cross-compilation, host/model regressions,
real Chrome replay tests, screenshot inspection, actual QNX experiments, hostile/malformed
evidence cases, storage refusal, collector loss, control-device probes, and package verification.
This is not exhaustive state-space exploration, a formal timing proof or a safety certification.

All paths starting with `artifacts/` below refer to the development checkout. They are plain
paths because source-only distributions intentionally exclude local evidence. The review packet
contains 14 selected historical raw runs and their current evaluations; it does not contain every
raw audit run or qualify the current build merely because its integrity checks pass.

## Remaining issues, in priority order

| Priority | Finding | Consequence and required next step |
| --- | --- | --- |
| P1 | Unexpected plant RPC timeouts during no-fault motion | A correct defensive stop still fails the normal-motion contract and interrupts a demo. Isolate the plant/controller scheduling and RPC path; qualify the final build with repeated no-fault controls before recording. |
| P1 | CPU workers below the required activity | Latest workers measured about 39.97% and 43.49%, below the unchanged 50% requirement. The scenario cannot claim demonstrated CPU pressure at its intended level. Investigate time-accounting costs, scheduling and host contention with controlled measurements. |
| P1 operational | QNX VM currently offline | VMware logged an unrecoverable `svga` / `mksSandbox` error on November 11. November 13 `vmrun start ... nogui` returned `Unknown error`; SSH timed out. Restore this guest before remaining native/UI checks. |
| P2 operational | Very limited guest file-entry capacity | The tiny QNX6 volume has 3,072 file entries. The last service launch was correctly refused with only 31 entries free despite about 30 MiB free. Verify archives and reclaim duplicate guest files, then confirm at least 32 free entries before launch. Capacity cannot currently be rechecked because the VM is offline. |
| P2 validation | Live UI manual rearm/abort and fresh service launch incomplete | A new opt-in live browser regression is syntax-checked; its native interaction checks remain unexecuted. Existing shell/device rearm/abort and cleanup tests provide narrower evidence. |
| Submission blocker | Public repository, final video, eligibility/registration confirmation and Devpost entry pending | Local source, evidence and drafts are prepared; public submission requirements are not complete. |

The timeout cause is **not isolated**. It would be unjustified to blame VMware alone, and no
deadline was relaxed to make these runs pass. The later VMware graphics crash is an observed
environment problem; it is not proof of the cause of the earlier timing or CPU failures.

## Repairs made during this audit

| Area | Change and reason |
| --- | --- |
| QNX resource manager | Per-open immutable status snapshots keep partial reads consistent. Rewind/EOF handling, embedded-NUL control rejection and partial-startup cleanup were corrected. A native probe exercises nine boundary cases. |
| Deployment storage | Host launch paths now require both 8 MiB and 32 free file entries before uploads. Native runners require 4 MiB and 16 entries. Inode exhaustion is handled even when byte capacity looks healthy. Confirmed refusal becomes NOT STARTED without an impossible fetch action. |
| Evidence validation | Nonobject configuration and invalid numeric control values cannot silently pass. Malformed saved config/status now render safely; detail, HTML export and diagnostic routes avoid the identified HTTP 500 paths while retaining raw evidence. |
| Optional AI explanation | Malformed cache/summary objects are rejected, cached templates are revalidated against current facts, and recognized number/verdict tokens outside fact placeholders are checked. Wording now acknowledges that these checks cannot guarantee semantically correct prose. |
| UI forms | Hidden, irrelevant scenario fields are disabled so they cannot block another fixture's launch. |
| UI replay/animation | New empty/live runs clear stale service facts; custom fault captions use the configured time; pause refreshes the display; IPC motion stops when paused, hidden or stale. Slow-timeout captions use the actual observation. |
| CPU worker | Pipe control polling moved from every arithmetic batch to the existing 10 ms cadence. Follow-up activity improved from roughly 15% to 40–43%, but the required load is still unmet. Abort cleanup passed. |
| Test harnesses | Service validation reports NOT_STARTED cleanly instead of dereferencing a missing report. Saved-browser validation distinguishes an offline guest from a low-storage guest. Live-browser diagnostics retain sampled state on failure. |
| Documentation | Corrected service v2 case counts, watchdog scope, AI claims, reproduction limits, artifact links and historical/current qualification wording. Added the present audit to judge-facing material. |

Storage recovery already completed on November 10 preserved and hash-verified 42 deployment
archives (9,397,016 bytes), eight preflight deployments and a two-file partial upload before
retiring duplicate guest files. Receipts and original failed attempts remain. The planned later
retirement of three service runs and removal of already archived empty deployment directories
did **not** execute: the November 13 attempts stopped at the offline-target check.

For the VMware startup investigation, the crash log and stale disk-lock directory belonging
to the confirmed dead VM process were preserved under `artifacts/vmware-recovery-20261113/`.
The live VMware application lock, virtual disk and snapshot contents were left intact. Restart
still failed. Computer Use could not inspect the UI because its native pipe was unavailable.

## Completed validation

| Check | Result | Evidence in development checkout |
| --- | --- | --- |
| Final Python suite | **233/233 PASS** | `artifacts/final-validation-20261113/python-final.log` |
| Final JavaScript suite | **99/99 PASS** | `artifacts/final-validation-20261113/javascript.log` |
| Deployment storage regression | **9/9 PASS** | `artifacts/final-validation-20261113/deployment-storage-process-policy.log` |
| Native builds with warnings as errors | **x86_64, trace x86_64 and aarch64le PASS**; negative service fixture included | `artifacts/final-validation-20261113/build-*.log` |
| PowerShell syntax | **18 files parsed successfully** | Final validation command record |
| Native resource-manager probe | **9 checks PASS** | `artifacts/resmgr-check-20261110T040647033Z/report.json` |
| QNX IPC preflight | **25 cases PASS** | `artifacts/20261110T040650034Z-05a3c1cf/` |
| Low-space/inode and collector-loss tests | **10 checks PASS** | `artifacts/boundaries-20261110T040655Z/report.json` |
| Windows live-status publication | **5 checks PASS** | `artifacts/live-status-publication-20261109T230046879Z/report.json` |
| Historical saved-report reevaluation | **404 compared, zero verdict/check/timing changes** | `artifacts/final-host-audit-20261109/saved-run-reevaluation.json` |
| Final real-browser saved replay | **13/13 PASS**, Chrome 157.0.8103.79, no page/console errors | `artifacts/final-browser-audit-20261113-offline/report.json` |
| Current setup availability | **9 host checks PASS; target check FAIL** | `artifacts/final-validation-20261113/setup.json` |

The saved-report scan included 844 supported directories representing 428 unique run IDs;
retained archives create duplicates. The 404 original saved reports comprise 327 PASS,
59 FAIL and 18 INCONCLUSIVE. These counts are historical coverage, not a current pass rate.

The first November 13 saved-browser attempt passed 12 checks and failed one overly narrow
test caption assertion: the UI correctly said to start the offline QNX VM. That attempt is
preserved at `artifacts/final-browser-audit-20261113/report.json`. After correcting that
harness assumption, all 13 passed. The first PowerShell storage-test invocation was blocked
by the host's script policy; the scoped `-ExecutionPolicy Bypass` invocation passed without
changing system policy. No failed native observation was discarded or reclassified as a pass.

## Fresh native results

Batch: `artifacts/final-native-audit-20261110T040823Z/report.json`.
Run IDs are `audit-20261110T040823Z-` followed by the row name. Each scenario was run once;
its original evidence and deployed binaries were archived and verified.

| Scenario / row name | Actual result | Matched expectation? |
| --- | --- | --- |
| `before-baseline` | INCONCLUSIVE: stopped before the injected fault | No |
| `before-hardened` | PASS | Yes |
| `after-baseline` | FAIL: expected cycle/brake/stationary violations | Yes |
| `after-hardened` | PASS | Yes |
| `delay60-baseline` | FAIL: expected cycle/brake violations | Yes |
| `delay60-hardened` | PASS | Yes |
| `delay5-baseline` | PASS | Yes |
| `delay5-hardened` | PASS | Yes |
| `normal` | FAIL: unexpected loss of normal motion | No |
| `crash-rearm` | PASS | Yes |
| `cpu` | FAIL: normal motion and insufficient CPU activity | No |
| `custom-plan` | PASS: custom fault/release/rearm schedule | Yes |
| `trace-after` | INCONCLUSIVE: stopped before fault; 43.294 ms controller gap exceeds 40 ms | No |

Result: **9/13 expected outcomes**, including two intentional baseline failures. An intentionally
failing control counts as expected only when the expected failure set is observed; missing
pre-fault motion does not qualify a comparison. Diagnostic runs remain separate from normal timing.

After the CPU-polling change, `artifacts/cpu-polling-20261110T143219Z/report.json` retained:

- `web-20261110T143220Z-7f6dfa89`: FAIL only on CPU-pressure strength; normal motion passed.
- `web-20261110T143256Z-89ffbfa9`: FAIL normal motion, with a plant RPC timeout late in the run.
- `web-20261110T143331Z-b371a6cc`: user-abort result INCONCLUSIVE as expected; both active CPU
  workers stopped and the cleanup check passed with no remaining owned processes.

Service validation at `artifacts/service-adapter-validation-20261110T143555Z/report.json`
passed the increment adapter (5 cases), temperature v2 (20 cases), deliberate boundary defect
(exactly two expected failed replies), and negative exports. The final web service launch was
refused for 31 free file entries. The batch therefore remains FAIL; it is not an all-pass service
validation. A missing-report assumption in that test was subsequently repaired.

The historical 90/90 session remains valid evidence for its own recorded build and environment.
It does not supersede these newer findings.

## Animation and interface assessment

Source and model review covered parcel interpolation and journey limits, observed versus planned
fault states, before/after receive diagrams, slow reply, sensor death/replacement/generation,
recovery versus explicit rearm, CPU worker cards, service-case animation, synchronized comparison,
pause/seek/speed controls, stale/buffered telemetry, reduced motion and lifecycle transitions.

Browser checks exercised saved normal motion, SEND/REPLY boundaries, crash/rearm replay, a
historical passing CPU run, service filters and HTML/JSON/JUnit downloads, matched comparison,
keyboard focus/seek, 390/960/1920 px layouts and reduced motion. The November 9 set of 13 captures
and all four documentation images were reviewed; key November 13 comparison, narrow-conveyor
and service-defect captures were inspected again. No overlap or blocking rendering defect was
found in those captures. Narrow-screen diagram labels are small; service tables intentionally
scroll horizontally. A 960 px layout check is not certification of actual browser zoom.

Remaining: real 200% zoom, full keyboard/accessibility traversal, other browser engines, live
manual UI controls, connection-loss/recovery interaction and a complete human-reviewed video.
No frame-rate guarantee or universal animation smoothness claim is supported. See the detailed
[browser checklist](../BROWSER_CHECKLIST.md).

## Hackathon fit and submission status

Official pages were rechecked November 13: [requirements](https://qnx.devpost.com/),
[rules](https://qnx.devpost.com/rules), and [schedule](https://qnx.devpost.com/details/dates).
The deadline is **December 15, 2026, 2 pm EST / 1 pm America/Chicago**.

| Requirement | FaultLab status |
| --- | --- |
| Meaningful QNX 8 project/support tool | Strong fit: native IPC, resource manager, scheduling, tracing, SDK builds and measured execution |
| One category | Recommended: Developer Tooling & Host Tools |
| Public repository with license, full source/assets and build/run instructions | MIT and local source/docs prepared; public URL pending |
| Feature description | Draft prepared; reliability limitations now explicit |
| Public YouTube demonstration under three minutes | Script/rehearsal exist; finished reviewed video and URL pending |
| Tutorial bonus URL | Codelab exists locally; publication/URL pending |
| Eligibility, rights and submission-period requirements | Development records begin November 4; creator must confirm personal eligibility, registration and rights |
| Completed Devpost entry | Pending |

The QNX-specific technology and tutorial bonus prizes are plausible fits. Registration counts
do not reveal the strength or number of completed eligible entries, so a numeric winning
probability would be invented.

## Rating and winning prospects

These are reviewer estimates, not official judging scores. The official rules give equal weight
to technological implementation, design, potential impact, and innovation/AI creativity.

| Dimension | Rating | Assessment |
| --- | ---: | --- |
| Technological implementation | 8.0/10 | Deep QNX integration, evidence integrity and useful negative tests; current native reliability prevents a higher score. |
| Design | 8.7/10 | Coherent measured replay, clear comparisons and service workflows; live/zoom/accessibility validation remains incomplete. |
| Potential impact | 7.8/10 | Specific value for testing QNX services and teaching bounded IPC; no external-user validation or independent-machine reproduction yet. |
| Innovation / AI creativity | 8.3/10 | Exact IPC-boundary injection combined with consequence replay, kernel correlation and reusable contracts is distinctive. Optional AI is secondary and appropriately constrained. |
| **Overall** | **8.2/10** | Rounded equal-weight assessment of the project as reviewed. |

FaultLab is a credible category contender once the reliability and submission gaps are closed.
Its QNX depth is its strongest competitive advantage. An unstable live demonstration, missing
public deliverables or unsupported performance claims would materially weaken that position.
There is insufficient evidence to call it a likely grand-prize winner or assign winning odds.

## Highest-value finishing work

1. Restore the existing QNX VM and verify its disk/file-entry capacity. Preserve evidence during
   cleanup; the prepared archival scripts must recheck idle state and hashes before retirement.
2. Diagnose normal-motion timeouts and insufficient CPU activity. Keep the current contracts;
   demonstrate repeatability on the final binaries, preferably on an independent setup.
3. Complete `tests/browser-live.cjs` and a fresh temperature-v2 UI launch. Review live-to-final
   transitions, rearm, abort and recovery with the actual final outcomes visible.
4. Record a clear sub-three-minute demonstration: one live QNX execution, the matched replay,
   and the real service defect. Label saved replay and state the measured environment.
5. Review and publish the source and selected evidence, verify public access, confirm eligibility,
   add the video/tutorial URLs, and complete Devpost before the deadline.

The optional paid Claude API request was not executed, Arm was cross-built but not run, no
physical conveyor was tested, and independent-machine reproduction remains pending. No source
was committed or published, no messages were sent, and no Devpost form was submitted by this audit.

## Local deliverables

- `artifacts/source-final-20261113/FaultLab-source.zip`: source, assets, instructions and this audit.
- `artifacts/submission-final-20261113.zip`: offline review packet with 14 selected historical
  native examples, a prominent current-audit notice and `submission_ready: false`.
- `artifacts/final-audit-evidence-20261113.zip`: current matrix/follow-up/service evidence,
  failed and successful browser attempts, setup failure, validation logs and source inventory.

Each ZIP has a companion SHA-256 file. Package verification checks archived bytes and selected
evidence, not general runtime correctness. SDKs, VM images, private keys and compiled programs
are excluded. Evidence includes local addresses, PIDs, paths and timestamps; review before public
release. The CI workflow is reviewed in the inventory but is not included by the existing
source-only packager; retain `.github/workflows/tests.yml` when publishing the repository itself.
