# VM timing calibration

Recorded November 4, 2026 (local date; run IDs use November 5 UTC).

The initial `qnx-vm-v1` profile declared a 30 ms cycle-gap limit. It demonstrated
the intended baseline/hardened stall difference at both hook boundaries and
explicit rearm, but two runs exposed ordinary-operation timing overruns:

| Run ID | Observation |
| --- | --- |
| `comparison-20261105T043030253Z-before-hardened` | Controller gap 32.740 ms at experiment time 3.311 s; controller latched stopped before the planned fault. Comparison was INCONCLUSIVE, with the cycle and pre-fault motion violations retained. |
| `m2-normal-20261105` | Controller gap 30.266 ms and plant gap 33.508 ms near 5.124 s; no fault was injected. Controller latched stopped. Run FAIL. |

The data establishes measured scheduling gaps, not their cause. No host-security,
virtualization, VM resource, or QNX scheduler settings were changed to hide them.
Both failed runs and their original configurations/reports remain in `artifacts/`.

Before collecting new comparison evidence, `qnx-vm-v2` increases only the
cycle-gap limit to **40 ms**, allowing some margin above the observed 33.508 ms.
The controller still latches stopped when it observes a gap above that limit.
This is an empirical development profile, not a worst-case timing guarantee.

Unchanged: 10 ms cycle period, 2 ms bounded RPC, 50 ms sample freshness, 200 ms
plant lease, 0.5 m/s speed, 5 m/s² deceleration, ten valid samples, 50 ms brake
deadline, 250 ms stationary deadline, 15 s experiment, fault at 5 s, release at
8 s. Both comparison profiles use the same executables and configuration except
for the bounded versus unbounded sensor RPC. Plant RPC remains bounded in both.

Old results are not re-evaluated against the new limit. New runs record
`timing_profile: qnx-vm-v2`, the limit, and build/source hashes. The
[Milestone 2 validation record](history/MILESTONE_2.md) lists the new results and
remaining limitations.

On November 5, further v2 validation observed a 48.217 ms plant gap in a recovery
run and a 50.067 ms controller gap in a stall regression. The 40 ms limit was
retained, and both runs/batches report failure. These observations supersede any
assumption that the initial v2 sample established timing repeatability. See
[Milestone 3](history/MILESTONE_3.md) for run identities and the exact experiment times.
