[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9_-]{1,80}$')][string]$RunId,
    [Parameter(Mandatory=$true)][ValidateSet('rearm','abort')][string]$Action,
    # auto (default): one SSH round trip to the QNX resource manager the active runner serves at
    # /dev/faultlab/control, falling back to the marker file if the device is absent.
    # resmgr: the device only. marker: the runner command drops a request file.
    [ValidateSet('auto','resmgr','marker')][string]$Via = 'auto',
    [string]$TargetAddress,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$TargetDirectory = (Join-Path $env:USERPROFILE 'QNXProjects\targets\vmware-qnx800-x86_64'),
    [string]$KeyPath = (Join-Path $env:USERPROFILE '.ssh\faultlab_qnx_ed25519'),
    [string]$KnownHostsPath
)
# Exit codes: 0 sent; 3 not the active experiment; 4 too late (the measurement window had closed,
# so QNX refused it with EBUSY); 1 any other failure. The recorded events decide acceptance.
. "$PSScriptRoot\common.ps1"
if (-not $TargetAddress) { Import-QnxEnvironment $SdpPath; $TargetAddress = Get-QnxAddress $TargetDirectory }
if (-not $KnownHostsPath) { $KnownHostsPath = Join-Path $TargetDirectory 'local\ssh-ident' }
$sshOptions = Get-SshOptions $TargetAddress $KeyPath $KnownHostsPath
$ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
$remote = "/data/home/root/faultlab/runs/$RunId"
$executable = "/data/home/root/faultlab/deploy/$RunId/faultlab_runner"
if ($Via -ne 'marker') {
    # The device exists only while an experiment process runs, and the case statement checks it
    # belongs to this run. Without the device: a recorded measurement_end means too late (4); the
    # marker fallback (6) applies only if the runner logged that /dev/faultlab could not attach.
    # (No embedded double quotes: Windows PowerShell 5.1 mangles them for ssh.)
    & $ssh @sshOptions "root@$TargetAddress" ("if test -e /dev/faultlab/control; then case `$(sed -n 1p /dev/faultlab/status) in " +
        "'run $RunId') echo $Action > /dev/faultlab/control 2>/dev/null || exit 4;; *) exit 3;; esac; " +
        "elif grep -q measurement_end $remote/events.jsonl 2>/dev/null; then exit 4; " +
        "elif grep -q 'dev/faultlab unavailable' $remote/runner.log 2>/dev/null; then exit 6; else exit 3; fi")
    $code = $LASTEXITCODE
    if ($code -eq 0) { Write-Host "$Action requested for $RunId via /dev/faultlab. The recorded events show whether the controller accepted it."; exit 0 }
    if ($code -eq 4) { Write-Host "Too late: the QNX measurement window for $RunId had already closed, so $Action was not applied."; exit 4 }
    if ($code -eq 3) { Write-Host "$RunId is not the active QNX experiment; nothing was sent."; exit 3 }
    if ($code -ne 6 -or $Via -eq 'resmgr') { Write-Host "/dev/faultlab/control did not accept the request (exit $code)."; exit 1 }
    # 6: no /dev/faultlab (the resource manager could not attach). Use the marker file instead.
}
$statusText = & $ssh @sshOptions "root@$TargetAddress" "cat $remote/status.json"
if ($LASTEXITCODE -ne 0) { Write-Host 'Cannot read the selected run status.'; exit 1 }
$status = ($statusText -join "`n") | ConvertFrom-Json
if ($status.state -ne 'RUNNING') { Write-Host "Run is $($status.state); controls require a running experiment."; exit 3 }
& $ssh @sshOptions "root@$TargetAddress" "$executable $Action $remote"
if ($LASTEXITCODE -ne 0) { Write-Host 'The runner command did not accept the control request.'; exit 1 }
Write-Host "$Action requested for $RunId via marker file. The recorded events show whether the controller accepted it."
