# Milestone 15: `/dev/faultlab` resource manager

Recorded November 9, 2026 on the development VM (QNX 8.0.0 x86_64, 2 vCPUs).

## What changed

The active runner now serves its experiment as a QNX resource manager. Any QNX
shell tool can see and control the run, without FaultLab's host side:

```sh
cat /dev/faultlab/status            # live snapshot of the run
echo rearm > /dev/faultlab/control  # request an explicit rearm
echo abort > /dev/faultlab/control  # abort the experiment
```

- **Implementation** (`src/runner_resmgr.c`): a dispatch thread inside
  `faultlab_runner`. It uses `dispatch_create`, `iofunc_func_init`,
  `iofunc_attr_init` and `resmgr_attach` for both paths, then a
  `dispatch_block` / `dispatch_handler` loop.
  - `status` is a regular 0444 file. Its read handler (`iofunc_read_verify`) copies
    one consistent snapshot under a mutex and replies with `resmgr_msgreply`.
  - `control` is a regular 0200 file. Its write handler (`iofunc_write_verify`,
    `resmgr_msgget`) accepts only `rearm` or `abort` (≤ 16 bytes, trailing
    whitespace ignored). Anything else returns `EINVAL`.
- **Same safety path as before.** A device request only sets a flag. The runner
  loop consumes it in the same cycle position as the marker files, and records
  it as evidence:
  - `rearm_requested a=3` (sources: 1 marker, 2 scheduled, 3 `/dev/faultlab`);
  - `aborted a=1` (0 marker, 1 `/dev/faultlab`).

  The controller still decides whether a rearm is authorized, and early rearms
  are still rejected. Abort outranks a pending rearm.
- **Lifetime.** The paths exist only while an experiment runs. The guest
  watchdog's target lock allows one experiment at a time. The paths disappear
  when the experiment process exits, because that process owns the pathname.
- **Priority.** The channel keeps QNX priority inheritance. `pidin` showed the
  resource-manager thread RECEIVE-blocked at priority 10, the priority of the
  last shell `cat`, while the runner's main thread stays at FIFO 20. Status
  readers therefore cannot preempt the runner or the conveyor (30–50).
- **Fallback.** If attaching fails, the runner says so on stderr, and marker-file
  controls keep working.
- **Host side.** `control-conveyor.ps1 -Via resmgr` (now the default, via `-Via auto`; see Milestone 17) writes to the device, and
  only if `/dev/faultlab/status` names the requested run. The workbench detail
  line names the device when the recorded source is `/dev/faultlab`.
- **Evaluator.** Unchanged. All 372 saved runs with complete evidence re-evaluate
  with identical verdicts, checks and measurements.

## Native results

| Run | What it shows | Verdict |
| --- | --- | --- |
| `conveyor-resmgr-rearm-20261109T014603Z` | Hardened crash at 5 s, no scheduled rearm. `echo rearm` at 12.778 s; the controller armed 1.98 ms later and motion resumed | PASS (11 checks) |
| `conveyor-resmgr-abort-20261109T014526Z` | Hardened after-receive stall. `echo abort` at 8.380 s; measurement ended 12 µs later | INCONCLUSIVE (aborted evidence never passes) |
| `comparison-20261109T014706350Z` | Stall pair, before and after receive | Baseline FAIL (195.0 / 195.4 ms to brake); hardened PASS (4.4 / 5.2 ms) |
| `conveyor-20261109T014827666Z-84c2e492` | No fault | PASS |
| `conveyor-20261109T014847706Z-429b1f81` | Crash with scheduled rearm at 10 s | PASS (`explicit_rearm`) |
| `conveyor-20261109T014908703Z-43508308` | Slow reply, 60 ms per reply | PASS |

Live status read over SSH during the crash run:

```text
run conveyor-resmgr-rearm-20261109T014603Z
phase after-fault
elapsed_ms 5320
fault crash at 5000 ms
controller RECOVERING
sensor_generation 2
plant_speed_um_s 0
control: echo rearm|abort > /dev/faultlab/control
```

```text
# ls -l /dev/faultlab/
--w-------  1 root root 0 2026-11-07 04:42 control
-r--r--r--  1 root root 0 2026-11-07 04:42 status

# pidin -p faultlab_runner
     pid tid name                         prio STATE          Blocked
1265381401   1 ./faultlab_runner             10r NANOSLEEP
1265385495   1 ./faultlab_runner             20f REPLY
1265385495   2 ./faultlab_runner             10f RECEIVE        1
```

The first line is the guest watchdog (`faultlab_runner start`). It holds the target
lock and supervises the experiment. The experiment runner is pid 1265385495. Thread 1 is its
FIFO 20 loop. Thread 2 is the resource manager, RECEIVE-blocked on channel 1.

`ls /dev/faultlab` after every run: `No such file or directory`.

## Software checks

- QNX `-Werror` builds, normal and diagnostic-trace.
- 210 Python tests.
- 86 Node tests, including the new source-labelling test: the device is named
  only when `a=3` (rearm) or `a=1` (abort) was recorded.
