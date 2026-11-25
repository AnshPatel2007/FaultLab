# Milestone 17: final pre-submission verification

Recorded November 9, 2026 (UTC) on the development machine and the QNX 8.0.0 x86_64
VMware guest (2 vCPUs).

Every scenario was run live on QNX. Every workbench view was opened in headless Chrome and
its screenshots reviewed. The live run, started from the browser, used the
**Request rearm** button. Three defects were found and fixed. They are listed first.

## Defects found and fixed

1. **Request rearm from the live workbench could not arrive in time.** The live view ran
   about 5 s behind QNX. With the default fault plan, a click made right after "Recovered ·
   awaiting rearm" appeared reached the target after the 15-second measurement window had
   closed.
   - The marker file was left unconsumed on the guest (`web-20261109T143634Z-b05186c5`,
     `web-20261109T143809Z-54c3ce68`), and the UI still said "Request sent".
   - **Fix, in four parts:**
     - Controls now travel in one SSH round trip to `/dev/faultlab/control`. The marker
       file remains as a fallback, used only if the runner logged that the device could
       not attach.
     - The live poll fetches status and events in one SSH call instead of two, and sleeps
       250 ms instead of 800 ms.
     - `/dev/faultlab/control` refuses writes with `EBUSY` once the window closes.
     - `control-conveyor.ps1` exits with code 4 for a late request, and the workbench
       says "Too late: the 15-second QNX measurement window had already closed".
   - **After the fix** (`web-20261109T144539Z-6175e52e`), the same click reached QNX at
     11.820 s as `rearm_requested a=3`. The controller armed 10 ms later, and the run
     passed.
   - **Late-request test** (`conveyor-late-rearm-20261109T144406Z`): a write during cleanup
     returned `EBUSY`, the control script exited with code 4, no `rearm_requested` event
     was recorded, and the run passed.
2. **The crash explanation contradicted the scene after a rearm.** The phase said
   "Rearmed · conveyor running", but the explanation still said "The belt stays stopped
   until QNX accepts rearm". It now uses the recorded detail. A new browser-model test
   covers it.
3. **The phone heading read "Put recoveryto the test."** The hidden line break had no
   space beside it. Fixed.

## Native QNX results

| Run | What it shows | Verdict |
| --- | --- | --- |
| Preflight (`scripts/preflight.ps1`) | Both timeout states, server crash, fresh-server recovery | PASS, 25/25 |
| `comparison-20261109T031314844Z` | Stalls before and after receive | Baselines FAIL as intended (brake 207.3 / 203.4 ms); hardened PASS (12.0 / 11.5 ms) |
| `comparison-20261109T143347082Z` | Slow reply, 60 ms | Baseline FAIL as intended (brake 67.5 ms, cycle 80.1 ms); hardened PASS (11.1 ms) |
| `conveyor-20261109T031542875Z-3531f060` | Crash, scheduled rearm at 11 s | PASS (brake 12.5 ms, recovery 248.7 ms) |
| `conveyor-20261109T031603560Z-2d8c93c2` | No-fault control | PASS |
| `conveyor-20261109T031644447Z-ab3f9962` | Custom plan: stall at 3 s for 1 s, rearm at 7 s | PASS |
| `service-20261109T031704358Z-67b9a424` | Temperature alarm v2, 4 iterations | PASS, 20/20 cases, including the ERANGE rejection |
| `conveyor-final-resmgr-20261109T031728Z` | `cat /dev/faultlab/status`, then `echo rearm` | PASS (`a=3`); the device is gone after the run |
| `conveyor-marker-check-20261109T144004Z` | Marker-file rearm during a run | PASS (`a=1`) |
| `conveyor-20261109T031752063Z-d22250a3` | Kernel-trace diagnostic, after-receive stall | PASS, and the trace correlation passes |
| `conveyor-20261109T144459396Z-d9af085a` | CLI run after the live-poll change | PASS |

**Kept, not hidden.**
- **`comparison-20261109T031437383Z`** (slow reply 60 ms, hardened) is INCONCLUSIVE:
  `motion_before_fault` failed, and controller and plant gaps of 55–56 ms appeared
  *before* the fault. That run overlapped a browser screenshot session while the Windows
  host was low on memory, and the workbench process was stopped for low memory at the same
  time. The rerun with the host idle passed.
- **CPU pressure** (`conveyor-20261109T031623539Z-72243499`) FAILS the `cpu_pressure`
  check, as recorded in Milestone 14. Each priority-5 worker received about 19% of a CPU,
  while the control loop stayed within budget (12.7 ms). `hogs` showed the guest otherwise
  idle. Host or VMware scheduling is a hypothesis, not an isolated cause; a shared
  implementation or measurement defect has not been ruled out. Re-qualify before
  presenting this scenario as reliable on the current environment.

## Workbench, browser and software checks

- **Screenshots reviewed:** every conveyor scenario at key moments, the focus view, the
  featured matched comparison ("Hardened braked 19.8× sooner"), and both service views
  (replay, case strip, expected versus returned answers, time axis). Also the AI panel's
  set-up state, the kernel-trace report, and the phone layout.
- **Browser health:** no console errors, and no page overflow at phone width.
- **Exports:** the HTML report downloads; the JSON report has verdict FAIL and 8 checks; the
  JUnit file has 8 tests and 3 failures, matching the 3 failed contracts.
- **Tests:** `tests/browser-review.cjs` 13 of 13; 223 Python tests; 94 browser-model tests.
- **Builds:** QNX builds for x86_64, the diagnostic trace and aarch64le.
- **Evidence:** all 400 saved runs with complete evidence re-evaluate with identical
  verdicts and checks.
- **Source ZIP:** 149 files, verified, with no build output, evidence or credentials. A
  local username in an old milestone was replaced.
- **Docs:** all 117 relative links in the README and docs resolve, and all 21 run IDs cited
  in the README, judge guide, demo script and write-up exist in the saved evidence.
