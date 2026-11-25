# Milestone 16: explainer, codelab, architecture and Arm build

Recorded November 9, 2026 (UTC) on the development machine and VM (QNX 8.0.0 x86_64).

Final-audit clarification: the explainer rejects digits and recognized number
words outside placeholders; this is a token check, not a guarantee that its prose
contains no unsupported claim. The current submission draft omits the earlier
ISO 26262 citation mentioned in this historical milestone.

## What changed

- **Optional AI explainer** (`host/explain.py`, workbench panel). Claude writes the prose,
  and FaultLab inserts every number and verdict word.
  - Templates cite `{{fact:…}}`, `{{check:…}}` and `{{verdict}}`.
  - A digit, a number word, a verdict verb or an unknown placeholder in Claude's own
    text rejects the whole answer.
  - The verdict badge never reads the explanation.
  - The input is scrubbed: a scan of all 397 saved reports found no paths, addresses
    or user names in the facts table.
  - Request: `claude-opus-5-5`, strict JSON schema, `effort: medium`, server-side
    `fallbacks: "default"`.
  - The `anthropic` package is optional. Without it, the panel is disabled with a
    setup message.
  - Ten tests use a fake client, with no network. A headless-Chrome check covered the
    panel at desktop and phone width (no overflow, no console errors), the cached
    explanation after a reload, and the disabled state without the SDK.
  - No live API call has been made. One needs the creator's key and approval.
- **QNX codelab** (`docs/codelab/qnx-bounded-msgsend/`): "Bound QNX Message Passing with
  TimerTimeout", in the claat format used by `qnx/codelabs`. The new standalone
  `server.c` and `client.c` compile for x86_64 and aarch64le, and build with `-Werror`
  in the normal CMake build. Every output in the codelab was captured on the VM:
  - unbounded SEND- and REPLY-blocked clients in `pidin`;
  - a priority-10 server running at its client's priority 25 (priority inheritance);
  - 50 ms bounds expiring at 50.9–51.8 ms;
  - a late `MsgReply` failing with `ESRCH`;
  - a crashed server returning `ESRCH` in 0.455 ms;
  - 5 / 20 / 100 ms timeouts measuring 6.181 / 20.874 / 101.690 ms on the 1 ms tick.
- **Architecture** (`docs/ARCHITECTURE.md`): eight Mermaid diagrams, all checked with
  Mermaid 11.4.1 in headless Chrome, plus an invariants table naming where each
  invariant is enforced.
- **Raspberry Pi build**: `cmake/qnx-aarch64le.cmake` and
  `scripts/build.ps1 -Architecture aarch64le`.
  - Every target builds as ELF 64-bit ARM aarch64: the normal build, the diagnostic
    trace build, the boundary-bug fixture and the codelab.
  - Run-tested on x86_64 only.
- **Write-up**: `SUBMISSION_DRAFT.md` is organised by the four judging criteria, with a
  verified impact citation: ISO 26262-6 lists fault-injection testing, highly
  recommended at ASIL D. The demo script adds the `/dev/faultlab` rearm and one line
  on the explainer. The demo catalog adds the resource-manager run, now 14 runs.

## Checks

- Python: 220 tests. Node: 86 tests.
- `tests/browser-review.cjs`: 13 of 13 checks against the restarted workbench.
- Review packet: rebuilt from this commit and verified with `prepare_submission.py --verify`.
  It contains the 14 catalog runs, the docs and the source ZIP.
- Saved runs re-evaluated with identical verdicts and checks: 372 (Milestone 15). The
  evaluator did not change in this milestone.
