[CmdletBinding()]
param(
    [string]$TargetAddress = '192.168.209.128',
    [ValidateRange(1024,65535)][int]$Port = 8765,
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$PythonPath = (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe')
)
. "$PSScriptRoot\..\scripts\common.ps1"
Import-QnxEnvironment $SdpPath
$outputDirectory = Join-Path $ProjectRoot 'build\test-fixtures'
New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
$libraryPath = Join-Path $outputDirectory 'libfaultlab_test_lowspace.so'
& (Join-Path $env:QNX_HOST 'usr\bin\qcc.exe') -Vgcc_ntox86_64 -Wall -Wextra -Werror -fPIC -shared `
    (Join-Path $PSScriptRoot 'lowspace_inject.c') -o $libraryPath
if ($LASTEXITCODE -ne 0) { throw 'Test injection library build failed' }
& $PythonPath (Join-Path $PSScriptRoot 'target-boundaries.py') --library $libraryPath --target $TargetAddress --port $Port
if ($LASTEXITCODE -ne 0) { throw 'Boundary verification failed; inspect its artifacts/boundaries-* report.' }
