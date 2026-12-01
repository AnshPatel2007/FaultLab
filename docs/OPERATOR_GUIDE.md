# FaultLab operator guide

Detailed commands, fault policies, evidence formats and validation records for
the configured Windows/VMware development setup. For the project overview, start
with the [README](../README.md); for a new machine, start with [fresh setup](FRESH_SETUP.md).

## Run on the configured development machine

For a new host or source ZIP, start with [fresh setup and reproduction](FRESH_SETUP.md).
It covers external tools, VM/SSH provisioning, diagnostics, the first native runs,
and verified source packaging. The commands below use the original development defaults.
The fresh-source validation passed both native fixtures and both test suites;
[Milestone 10](history/MILESTONE_10.md) records the results and independent-machine limits.

Start `vmware-qnx800-x86_64` in VMware and wait for the QNX shell/startup-complete
screen, then run in Windows PowerShell:

```powershell
cd "$env:USERPROFILE\QNXProjects\FaultLab"
.\scripts\start-workbench.ps1
```

Open **http://127.0.0.1:8765** in your browser. Keep the PowerShell window open.
Choose **Conveyor**, a scenario and profile, then **Run on QNX**. The workbench shows measured
events while the VM runs; final contract verdicts appear after retrieval. Use
**Request rearm** for an explicit motion request, or **Abort run** to stop the
experiment. Aborted evidence is INCONCLUSIVE. Saved runs are visibly marked
**REPLAY** and can be inspected with the VM offline.

Choose **IPC request/reply service** to run 1 through 20 iterations of its five
native cases. Select **Increment service**, or **Temperature alarm** with at least
4 iterations to cover all inputs. That view displays final measured RPC durations, response errors,
owned process exits, and contract results after retrieval. It provides its own
saved-evidence replay and exports. Motion and rearm/abort controls apply
to conveyor experiments. Both fixtures share one active-run slot.

The workbench binds only to loopback and uses the existing dedicated SSH key.
It finds the VM address from VMware's DHCP lease for the image's MAC address, once SSH answers there, and otherwise asks
`mkqnximage --getip`, which only works while Windows still has the VM in its ARP cache (pass `-TargetAddress` to choose one).
Saved runs replay even when the VM is off.
Only one workbench can own the project. Closing a browser tab does not stop the
guest experiment. Ctrl+C stops the host server; an unfinished run offers
**Fetch final evidence** on the next launch. The guest watchdog remains bounded.
See [the workbench guide and validation record](history/MILESTONE_5.md).

For the CLI stall comparison:

```powershell
.\scripts\compare-stall.ps1
```

Expected result: **two accepted comparison pairs**. Each baseline intentionally
reports FAIL for the stopping deadlines; each hardened run must report PASS.
The comparison validates identical binaries and configuration except for the
sensor timeout. A baseline FAIL is retained as FAIL in its own report.

This command initializes the SDK for its process, builds with CMake and Ninja,
discovers the VM address, deploys over SCP/SSH, runs both stall boundaries, and
saves measured evidence. It takes about a minute plus transfer time. No global
PATH change is required. Only one experiment can run at a time.

Optional commands:

```powershell
.\scripts\build.ps1
.\scripts\run-conveyor.ps1 -Profile hardened -Hook none
.\scripts\run-conveyor.ps1 -Profile hardened -Hook after
.\scripts\run-conveyor.ps1 -Profile hardened -Hook after -RearmAtMs 11000
.\scripts\run-conveyor.ps1 -Profile hardened -Hook before -RearmAtMs 6000
.\scripts\run-conveyor.ps1 -Hook crash
.\scripts\run-conveyor.ps1 -Hook crash -RearmAtMs 11000
.\scripts\run-conveyor.ps1 -Hook cpu
.\scripts\compare-cpu.ps1
.\scripts\compare-stall.ps1 -Hook before -NoBuild
.\scripts\preflight.ps1
.\scripts\run-service.ps1 -Iterations 5
.\scripts\run-service.ps1 -Service temperature-alarm-v2 -Iterations 4
.\scripts\trace-smoke.ps1
```

The IP shown is from the verified VM. The native run/comparison CLI discovers
the address when omitted; the workbench takes an explicit configured address.
Only run the trace smoke check when another profiler or tracelogger is not active.

On this Windows/VMware configuration, a cold boot can remain at
`QNX v1.2d Boot Loader: qnx_sdp.ifs` for several minutes. In the restart check,
the kernel started about 2.5 minutes after power-on and SSH was confirmed by
4 minutes 22 seconds. Do not repeatedly reset the VM during that delay.
If address discovery fails while it is still booting, wait for startup to complete
and rerun the command. The precise cause of the delay has not been isolated.

Saved development baseline: VMware snapshot `FaultLab-m1-20261104`. Snapshot
creation and listing were verified; a restore has not been exercised.

## Conveyor experiment

| Process | Verified FIFO priority | Responsibility |
| --- | ---: | --- |
| Runner | 20 | Launch owned children, collect events, inject/release faults, supervise cleanup |
| Sensor | 30 | Serve synthetic path-clear samples through native QNX IPC |
| Controller | 40 | Validate samples, enforce timeouts, latch stopped, authorize rearm |
| Plant | 50 | Independently simulate velocity/position, brake, enforce the command lease |
| CPU workers (CPU scenario only) | 5 | One finite, affinity-verified busy worker per online vCPU |

After ten valid samples and 100 ms at 0.5 m/s, a 15-second observation starts.
The sensor stops at 5 seconds either **before receive** (SEND blocking) or
**after receive, before reply** (REPLY blocking). It resumes at 8 seconds.
The baseline omits the sensor RPC timeout; the hardened profile bounds it to
2 ms. Plant RPC is bounded in both. The plant independently brakes if its
200 ms motion-command lease expires.

Braking must begin within **50 ms** of the fault request and the simulated
conveyor must be stationary within **250 ms**. Both are measured from plant
events using guest monotonic time. The reference model starts at a constant
0.5 m/s and decelerates at 5 m/s²; it is a software simulation.

The calibrated `qnx-vm-v2` profile uses 10 ms updates and a **40 ms maximum cycle
gap**. The initial 30 ms profile had two observed overruns; its failed evidence
is retained. See [timing calibration](TIMING_CALIBRATION.md). This VM profile
is empirical; these runs do not establish worst-case scheduling bounds. Later
recovery/stall trials observed gaps up to 50.1 ms and correctly failed that budget; see
[Milestone 3](history/MILESTONE_3.md) for the retained result.

After a fault, ten fresh samples permit `RECOVERING`, which still commands zero
motion. A new explicit rearm is required for `RUNNING`. Early rearm is rejected,
not queued for eventual restart. `-RearmAtMs 11000` explicitly requests a scheduled
rearm for testing; the default schedules none. `-RearmAtMs 6000` tests rejection
while the sensor is stopped.

To request a control from another PowerShell window during a run, use its printed
run ID:

```powershell
.\scripts\control-conveyor.ps1 -RunId <run-id> -Action rearm
.\scripts\control-conveyor.ps1 -RunId <run-id> -Action abort
```

These requests and the workbench's **Request rearm** and **Abort run** buttons travel in one
SSH round trip to `/dev/faultlab/control` (see below). They fall back to a marker file only if
the runner logged that the device could not attach.
- **The window.** A request counts only inside the 15-second measurement window. After it
  closes, QNX refuses the write with `EBUSY`. The script then exits with code 4, and the
  workbench says "Too late: the 15-second QNX measurement window had already closed". A late
  request is never applied silently.
- **The live view lags QNX.** The browser runs 3–5 s behind the target, because it polls and
  then buffers 2 s for smooth motion. With the default plan the sensor recovers at about 8.1 s,
  so press **Request rearm** soon after "Recovered · awaiting rearm" appears. Measured:
  - a click at that point reached QNX at 11.8 s and was accepted;
  - before this fix, the same click arrived after 15 s and was lost.

  To deliver a rearm request independently of browser lag, schedule it in the run form.
  The controller still requires fresh samples and successful recovery before accepting it.
  An earlier or shorter fault plan gives more time for a manual request.

### `/dev/faultlab`: the run as a QNX resource manager

While an experiment runs, its runner also serves two paths through the QNX resource
manager framework (`src/runner_resmgr.c`). Any QNX shell tool can use them, without
FaultLab's host side:

```sh
cat /dev/faultlab/status            # live snapshot: run, phase, guest elapsed time,
                                    # fault plan, controller state, sensor generation, speed
echo rearm > /dev/faultlab/control  # same as -Action rearm
echo abort > /dev/faultlab/control  # same as -Action abort
```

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

From the host, `control-conveyor.ps1` writes to the device by default (`-Via auto`). It writes
only if `/dev/faultlab/status` names the run you asked for. `-Via resmgr` forces the device, and
`-Via marker` forces the old marker file.

- **Mode and permissions.** `status` is read-only (0444). `control` is write-only for
  root (0200). Anything other than `rearm` or `abort` (≤ 16 bytes) is rejected with
  `EINVAL`.
- **Evidence.** A device request is recorded like any other:
  `rearm_requested a=3` or `aborted a=1`. Marker files record `a=1` and `a=0`. The
  controller still decides whether a rearm is authorized, and an early rearm is
  rejected exactly as before.
- **Lifetime.** The paths exist only while an experiment runs. The guest
  watchdog's target lock allows one experiment at a time. They vanish when the
  experiment process exits, even after a crash, because that process owns the
  pathname.
- **Priority.** The channel keeps QNX priority inheritance, so a status read runs at
  the reader's priority. A shell `cat` at priority 10 is served at 10. It cannot
  preempt the runner (20) or the conveyor processes (30–50). `pidin` shows the
  thread RECEIVE-blocked at priority 10 between reads.
- **Fallback.** If the paths cannot be attached, the runner logs that on stderr and
  marker-file controls keep working.

The launch SSH connection closes immediately. A separate guest watchdog owns
the run's process group and enforces a 23-second outer deadline. Losing SSH does
not grant more runtime. If retrieval is interrupted, fetch the same run later:

```powershell
.\scripts\run-conveyor.ps1 -FetchRunId <run-id> -NoBuild
```

Individual run exit codes: `0` PASS, `1` FAIL, `2` INCONCLUSIVE. Guest
`status.json: COMPLETE` means the experiment and cleanup finished; it does not
mean its behavior passed. Missing evidence, transfer failures, aborts, and
watchdog termination cannot produce a PASS. Per-check measured violations are
retained even when other checks are inconclusive.

## Fault plan and slow reply

The 5 s fault and 8 s release above are defaults. Stalls, slow replies and
crashes can choose another plan:

```powershell
# After-receive stall at 3 s, released at 4 s, explicit rearm at 7 s.
.\scripts\run-conveyor.ps1 -Profile hardened -Hook after -FaultAtMs 3000 -FaultDurationMs 1000 -RearmAtMs 7000

# Slow reply: from 5 s to 8 s the sensor holds every request 60 ms before replying.
.\scripts\run-conveyor.ps1 -Profile baseline -Hook delay -DelayMs 60

# Matched slow-reply pair (identical binaries and configuration except the timeout profile).
.\scripts\compare-stall.ps1 -Hook delay -DelayMs 5
```

Bounds, enforced by the script, the workbench, the QNX runner and the evaluator:
- the fault starts at 1–12 s;
- a stall or delay lasts 0.1–9 s and ends by 14 s;
- a reply delay is 1–1000 ms, only with `-Hook delay`;
- no-fault and CPU runs keep the fixed 5 s schedule.

The workbench offers the same plan under **Fault plan**, and its scheduled rearm
moves to 3 s after the fault ends (6 s after a crash). With the defaults this is
still 11 s.

A slow reply holds each received request, then replies with a fresh sample. The
sensor records the measured hold of every delayed reply in its sample events. The
VM kernel tick is 1 ms, so a 5 ms request typically measures 5–6 ms. The evaluator
accepts two outcomes:
- **Tolerated:** no brake is recorded, the plant keeps its speed and the cycle
  budget holds (`delay_tolerated`).
- **Stopped:** a brake is recorded, and the stall contracts apply (≤ 50 ms to
  brake, ≤ 250 ms to stationary, no automatic rearm).

Braking late or overrunning the cycle budget fails. For a slow-reply pair,
`compare-stall.ps1` accepts matched evidence when the hardened run passes; the
baseline may pass (tolerated) or fail (late). See [Milestone 14](history/MILESTONE_14.md)
for the recorded 5 ms and 60 ms pairs.

## Sensor crash and recovery

`-Hook crash` stops the sensor after receiving a request, confirms the stopped
owned child, kills it, and records its actual exit. The controller latches zero
motion. The runner restarts the sensor with a fresh PID/channel/generation; the
controller detaches the old connection and accepts only a newer endpoint.
Ten fresh samples are required before recovery is confirmed. Motion still needs
a separate explicit rearm.

The recovery deadline is **2 seconds from the fault request to ten validated
samples**. At most three replacement attempts are allowed, with 100/250/500 ms
backoff. Each candidate has 250 ms to become ready. The original controller and
plant keep running throughout. Exhausting retries leaves motion stopped and
reports a failed recovery contract while collecting the rest of the observation.

Failed-start fixtures exercise the policy deliberately:

```powershell
# Two replacement processes exit before readiness; the third should recover.
.\scripts\run-conveyor.ps1 -Hook crash -RestartFailures 2 -RearmAtMs 5050

# All three replacements fail. Recovery must report FAIL and motion must stay stopped.
.\scripts\run-conveyor.ps1 -Hook crash -RestartFailures 3 -RearmAtMs 11000

# All three replacements hang before readiness and must be terminated after their deadlines.
.\scripts\run-conveyor.ps1 -Hook crash -RestartFailures 3 -RestartFailureMode hang

# Full recovery matrix; expected recovery failures remain FAIL in individual reports.
.\tests\target-recovery.ps1 -NoBuild
```

`RestartFailures` is a declared test fixture, not a random failure rate. The
default is zero. `exit` returns fixture code 75 before readiness; `hang` blocks
before readiness so the supervisor must enforce its timeout. An early rearm
at 5.05 seconds is rejected and never queued. See
[the implementation and evidence record](history/MILESTONE_3.md).

## CPU pressure and timing diagnostics

```powershell
.\scripts\run-conveyor.ps1 -Hook cpu
.\scripts\compare-cpu.ps1
```

The CPU scenario launches one priority-5 worker per online vCPU (1–4 supported,
2 tested). Each verifies a single-CPU runmask and runs a finite busy loop from
seconds 5–10. Workers record their actual thread CPU time, cumulative progress,
termination, and owned process exit. The pressure check requires at least 2.5 s
of guest-accounted CPU time per worker, with 100 ms allowed at each interval
boundary. Failure to establish that load cannot pass. This is a defined test
workload; it does not assert 100% host CPU utilization.

`compare-cpu.ps1` runs unloaded, loaded, then unloaded again, verifies identical
binaries/configuration except load, and preserves every run's verdict. It prints
the 5–10 s timing window and saves full before/during/after statistics: p50, p95,
p99, maximum gap, sample count, and conservative additional whole periods per
gap. These are observations, not worst-case bounds or proof of causation.
See [Milestone 4](history/MILESTONE_4.md) for actual results and definitions.

## Verified guest evidence retention

The guest data partition is small. Build the storage helper once, inspect the
eligible completed runs, then archive and retire their bulky guest copies:

```powershell
.\scripts\build.ps1
.\scripts\retain-evidence.ps1                 # Preview; no evidence removed
.\scripts\retain-evidence.ps1 -Apply          # Verify host copies, then retire guest logs
```

The default retention target is this development VM's address; pass
`-TargetAddress` if it changes. Archives are saved separately under
`artifacts/retained/<run-id>/`. Existing run reports and failed evidence remain.
The helper refuses active runs and verifies SHA-256 for status, configuration,
events, and runner log before accepting a host acknowledgement. It removes only
the guest `events.jsonl` and `runner.log`, leaving status, configuration, and a
receipt. It never recursively deletes directories or removes deployed binaries.
Deployment requires 8 MiB and 32 free file entries; native launch requires
4 MiB and 16 free file entries after upload. Inspect `df -g /data` as well as
`df -k /data`; free bytes alone do not establish capacity.

After retention, use the complete original host directory,
`host/evaluate.py artifacts/<run-id>`, rather than fetching removed guest logs.
Its report, manifest, transfer record and target metadata remain there (lifecycle
artifacts are nested under their batch directory). Conveyor raw archives can also
be evaluated with `host/evaluate.py artifacts/retained/<run-id>`. A retained raw
service archive contains only status, configuration, events and the runner log;
it omits the required `transport.json`, so evaluating that copy alone is
INCONCLUSIVE even when the original complete service directory passes.
An interrupted retirement can leave a receipt and one or both guest logs; it is
safe but requires review rather than deleting additional files automatically.

Completed executable copies can also be archived and retired explicitly after
raw evidence retention:

```powershell
python .\host\retain_deployments.py --apply --stop-free-kib 38000
```

This verifies the original manifest, raw archive, and every executable hash,
saves the programs under `artifacts/retained-deployments/`, and removes only their
matching completed-run guest copies. Build and deploy the current storage helper
through `retain-evidence.ps1` first. See [deployment retention](DEPLOYMENT_RETENTION.md)
for preview commands, safeguards, and limits.

## What the IPC checks prove

| Check | Actual QNX behavior required |
| --- | --- |
| Normal reply | Message version, size, kind, sequence, and returned value validate |
| Server stopped before receive | SEND-blocked client returns `ETIMEDOUT` |
| Server stopped after receive | REPLY-blocked client returns `ETIMEDOUT` |
| Resume after timeout | Server's late `MsgReply` rejects the expired request with `ESRCH` |
| Server crash | `SIGKILL` after receive unblocks the client with `ESRCH` |
| Fresh server after crash | A newly launched process/channel accepts a valid request |

The five reported cases run five times by default; late-reply rejection is part
of the REPLY-blocked case. The client launches and reaps its own server processes.
Readiness events and `waitpid(..., WUNTRACED)` establish the fault boundary;
there are no guessed sleeps. Each case has a 10-second emergency guard that exits
with code 124 and kills its owned server. This guard cannot produce a PASS.

The initial RPC timeout is **50 ms**, and the declared maximum observed RPC
duration is **250 ms**. Both timeout cases must also last at least 50 ms. These
are development preflight thresholds, separate from the conveyor's 2 ms RPC.

Client and server verify `SCHED_FIFO` priorities 40 and 30 respectively. The
server channel uses `_NTO_CHF_FIXED_PRIORITY` and omits `_NTO_CHF_UNBLOCK`.
`TimerTimeout(CLOCK_MONOTONIC, SEND | REPLY, ...)` is immediately followed by
`MsgSend`. See [QNX timeout semantics](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html).

These are observed VM measurements. The fresh-server check verifies a new
connection; the conveyor scenario separately implements bounded automatic
sensor restart and explicit rearm.

## Repeated-run reliability session

Leave the workbench running and keep the target free of other experiments. In a
second PowerShell, archive eligible old evidence and start the fixed test matrix:

```powershell
.\scripts\retain-evidence.ps1 -Apply
.\scripts\run-reliability.ps1 -Minutes 30 -MinimumCycles 3
```

The session completes full ten-case cycles, records every failure, checks cleanup
and free space, and hash-verifies each host archive before retiring duplicate
guest logs. It stops if fewer than 8 MiB remain. It measures repeated finite runs
with deployment/retrieval gaps, not 30 minutes of continuous process uptime.
Wall time and measured native windows are reported separately.

Export its printed artifact directory to HTML with
`host/reliability_report.py artifacts/reliability-<timestamp>`. After the session
is idle, `tests/target-boundaries.ps1` tests storage startup guards using explicit
API fault injection and recovery after terminating an owned host collector.
See [Milestone 8](history/MILESTONE_8.md) for acceptance rules and limits.

## Qualify a build: the scenario matrix

`host/qualify.py` runs the 13-scenario matrix through `run-conveyor.ps1` with the binaries already
built, checks each report against its expected outcome, and archives each run's guest copies:

```powershell
python host\qualify.py --target <vm-address>                       # all 13 scenarios once
python host\qualify.py --target <vm-address> --repeat 3            # three repeats
python host\qualify.py --target <vm-address> --matrix no-fault --repeat 20
```

Matrices: `standard`, `no-fault`, `pairs`, `cpu`. An intentionally unbounded baseline counts as
expected only when exactly its intended checks fail. The batch report is
`artifacts/<tag>-<timestamp>/report.json`. A run that cannot be collected stops the batch, so
nothing is stacked on an unknown guest state. **Keep the host idle during a session**: heavy host
work can freeze the VM (see [testbed](TESTBED.md)).

After changing the evaluator, `python host\reevaluate.py` re-evaluates every saved run and lists
any verdict or check that changed.

## Testbed probe

Every conveyor run starts `faultlab_probe` before the other processes: one `SCHED_FIFO` 60 thread
per CPU wakes every millisecond and records how late it ran. The report's `metrics.testbed` holds
the worst wake-up, the stalls (2 ms or more late) and a histogram per CPU, and the workbench shows
a testbed line and stall markers under the control-cycle chart. A failed timing check is marked
`"attribution": "testbed"` and becomes INCONCLUSIVE only when measured stalls cover its whole
excess. The rule and its limits are in [TESTBED.md](TESTBED.md).

## Hosted replay

`python host\export_static.py --evidence evidence\featured --output site` writes a static copy of
the workbench that replays the featured runs with no server: every answer comes from the real
workbench code. `.github/workflows/pages.yml` publishes it to GitHub Pages on every push to `main`
that changes the evidence, UI or host code. `node tests\static-review.cjs` checks an exported site
in headless Chrome (see the header of that file).

The replay opens on the featured bounded run under four **Start here** steps, which come from the
keys in `docs/demo-catalog.json` (`hardened`, `baseline`, `testbed-vm-pause`, `temperature-bug`); a
step whose runs are missing is left out. The catalog's titles and order also name and order the
saved-run list. Every run states its result in one sentence, built in the browser from that run's
own report and recorded events (`resultSummary` in `ui/model.js`), and every view has an address:
`?run=<run ID>` or `?compare=<baseline>,<hardened>`. The local workbench shows the same titles,
results and addresses.

## AI explanation (optional)

FaultLab can ask Claude to explain one saved run in plain language. This is optional,
off by default, and never part of evaluation.

```powershell
pip install anthropic                     # optional; FaultLab itself needs no packages
$env:ANTHROPIC_API_KEY = '<your key>'     # or sign in once with `ant auth login`
python host\explain.py artifacts\<run-id> --facts   # print exactly what would be sent (no network)
python host\explain.py artifacts\<run-id>           # explain; result cached in explanation.json
```

In the workbench, the **AI explanation** panel below the contract results has an
**Explain with Claude** button. The panel says what will be sent, and nothing is sent until
you press the button. The request goes from `host/explain.py`:

- **What is sent.** The evaluator's contract results and metrics, plus the run's fault
  plan, as a facts table. PIDs, IP addresses, file paths and e-mail addresses are removed,
  and check details are truncated. `--facts` prints the exact input.
- **Model.** `claude-opus-5-5`, with adaptive thinking at `medium` effort. The output uses
  a strict JSON schema: a summary, up to six points and up to three next experiments.
  Server-side fallbacks are enabled (`fallbacks: "default"`), so a request the model
  declines can be retried on Anthropic's recommended fallback model. The panel says
  when that happened.
- **Cited values and verdicts come from FaultLab.** Claude must cite values as
  `{{fact:KEY}}`, contract results as `{{check:NAME}}`, and the run verdict as `{{verdict}}`.
  FaultLab substitutes the real values and highlights them in the panel. The whole
  answer is rejected, and nothing is saved, if Claude's own text contains any of these:
  - a digit or a recognized number word;
  - a verdict verb (pass, failed, inconclusive…);
  - an unknown placeholder.
- **The verdict cannot change.** The verdict badge and the report never read the explanation.
  A cached `explanation.json` is reused only for the identical report and prompt, and its
  stored verdict is ignored in favour of the report's.
- **Prose still needs review.** Token validation reduces unsupported measurements;
  it does not prove that every sentence or causal explanation is correct.
- **Failures are explicit.** Missing package, missing credentials, a refusal, a cut-off
  answer or a rejected template are shown as "No explanation: …". The report is unaffected.

`POST /api/runs/<id>/explain` requires the session token, a same-origin request and
`{"consent": true}`. Only one explanation runs at a time.

## Prerequisites and paths

| Component | Tested configuration |
| --- | --- |
| QNX SDP | `~/qnx800`, QNXOS_805-145, qcc / GCC 12.2.0 |
| Target | QNX 8.0 x86_64, matching maintenance build, instrumented kernel |
| VMware | 26H1u1 / 26.0.1 build 25688693; 2 vCPUs, 1 GiB RAM, NAT |
| CMake | 4.4.5 portable Windows x86_64 |
| Ninja | 1.13.2 portable Windows x86_64 |
| SSH/SCP | Windows OpenSSH 9.5p2; dedicated ED25519 login key |
| PowerShell | Windows PowerShell 5.1 |
| Python | 3.13.9; standard-library evaluator and tests |

`~` above means the Windows user profile. Build tools are installed under
`~/QNXProjects/tools/`. See [environment.json](environment.json) for the
verified download locations and SHA-256 hashes. SDK and build tools are external
prerequisites and are not included in this source repository.

`build.ps1` accepts `-SdpPath`, `-CMakePath`, and `-NinjaPath`. `preflight.ps1`
accepts `-SdpPath`, `-TargetDirectory`, `-TargetAddress`, `-KeyPath`, and
`-KnownHostsPath`. For nondefault build-tool locations, run `build.ps1` with your
paths first, then `preflight.ps1 -NoBuild`.
`run-conveyor.ps1` accepts the same target/SSH overrides plus `-PythonPath`.

The connection uses:

- Login key: `~/.ssh/faultlab_qnx_ed25519`, outside this repository.
- Trusted VM host keys: `~/QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident`.
- Guest authorization: the corresponding public key in `/data/home/root/.ssh/authorized_keys`.
- Connection-specific MAC: `hmac-sha2-256-etm@openssh.com`, needed by the tested Windows client.

QNX's generated **`ssh-ident` is a known-hosts file, not a private login key**.
SSH verifies that file with `StrictHostKeyChecking=yes`. No global SSH configuration
is changed. To provision another VM, install your public key through its console
or QNX debugger, and use that VM's generated known-hosts file. Never copy the
private key into the guest or repository.

## Evidence and source layout

Each conveyor run creates `artifacts/<run-id>/` containing:

- `events.jsonl`: producer-sequenced native events, nanoseconds, states, motion, and cleanup.
- `config.json`: named timing profile, scenario, model, and declared limits.
- `status.json`: guest lifecycle outcome; `report.json`: evaluated behavioral verdicts.
- `target.txt`: actual guest identity, kernel package metadata, and CPU/RAM information.
- `manifest.json`: run parameters, executable hashes, and source hashes.
- `launch.json`, `transport.json`, `runner.log`: launch, retrieval, and diagnostic evidence.

Comparison directories contain `comparison.json` referencing the individual
run IDs. Missing latency displays as `unmeasured`, never zero. Nanoseconds are
decimal strings; the workbench subtracts them with BigInt before converting relative times.
Realtime producers write fixed-size nonblocking events; dropped records or
missing final records invalidate evidence. The runner formats JSON at priority 20.

The separate `trace-smoke.ps1` command saves a bounded `.kev` file, decoded text,
and a manifest. This smoke capture is limited to one second and 2 MiB.
Conveyor `-DiagnosticTrace` runs additionally correlate kernel states and
application event identities; see [Milestone 11](history/MILESTONE_11.md).

| Path | Purpose |
| --- | --- |
| `src/ipc_server.c` | QNX server and deterministic failure hooks |
| `src/ipc_check.c` | Native client, supervision, assertions, and JSONL evidence |
| `src/ipc_protocol.h` | Fixed-size versioned messages and readiness events |
| `src/service_adapter.h`, `examples/`, `contracts/services/` | Application function interface, increment/alarm examples and independent versioned expectations |
| `cmake/faultlab_services.cmake`, `host/new_service.py` | Discover each contract + adapter pair, generate the native vector table, and scaffold new services |
| `src/runner.c` | Detached experiment, owned child lifecycle, watchdog and exclusive run lock |
| `src/sensor.c`, `src/controller.c`, `src/plant.c` | Native reference conveyor and deterministic stall hooks |
| `src/conveyor.h`, `src/conveyor_common.c` | Versioned wire records, bounded IPC, scheduler and event helpers |
| `host/evaluate.py` | Evidence validation and measured behavioral checks |
| `host/contracts.py`, `host/service.py`, `contracts/` | Shared measured-bound/verdict semantics and versioned service fixture contracts |
| `host/workbench.py`, `ui/` | Loopback API, conveyor replay, and measured service case views; experiments stay on QNX |
| `host/reliability.py`, `host/reliability_report.py` | Fixed repeated-run matrix, preserved failures, verified retention, and HTML session summaries |
| `host/reporting.py`, `host/report.py` | Shared HTML/JUnit exports and offline export CLI |
| `host/setup_check.py`, `host/package_source.py`, `tests/clean-source.py` | Setup diagnostics, verified source ZIPs and fresh-build reproduction checks |
| `src/load.c` | Finite affinity-verified CPU workers with thread CPU measurements |
| `src/storage.c`, `host/retain.py`, `host/retain_deployments.py` | Locked guest retention and verified raw-evidence/executable archives |
| `cmake/qnx-x86_64.cmake` | Windows QNX cross-compilation configuration |
| `scripts/` | Build, SSH deployment, preflight, and trace capture |
| `tests/` | Evaluator negative cases and actual-target lifecycle checks |
| `docs/MILESTONE_1.md` through `docs/MILESTONE_17.md`, `docs/FINAL_AUDIT.md` | Recorded validation, run IDs, and limitations |

Generated binaries, runs, local provisioning files, and traces are ignored by Git.
Guest files are kept under `/data/home/root/faultlab/`; the current data partition
is about 61 MiB. Use verified raw and executable retention before large batches;
host archives have no automatic quota or expiration.

## Verification and next milestone

```powershell
python -m unittest discover -s tests -v
.\tests\target-lifecycle.ps1 -NoBuild
.\tests\target-recovery.ps1 -NoBuild
```

The lifecycle test deliberately aborts a stalled baseline, attempts an overlapping
run, stops its own runner to test watchdog cleanup, and aborts during a sensor
restart, aborts before/during CPU load, and checks active-run retention refusal.
Keep the target otherwise idle. It saves evidence and verifies that
the recorded owned process IDs are gone.

The earlier 31.75-minute repeated-run session and separate completion batch recorded
90 experiments: 76 matched expectations, 14 did not, and all 900 IPC cases passed.
The interrupted original record remains FAIL. Eight storage-guard/collector-loss
checks passed. See [Milestone 8](history/MILESTONE_8.md) for durations and limits.

The conveyor display now uses buffered animation between measured positions,
preserves recorded stops, and holds on stale evidence. Smooth motion is user-confirmed.
The recurring-warning follow-up speeds up run lookup and distinguishes preparation,
active telemetry and final collection. All 118 host tests, 40 Node tests, five
preserved-run checks and one native live capture passed; visual confirmation of
the corrected messages is pending. Refresh the local dashboard with Ctrl+F5. See
[Conveyor playback](history/CONVEYOR_PLAYBACK.md) for behavior and validation.

The subsequent [timing collection study](TIMING_STUDY.md) passed all 24
paired CLI experiments on a mostly idle host, with unchanged 40 ms cycle limits.
Maximum controller/plant gaps were 28.683 / 31.319 ms. This smaller diagnostic
does not replace the failed long session or establish its cause.

After verified executable archival and a Windows live-status publication fix,
the fresh full matrix completed **90 of 90 accepted experiments in 31.22 minutes**:
72 hardened conveyor passes, nine baselines with exactly their intended failures,
and nine service passes covering 900 IPC cases. Actual native measurement windows
totalled 20.61 minutes. Maximum hardened controller/plant gaps were
**32.812 / 33.183 ms**, below the unchanged 40 ms limit. All 126 host tests and
five Windows publication checks passed. Source hashes stayed fixed during the
session; all 90 raw archives were verified. The guest ended clean with 17,920 KiB
free. Both earlier failed session reports remain unchanged. See
[the full qualification record](history/MILESTONE_8.md).

Kernel trace correlation now verifies SEND/REPLY blocking alongside the recorded
fault-to-stop response. The two diagnostic captures passed all application and
correlation checks; the normal build keeps tracing disabled. See
[Milestone 11](history/MILESTONE_11.md) for the dashboard report, commands and limits.

Fresh-source reproduction on this computer is complete (Milestone 10), and automated
saved-evidence browser rehearsal is complete (Milestone 13). Human/live browser
interaction review, actual mid-run storage exhaustion, broader network/VM failure
testing, independent-machine reproduction and the final demo/submission remain.
Use verified retention before longer target batches.

The local review packet now contains fourteen selected native runs, source, reports,
kernel diagnostics, the solo-entry draft and a timed recording script. It is
ready for review; a finished video and public submission are still pending.
See [Milestone 12](history/MILESTONE_12.md). On the development checkout with the
recorded artifacts present, regenerate it with `python host/prepare_submission.py`.
The builder never launches experiments or publishes files. A fresh source-only
checkout can build and run new experiments without these historical artifacts.

## Development status notes

These notes were the opening of the README during development. They are kept
here unchanged so that every recorded claim and limitation stays traceable.

FaultLab runs repeatable fault experiments on an actual QNX target. Its current
working milestone is a four-process conveyor simulation with a detached runner,
deterministic sensor stalls and crashes, bounded sensor restart, baseline/hardened
comparisons, measured stopping, explicit rearm, bounded CPU pressure, and JSON
evidence reports with timing distributions and verified evidence retention.
Windows builds, deploys, and evaluates;
the QNX processes own motion, fault injection, timing, and cleanup.

A second fixture evaluates a native request/reply service: valid replies, both
IPC timeout states, a server crash, and a fresh endpoint. It shares evidence-aware
timing contracts and HTML/JSON/JUnit exports with the conveyor. Select **IPC
request/reply service** in the workbench's Application menu, or run
`.\scripts\run-service.ps1`. See [the integrated workbench guide](history/MILESTONE_7.md)
and [the native service contracts](history/MILESTONE_6.md).

The service harness now accepts a small C application adapter. A temperature
alarm example tests 79, 80 and 81 C against an explicit threshold contract, using
the same five native fault cases. Its deliberately incorrect boundary variant
is caught as FAIL. Follow the [service integration tutorial](SERVICE_INTEGRATION.md)
to run the example and connect your application logic; see
[Milestone 9](history/MILESTONE_9.md) for the recorded validation.

The local browser workbench adds live QNX telemetry, measured conveyor replay,
process/timing views, explicit controls, matched run comparison, service case
tables and timing summaries, and offline HTML/JSON/JUnit downloads. The CLI remains available.
An isolated real Chrome browser passed 13 saved-evidence checks, including replay,
scenario boundaries, comparison, downloads, reduced motion and narrow layouts.
Screenshots were inspected; the full human/live-interaction checklist remains
pending. See [the browser rehearsal](history/MILESTONE_13.md).

Scenario visuals now distinguish SEND/REPLY stalls, lost and replacement sensors,
CPU workers, and recovery/rearm stages at the conveyor's displayed guest time.
Saved runs support **Inspect fault** at one-tenth speed and a synchronized
baseline/hardened comparison. See [scenario visuals and the verified example
pair](history/SCENARIO_VISUALS.md). Refresh the browser with Ctrl+F5 to load the update.

The historical November 7 repeatability session passed all 90 expected outcomes across
31.22 minutes ([Milestone 8](history/MILESTONE_8.md)). The [November 13 audit](history/FINAL_AUDIT.md)
then recorded a no-fault stop and weak CPU pressure on the original VM. Both were traced to the
test platform: a virtual CPU that stalled inside a 2 ms bounded call. Every run now measures its
platform with the [testbed probe](TESTBED.md). The current build's qualification (39 of 39
matrix outcomes, 20 of 20 no-fault runs) is summarized in the [README](../README.md#-qualification).
