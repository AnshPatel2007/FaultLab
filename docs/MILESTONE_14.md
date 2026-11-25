# Milestone 14: fault plan, slow reply and error-path contracts

Recorded November 9, 2026 on the development VM (QNX 8.0.0 x86_64, 2 vCPUs).

## What changed

**Configurable fault plan.** A conveyor fault no longer has to start at 5 s and
last 3 s. Runs choose the fault time (1–12 s) and, for stalls and slow replies,
its duration (0.1–9 s, ending by 14 s). The runner, `run-conveyor.ps1`, the
workbench and the evaluator enforce the same bounds. Defaults reproduce the
original schedule exactly. No-fault and CPU runs keep their fixed schedule,
because their contracts are defined for it.

```powershell
.\scripts\run-conveyor.ps1 -Profile hardened -Hook after -FaultAtMs 3000 -FaultDurationMs 1000 -RearmAtMs 7000
```

**Slow-reply fault.** `-Hook delay -DelayMs N` makes the sensor hold every
request for N ms (1–1000) before replying, for the duration of the fault. The
sensor records the *measured* hold of every delayed reply. The VM kernel tick is
1 ms, so a 5 ms request typically measures 5–6 ms. The evaluator accepts two
outcomes:
- **Tolerated:** no brake is recorded and the conveyor keeps its speed
  (`delay_tolerated`).
- **Stopped:** the existing `fault_to_brake`, `fault_to_stationary` and
  `no_automatic_rearm` contracts apply unchanged.

Overrunning the cycle budget, or braking after the 50 ms limit, still fails.
`compare-stall.ps1 -Hook delay -DelayMs N` records a matched pair.

**Service error-path contracts.** A vector may require a rejection:
`{"request": "151000", "error": "ERANGE"}`. Allowed names come from the QNX SDK
`errno.h`. `ESRCH`, `ETIMEDOUT` and `EINTR` are refused, because they are the
harness's own IPC outcomes. The server now reports *how* a response was delivered
separately from *what* the application answered. A correctly delivered rejection
is therefore a clean exit. The application's late answer after a REPLY-blocked
timeout is not judged, since the client never receives it.
`temperature-alarm-v2` adds the 151 C → ERANGE vector. v1 is unchanged: saved runs
embed it, and the deliberate boundary-bug check uses it.

## Native results

| Run | Result |
| --- | --- |
| Slow reply 5 ms, baseline `comparison-20261109T001127197Z-delay-baseline` | PASS: tolerated, controller max gap 11.7 ms |
| Slow reply 5 ms, hardened `comparison-20261109T001127197Z-delay-hardened` | PASS: timeout, brake 8.183 ms, stationary 114.311 ms |
| Slow reply 60 ms, baseline `comparison-20261109T001252742Z-delay-baseline` | **FAIL (intended)**: cycle 71.815 ms > 40 ms, brake 71.533 ms > 50 ms |
| Slow reply 60 ms, hardened `comparison-20261109T001252742Z-delay-hardened` | PASS: brake 11.576 ms, stationary 120.185 ms |
| Custom plan, after-stall at 3 s for 1 s, rearm 7 s `conveyor-20261109T001629469Z-933f0869` | PASS |
| Live workbench slow reply, 5 ms at 3–5 s `web-20261109T002001Z-9558c348` | PASS: brake 6.8 ms |
| Default regression `comparison-20261109T001347135Z` (before/after pairs) | Both pairs accepted: baselines 200.8 / 205.1 ms FAIL, hardened 5.0 / 11.1 ms PASS |
| No-fault, crash, crash + rearm 11 s (`conveyor-20261109T0015…`) | PASS |
| Temperature alarm v2 `service-20261109T002838659Z-24005734` | PASS 20/20, both `rejection` checks |
| `tests/target-service-adapter.py` → `service-adapter-validation-20261109T002853Z` | PASS 11/11; v1 boundary bug still exactly 2 FAILs |
| `preflight.ps1` → `20261109T002927569Z-873e0c51` | PASS 25/25 |

The slow-reply pairs show a trade-off rather than a single winner. At 5 ms the
strict timeout stops a line the unbounded controller could have kept running. At
60 ms the unbounded controller overruns its cycle and brakes too late.

## CPU pressure: unresolved load shortfall

Two CPU-pressure runs failed `cpu_pressure`: `conveyor-20261109T001609473Z-2b6c608a`
and `conveyor-20261109T001727551Z-bc3f52a0`. Each priority-5 worker received only
about 19% of its CPU time, against the 50% the contract requires. In 36 earlier
CPU runs, the lowest worker fraction was 57%.

A rebuild of the previous commit (`d505188`, before these changes) failed the
same way, at 19%. The guest showed no competing process.

The Windows host was on AC power, on the Balanced plan, at full clock. These
observations do not isolate the cause. Host/VM scheduling and guest CPU-time
accounting remain hypotheses; the same result in older code does not exclude a
shared defect. The FAIL
is kept: the evaluator correctly reports that the load was never established.
Restart the VM and close competing applications before re-running CPU
qualification.

## Software checks

- 210 host tests and 84 browser-model tests pass.
- All 355 previously saved runs re-evaluate to byte-identical reports under the
  new evaluator. The only differences are the three new temperature-v2 runs, which
  the previous evaluator did not know.
- The native build passes `-Wall -Wextra -Wpedantic -Werror`, including the
  diagnostic-trace build.
- The browser rehearsal (`tests/browser-review.cjs`) passes 13/13.
- Headless Chrome confirmed the fault-plan form, live slow-reply view and
  slow-reply comparison race.
