Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path $PSScriptRoot -Parent

function Resolve-FaultLabPython([string]$Requested) {
    # An explicit -PythonPath wins. Otherwise FAULTLAB_PYTHON, then the newest installed
    # python.org interpreter (3.12 or newer), then python.exe on PATH. The Microsoft Store
    # alias under WindowsApps only opens the Store, so it is never used.
    if ($Requested) {
        if (-not (Test-Path -LiteralPath $Requested)) { throw "Python executable missing: $Requested" }
        return $Requested
    }
    $candidates = @()
    if ($env:FAULTLAB_PYTHON) { $candidates += $env:FAULTLAB_PYTHON }
    foreach ($version in @('315', '314', '313', '312')) {
        $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python$version\python.exe"
        $candidates += "C:\Python$version\python.exe"
    }
    $onPath = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }
    foreach ($candidate in $candidates) {
        if (-not $candidate -or $candidate -match '\\WindowsApps\\' -or -not (Test-Path -LiteralPath $candidate)) { continue }
        & $candidate -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' 2>$null
        if ($LASTEXITCODE -eq 0) { return $candidate }
    }
    throw 'Python 3.12 or newer was not found. Install it from python.org, or pass -PythonPath.'
}

function Assert-QnxStorageOutput([string]$Output) {
    $blocks = [regex]::Match($Output, '(?m)^\S+\s+\d+\s+\d+\s+(\d+)\s+\S+\s+/data/?\s*$')
    $files = [regex]::Matches($Output, '(?m)^\s*Files\s*:\s*\d+\s+total\s+(\d+)\s+avail\s*$')
    if (-not $blocks.Success -or $files.Count -ne 1) {
        throw 'QNX /data storage could not be verified; deployment did not start.'
    }
    if ([long]$blocks.Groups[1].Value -lt 8192 -or [long]$files[0].Groups[1].Value -lt 32) {
        throw 'QNX /data requires at least 8 MiB and 32 free file entries before deployment. Archive and verify completed evidence before retiring guest duplicates. Deployment did not start.'
    }
}

function Assert-QnxDeploymentStorage([string]$SshPath, [string[]]$Options, [string]$Destination) {
    $capacity = @(& $SshPath @Options $Destination 'df -k /data; df -g /data')
    if ($LASTEXITCODE -ne 0) { throw 'QNX storage probe failed; deployment did not start.' }
    Assert-QnxStorageOutput ($capacity -join "`n")
}

function Publish-LiveStatus([string]$Directory, [string[]]$Lines) {
    # Preview publication must not terminate the authoritative final collector.
    # A reader can temporarily prevent replacing the Windows destination file.
    $temporary = Join-Path $Directory 'live-status.tmp'
    $destination = Join-Path $Directory 'live-status.json'
    $encoding = New-Object System.Text.UTF8Encoding($false)
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
        try {
            [IO.File]::WriteAllLines($temporary, $Lines, $encoding)
            if ([IO.File]::Exists($destination)) {
                [IO.File]::Replace($temporary, $destination, [NullString]::Value)
            } else {
                [IO.File]::Move($temporary, $destination)
            }
            return $true
        } catch [IO.IOException], [UnauthorizedAccessException] {
            if ($attempt -lt 3) { Start-Sleep -Milliseconds 25 }
        }
    }
    return $false
}

function Import-QnxEnvironment([string]$SdpPath) {
    $environmentScript = Join-Path $SdpPath 'qnxsdp-env.bat'
    if (-not (Test-Path -LiteralPath $environmentScript)) {
        throw "QNX environment script not found: $environmentScript"
    }
    if ($environmentScript.Contains('"')) { throw 'Invalid SDK path' }
    $environmentLines = & cmd.exe /d /s /c ('call "' + $environmentScript + '" >nul && set')
    if ($LASTEXITCODE -ne 0) { throw 'QNX environment initialization failed' }
    foreach ($line in $environmentLines) {
        if ($line -match '^(QNX_HOST|QNX_TARGET|PATH)=(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
        }
    }
}

# True when something accepts a TCP connection at Address:Port within TimeoutMs.
function Test-TcpPort([string]$Address, [int]$Port, [int]$TimeoutMs = 1500) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { return ($client.ConnectAsync($Address, $Port).Wait($TimeoutMs) -and $client.Connected) }
    catch { return $false }
    finally { $client.Dispose() }
}

# The address VMware's NAT DHCP server most recently leased to this image's MAC address
# (OPT_MACADDR in local/options), or $null when either file is missing or has no such lease.
function Get-VmwareLeaseAddress([string]$TargetDirectory,
                                [string]$LeasesPath = (Join-Path $env:ProgramData 'VMware\vmnetdhcp.leases')) {
    $options = Join-Path $TargetDirectory 'local\options'
    if (-not (Test-Path -LiteralPath $options) -or -not (Test-Path -LiteralPath $LeasesPath)) { return $null }
    $match = Select-String -LiteralPath $options -Pattern "^OPT_MACADDR='([0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5})'" | Select-Object -First 1
    if (-not $match) { return $null }
    $mac = $match.Matches[0].Groups[1].Value
    $address = $null; $found = $null
    foreach ($line in Get-Content -LiteralPath $LeasesPath) {
        if ($line -match '^lease (\d{1,3}(\.\d{1,3}){3}) \{') { $address = $Matches[1] }
        elseif ($address -and $line -match '^\s*hardware ethernet ([0-9A-Fa-f:]{17});' -and $Matches[1] -ieq $mac) { $found = $address }
        elseif ($line -match '^\}') { $address = $null }
    }
    return $found  # leases are appended in time order, so the last match is the newest
}

# mkqnximage --getip finds the VM through the host ARP cache, which Windows empties after a few
# idle minutes; it then reports "Failed to find address" for a VM that is running. Ask VMware's
# DHCP lease first and use it when SSH answers there; otherwise fall back to mkqnximage --getip.
function Get-QnxAddress([string]$TargetDirectory) {
    if (-not (Test-Path -LiteralPath $TargetDirectory)) { throw "Missing target directory: $TargetDirectory" }
    $leased = Get-VmwareLeaseAddress $TargetDirectory
    if ($leased -and (Test-TcpPort $leased 22)) { return $leased }
    Push-Location $TargetDirectory
    try {
        $lines = & cmd.exe /d /c 'mkqnximage --getip'
        if ($LASTEXITCODE -ne 0) { throw 'Could not discover the VM address; make sure it is running.' }
        $addresses = @($lines | Where-Object { $_ -match '^\d{1,3}(\.\d{1,3}){3}$' })
        if ($addresses.Count -ne 1) { throw 'VM discovery did not return one IPv4 address.' }
        return $addresses[0]
    } finally { Pop-Location }
}

function Get-SshOptions([string]$Address, [string]$KeyPath, [string]$KnownHostsPath) {
    $parsedAddress = $null
    if (-not [System.Net.IPAddress]::TryParse($Address, [ref]$parsedAddress) -or
        $parsedAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'TargetAddress must be an IPv4 address.'
    }
    foreach ($path in @($KeyPath, $KnownHostsPath)) {
        if (-not (Test-Path -LiteralPath $path)) { throw "Missing SSH file: $path" }
    }
    return @('-o', 'MACs=hmac-sha2-256-etm@openssh.com', '-o', 'BatchMode=yes',
             '-o', 'ConnectTimeout=8', '-o', 'ConnectionAttempts=1',
             '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2',
             '-o', 'StrictHostKeyChecking=yes', '-o', "UserKnownHostsFile=$KnownHostsPath",
             '-o', 'IdentitiesOnly=yes', '-i', $KeyPath)
}
