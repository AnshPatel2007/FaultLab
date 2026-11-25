. "$PSScriptRoot\..\scripts\common.ps1"
$checks = 0
foreach ($case in @(
    @{Bytes=22000; Files='128'; Pass=$true},
    @{Bytes=8192; Files='32'; Pass=$true},
    @{Bytes=8191; Files='128'; Pass=$false},
    @{Bytes=22000; Files='0'; Pass=$false},
    @{Bytes=22000; Files='31'; Pass=$false},
    @{Bytes=22000; Files='unknown'; Pass=$false}
)) {
    $output = "/dev/hd0t179 62592 40000 $($case.Bytes) 64% /data/`n Files : 3072 total $($case.Files) avail`n"
    $accepted = $true
    try { Assert-QnxStorageOutput $output } catch { $accepted = $false }
    if ($accepted -ne $case.Pass) { throw "Unexpected storage decision for $output" }
    $checks++
}
foreach ($output in @('', '/dev/hd0 62592 40000 22000 64% /data/', "/dev/hd0 62592 40000 22000 64% /other/`nFiles : 3072 total 128 avail")) {
    $accepted = $true
    try { Assert-QnxStorageOutput $output } catch { $accepted = $false }
    if ($accepted) { throw 'Unverified storage was accepted.' }
    $checks++
}
Write-Host "PASS: $checks deployment storage checks."
