param([Parameter(Mandatory=$true)][string]$OutputDirectory, [string]$InputManifest = '')
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'Requires a native Windows x64 host and process'
}
$dest = [IO.Path]::GetFullPath($OutputDirectory)
$parent = [IO.Path]::GetDirectoryName($dest)
if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
    throw 'The output parent directory must exist.'
}
if (Test-Path -LiteralPath $dest) { throw 'Output directory already exists.' }
$stage = Join-Path $parent ('.zincar-native-' + [Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($stage)
$clock = [Diagnostics.Stopwatch]::StartNew()
try {
    Write-Output 'Zincar source bootstrap'
    Write-Output '  Building and verifying the native toolchain...'
    & (Join-Path $PSScriptRoot 'tests/replay_seed0_windows_x64.ps1') -ExportDirectory $stage
    $names = @('zincar1.exe','zincar-as.exe')
    if ($InputManifest -ne '') {
        Copy-Item -LiteralPath $InputManifest -Destination (Join-Path $stage 'SOURCE_SHA256SUMS')
        $names += 'SOURCE_SHA256SUMS'
    }
    $lines = foreach ($name in $names) {
        $file = Join-Path $stage $name
        if ((Get-Item -LiteralPath $file).Length -le 0) { throw "Missing verified $name" }
        "$((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant())  $name"
    }
    [IO.File]::WriteAllText((Join-Path $stage 'SHA256SUMS'), ($lines -join "`n") + "`n")
    # Windows refuses to move a directory onto a pre-existing destination.
    [IO.Directory]::Move($stage, $dest)
    Write-Output "  Verified compiler and assembler: $dest"
    Write-Output "  Completed in $([Math]::Round($clock.Elapsed.TotalSeconds,2))s"
}
finally {
    if (Test-Path -LiteralPath $stage) { Remove-Item -Recurse -Force -LiteralPath $stage }
}
