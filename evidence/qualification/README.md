# Qualification records

The batch reports behind the [Qualification](../../README.md#-qualification) numbers, copied byte for
byte from the development machine. `host/qualify.py` wrote each one; for every run it lists the
scenario, the expected outcome, the verdict, the checks that did not pass and the measured metrics.

All five sessions ran one build on QNX 8.0.0 x86_64 in a 2-vCPU VMware guest: every run deployed the
same six `faultlab_*` binaries (SHA-256 in each run's `manifest.json`), plus one trace-enabled set for
the `trace-after` scenario.

| Batch report | What it is | Runs | Met expected outcome |
| --- | --- | ---: | ---: |
| [`session-20261125T051736Z`](session-20261125T051736Z.json) | Seven repeats of the 13-scenario matrix, back to back: started 05:17:36 UTC, last run collected 05:49:26 UTC (32 minutes) | 91 | 91 |
| [`qual-20261125T011246Z`](qual-20261125T011246Z.json) | Three repeats of the matrix; 13 of the [featured runs](../featured/README.md) come from it | 39 | 39 |
| [`gate2-20261125T010419Z`](gate2-20261125T010419Z.json) | 20 no-fault runs: 30,013 bounded sensor calls, no stop | 20 | 20 |
| [`phase1-20261125T005723Z`](phase1-20261125T005723Z.json) | The first matrix on this build | 13 | 13 |
| [`session-20261125T012859Z`](session-20261125T012859Z.json) | An attempted long session, stopped after heavy work on the host froze the VM (below) | 12 | 11 |
| **Total** | | **175** | **174** |

In the 91-run session every hardened run PASSed, with bounded brakes of 4.9–14.3 ms. The unbounded
baselines failed exactly their intended checks after a stalled sensor (198.6–207.9 ms) or a 60 ms slow
reply (63.3–70.2 ms), and passed with a 5 ms delay, as expected. The testbed probe recorded 7,891
platform stalls, the worst 16.2 ms; none affected a contract.

**The one miss.** The batch report lists `session-20261125T012859Z-01-custom-plan` as NOT_COLLECTED:
the VM froze and the host's SSH connection dropped before the run could be fetched. Fetched afterwards,
its damaged evidence was refused as INCONCLUSIVE. The run folder is
[included](session-20261125T012859Z-01-custom-plan/), and the
[testbed page](../../docs/TESTBED.md#an-unplanned-stall-handled-the-same-way) explains what happened.

Also here:

- [`service-adapter-validation-20261125T012715Z.json`](service-adapter-validation-20261125T012715Z.json):
  11 of 11 service checks PASS: an idle target with storage, a warnings-as-errors build, the increment
  and temperature-alarm services, detection of the deliberate boundary defect, an export that keeps the
  failing result, a workbench-launched service run, service history, a saved failure that stays FAIL,
  preserved earlier service verdicts, and native process cleanup.
- [`reevaluation-20261125.json`](reevaluation-20261125.json): `host/reevaluate.py` re-evaluated all
  1,241 saved run folders (646 distinct runs) with the current evaluator; for the 622 with a saved
  report, zero verdict or check changes.

Check a number yourself, from the repository root:

```powershell
python -c "import json; s = json.load(open('evidence/qualification/session-20261125T051736Z.json', encoding='utf-8-sig'))['summary']; print(s['runs'], 'runs,', s['matched'], 'matched')"
```
