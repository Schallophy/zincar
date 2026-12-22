param([switch]$Cold, [switch]$Audit, [string]$Toolchain = '', [switch]$VerboseOutput, [string]$VerifySources = '')
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'This host does not have a native source bootstrap.'
}
if (([int]$Cold.IsPresent + [int]$Audit.IsPresent + [int]($Toolchain -ne '') + [int]($VerifySources -ne '')) -gt 1) {
    throw 'Choose one of -Cold, -Audit, -Toolchain NEW_DIRECTORY or -VerifySources MANIFEST.'
}
$dest = if ($Toolchain -ne '') { [IO.Path]::GetFullPath($Toolchain) } else { '' }
if ($dest -ne '' -and (Test-Path -LiteralPath $dest)) { throw 'Output already exists.' }
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-cold-' + [Guid]::NewGuid().ToString('N'))
$staged = Join-Path $work 'source'
[void][IO.Directory]::CreateDirectory($staged)
$clock = [Diagnostics.Stopwatch]::StartNew()
$utf8 = [Text.UTF8Encoding]::new($false, $true)
function Copy-TextFile($file) {
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular source file: $($file.FullName)"
    }
    $rel = [IO.Path]::GetRelativePath($root, $file.FullName)
    $bytes = [IO.File]::ReadAllBytes($file.FullName)
    if ([Array]::IndexOf($bytes, [byte]0) -ge 0) { throw "Expected UTF-8 text: $rel" }
    try { [void]$utf8.GetString($bytes) }
    catch { throw "Expected UTF-8 text: $rel" }
    $target = Join-Path $staged $rel
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
    [IO.File]::WriteAllBytes($target, $bytes)
}
function Copy-TextTree([string]$Relative, [string[]]$Extensions) {
    $dir = Join-Path $root $Relative
    $item = Get-Item -LiteralPath $dir -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a source directory: $Relative"
    }
    $count = 0
    $items = Get-ChildItem -LiteralPath $dir -Recurse -Force
    foreach ($file in $items) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Source trees must not contain redirected entries: $($file.FullName)"
        }
        if ($file.PSIsContainer -or $file.Extension -notin $Extensions) { continue }
        Copy-TextFile $file
        $count++
    }
    $count
}
try {
    Write-Output 'Zincar native bootstrap (windows-x86_64)'
    Write-Output '  Checking and staging text sources...'
    foreach ($parent in @('bootstrap','tools')) {
        $item = Get-Item -LiteralPath (Join-Path $root $parent) -Force
        if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a normal $parent directory."
        }
    }
    $count = 0
    foreach ($dir in @('compiler','lib','rt','examples')) {
        $count += Copy-TextTree $dir @('.zcr','.modules')
    }
    $count += Copy-TextTree 'bootstrap/native' @('.zcr','.modules','.hex','.hex0','.hex1','.s','.as1','.sh','.ps1','.md')
    # Record both orchestrators as source inputs on every native host.
    foreach ($name in @('tools/bootstrap.sh', 'tools/bootstrap.ps1')) {
        Copy-TextFile (Get-Item -LiteralPath (Join-Path $root $name) -Force)
        $count++
    }
    foreach ($manifest in Get-ChildItem -LiteralPath $staged -Recurse -Filter '*.modules' -File) {
        foreach ($line in [IO.File]::ReadAllLines($manifest.FullName)) {
            $module = $line.Trim()
            if ($module -eq '') { continue }
            if ($module -match '^/|(^|/)\.\.(/|$)|[:\\]' -or -not $module.EndsWith('.zcr') -or
                -not (Test-Path -LiteralPath (Join-Path $staged $module) -PathType Leaf)) {
                throw "Module not in staged sources: $module"
            }
        }
    }
    Write-Output "  Staged $count text inputs; no cached tools."
    $paths = [string[]]@(Get-ChildItem -LiteralPath $staged -Recurse -File | ForEach-Object {
        [IO.Path]::GetRelativePath($staged, $_.FullName).Replace('\','/')
    })
    [Array]::Sort($paths, [StringComparer]::Ordinal)
    $sourceManifest = Join-Path $work 'SOURCE_SHA256SUMS'
    $sourceLines = foreach ($path in $paths) {
        "$((Get-FileHash -LiteralPath (Join-Path $staged $path) -Algorithm SHA256).Hash.ToLowerInvariant())  $path"
    }
    [IO.File]::WriteAllText($sourceManifest, ($sourceLines -join "`n") + "`n", $utf8)
    if ($VerifySources -ne '') {
        # The generated inventory and every source digest must match the
        # candidate byte for byte. This mode never runs a compiler.
        $candidate = Get-Item -LiteralPath ([IO.Path]::GetFullPath($VerifySources)) -Force
        if ($candidate.PSIsContainer -or ($candidate.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Expected a regular source manifest.'
        }
        if ($candidate.Length -ne (Get-Item -LiteralPath $sourceManifest).Length -or
            (Get-FileHash -LiteralPath $candidate.FullName -Algorithm SHA256).Hash -ne
            (Get-FileHash -LiteralPath $sourceManifest -Algorithm SHA256).Hash) {
            throw 'Source manifest does not match the exact checkout.'
        }
        Write-Output 'Verified exact source inventory and content.'
        return
    }
    if ($VerboseOutput) {
        Write-Output "  Staged source manifest fingerprint: $((Get-FileHash -LiteralPath $sourceManifest).Hash.ToLowerInvariant())"
    }
    $native = Join-Path $staged 'bootstrap/native'
    $log = Join-Path $work 'build.log'
    try {
        if ($Audit) {
            Write-Output '  Replaying two independent cold roots...'
            & (Join-Path $native 'tests/replay_seed0_windows_x64.ps1') *> $log
        } else {
            Write-Output '  Rebuilding and checking the native compiler and assembler...'
            if ($dest -eq '') { $dest = Join-Path $work 'verified' }
            & (Join-Path $native 'build-native.ps1') -OutputDirectory $dest -InputManifest $sourceManifest *> $log
        }
    }
    catch {
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log | Write-Output }
        throw
    }
    if ($VerboseOutput) { Get-Content -LiteralPath $log | Write-Output }
    if ($Toolchain -ne '') { Write-Output "  Verified tools: $dest" }
    else { Write-Output '  Compiler and assembler fixed points verified; no tools installed.' }
    Write-Output "  Finished in $([Math]::Round($clock.Elapsed.TotalSeconds,2))s."
}
finally {
    Remove-Item -Recurse -Force -LiteralPath $work
}
