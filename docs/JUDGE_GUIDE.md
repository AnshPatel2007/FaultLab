# Review FaultLab in five minutes

By Ansh Patel, solo developer. FaultLab is a fault-injection workbench for QNX 8 services. The
conveyor is a simulated plant that makes the consequences of an IPC fault visible; every process
in it is native QNX code.

## 1. In your browser, nothing to install (3 minutes)

Open the **recorded replay** linked at the top of the [README](../README.md). It is the real
workbench UI, served with precomputed answers from saved QNX 8 runs, so every motion, timing and
verdict you see was measured on a QNX target. Nothing runs in your browser. Each run opens with a
one-sentence result built only from its own report, under its verdict.

The four **Start here** steps at the top cover the headline results:

1. **Watch a bounded call stop the line.** The sensor freezes mid-request; the controller's
   `TimerTimeout`-bounded `MsgSend` times out and the replay slows to one-tenth speed around the brake.
2. **Race it against an unbounded call.** The featured matched pair loads and plays: the same fault,
   the same QNX binaries, only the sensor timeout differs. The unbounded baseline misses the 50 ms
   brake deadline by four times and stays FAIL; the bounded run brakes in milliseconds.
3. **Blame the platform, not the code.** The VM was paused from Windows mid-run. The violet band on
   the cycle chart is the probe's measured 594 ms stall; the checks read INCONCLUSIVE with a
   *testbed* tag, where without the probe they would read FAIL. See
   [how the testbed probe decides](TESTBED.md).
4. **Catch a bug with a two-file contract.** One C function and one JSON contract: the deliberate
   80 °C off-by-one is caught in exactly two of the cases, while the timeout and crash cases pass.

Then, from the saved-run list: the **crash and recovery** runs (a replacement sensor process with a
new PID and generation is validated, but the conveyor stays stopped until an explicit rearm), and a
**kernel diagnostic** with its **Kernel trace** link (the controller is REPLY-blocked in one stall and
SEND-blocked in the other, joined to the application events by exact identity). Any view's address
can be shared: `?run=<run ID>` opens a run, `?compare=<baseline>,<hardened>` a comparison.

Every run offers its HTML, JSON and JUnit report and the original `events.jsonl`.

## 2. On a QNX 8 target (about 30 minutes the first time)

1. Follow [fresh setup](FRESH_SETUP.md): QNX SDP 8.0 from your myQNX account, VMware Workstation,
   and one `mkqnximage` command that builds a VM with your SSH key already authorized.
2. Run the same matched comparison yourself:

   ```powershell
   .\scripts\compare-stall.ps1          # baseline and hardened, about one minute
   .\scripts\start-workbench.ps1        # http://127.0.0.1:8765
   ```

3. Test a service: `.\scripts\run-service.ps1 -Service temperature-alarm-v2 -Iterations 4`, or
   scaffold your own with `python host\new_service.py <name>` ([tutorial](SERVICE_INTEGRATION.md)).
4. Qualify a build on your machine: `python host\qualify.py --target <vm-address>` runs all 13
   scenarios and checks each against its expected outcome.

Host tests need only Python and Node: `python -m unittest discover -s tests` and
`node --test tests/ui-*.test.cjs`.

## Where to look in the code

| Question | Answer |
| --- | --- |
| Are faults injected at real QNX blocking states? | `src/runner.c` (`SIGSTOP`, `waitpid(WUNTRACED)`) and the sensor hooks in `src/sensor.c`, before `MsgReceive` and after it, before `MsgReply` |
| Is the timeout really `TimerTimeout` on `MsgSend`? | `src/conveyor_common.c`, `cv_rpc()` |
| How is the platform measured? | `src/probe.c`, `host/testbed.py` |
| How is a verdict reached? | `host/evaluate.py` (conveyor), `host/service.py` (services), `host/contracts.py` |
| Is `/dev/faultlab` a real resource manager? | `src/runner_resmgr.c` |
| Can the result be reproduced? | [fresh setup](FRESH_SETUP.md), `host/qualify.py`, `host/reevaluate.py` |

## Scope

The plant and sensor are software simulations. Timings are observations on a 2-vCPU VMware guest
on one Windows laptop, not worst-case bounds or a safety certification. Development history,
including earlier failures, is kept in [docs/history](history/README.md).
