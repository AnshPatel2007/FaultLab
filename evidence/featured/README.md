# Featured evidence

Twenty-one recorded QNX 8 runs, copied unchanged from the development machine. They are the
runs shown in the hosted replay, the README and the demo video, including the video's own live
run and the run during which `pidin` was captured on the target. The list, with each run's
expected verdict, is in [`docs/demo-catalog.json`](../../docs/demo-catalog.json).

Each folder holds what the target produced and what the host recorded about it:

| File | Origin |
| --- | --- |
| `events.jsonl` | Every sequence-numbered record from every QNX process, in arrival order |
| `config.json`, `status.json`, `runner.log` | Written on the target by `faultlab_runner` |
| `manifest.json` | SHA-256 of every deployed binary and of the host sources used |
| `target.txt` | `uname`, kernel build and CPU information of the target |
| `transport.json`, `launch.json` | Host-side retrieval and launch records |
| `report.json` | The evaluation at the time of the run |
| `trace-report.json`, `trace.json` | Kernel-trace correlation (diagnostic runs only) |

Re-check every verdict with the current evaluator (no QNX target needed):

```powershell
python host/reevaluate.py --artifacts evidence/featured
```

Rebuild the hosted replay from this folder:

```powershell
python host/export_static.py --evidence evidence/featured --output site
```

Raw kernel captures (`diagnostic.kev`) and their decoded text are larger. They are in the review
packet attached to the repository's release; their SHA-256 hashes are recorded in each
`trace-report.json`. Addresses in these files are private VMware NAT addresses.
