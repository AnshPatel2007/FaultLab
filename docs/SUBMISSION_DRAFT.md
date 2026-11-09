# FaultLab for QNX

Creator: **Ansh Patel** — solo entry.

Category: **Developer Tooling & Host Tools**.

Tagline: **Inject a failure. Measure the response. Keep the proof.**

Draft text for the submission form; repository and video links remain unset.

## Inspiration

A service can look correct until its peer stops replying. In a real-time system,
“it eventually recovered” leaves the important questions unanswered: how long
did control stall, what stopped the plant, and was motion authorized to resume?

I wanted a small QNX fault laboratory that makes those questions observable and
repeatable on a development laptop. The conveyor makes the consequence visible;
the product is the testing workflow and the evidence behind it.

## What it does

FaultLab runs finite experiments on an actual QNX 8 target from a Windows host.
It injects deterministic stalls before message receipt or before reply, slow
replies that answer late instead of never, sensor crashes, and bounded CPU
pressure. Each run declares its fault plan: when the fault starts and how long it
lasts. Separate QNX processes simulate the sensor,
controller and conveyor plant. The guest controls fault timing, stopping,
bounded restart, explicit rearm and cleanup even if the browser closes.

The workbench shows measured motion, process generations, timing distributions,
fault inspection and matched baseline/hardened comparisons. Saved runs are
labelled replay. HTML, JSON and JUnit exports preserve PASS, FAIL and INCONCLUSIVE
outcomes; missing evidence does not become a pass.

A reusable C service adapter extends the workflow beyond the conveyor. Adding a
service takes two files, a C function and a versioned JSON contract; the build,
evaluator, CLI and workbench discover the pair automatically. The
temperature-alarm example checks boundary inputs, an out-of-range input that
must be rejected with `ERANGE`, and the same five IPC cases: normal reply, SEND
timeout, REPLY timeout, server crash and a fresh endpoint.
A deliberately incorrect boundary implementation is detected by the unchanged
application contract. Optional bounded kernel captures correlate thread blocking
states with exact application events.

## How it is built

The target programs use C17 and QNX native message passing: `MsgSend`,
`MsgReceive`, `MsgReply`, and `TimerTimeout` covering both SEND and REPLY states.
Fixed-priority processes, monotonic clocks, generation-tagged endpoints and
independent watchdog cleanup make experiments bounded and attributable.
Diagnostic builds use `TraceEvent` markers and `tracelogger`; the host decodes
them with `traceprinter` and verifies identities and clock intervals.

Windows PowerShell builds and deploys through the QNX SDP toolchain, CMake,
Ninja and OpenSSH. Python evaluates recorded evidence and serves a loopback-only
workbench. Vanilla JavaScript renders the measurements and replay. The tested
environment is SDP 8.0.5 with a QNX 8.0.0 x86_64 guest in VMware, two virtual CPUs
and 1 GiB RAM. No physical conveyor or sensor is required.

Original project source uses the MIT license. The QNX SDK and VM image are
obtained separately under their own terms; they are not included in the source ZIP.

## Results we can demonstrate

- A matched recorded reply-stall pair started braking at **206.083 ms** in the
  unbounded baseline and **10.402 ms** in the hardened profile. The independent
  plant lease eventually brakes the baseline; the baseline still fails its
  controller-cycle, brake and stationary contracts.
- One **31.22-minute, mostly idle host session** accepted all **90 expected
  outcomes**: 72 hardened passes, nine intentional baseline failures and nine
  service passes covering 900 IPC cases. This qualifies that finite historical
  session and its recorded binaries, not every subsequent source revision.
- The deliberate temperature bug produces exactly two incorrect-reply failures
  at 80 C. The correct implementation passes all 15 native cases, and the v2
  contract passes all 20, including the required `ERANGE` rejection at 151 C.
- A 60 ms slow reply makes the unbounded baseline overrun its 40 ms control cycle
  (71.8 ms) and brake at **71.5 ms**, past its 50 ms limit; the hardened timeout
  stops in **11.6 ms**. At 5 ms the trade-off flips: the baseline tolerates the
  delay and keeps moving, while the strict timeout stops the line in 8.2 ms.
- Before/after kernel diagnostics confirm different controller blocking states
  and correlate them with the recorded stop response. These instrumented runs
  remain separate from normal timing qualification.
- A clean source extraction on this computer rebuilt and ran both fixtures.
  Independent-machine reproduction is still pending.

## Challenges and what I learned

The difficult part was preserving the distinction between an application fault,
lost evidence, and a browser display delay. A stalled display must not invent
plant motion, and successful recovery must not erase a missed deadline.

Development uncovered timing violations under different host conditions,
guest-storage pressure, a Windows live-status publication failure, and QNX build
path restrictions. Their records remain documented. I learned to verify the
fault boundary and process ownership, retain failed results, and separate
instrumented diagnostics from ordinary performance observations.

## Why it is useful

QNX service developers, integration teams and learners can test timeout handling
and recovery policies before attaching hardware. A small adapter and explicit
contract make an application boundary test repeatable. A shared evidence format
lets the developer inspect the same result in the UI, a report or a CI artifact.

The demonstrated value is reproducible fault diagnosis and concrete defect
detection. We have not measured customer time savings, deployed this in a factory,
or established production safety. Physical I/O, more service contracts and
independent-host validation are future work.

## AI assistance

I used Codex to assist with architecture proposals, implementation, testing,
debugging and documentation. I chose the project direction, installed and
operated the QNX environment, reviewed the product behavior and supplied feedback
that changed the conveyor visualization and scenario explanations. I also used
Claude Code to review the finished project and restructure the README. The reported
results come from recorded QNX executions and explicit checks. AI is not part of
the runtime controller or its timing decisions.

## Where to inspect the QNX connection

| Reviewer question | Source or evidence |
| --- | --- |
| Are the IPC calls native? | `src/conveyor_common.c`, `src/ipc_check.c`, `src/ipc_server.c` |
| Who owns fault timing and cleanup? | `src/runner.c`, target watchdog and final status/events |
| Is a restart a new sensor? | `src/controller.c`, generation and endpoint checks |
| Does it build for QNX? | `cmake/qnx-x86_64.cmake`, `scripts/build.ps1`, fresh-source record |
| Can a real defect fail? | `tests/fixtures/temperature-boundary-bug.c`, unchanged service contract and negative report |
| Are kernel observations genuine? | `src/conveyor_trace.c`, `.kev` capture, decoded trace and correlation hashes |
| Can I repeat it? | `docs/FRESH_SETUP.md`, `docs/SERVICE_INTEGRATION.md`, `docs/JUDGE_GUIDE.md` |

Optional tutorial entry: the service-integration tutorial above teaches one
concrete QNX task. Supply its actual public URL after the repository is published.

Public repository URL: **not created or published in this milestone**.

Public video URL: **not recorded or uploaded yet**.
