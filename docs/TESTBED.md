# Testbed probe: your code failed, or the platform did?

A timing test is only as trustworthy as the machine it runs on. On a virtual machine, the
hypervisor can take a virtual CPU away for milliseconds, and a correct real-time program then
misses a deadline it would meet on real hardware. Without evidence, that looks exactly like a bug.

FaultLab measures the platform during every conveyor run and keeps the two cases apart.

## What the probe measures

`faultlab_probe` (`src/probe.c`) starts before every other process in a run:

- one thread per CPU, pinned with a verified runmask (`ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`);
- `SCHED_FIFO` priority **60**, above every conveyor process (sensor 30, controller 40, plant 50);
- each thread asks to wake every **1 ms** with an absolute `clock_nanosleep` and records how late it woke.

A late wake-up of a priority-60 thread means that CPU was not available to the most important
work in the experiment. The measuring threads do no IPC and no logging; the main thread publishes
250 ms windows, every wake-up 2 ms or more late (a **stall**, with its scheduled time), and a final
histogram. A missing record, a histogram that does not add up, or an unfinished probe makes the
run's evidence incomplete, so it cannot pass.

## The one rule that uses it

A failed timing check becomes **INCONCLUSIVE, attributed to the testbed**, only when measured
stalls overlapping the violation cover the whole amount by which the limit was missed. Each stall
counts only from its scheduled wake-up plus the run's ordinary wake-up latency (the 99th percentile
of its own histogram, at most one period), so the rule never overstates a stall.

| Failure | Window weighed against stalls | Explained when stalls cover |
| --- | --- | --- |
| Control-cycle gap over 40 ms | the overrunning cycle | the excess over 40 ms |
| Brake or stationary deadline missed | fault request to the plant event | the excess over the deadline |
| Conveyor stopped with no fault injected | the cycle whose bounded call timed out (`ETIMEDOUT` only) or overran | the 2 ms bound less 0.25 ms of service time, or the cycle excess |
| CPU worker below 2.5 s of CPU time | that worker's 5 s load window, stalls on its own CPU only | the shortfall |

What the rule never does:

- turn anything into PASS;
- excuse a failure the stalls cannot account for. The unbounded baseline's 200 ms brake stays
  FAIL even with stalls in the window: a 17 ms stall cannot explain a 150 ms miss;
- excuse a stop for any reason other than a bounded call that timed out or an overrun cycle;
- change a historical run. Runs recorded before the probe existed are evaluated exactly as
  before. `host/reevaluate.py` re-checks every saved report: 1,239 runs, 0 verdict or check changes.

## Proof on real evidence

During a no-fault run we froze the whole VM from Windows for a moment (`vmrun pause`, then
`unpause`). Inside the guest, time jumped by about 0.6 s:

| Check | Without the probe | With the probe |
| --- | --- | --- |
| normal motion | FAIL | INCONCLUSIVE (testbed) |
| controller cycle budget, 603.2 ms / 40 ms | FAIL | INCONCLUSIVE (testbed) |
| plant cycle budget, 595.1 ms / 40 ms | FAIL | INCONCLUSIVE (testbed) |

The report reads: *"Testbed stall: CPU 0 was unavailable to the FIFO 60 probe for 594.2 ms at
8.101 s; measured stalls cover 595.3 ms of the 563.2 ms excess. The platform, not the code under
test, missed real-time service."* Both CPUs show the same stall. Run
`stress-vmpause-20261125T010343Z` is included in the featured evidence.

![The VM-freeze run's control-cycle chart: a violet testbed-stall band covers the controller's 603 ms cycle gap](images/testbed-chart.png)

![Contract results of the VM-freeze run: normal motion and both cycle budgets INCONCLUSIVE with a testbed tag and the measured stall](images/testbed-attribution.png)

The opposite case is in every qualification matrix: the deliberately unbounded baselines record
dozens of short stalls and still FAIL, because no stall explains a 200 ms brake.

## An unplanned stall, handled the same way

During one attempted long qualification session we ran heavy jobs on the Windows host at the same
time (building a 40 MB evidence archive). Run `session-20261125T012859Z-01-custom-plan` shows what
followed, and every layer did its job:

1. At 7.186 s both vCPUs stopped for 1,919 ms (the probe recorded the stall on each CPU). The
   controller saw a 1,924 ms control cycle, latched a stop, and the plant braked.
2. From 12.2 s no guest process produced a record for about 15 s: the whole VM was frozen.
3. When the VM resumed, the guest watchdog found its 23 s deadline passed and ended the run's
   process group, cutting the last record mid-write. The target reported `ERROR`.
4. The evaluator refused the damaged evidence: **INCONCLUSIVE**, evidence incomplete. Nothing was
   counted as a pass or a failure of the code.

We stopped that session, kept its evidence, and re-ran the qualification with the host idle.

## What the probe found on our machine

- Ordinary wake-ups are 0.25–1 ms late: the QNX timer fires on the 1 ms clock tick.
- Under Windows with Hyper-V active, VMware runs the guest in its user-level monitor mode
  (`Monitor Mode: ULM` in `vmware.log`). Each 15 s run records tens of short stalls (2–3 ms) and
  occasionally one near 10 ms.
- With one CPU worker per vCPU, execution continuity (cycle-counter gaps measured by the worker
  itself) and the kernel's CPU-time accounting agree: 84% executing versus 87% accounted. Each
  timer tick costs the guest about 0.2 ms.
- The November 10 no-fault stop on the original VM had exactly this shape: the sensor received
  a request, then did not run again for about 4 ms, so the controller's 2 ms bounded call timed out
  and the conveyor stopped safely.

These are observations on one Windows + VMware host, not guarantees. The probe exists so that every
run carries its own record of how real-time its platform actually was.
