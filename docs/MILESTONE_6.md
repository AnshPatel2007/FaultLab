# Milestone 6: reusable contracts and the IPC service fixture

Implemented November 5, 2026 (America/Chicago; evidence IDs use November 6 UTC).

FaultLab now evaluates two native application fixtures: the conveyor and a
request/reply service. This milestone promotes the original IPC preflight pair
into a supported fixture with independently evaluated raw facts, a versioned
contract, bounded supervision, and portable reports. It extends the existing
native service rather than introducing an unrelated application.

## Run it

Start the QNX VM and wait for its shell, then run from PowerShell:

```powershell
cd "$env:USERPROFILE\QNXProjects\FaultLab"
.\scripts\run-service.ps1 -Iterations 5
```

The command builds the native binaries, discovers the configured VM address,
deploys, runs 25 cases, fetches evidence, and writes `report.json`, `report.html`,
and `junit.xml` in the printed artifact directory. Open `report.html` in a browser
to inspect the saved results. Default execution takes a few seconds including
transfer; five iterations measure five instances of every case.

On the currently configured machine an explicit target is also supported:

```powershell
.\scripts\run-service.ps1 -Iterations 5 -TargetAddress 192.168.209.128 -NoBuild
```

`-NoBuild` requires current binaries. Other overrides are `-SdpPath`,
`-TargetDirectory`, `-KeyPath`, `-KnownHostsPath`, and `-PythonPath`. A caller can
set a new validated `-RunId`. Existing run directories are not overwritten.

Retrieve a saved run again with:

```powershell
.\scripts\run-service.ps1 -FetchRunId <service-run-id> -NoBuild
```

Fetch does not relaunch the experiment. Missing status or records remain
INCONCLUSIVE. This service command uses a foreground SSH execution; unlike the
detached conveyor runner, it does not promise to finish normally after an SSH
disconnect. The independent native watchdog bounds the owned process group.

Both fixtures support offline exports through the same entry point:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" host\report.py artifacts\<run-id>
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" host\report.py artifacts\<run-id> --format junit
```

CLI exit codes remain 0 for PASS, 1 for FAIL, and 2 for INCONCLUSIVE. JUnit uses
failures for violations and errors for incomplete evidence; incomplete runs are
never marked skipped. HTML identifies the fixture and provides its reproduction
command and recorded target information.

## Service contracts

The service validates a request containing 41 and replies with 42. The client
and service are actual QNX processes using `MsgSend`, `MsgReceive`, `MsgReply`,
and `TimerTimeout`. FIFO priorities remain client 40 and server 30; fixed channel
priority preserves the intended experiment.

| Case | Required facts |
| --- | --- |
| Normal reply | Valid message magic, version, size, kind, sequence, value, and clean owned exit |
| SEND-blocked timeout | Service observed stopped before receive; client returns QNX ETIMEDOUT |
| REPLY-blocked timeout | Request received before service stops; client returns ETIMEDOUT; resumed late reply returns ESRCH |
| Server crash | Service receives the request, dies with SIGKILL, and client returns ESRCH |
| Fresh endpoint | A distinct newly launched service accepts a valid request after the crash case |

Every RPC has a 250 ms measured upper bound. Both stopped-service cases must
take at least the configured 50 ms timeout. These are the original IPC fixture
limits; the conveyor retains its separate 2 ms RPC timeout, 40 ms cycle budget,
50 ms braking deadline, and 250 ms stationary deadline.

`contracts/ipc-service-v1.json` declares the five cases, priorities, clock and
limits. Each run saves that contract in its configuration. A modified contract
under the same version, mismatched native timeout, unknown schema, reordered or
missing cases, inconsistent timestamps, mixed identities, or missing cleanup
prevents a PASS. Native PASS labels alone cannot establish correctness: the host
recomputes results from returned errno, reply fields, boundaries, and exits.

The service emits evidence schema 2. Existing conveyor evidence schema 1 and
native wire version 3 are unchanged. QNX errno and signal constants used by the
service validator were checked against the installed SDK headers, including
SIGSTOP 23 rather than a Linux signal-number assumption.

`host/contracts.py` supplies shared measured upper/lower bounds and verdict
aggregation. The conveyor's cycle checks and the service's RPC checks both use
it. An observed bound violation stays FAIL even when another required check is
INCONCLUSIVE; the overall incomplete run remains INCONCLUSIVE. Missing values
remain unmeasured. Each application adapter validates its own evidence before
using the shared contract/report machinery. This is a concrete reuse boundary,
not an arbitrary executable or user-supplied contract language.

## Bounded ownership and resource use

- A separate parent supervises the service client and its process group. It holds
  the same `active.lock` as the conveyor and retention helper.
- The client retains its 10-second per-case emergency alarm. The independent
  parent enforces an outer deadline of `2 + 2 * iterations` seconds, including
  when the client is stopped and cannot execute its own alarm handler.
- Iterations are restricted to 1 through 100. The default outer deadline is
  12 seconds; the maximum is 202 seconds. The parent kills remaining owned group
  members before reaping the group leader and releasing the lock.
- Launch requires at least 4 MiB free guest space. The guard was built and
  exercised on a target with sufficient space; a new low-space rejection test
  was not performed in this milestone.
- Binary/source hashes, target identity, configuration, raw records, status,
  transport outcome, launcher, and diagnostics remain in the artifact directory.
  No existing evidence was deleted, and no VM or global SSH settings changed.

The fresh-endpoint case verifies a new process and connection after a crash. The
conveyor's separate recovery scenario remains the demonstration of automatic
bounded restart and explicit operator rearm.

## Recorded results

Final normal-entry-point run:
`service-20261106T024134727Z-06dadc7a` -- **PASS**, 25 cases, 121 contract checks.

| Case | Minimum observed RPC (ms) | Maximum observed RPC (ms) |
| --- | ---: | ---: |
| Normal reply | 0.006 | 0.059 |
| SEND-blocked timeout | 50.502 | 50.995 |
| REPLY-blocked timeout | 50.823 | 51.333 |
| Server crash | 0.011 | 0.045 |
| Fresh endpoint | 0.006 | 0.029 |

An earlier matrix, `service-20261106T023733675Z-f769f9a3`, also passed all 25
cases. The first attempt, `service-20261106T023645049Z-6fb5cdb0`, remains
INCONCLUSIVE: Windows PowerShell native argument quoting damaged the shell's
status JSON. The launcher now transfers a literal UTF-8 shell script before
execution; its JSON reaches the guest unchanged. The failed artifact was kept.

`artifacts/service-validation-20261106T023859Z/report.json` records eight passing
integration checks: saved matrix, suspension of the owned client, service/service
overlap rejection, conveyor/service overlap rejection, independent watchdog,
reverse-direction overlap rejection, conveyor regression, and process cleanup.

The deliberately stopped client run `service-held-20261106T023859Z` ended
INCONCLUSIVE with an expired independent supervisor and confirmed group cleanup.
That is the expected evidence outcome. The regression run
`conveyor-service-regression-20261106T023859Z` passed: braking began in 13.392 ms
and the simulated plant became stationary in 113.419 ms.

Post-checks fetched a completed service run with exit code 0 and the interrupted
run with exit code 2. The latter exported 59 JUnit errors and no skipped cases.
Re-evaluating 48 saved conveyor runs changed zero verdicts and did not overwrite
their original reports. Final host validation passed **85 tests**, including
16 service/shared-contract cases and the fixture-selection regression. PowerShell
scripts parse, and QNX compilation passes with warnings treated as errors.

Final target inspection found no FaultLab processes and 17,660 KiB free on `/data`.
No test server was left running.

## Remaining product validation

Subsequent update: [Milestone 7](MILESTONE_7.md) implements the service workbench
view and records its API/native validation. The notes below describe the boundary
at the completion of Milestone 6.

The current browser replay/control page supports the conveyor. Service results
are available through the CLI and standalone HTML/JSON/JUnit files; a service
view in the workbench remains to be implemented.

Browser automation was retried this milestone through both browser and Windows
Computer Use routes. Both reported an unavailable native pipe, and no browser
was exposed. Rendered layout, actual clicks, keyboard navigation and responsive
review remain unverified; this milestone does not claim browser end-to-end QA.

Next complete the workbench service view, conveyor repeatability and the planned
30-minute soak, trace/application correlation, broader storage/disconnect faults,
and clean-machine reproduction. These small passing samples do not establish
worst-case execution times or erase previously recorded timing failures.
