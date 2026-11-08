# Milestone 1: native QNX development preflight

Implemented November 4, 2026 (America/Chicago; evidence timestamps use UTC).

This is the historical preflight record. The subsequent conveyor implementation
and current validation are recorded in [Milestone 2](MILESTONE_2.md).

## Verified results

Initial recorded run: `20261105T014909357Z-5ba56144`.
All 25 cases passed on the actual QNX VM, not a host-side simulation.

| Case | Repetitions | Observed minimum (ms) | Observed maximum (ms) |
| --- | ---: | ---: | ---: |
| Normal reply | 5 | 0.005841 | 0.013785 |
| SEND-blocked timeout | 5 | 50.637786 | 51.403353 |
| REPLY-blocked timeout | 5 | 50.924468 | 51.919283 |
| Server crash | 5 | 0.012654 | 0.040371 |
| Fresh server after crash | 5 | 0.006782 | 0.027181 |

Each stalled call requested a 50 ms timeout and had to return within 250 ms.
The client verified the server's stopped state, and late replies were rejected
after the client timed out. Every test server was reaped; a subsequent process
inventory showed no remaining FaultLab test processes.

The strict C17 build uses `-Wall -Wextra -Wpedantic -Werror`. Both programs compiled
with QNX qcc / GCC 12.2.0. Actual scheduler policies/priorities were checked by
both programs, not inferred from configuration.

The original run's source hashes identify the exact tested revision. A later
cleanup improvement avoids signalling a PID that `waitpid` has already reaped
on an unexpected early exit. The final revision passed all 25 checks again in
post-restart run `20261105T015953948Z-91410333`.

A negative control invoked the client with a nonexistent server path. It produced
five FAIL cases, a FAIL summary, and exit code 1, as required. Its evidence is
`negative-startup.jsonl` in the post-restart run directory. This confirms missing
readiness evidence cannot accidentally produce a passing result.

## Kernel trace

Run: `trace-20261105T015051984Z`.

- Capture limits: one second and 2 MiB.
- Actual `.kev` size: 67,636 bytes.
- SHA-256: `68678056984e7dd4502ef1b3526e9f0585a3a945dc881e3912d123956d3d62e9`.
- Windows `traceprinter` decoded kernel/thread events successfully.
- This is a capability check, not yet trace-to-contract correlation.

## Setup corrections

The earlier setup audit called QNX's generated `local/ssh-ident` a private key.
Its header proves it is a known-hosts file. Its original permissions were restored.
A separate ED25519 login key was created in the Windows user's `.ssh` directory;
only the public key was installed into the guest's root `authorized_keys` file.

The verified Windows SSH client needs the SHA-256 MAC selected in `common.ps1`.
Strict host-key checking remains enabled, scoped to the generated VM identity.
SSH login and SCP upload/download were both exercised successfully.

Portable CMake 4.4.5 and Ninja 1.13.2 were installed from their official releases
and verified against published SHA-256 values. Their paths and versions are pinned
in this milestone's build script and environment manifest.

## Restart and recovery verification

An orderly reboot did not restore network services within the image-discovery
timeout. We then power-cycled the VM. The console remained at
`QNX v1.2d Boot Loader: qnx_sdp.ifs` during a lengthy early-boot phase and eventually
booted successfully. Cold power-on was at 01:55:09 UTC; guest kernel BootTime was
01:57:38 UTC; an SSH probe succeeded at 01:59:31 UTC. These are observations, not
an exact measurement of the first instant SSH became available.

The full build/deploy/test command then passed all 25 cases, using the persistent
public-key authorization. The orderly reboot attempt was interrupted before it
finished, so the verified restart path is the subsequent cold start.

VMware logs show `Monitor Mode: ULM`. Broadcom documents performance effects from
Windows virtualization layers, but this does not establish the precise cause on
this machine. [Vendor context](https://knowledge.broadcom.com/external/article/417896/after-the-host-os-upgrade-to-version-win.html).
Windows virtualization and security settings were not changed.

Wait for the guest's startup-complete/shell screen before running preflight.
The long boot delay remains a known development limitation; fault experiments
run normally once the guest is ready. Suspend/resume may be useful during daily
development, but has not yet been separately validated.

## Saved baseline and handoff

VMware successfully created the running-VM snapshot `FaultLab-m1-20261104`.
`vmrun listSnapshots` confirmed it exists. A subsequent SSH check confirmed that
the guest is reachable, reports QNX, and has two virtual CPUs and approximately
853 MiB free memory. Restoring the snapshot has not been tested.

The separate local Git repository contains source, scripts, MIT license, and
documentation. No remote repository has been created or source published.
Generated binaries, evidence, and local provisioning files are excluded from Git;
the private login key is outside the repository. PowerShell parser checks and
environment-manifest JSON parsing passed.

Milestone 1 is complete. Start the VM, wait for QNX startup, then run
`scripts/preflight.ps1` from the project to rebuild, deploy, and repeat the checks.

## Next implementation milestone

1. Define the versioned application messages, event records, and run configuration.
2. Build the runner with owned-process supervision and bounded experiment lifetime.
3. Add sensor, controller, and independent plant simulation processes.
4. Demonstrate the same deterministic sensor stall with unbounded and bounded RPC.
5. Measure fault-to-brake and stationary times from plant events; latch stopped
   state and require an explicit rearm after recovery.
6. Only then add the host API, workbench visualization, and comparison reports.

The current preflight is the foundation for that product. It does not yet claim
conveyor behavior, automatic recovery policy, detached run persistence, or a GUI.
