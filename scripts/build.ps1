[CmdletBinding()]
param(
    [string]$SdpPath = (Join-Path $env:USERPROFILE 'qnx800'),
    [string]$CMakePath = (Join-Path $env:USERPROFILE 'QNXProjects\tools\cmake-4.4.5-windows-x86_64\bin\cmake.exe'),
    [string]$NinjaPath = (Join-Path $env:USERPROFILE 'QNXProjects\tools\ninja-1.13.2\ninja.exe'),
    [switch]$IncludeTestFixtures,
    # x86_64: the VMware/QEMU targets the run scripts deploy to. aarch64le: Raspberry Pi 4/5 (build only).
    [ValidateSet('x86_64','aarch64le')][string]$Architecture = 'x86_64',
    [switch]$DiagnosticTrace
)
. "$PSScriptRoot\common.ps1"
foreach ($nativePath in @($ProjectRoot, [IO.Path]::GetFullPath($SdpPath))) {
    if ($nativePath -match '\s') {
        throw "QNX Windows builds require paths without whitespace. Use a source/SDK path such as C:\Work\FaultLab or C:\QNX800. Unsupported path: $nativePath"
    }
}
foreach ($path in @($CMakePath, $NinjaPath)) {
    if (-not (Test-Path -LiteralPath $path)) { throw "Build tool missing: $path" }
}
Import-QnxEnvironment $SdpPath
$buildDirectory = Join-Path $ProjectRoot "build\qnx-$Architecture"
if ($DiagnosticTrace) { $buildDirectory = Join-Path $ProjectRoot "build\qnx-$Architecture-trace" }
$traceOption = if ($DiagnosticTrace) { 'ON' } else { 'OFF' }
& $CMakePath -S $ProjectRoot -B $buildDirectory -G Ninja `
    "-DCMAKE_MAKE_PROGRAM=$NinjaPath" `
    "-DCMAKE_TOOLCHAIN_FILE=$ProjectRoot\cmake\qnx-$Architecture.cmake" `
    '-DCMAKE_BUILD_TYPE=Debug' "-DFAULTLAB_DIAGNOSTIC_TRACE=$traceOption"
if ($LASTEXITCODE -ne 0) { throw 'CMake configuration failed' }
& $CMakePath --build $buildDirectory --parallel 2
if ($LASTEXITCODE -ne 0) { throw 'QNX build failed' }
if ($IncludeTestFixtures) {
    & $CMakePath --build $buildDirectory --target faultlab_temperature_boundary_bug --parallel 2
    if ($LASTEXITCODE -ne 0) { throw 'QNX negative test fixture build failed' }
}
