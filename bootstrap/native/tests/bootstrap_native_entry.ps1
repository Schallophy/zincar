$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'Requires native Windows x64'
}
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-entry-test-' + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $work 'checkout'
[void][IO.Directory]::CreateDirectory((Join-Path $checkout 'tools'))
[void][IO.Directory]::CreateDirectory((Join-Path $checkout 'bootstrap'))
[void][IO.Directory]::CreateDirectory((Join-Path $checkout '.build'))
function Check-Rejected([string]$Expected) {
    $log = Join-Path $work 'rejected.log'
    $process = Start-Process -FilePath (Get-Process -Id $PID).Path -ArgumentList @('-NoProfile', '-File', ('"' + (Join-Path $checkout 'tools/bootstrap.ps1') + '"'), '-Cold') -RedirectStandardOutput $log -RedirectStandardError (Join-Path $work 'rejected-error.log') -Wait -PassThru
    if ($process.ExitCode -eq 0) { throw "Expected rejected input: $Expected" }
    $text = (Get-Content -LiteralPath $log -Raw) + (Get-Content -LiteralPath (Join-Path $work 'rejected-error.log') -Raw)
    if (-not $text.Contains($Expected)) { throw "Unexpected failure: $text" }
}
try {
    foreach ($dir in @('compiler','lib','rt','examples')) {
        Copy-Item -Recurse -LiteralPath (Join-Path $root $dir) -Destination $checkout
    }
    Copy-Item -Recurse -LiteralPath (Join-Path $root 'bootstrap/native') -Destination (Join-Path $checkout 'bootstrap')
    foreach ($name in @('bootstrap.sh','bootstrap.ps1')) {
        Copy-Item -LiteralPath (Join-Path $root "tools/$name") -Destination (Join-Path $checkout 'tools')
    }
    $marker = Join-Path $checkout '.build/zincar1.exe'
    [IO.File]::WriteAllText($marker, 'cached tool must not be consumed or changed')
    $bad = Join-Path $checkout 'compiler/invalid.zcr'
    [IO.File]::WriteAllBytes($bad, [byte[]]@(0,1))
    Check-Rejected 'Expected UTF-8 text'
    Remove-Item -LiteralPath $bad
    $bad = Join-Path $checkout 'compiler/invalid.modules'
    [IO.File]::WriteAllText($bad, '/absolute-source.zcr')
    Check-Rejected 'Module not in staged sources'
    Remove-Item -LiteralPath $bad
    $verified = Join-Path $work 'verified'
    & (Join-Path $checkout 'tools/bootstrap.ps1') -Toolchain $verified
    if ([IO.File]::ReadAllText($marker) -cne 'cached tool must not be consumed or changed' -or
        @(Get-ChildItem -LiteralPath (Join-Path $checkout '.build') -Force).Count -ne 1) {
        throw 'Source bootstrap modified the existing cache'
    }
    $expectedNames = @('zincar1.exe','zincar-as.exe','SOURCE_SHA256SUMS')
    $seenNames = @()
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $verified 'SHA256SUMS'))) {
        if ($line -notmatch '^([0-9a-f]{64})  (zincar1\.exe|zincar-as\.exe|SOURCE_SHA256SUMS)$') { throw 'Invalid checksum manifest' }
        $name = $Matches[2]
        $hash = $Matches[1]
        if ($name -cin $seenNames) { throw 'Repeated checksum manifest entry' }
        $seenNames += $name
        if ((Get-FileHash -LiteralPath (Join-Path $verified $name)).Hash.ToLowerInvariant() -cne $hash) {
            throw 'Export checksum mismatch'
        }
    }
    if ($seenNames.Count -ne $expectedNames.Count -or
        @($expectedNames | Where-Object { $_ -cnotin $seenNames }).Count -ne 0) {
        throw 'Incomplete checksum manifest'
    }
    $sourceManifest = Join-Path $verified 'SOURCE_SHA256SUMS'
    if (-not (Test-Path -LiteralPath $sourceManifest -PathType Leaf)) { throw 'Missing staged source manifest' }
    $sourceLines = [IO.File]::ReadAllLines($sourceManifest)
    if (-not ($sourceLines -cmatch '  compiler/main\.zcr$') -or
        -not ($sourceLines -cmatch '  tools/bootstrap\.sh$') -or
        -not ($sourceLines -cmatch '  tools/bootstrap\.ps1$') -or ($sourceLines -cmatch '  \.build/')) {
        throw 'Incorrect staged source manifest'
    }
    $checksumBefore = (Get-FileHash -LiteralPath (Join-Path $verified 'SHA256SUMS')).Hash
    try {
        & (Join-Path $checkout 'tools/bootstrap.ps1') -Toolchain $verified
        throw 'Expected existing output rejection'
    }
    catch {
        if (-not $_.Exception.Message.Contains('Output already exists.')) { throw }
    }
    if ((Get-FileHash -LiteralPath (Join-Path $verified 'SHA256SUMS')).Hash -cne $checksumBefore) {
        throw 'Existing export was modified'
    }
    $cas = Join-Path $work 'fib.cas'
    $exe = Join-Path $work 'fib.exe'
    $compiler = Start-Process -FilePath (Join-Path $verified 'zincar1.exe') -WorkingDirectory $checkout -ArgumentList @('examples/fib.zcr','--target=windows-x86_64') -RedirectStandardOutput $cas -Wait -PassThru
    if ($compiler.ExitCode -ne 0) { throw 'Exported compiler failed' }
    $assembler = Start-Process -FilePath (Join-Path $verified 'zincar-as.exe') -WorkingDirectory $checkout -ArgumentList @(('"' + $cas + '"'),'--target=windows-x86_64') -RedirectStandardOutput $exe -Wait -PassThru
    if ($assembler.ExitCode -ne 0) { throw 'Exported assembler failed' }
    $program = Start-Process -FilePath $exe -Wait -PassThru
    if ($program.ExitCode -ne 55) { throw 'Exported toolchain produced incorrect program' }
    if ($env:ZINCAR_ENTRY_EXPECTED_MANIFEST) {
        $expected = (Get-FileHash -LiteralPath $env:ZINCAR_ENTRY_EXPECTED_MANIFEST).Hash
        if ((Get-FileHash -LiteralPath $sourceManifest).Hash -cne $expected) {
            throw 'Native source manifest differs from independent Linux input inventory'
        }
        Write-Output 'PASS: native source manifest matches independent Linux input inventory'
    }
    Write-Output 'PASS: Windows text-only entry and actual exported compiler'
}
finally { Remove-Item -Recurse -Force -LiteralPath $work }
