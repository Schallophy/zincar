# Run from the exact source-installed Windows checkout. No tool/kit fallback.
$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$cache = Join-Path $root '.build/windows-x86_64'
$current = (Get-Content -LiteralPath (Join-Path $cache 'current') -Raw).Trim()
if ($current -cnotmatch '^[a-f0-9]{64}$') { throw 'Invalid Windows generation pointer' }
$generation = Join-Path $cache $current
foreach ($name in 'zincar1.exe', 'zincar-as.exe', 'zincar-jit.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $generation $name) -PathType Leaf)) {
        throw "Incomplete native Windows installation: $name"
    }
}
if ($env:GITHUB_SHA) {
    $actual = git rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $actual -cne $env:GITHUB_SHA) { throw 'Unexpected checkout SHA' }
}
$launcher = Join-Path $root 'bin/zincar.cmd'
$work = Join-Path $env:RUNNER_TEMP ("zincar-f128-ci-" + [Guid]::NewGuid().ToString('N'))
New-Item -Path $work -ItemType Directory | Out-Null
$nativeCount = 0
$jitCount = 0
try {
    foreach ($line in (Get-Content -LiteralPath 'tests/binary128-installed.cases')) {
        if ($line -cnotmatch '^(native|both) ([a-z0-9-]+)$') { throw "Invalid binary128 case: $line" }
        $mode = $Matches[1]
        $case = $Matches[2]
        $source = "experiments/binary128/$case.zcr"
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing $source" }
        $output = Join-Path $work "$case.exe"
        Write-Host "binary128 windows-x86_64 native --safe --opt: $case"
        & $launcher build $source --safe --opt -o $output
        if ($LASTEXITCODE -ne 0) { throw "Build failed: $case (exit $LASTEXITCODE)" }
        & $output
        if ($LASTEXITCODE -ne 0) { throw "Native test failed: $case (exit $LASTEXITCODE)" }
        $nativeCount++
        if ($mode -eq 'both') {
            Write-Host "binary128 windows-x86_64 JIT --safe: $case"
            & $launcher run $source --safe
            if ($LASTEXITCODE -ne 0) { throw "JIT --safe failed: $case (exit $LASTEXITCODE)" }
            Write-Host "binary128 windows-x86_64 JIT --safe --opt: $case"
            & $launcher run $source --safe --opt
            if ($LASTEXITCODE -ne 0) { throw "JIT --safe --opt failed: $case (exit $LASTEXITCODE)" }
            $jitCount += 2
        }
    }
    if ($nativeCount -eq 0 -or $jitCount -eq 0) { throw 'Missing native or JIT cases' }
    Write-Host "BINARY128 INSTALLED PASS windows-x86_64: $nativeCount native + $jitCount JIT"
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
