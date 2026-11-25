# Development history

Dated engineering records written while FaultLab was built, kept unedited as evidence of
how each result was obtained, including the failures. For current results and instructions,
start at the [README](../../README.md).

| Record | What it covers |
| --- | --- |
| [Milestones 1–4](MILESTONE_1.md) | Native conveyor, bounded IPC, crash recovery, CPU pressure |
| [Milestones 5–7](MILESTONE_5.md) | Browser workbench, live telemetry, comparison |
| [Milestone 8](MILESTONE_8.md) | The 90/90 repeated-run session (November 7) |
| [Milestones 9–13](MILESTONE_9.md) | Service contracts, clean-source rebuild, kernel tracing, browser review |
| [Milestones 14–17](MILESTONE_14.md) | Slow replies and error paths, `/dev/faultlab`, explainer and codelab, final verification |
| [November 13 audit](FINAL_AUDIT.md) | Two open reliability findings, later traced to the test platform |
| [Conveyor playback](CONVEYOR_PLAYBACK.md), [scenario visuals](SCENARIO_VISUALS.md) | How replay motion and the scenario diagrams were derived from recorded evidence |
| [Earlier submission draft](SUBMISSION_DRAFT.md) | The write-up before the November 25 requalification; replaced by [DEVPOST.md](../DEVPOST.md) |

The November 13 audit's open findings (a no-fault stop and weak CPU pressure) were
investigated on November 24–25. The stop was a 2 ms sensor timeout inside a multi-millisecond
stall of the virtual machine; FaultLab now measures such stalls with its testbed probe and
attributes them explicitly instead of blaming the code under test.
