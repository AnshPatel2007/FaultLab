# Milestone 11: kernel trace correlation

Completed 8 November 2026 on the existing QNX 8 x86_64 VMware target.

FaultLab can now connect its recorded sensor fault and conveyor response to
kernel thread states from the same experiment. The two native diagnostics passed:

| Diagnostic | Observed controller state | Fault to brake | Fault to stationary |
| --- | --- | ---: | ---: |
| Before receive | SEND blocked (`THSEND`) | 8.110 ms | 108.391 ms |
| After receive | REPLY blocked (`THREPLY`) | 8.729 ms | 117.216 ms |

These are instrumented measurements. They are **not** additions to the prior
90-run uninstrumented reliability qualification, worst-case bounds, or hardware
conveyor measurements. Tracing itself introduces overhead.

## View the results

1. Open `http://127.0.0.1:8765` and refresh with Ctrl+F5.
2. In saved runs, search for `trace-before-20261108T1601Z` or
   `trace-after-20261108T1551Z`.
3. Select the run. Its badge says **KERNEL TRACE / DIAGNOSTIC**.
4. Under Contract results, select **Kernel trace**. The report opens in another tab.

The report compares application-clock and trace-clock intervals for the fault
request, sensor hook, timeout detection, brake application and stationary event.
Expand the thread-state table to see the owned processes' kernel states, CPU,
thread ID and source line in the decoded trace. The JSON and decoded text are
linked beside the application contract report. Each artifact directory also
contains a standalone `trace-report.html` for offline inspection.

“Before” and “after” still identify the IPC boundary, not parcel crossing. The
kernel evidence makes that difference inspectable without inventing a visual
sensor collision.

## Reproduce

Keep the QNX target idle and do not run an IDE/qconn capture or another profiler
at the same time. At least 8 MiB must be free on `/data`. From the project directory:

```powershell
.\scripts\run-conveyor.ps1 -DiagnosticTrace -Hook before -TargetAddress 192.168.209.128
.\scripts\run-conveyor.ps1 -DiagnosticTrace -Hook after -TargetAddress 192.168.209.128
```

Use your target's address on a different setup. The existing SDP, SSH key and
known-host options remain available. Only hardened before/after diagnostics are
supported. Each command builds the diagnostic binaries in
`build/qnx-x86_64-trace`; ordinary builds continue using `build/qnx-x86_64` with
the diagnostic CMake option explicitly OFF. Do not use `-NoBuild` until the
appropriate build exists and matches the current sources.

The guest starts its owned logger approximately 500 ms before the scheduled fault.
`tracelogger` is limited to 3 seconds and 1 MiB, whichever ends capture first.
Thread, process and user events are retained; kernel-call, interrupt, communication
and system event classes are filtered out. SEND/REPLY states come from the Thread
class. This milestone does not decode individual kernel-call arguments.

The actual trace spans were 2.096 seconds (before) and 1.971 seconds (after), with
1,037,781 and 1,023,091 bytes respectively. The file-size bound can end capture
before three seconds; both traces cover the entire fault-to-stationary interval.
The ordinary 15-second application observation still completes independently.

For a completed run whose guest evidence is still available:

```powershell
.\scripts\run-conveyor.ps1 -FetchRunId YOUR_RUN_ID -NoBuild
```

The fetched configuration identifies diagnostics, so trace files are retrieved
automatically. Once duplicate guest raw logs have been retired, use the verified
Windows evidence instead of fetching those removed logs again. To recompute a
saved correlation report:

```powershell
python .\host\trace_correlate.py .\artifacts\YOUR_RUN_ID
```

## Evidence rules

- Selected application boundaries emit user event 777 with role, generation,
  producer sequence, application monotonic timestamp, event name, owned PID and
  run token. Markers match exact application records, not approximate wall time.
- `traceprinter` emits `CONTROL:TIME` records containing upper cycle-count bits.
  The parser reconstructs the full clock for each CPU, checks nondecreasing CPU
  clocks and consecutive buffer sequences, and uses the trace's recorded cycle
  frequency. It does not align host or guest calendar clocks.
- All six captured markers match the application records, owned PIDs and one
  nonzero token. Five markers form the response table; the additional marker
  records the runner observing the stopped sensor.
- The final observed controller IPC-blocking state before timeout must be SEND
  after the before-receive hook, or REPLY before the after-receive hook. The
  application must independently record timeout reason 1 and QNX errno 260.
- Relative trace/application intervals must agree within a 1 ms diagnostic
  consistency tolerance. Maximum differences observed were 6.161 microseconds
  (before) and 10.680 microseconds (after). This tolerance is not a control deadline.
- Missing markers, incorrect identity, missing clock anchors, backward CPU time,
  missing buffers, wrong thread states or unsuccessful capture remain
  INCONCLUSIVE. Original application failures are preserved in their own report.
- Raw input hashes and analysis-source hashes accompany the correlation report.
  The deployment manifest records the binaries and sources used at capture time.

## Isolation and cleanup

The diagnostic flag is compile-time; normal runner symbols contain neither
`cv_trace_event` nor a `TraceEvent` dependency. The timeout-to-blocking-call
adjacency is unchanged. Marker insertion preserves `errno`.

The normal guest experiment lock covers diagnostic runs too. The host checks for
an existing `tracelogger` before launch. The QNX logger attachment provides the
exclusive kernel logger slot; this does not authorize interfering with IDE
captures, and users must keep external profilers idle.

The logger remains an owned child in the runner's process group. It has its own
time/file bounds, is reaped during cleanup, and is covered by the existing guest
watchdog if its runner disappears. Failed or forced logger cleanup makes
correlation inconclusive without hiding the application evidence.

After verification, only `events.jsonl` and `runner.log` duplicates from the three
new runs were retired using the existing locked, hash-verified retention path.
4,119,349 bytes were reclaimed. Original Windows artifacts and separate archives
remain. Guest trace files, binaries, configuration and status remain. The guest
ended with 8,604 KiB free and no remaining conveyor or tracelogger processes.

## Validation and limits

- 167 host tests passed, including 12 trace tests covering clock rollover,
  missing/mismatched records, blocking-state identity, invalid captures and HTML
  escaping, plus two diagnostic dashboard tests.
- 70 frontend tests passed, including diagnostic labelling/report links and
  exclusion from normal matched-comparison choices.
- Both native captures passed all eight application checks and all 13 correlation
  checks. A separate normal no-fault run passed all four checks with tracing OFF.
- All six served UI assets matched the files on disk. The two report pages,
  correlation JSON endpoints, decoded-text endpoints and reproduction commands
  passed HTTP verification. Server security headers were retained.
- A first regression attempt encountered Windows loopback connection error 10053
  in an existing unauthorized-POST test. Its log is retained. Subsequent complete
  suites passed; no access-control checks were relaxed.
- The first trace decode correctly stayed INCONCLUSIVE until its actual QNX
  user-event format and upper timestamp words were handled. Raw captures were
  retained and reanalysed; no application measurements were replaced.
- Browser automation remains unavailable (native connection error 2). HTTP and
  DOM-double tests passed, but a human browser visual review remains outstanding.
- This uses the existing computer and VM. Independent-machine reproduction,
  broader VM/network failure testing and the final demo/submission remain open.

Evidence: `artifacts/trace-validation-20261108/report.json`, associated test logs
and `guest-cleanup.txt`; the two trace run directories above;
`artifacts/trace-normal-regression-20261108T1608Z`; and the three corresponding
`artifacts/retained/` archive receipts.

References: QNX 8 [TraceEvent](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/traceevent.html),
[tracelogger](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/tracelogger.html),
and [traceprinter](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/traceprinter.html).
