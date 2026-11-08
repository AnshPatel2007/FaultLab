[CmdletBinding()]
param()
. "$PSScriptRoot\..\scripts\common.ps1"
$directory = Join-Path $ProjectRoot ('artifacts\live-status-publication-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssfffZ'))
New-Item -ItemType Directory -Path $directory | Out-Null
$destination = Join-Path $directory 'live-status.json'
$first = '{"state":"RUNNING","sample":1}'
$next = '{"state":"RUNNING","sample":2}'
if (-not (Publish-LiveStatus $directory @($first))) { throw 'Initial publication failed' }
if (-not (Publish-LiveStatus $directory @($next))) { throw 'Replacement publication failed' }
if ((Get-Content -Raw -LiteralPath $destination | ConvertFrom-Json).sample -ne 2) { throw 'Replacement content differs' }
$reader = [IO.File]::Open($destination, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
try {
    $elapsed = [Diagnostics.Stopwatch]::StartNew()
    $published = Publish-LiveStatus $directory @('{"state":"COMPLETE","sample":3}')
    $elapsed.Stop()
    if ($published -or $elapsed.Elapsed.TotalSeconds -gt 3) { throw 'Locked publication was not bounded/refused' }
    if ((Get-Content -Raw -LiteralPath $destination | ConvertFrom-Json).sample -ne 2) { throw 'Locked preview was corrupted' }
} finally { $reader.Dispose() }
if (-not (Publish-LiveStatus $directory @('{"state":"COMPLETE","sample":3}'))) { throw 'Publication did not recover after reader release' }
if ((Get-Content -Raw -LiteralPath $destination | ConvertFrom-Json).sample -ne 3) { throw 'Recovered preview content differs' }
$temporary = Join-Path $directory 'live-status.tmp'
[IO.File]::WriteAllText($temporary, 'held')
$writer = [IO.File]::Open($temporary, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::None)
try {
    if (Publish-LiveStatus $directory @('{"state":"COMPLETE","sample":4}')) { throw 'Locked temporary file unexpectedly published' }
    if ((Get-Content -Raw -LiteralPath $destination | ConvertFrom-Json).sample -ne 3) { throw 'Temporary contention changed published preview' }
} finally { $writer.Dispose() }
[ordered]@{state='PASS'; checks=@('initial publication','complete replacement','bounded reader contention preserves preview','recovery after reader release','temporary-file contention preserves preview'); locked_seconds=$elapsed.Elapsed.TotalSeconds} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $directory 'report.json') -Encoding UTF8
Write-Output "PASS: five live-status publication checks; $directory"
