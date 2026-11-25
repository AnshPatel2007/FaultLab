# Reproduce FaultLab from source

This path is for a Windows x86_64 development host and a QNX 8 x86_64 VMware
target. Source, the dashboard and the host evaluator are included. The licensed
QNX SDK, VM, hypervisor, build tools and SSH credentials are external prerequisites.
The dashboard uses Python's standard library and plain JavaScript; there is no
`pip install`, npm dependency install or frontend bundle step.

**Use a source, build and SDK path without spaces**, for example
`C:\Work\FaultLab` and `C:\QNX800`. The tested Windows qcc compiler failed with
quoted source/include paths containing spaces. The setup checker, build script
and CMake now reject that configuration before compilation. This matches the
[QNX workspace-path guidance](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.ide.userguide/topic/starting.html).
If your Windows username contains spaces, use locations outside your profile
for the source and SDK. Python/Node executable paths may contain spaces.

## 1. Install the external tools

| Tool | Verified development version | Needed for |
| --- | --- | --- |
| QNX SDP | 8.0.5; QNXOS_805-145; qcc GCC 12.2.0 | Cross-compilation and QNX target image |
| VMware Workstation | 26H1u1 / 26.0.1 | Running the development VM |
| CMake | 4.4.5 (project requires at least 3.24) | Build configuration |
| Ninja | 1.13.2 (setup check accepts at least 1.10) | Build execution |
| Python | 3.13.9 and 3.15.2 (at least 3.12; found automatically) | Workbench, evaluation, packaging and tests |
| Windows PowerShell | 5.1 | Build/deployment scripts |
| Windows OpenSSH | 9.5p2 | SSH and SCP |
| Node.js | 24.11.0 (at least 18 for the test runner) | Frontend tests only |

Lower accepted versions are diagnostic thresholds, not a tested compatibility
matrix. Use the recorded versions when reproducing the measured configuration.

Install and activate QNX SDP through your own myQNX account and Software Center.
Follow the [QNX installation guide](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.quickstart/topic/install_host.html)
and [SDP installation instructions](https://www.qnx.com/developers/docs/qsc/com.qnx.doc.qsc.user_guide/topic/install_qnx_sdp.html).
FaultLab does not redistribute or automate acceptance of the SDK license.

The tested portable CMake and Ninja download URLs and SHA-256 checksums are in
[`environment.json`](environment.json). Download those releases from their
official project release pages, compare each ZIP's `Get-FileHash -Algorithm
SHA256` with that record, then extract them. Install Python and Node from their
official distributions and enable the Windows OpenSSH Client feature.

These are the default locations used by the scripts; custom locations can be
passed explicitly:

```text
%USERPROFILE%\qnx800
%USERPROFILE%\QNXProjects\tools\cmake-4.4.5-windows-x86_64\bin\cmake.exe
%USERPROFILE%\QNXProjects\tools\ninja-1.13.2\ninja.exe
C:\Program Files\nodejs\node.exe
```

Python is found automatically: `-PythonPath` if given, then the `FAULTLAB_PYTHON`
environment variable, then the newest python.org install of 3.12 or newer, then
`python.exe` on `PATH`.

## 2. Prepare a QNX target and SSH access

This procedure was re-run end to end on November 24–25, 2026, after a complete
reinstall of Windows, the QNX SDK and VMware, so it is the recorded path, not a sketch.

**1. Create a dedicated login key** on the Windows host, outside the checkout. Do not
overwrite an existing key:

```powershell
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\faultlab_qnx_ed25519"
```

**2. Build a QNX 8 VMware image with the key already authorized.** `--ssh-ident` places
the public key in the guest's `/data/home/root/.ssh/authorized_keys`, so nothing has
to be typed into the VM console. A larger `/data` partition keeps evidence collection
from running out of space or file entries. Use a new, empty directory:

```powershell
. .\scripts\common.ps1
Import-QnxEnvironment "$env:USERPROFILE\qnx800"
$targetFolder = "$env:USERPROFILE\QNXProjects\targets\vmware-qnx800-x86_64"
New-Item -ItemType Directory -Path $targetFolder -ErrorAction Stop
Push-Location $targetFolder
mkqnximage --type=vmware --arch=x86_64 --policy=none --hostname=vmware-qnx800-x86_64 `
    --data-size=1024 --data-inodes=30000 `
    --ssh-ident="C:/Users/<you>/.ssh/faultlab_qnx_ed25519.pub" --build
Pop-Location
```

This is the policy-free development image used for every recorded result. FaultLab's
native processes need root for FIFO scheduling, IPC and owned-process fault injection;
it is a development fixture, not a production configuration. The image keeps the
defaults of **2 vCPUs, 1 GiB RAM and NAT**. See the
[image utility reference](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html).

**3. Trim the virtual hardware before the first boot.** The guest has no graphical
desktop, so in `local\vmware_files\vmware.vmx` set `mks.enable3d = "FALSE"` and
`sound.present = "FALSE"`, and delete the `vhv.enable = "TRUE"` line (nested
virtualization is not used). The original development VM was configured the same way
for virtualization; its graphics process crashed once, which this removes.

**4. Start it without a console window and find its address:**

```powershell
$vmx = "$targetFolder\local\vmware_files\vmware.vmx"
& "C:\Program Files\VMware\VMware Workstation\vmrun.exe" -T ws start $vmx nogui
```

The guest takes one to four minutes to boot. The FaultLab scripts find its address
themselves, from VMware's DHCP lease for the VM. To see it, run `mkqnximage --getip` in the
target folder (it can report *Failed to find address* for a running VM once Windows has
dropped the VM from its ARP cache), or `ifconfig` in the VM console. With no VMware Tools in the guest,
`vmrun stop ... soft` waits forever; run `sync` over SSH and then `vmrun stop ... hard`.

**5. Trust the right host key.** `local\ssh-ident` in the target folder holds the new
guest's public host keys and is used as the known-hosts file with
`StrictHostKeyChecking=yes`. It belongs to your VM; never reuse another machine's file or
disable host-key checking.

Ensure `/data` has at least **8 MiB and 32 file entries free** before new runs; the
1 GiB image above starts with about 1 GB and 30,000 entries. Check both `df -k /data` and
`df -g /data`: QNX6 can run out of file entries while free bytes remain.

**Host settings that matter for timing.** On a Windows host with Hyper-V or Memory
Integrity enabled, VMware runs the guest in its user-level monitor mode
(`Monitor Mode: ULM` in `vmware.log`), which adds scheduling jitter. FaultLab does not ask
you to change security settings: its [testbed probe](TESTBED.md) measures that jitter in
every run instead. Plugging in a laptop and choosing the *Best performance* power mode,
and keeping the host otherwise idle during runs, reduced platform stalls on the
development machine.

## 3. Check the setup before building

Open PowerShell in the extracted source directory. Configure these variables
for your own installation and VM:

```powershell
. .\scripts\common.ps1
$python = Resolve-FaultLabPython ''   # or the full path of your python.exe
$sdp = "$env:USERPROFILE\qnx800"
$cmake = "$env:USERPROFILE\QNXProjects\tools\cmake-4.4.5-windows-x86_64\bin\cmake.exe"
$ninja = "$env:USERPROFILE\QNXProjects\tools\ninja-1.13.2\ninja.exe"
$targetAddress = '192.168.120.129' # Replace with YOUR VM's address.
$loginKey = "$env:USERPROFILE\.ssh\faultlab_qnx_ed25519"
$trustedHosts = "$env:USERPROFILE\QNXProjects\targets\vmware-qnx800-x86_64\local\ssh-ident"

& $python .\host\setup_check.py --sdp $sdp --cmake $cmake --ninja $ninja `
    --with-tests --target $targetAddress --key $loginKey --known-hosts $trustedHosts
```

Omit `--target` for host-only checks and `--with-tests` if Node is not installed.
`--node` accepts a nondefault Node executable path. The checker reports failures
and saves a JSON report under `artifacts/setup-.../`. It installs nothing,
changes no persistent environment variables and makes only read-only SSH calls.
A successful compiler version probe does not prove the license can compile;
the real build below checks that separately.

## 4. Build and run the first native experiment

```powershell
.\scripts\build.ps1 -SdpPath $sdp -CMakePath $cmake -NinjaPath $ninja
.\scripts\run-service.ps1 -NoBuild -SdpPath $sdp -TargetAddress $targetAddress `
    -KeyPath $loginKey -KnownHostsPath $trustedHosts -PythonPath $python `
    -Service temperature-alarm-v2 -Iterations 4
```

Expected: 20 measured native cases, a PASS report and no leftover owned service
processes. Each run gets its own ID and HTML/JSON/JUnit reports. If it fails,
retain the report and inspect the failed check or `runner.log`; do not relax a
contract to make the result pass. See [service integration](SERVICE_INTEGRATION.md).

Test the conveyor from the same fresh build:

```powershell
.\scripts\run-conveyor.ps1 -NoBuild -SdpPath $sdp -TargetAddress $targetAddress `
    -KeyPath $loginKey -KnownHostsPath $trustedHosts -PythonPath $python `
    -Profile hardened -Hook after
```

The experiment observes 15 guest seconds. The sensor stops after receiving a
request at 5 seconds; the plant brakes and remains stopped without explicit
rearm. Braking and stationarity limits remain 50 ms and 250 ms, with a 40 ms
cycle-gap limit. A different host or concurrent workload may produce genuine
timing failures; the recorded VM passes are not guarantees for every host.

## 5. Open the dashboard and run host tests

```powershell
.\scripts\start-workbench.ps1 -NoBuild -TargetAddress $targetAddress `
    -KeyPath $loginKey -KnownHostsPath $trustedHosts -PythonPath $python -SdpPath $sdp
```

Open **http://127.0.0.1:8765**. It should list the two saved runs from this
checkout. Keep the PowerShell window open. Use `-Port 8766` if another workbench
is already running. The selected SDK path is passed through to browser-launched
runs and evidence fetching. Without `-NoBuild`, the startup script also accepts
`-CMakePath` and `-NinjaPath` for nondefault build tools.

In another PowerShell window, from the same source directory:

```powershell
& $python -m unittest discover -s tests -p 'test_*.py'
& 'C:\Program Files\nodejs\node.exe' --test tests/ui-model.test.cjs tests/ui-motion.test.cjs tests/ui-playback.test.cjs tests/ui-service.test.cjs tests/ui-scenario.test.cjs tests/ui-compare.test.cjs tests/ui-service-visuals.test.cjs
```

Host tests use temporary directories and constructed evidence. Frontend tests
use model checks and a minimal DOM double. Neither substitutes for the actual
VM experiments or the [manual browser checklist](BROWSER_CHECKLIST.md).

## 6. Create or verify a source package

```powershell
& $python .\host\package_source.py
# Use the printed path in the following commands:
& $python .\host\package_source.py --verify 'artifacts\source-...\FaultLab-source.zip'
& $python .\host\package_source.py --verify 'artifacts\source-...\FaultLab-source.zip' `
    --extract-to 'C:\Work\FaultLabFresh'
```

The ZIP contains the source, tests, contracts, UI, documentation, MIT license and
a file-by-file SHA-256 manifest. Packaging uses explicit source roots and file
types; it excludes `build`, `artifacts`, `.git`, `.local`, caches and external SSH
or SDK directories. Unexpected file types and source links/junctions are rejected.
Review the manifest before publishing. Hashes detect accidental changes; they
are not a publisher signature. Extraction requires a new destination directory.

## 7. Rehearse a fresh-source build on an existing development host

```powershell
& $python .\tests\clean-source.py
# With the main workbench running and idle, add your VM and SSH paths to also run native smoke tests:
& $python .\tests\clean-source.py --target $targetAddress --key $loginKey --known-hosts $trustedHosts
```

Use `--sdp`, `--cmake`, `--ninja` and `--node` for nondefault tools. The second
command checks that the main dashboard's target matches and is idle. It makes a
new source package, verifies early rejection of a path containing spaces, builds
in a fresh supported path without an old CMake cache, runs both test suites, optionally executes both native
fixtures, and serves the fresh directory using a temporary loopback server.
It verifies saved history contains only that checkout's runs, then closes its
temporary server. Your original dashboard stays running. The entire fresh
checkout and all logs/evidence remain under `artifacts/clean-source-.../`.

This establishes reproducibility from a clean source directory on the existing
host. Installing the SDK and VM on another computer and having another developer
follow these instructions remain separate validation steps.
