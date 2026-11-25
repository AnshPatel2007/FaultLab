# Test application logic with FaultLab

FaultLab can wrap a small C service function in a native QNX request/reply
process, inject failures at known IPC boundaries, and check both its answers and
its communication behavior. This example tests a temperature alarm. The inputs
are synthetic: no temperature sensor or other hardware is needed.

This is useful when a developer has service logic to validate before connecting
it to a larger QNX application. The same five-case harness and evidence exports
are reused for both the original increment service and this alarm service.

## 1. Run the supplied example

Use the configured Windows host, installed QNX SDP and running QNX VM described
in the [operator guide](OPERATOR_GUIDE.md). The verified environment uses SDP 8.0.5,
a QNX 8.0.0 x86_64 guest, CMake 4.4.5, Ninja 1.13.2 and Python 3.13. No additional
packages or global PATH changes are required for this example.

From PowerShell:

```powershell
cd "$env:USERPROFILE\QNXProjects\FaultLab"
.\scripts\run-service.ps1 -Service temperature-alarm-v2 -Iterations 4
```

This builds, deploys and runs **20 cases**: five IPC cases for each of four
temperature inputs, one of which must be rejected. The last line gives the artifact directory. Open its
`report.html` for an offline report; `report.json`, `junit.xml` and `events.jsonl`
contain the evaluated result, CI output and original native measurements.

To use the dashboard, start `scripts/start-workbench.ps1`, open
**http://127.0.0.1:8765**, and choose:

1. **Application: IPC request/reply service**
2. **Service implementation: Temperature alarm**
3. **Iterations: 4** (or more, up to 20 in the browser)
4. **Run on QNX**

Results appear after the finite experiment and evidence retrieval finish.
Every case row identifies its input, reply or IPC error, duration, service PID
and evaluated verdict. The service view uses measured tables; the conveyor
animation belongs to the separate conveyor fixture. Refresh with Ctrl+F5 after
an update. If the backend changed, restart it while no run or fetch is active.

## 2. Understand the application contract

The function receives unsigned milli-degrees Celsius and returns `0` below 80 C
or `1` at or above 80 C. Its declared input domain is 0 through 150 C.

| Iteration in each four-iteration cycle | Input | Expected answer |
| --- | --- | --- |
| 1 | 79000 = 79 C | reply 0: below threshold |
| 2 | 80000 = 80 C | reply 1: alarm active at the boundary |
| 3 | 81000 = 81 C | reply 1: alarm active above the boundary |
| 4 | 151000 = 151 C | rejection `ERANGE`: outside the 0–150 C domain |

Iterations rotate through these inputs. At least four are required so a PASS
cannot omit the boundary or the rejection. More iterations repeat the same finite
input set; they do not prove correctness for every input in the domain.

The specification lives in
[`contracts/services/temperature-alarm-v2.json`](../contracts/services/temperature-alarm-v2.json).
Version 1 ([`temperature-alarm-v1.json`](../contracts/services/temperature-alarm-v1.json)), with
only the three boundary inputs, stays registered so earlier saved runs keep their meaning.
At configure time, [`cmake/faultlab_services.cmake`](../cmake/faultlab_services.cmake)
turns every contract into the native client's vector table. The server is never
linked with that table, so it cannot use it to calculate its answers. The host
independently re-checks each recorded input and returned value against the
versioned JSON. A modified contract under
the same ID, missing input, unknown service or mismatched identity is
INCONCLUSIVE. A measured incorrect answer is FAIL, even if the native record
claims PASS.

## 3. Understand the five fault cases

Each case starts a fresh owned service process and sends one request. All cases
in an iteration use the same temperature. Fixed process priorities remain
client FIFO 40 and server FIFO 30.

| Case | What FaultLab does | Required evidence |
| --- | --- | --- |
| Normal reply | Runs the function and replies, or delivers its rejection | Correct wire fields and reply, or exactly the contract's errno; RPC no longer than 250 ms |
| SEND-blocked timeout | Stops the server before it receives the message | No receive observed; QNX ETIMEDOUT; elapsed 50–250 ms; owned server killed and reaped |
| REPLY-blocked timeout | Stops the server after receive, before the function and reply | Receive and stop observed; ETIMEDOUT in 50–250 ms; resumed server's late reply rejected with ESRCH |
| Server crash | Kills the server after receive, before the function | Client receives ESRCH within 250 ms; owned SIGKILL exit observed |
| Fresh endpoint | Starts a new process after the crash | New endpoint returns the correct answer within 250 ms |

The function executes only after the receive-stage fault hooks. This isolates
the two IPC blocking states. The fresh-endpoint case starts a new process; it
does not claim to test restoration of application state after a crash.

An independent supervisor bounds the whole run to `2 + 2 * iterations` seconds,
kills remaining owned process-group members, and records cleanup. All fixtures
share the existing target lock. Missing execution, transfer or cleanup evidence
stays INCONCLUSIVE. Native IPC behavior and existing timing limits are unchanged.

## 4. Put your implementation behind the adapter

The public C interface is in
[`src/service_adapter.h`](../src/service_adapter.h):

```c
int faultlab_service_handle(uint64_t request, uint64_t *reply);
```

The supplied implementation is
[`examples/temperature-alarm/service.c`](../examples/temperature-alarm/service.c).
To test another implementation of this same alarm specification:

1. Implement the function there, or call your application function from it.
2. Put any additional application `.c` files in `examples/temperature-alarm/`.
   Every `.c` file there is compiled into `faultlab_service_temperature_alarm`
   together with the common `src/ipc_server.c` transport wrapper. An external
   library needs a deliberate `target_link_libraries` line in `CMakeLists.txt`.
3. Return zero after writing the reply. Returning a nonzero QNX errno sends that
   error to the client; it passes only where the contract expects that error for that input.
4. Keep diagnostics on `stderr`. The harness reserves `stdout` for binary
   lifecycle events. Do not detach, escape the owned process group, or terminate
   the harness from application code.
5. Run the command in step 1 again. Use a new run ID or let the script create
   one. Do not use `-NoBuild` after changing C code.

Each case starts with fresh application state. There is no multi-request
session, variable-length payload, hardware access, or automatic attachment to
an existing daemon. The adapter wraps a function in FaultLab's own native
service. A service with another wire protocol needs a deliberate protocol and
evaluator extension; pointing the runner at any executable is not sufficient.

The deployment keeps the standard name `faultlab_ipc_server` for cleanup and
retention. `manifest.json` records both that name and the source build filename,
the SHA-256 of each deployed binary, and relevant source/contract hashes. The
alarm is linked into a different binary from the increment implementation.

## 5. Add a new service: two files

A service is a versioned contract plus an adapter directory with the same name:

| File | Purpose |
| --- | --- |
| `contracts/services/<name>-v1.json` | Independent expectations: title, request unit, reply meaning and 1–20 request/reply pairs |
| `examples/<name>/service.c` | Your `faultlab_service_handle()`; other `.c` files in that directory are compiled too |

Nothing else is registered by hand. CMake builds `faultlab_service_<name>`, with
hyphens replaced by underscores, and generates the native vector table. The host
evaluator, `run-service.ps1` and the workbench's service list all read the same files.

Start from the scaffold:

```powershell
python host/new_service.py pressure-limit --title "Pressure limit"
```

It creates both files and never overwrites anything. The stub rejects every
request with `ENOSYS`, so its first run fails the two cases whose answer is
delivered: the normal reply and the fresh endpoint. The timeout and crash cases
still pass, because they test IPC behavior, not your answer. That failure shows the contract is really being checked. Then:

1. Write the real request/reply pairs in the contract. Each value is a canonical
   unsigned 64-bit decimal string, and each request appears only once. An input
   your service must refuse uses `"error"` instead of `"reply"`, for example
   `{"request": "151000", "error": "ERANGE"}`. Allowed names: EPERM, EIO, EAGAIN,
   EACCES, EBUSY, EINVAL, EDOM, ERANGE, ECANCELED, ENOTSUP, ENODATA, EPROTO, EBADMSG,
   EOVERFLOW, ENOSYS, EOPNOTSUPP. `ESRCH`, `ETIMEDOUT` and `EINTR` are refused because
   they are FaultLab's own IPC outcomes.
2. Implement the function in `examples/<name>/service.c`.
3. Run `.\scripts\run-service.ps1 -Service pressure-limit-v1 -Iterations N`, with N
   at least the number of vectors. Alternatively, restart the workbench and choose the service from the list.

`python host/service.py --list` shows every registered contract and whether it
can be launched. A malformed contract stops the build and names the file.

**Changing expectations.** Never weaken a contract in place. Saved runs embed
their contract, and the evaluator reports INCONCLUSIVE for any run whose contract
no longer matches. Add `<name>-v2.json` instead. The highest version is the one that
builds and launches. Earlier versions stay registered, so their saved runs still
evaluate and appear in history, but the workbench no longer offers them.

Add a deliberately wrong implementation of your own, like the one in section 6,
to show a wrong answer cannot become PASS. Registration is reviewed source
configuration, not an arbitrary command or contract upload endpoint. The
integration API supports a bounded unsigned-integer request and reply on the
local x86_64 QNX target. Multi-request sessions, variable-length payloads and
attaching to an existing daemon remain out of scope.

## 6. Demonstrate that FaultLab catches a real defect

The validation-only source
[`tests/fixtures/temperature-boundary-bug.c`](../tests/fixtures/temperature-boundary-bug.c)
uses `request > 80000` instead of `request >= 80000`. It incorrectly returns
zero at exactly 80 C. It is excluded from the default build and from the
dashboard's selectable implementations.

With the VM and workbench running and no active experiment:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" tests/target-service-adapter.py
```

The check builds the validation-only executable, runs the two correct services,
runs the defective implementation against the unchanged v1 alarm contract (the
three boundary inputs it was written for), and launches the correct alarm (v2)
through the dashboard API. It preserves every run.
The defective run must remain **FAIL**, with exactly these failures:

- `iteration_2/normal_reply/reply`
- `iteration_2/fresh_server_after_crash/reply`

Its timeout and crash checks still pass. The validation session itself passes
only when that defect is detected, the correct services pass, old saved service
verdicts remain unchanged, and owned processes are cleaned up. Negative runs are
labelled **Temperature alarm / deliberate bug** in saved evidence. Their
reproduction command runs this validation, not the correct implementation.

See [Milestone 9](history/MILESTONE_9.md) for the original native outcomes and
[Milestone 14](history/MILESTONE_14.md) for the error-path contracts and their validation. These finite VM observations are not a physical control
system, a safety certification, or a worst-case timing guarantee.
