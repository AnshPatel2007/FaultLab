# Preserve completed deployments before reclaiming guest space

Each experiment deploys its own executable copies. Raw-log retention does not
remove those copies, so long sessions can eventually exhaust the small guest
partition. `host/retain_deployments.py` archives completed-run executables on
Windows, verifies their SHA-256 hashes, and then retires only the matching guest
files. It preserves failed experiments as well as passing ones.

Keep the workbench and target idle. From the project directory in PowerShell:

```powershell
.\scripts\build.ps1
.\scripts\retain-evidence.ps1 -Apply
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" .\host\retain_deployments.py
& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" .\host\retain_deployments.py --apply --stop-free-kib 38000
```

The evidence-retention command deploys the built storage helper and verifies raw
archives first. The next command previews eligible deployments. The final command
archives and retires them until a measured free-space check reaches 38,000 KiB,
or until eligible entries are exhausted. Check the reported free space; exhausting
eligible entries does not guarantee that the requested space target was reached.
Deployment requires 8 MiB and 32 free file entries; native launch requires
4 MiB and 16 free file entries after upload. Inspect both `df -k /data` and
`df -g /data`. A QNX6 filesystem can run out of file entries despite ample
free bytes. `--stop-free-kib` only measures bytes: omit that option when
reclaiming file entries, and verify the resulting `Files ... avail` count.
Keep some free entries for archive receipts; maintain the guest before it
reaches zero. Directory and receipt entries are intentionally preserved.

The Python command accepts `--target`, `--key`, `--known-hosts`, and explicit run
IDs. It skips runs without a direct original host manifest and raw-archive receipt,
recording each skip. It refuses mismatched, corrupt, or incomplete evidence.

Before any executable is removed:

1. The guest helper takes the existing exclusive experiment lock and verifies
   terminal run status plus the prior raw-evidence retention receipt.
2. Only the exact five conveyor or two IPC executable names are accepted.
   Symlinks, nonregular files, extra entries, and multiply linked files are refused.
3. The host verifies the raw archive, original manifest, and complete executable
   inventory. It copies identical local build bytes when their hash matches, or
   fetches the original guest executable otherwise. Existing archives are never
   overwritten to conceal a mismatch.
4. Every host executable copy is flushed and hash-verified. The guest rechecks
   all hashes before writing its receipt and unlinking the individual files.

Windows keeps `artifacts/retained-deployments/<run-id>/`, including the binaries
and `retention.json`. The guest keeps the deployment directory and
`runs/<run-id>/deployment-retention.json`; status, configuration, raw evidence
archives, and original reports remain available. There is no recursive deletion
and no removal of active executables. An interruption after receipt creation
requires review; the tool does not silently retry a partially retired set.

The first two batches verified and archived **140 deployments / 27,709,624 bytes**.
The full subsequent reliability session passed without changing the measured
application binaries. Native incorrect-hash/path refusal checks and host
archive-integrity tests are recorded in [Milestone 8](history/MILESTONE_8.md).

This is an explicit maintenance command. It does not impose a host archive quota,
automatically expire evidence, or validate actual mid-run disk exhaustion.
