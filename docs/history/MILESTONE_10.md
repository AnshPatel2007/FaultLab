# Milestone 10: fresh-source reproduction and setup diagnostics

Completed November 7, 2026 (America/Chicago; November 8 UTC artifact timestamps).
The [fresh setup guide](../FRESH_SETUP.md) now covers external tools, VM/SSH access,
diagnostics, building, native smoke tests, the dashboard and source packaging.

## What changed

- `host/setup_check.py` checks the Windows host, Python, build tools, optional
  Node test runner, OpenSSH/SCP, QNX compiler configuration, compatible paths and
  optional read-only QNX identity/root/free-space checks. It records failures
  clearly and writes JSON; it does not install software or provision the VM.
- `host/package_source.py` packages explicit source roots and file types, with
  an SHA-256 manifest and archive checksum. It rejects source links/junctions,
  unexpected types, path traversal, duplicate paths, and altered/missing/extra
  archive files. It excludes local builds, evidence, caches, Git metadata and
  external credentials/SDK files. Extraction requires a new directory.
- `tests/clean-source.py` verifies/extracts the package, rebuilds without any old
  cache, runs host/frontend tests, optionally runs both native fixtures, and
  verifies an isolated local dashboard. It preserves the source copy and all
  evidence, and closes only its own temporary server.
- The dashboard now accepts an explicit SDK path (`--sdp` in Python,
  `-SdpPath` in `start-workbench.ps1`) and passes it to launch/fetch scripts.
  The startup script also accepts nondefault CMake/Ninja paths.
- Windows source/build/SDK paths containing whitespace are rejected early by
  setup/build checks. A real fresh build exposed this toolchain constraint.

## Discovered failures and corrections

The first diagnostic run, `setup-20261108T022850658987Z`, falsely rejected Node
24 because its version starts with `v`, and escaped the SDK batch filename
using Windows C argv rules rather than cmd's quoting rules. Both diagnostic
bugs were corrected and covered by tests. The subsequent setup report
`setup-20261108T023030145732Z/report.json` passed.

The first fresh build, `clean-source-20261108T023511781503Z`, configured but
failed in qcc when quoted source/include paths contained spaces. Its logs and
archive are preserved; no native experiment started. The next version checks
and explains this restriction before compilation. It also verifies that a
space-containing source path is rejected without creating a build directory.
QNX's [workspace-path guidance](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.ide.userguide/topic/starting.html)
describes the underlying tool restrictions. No compiler, SDK or host-security
configuration was modified to work around them.

## Passing fresh-source validation

Evidence: `artifacts/clean-source-20261108T023713344929Z/report.json`.
All **20 checks passed**. The new source folder initially contained no build,
artifacts, local settings, Git metadata or SSH directory. CMake's cache points
to that fresh source folder. The build compiled all ordinary native targets
with warnings treated as errors.

- **153 host tests** passed in the extracted source.
- **68 frontend tests** passed in the extracted source.
- `clean-temperature-20261108T023713344929Z`: PASS, 15 native cases.
- `clean-conveyor-20261108T023713344929Z`: PASS, hardened reply-stage stall.
- Both deployment manifests match the binaries built in the fresh directory.
- All five HTTP assets match that directory's UI files. Its saved history
  contains exactly the two fresh runs, both readable as PASS replay evidence.
- The temporary dashboard was closed; the original workbench was kept running.

The conveyor's measured fault-to-brake time was **4.938 ms** and its
fault-to-stationary time **110.190 ms**, against unchanged 50/250 ms limits.
Maximum controller and plant cycle gaps were **11.337 ms** and **10.833 ms**,
against the unchanged 40 ms limit. These are finite observations on the current
VM, not a worst-case scheduling claim.

The verified archive used in the native acceptance run is stored beside that
report as `FaultLab-source.zip` with `FaultLab-source.zip.sha256`. Its exact
source manifest remains inside the archive. Later release packaging may include
this completed milestone record; production-source hashes must still match the
accepted snapshot, and changed host tests must be rerun. No old evidence is
rewritten to represent a newer snapshot.

## What this establishes, and what remains

This establishes a clean-source build and successful native smoke tests using
the **existing installed toolchain and existing VM**. It does not establish an
installation on another computer, an independently provisioned VM, or another
developer's success following the guide. Those remain explicit validation work.

The full nine-scenario reliability matrix was not repeated; this milestone
changed packaging, setup checks and SDK-path forwarding, and used two focused
native smoke tests. Earlier reliability evidence and failures remain intact.
Browser verification here is HTTP/API and frontend logic, not visual review.

Remaining product/submission work includes independent setup feedback,
trace-to-contract correlation, manual browser review and the final demo video
and repository submission. The project was not published by this milestone.
