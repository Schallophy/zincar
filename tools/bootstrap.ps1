param([switch]$Cold, [switch]$Audit, [switch]$Install, [string]$Toolchain = '', [switch]$VerboseOutput, [string]$VerifySources = '', [switch]$ManifestOnly, [string]$LocalToolchain = '', [switch]$NoCache)
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'This host does not have a native source bootstrap.'
}
if (([int]$Cold.IsPresent + [int]$Audit.IsPresent + [int]$Install.IsPresent + [int]($Toolchain -ne '') + [int]($LocalToolchain -ne '') + [int]($VerifySources -ne '') + [int]$ManifestOnly.IsPresent) -gt 1) {
    throw 'Choose one of -Cold, -Audit, -Install, -Toolchain NEW_DIRECTORY, -LocalToolchain NEW_DIRECTORY, -VerifySources MANIFEST or -ManifestOnly.'
}
if ($NoCache -and ($Audit -or $Install -or $Toolchain -ne '' -or $LocalToolchain -ne '' -or $VerifySources -ne '' -or $ManifestOnly)) {
    throw '-NoCache applies only to cold verification.'
}
$dest = if ($Toolchain -ne '') { [IO.Path]::GetFullPath($Toolchain) } elseif ($LocalToolchain -ne '') { [IO.Path]::GetFullPath($LocalToolchain) } else { '' }
if ($dest -ne '' -and (Test-Path -LiteralPath $dest)) { throw 'Output already exists.' }
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-cold-' + [Guid]::NewGuid().ToString('N'))
$staged = Join-Path $work 'source'
[void][IO.Directory]::CreateDirectory($staged)
$clock = [Diagnostics.Stopwatch]::StartNew()
$utf8 = [Text.UTF8Encoding]::new($false, $true)
# Local exports are installation conveniences, not independent cold evidence.
$exportNames = @('zincar1.exe','zincar-as.exe','SOURCE_SHA256SUMS','SHA256SUMS')
function Test-ZincarLocalExport([string]$Directory, [string]$Manifest) {
    try {
        $dir = Get-Item -LiteralPath $Directory -Force -ErrorAction Stop
        if (-not $dir.PSIsContainer -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
        foreach ($name in $exportNames) {
            $file = Get-Item -LiteralPath (Join-Path $Directory $name) -Force -ErrorAction Stop
            if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
        }
        if ((Get-FileHash -LiteralPath (Join-Path $Directory 'SOURCE_SHA256SUMS')).Hash -ne
            (Get-FileHash -LiteralPath $Manifest).Hash) { return $false }
        $rows = foreach ($name in $exportNames[0..2]) {
            "$((Get-FileHash -LiteralPath (Join-Path $Directory $name)).Hash.ToLowerInvariant())  $name"
        }
        return [IO.File]::ReadAllText((Join-Path $Directory 'SHA256SUMS'), $utf8) -ceq (($rows -join "`n") + "`n")
    } catch { return $false }
}
function Get-ZincarCacheBase([bool]$Create) {
    try {
        $directory = $root
        foreach ($component in @('.build','cold-export')) {
            $directory = Join-Path $directory $component
            if (-not (Test-Path -LiteralPath $directory)) {
                if (-not $Create) { return $null }
                [void][IO.Directory]::CreateDirectory($directory)
            }
            $item = Get-Item -LiteralPath $directory -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $null }
        }
        return $directory
    } catch { return $null }
}
function Copy-ZincarLocalExport([string]$Source, [string]$Output, [string]$Manifest) {
    $created = $false
    $success = $false
    try {
        if (-not (Test-ZincarLocalExport $Source $Manifest) -or (Test-Path -LiteralPath $Output)) { return $false }
        [void][IO.Directory]::CreateDirectory($Output)
        $created = $true
        foreach ($name in $exportNames) {
            $file = Get-Item -LiteralPath (Join-Path $Source $name) -Force
            if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
            [IO.File]::Copy($file.FullName, (Join-Path $Output $name))
        }
        $success = Test-ZincarLocalExport $Output $Manifest
        return $success
    } catch { return $false }
    finally {
        if ($created -and -not $success) {
            foreach ($name in $exportNames) {
                $file = Join-Path $Output $name
                if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
            }
            try { [IO.Directory]::Delete($Output) } catch { }
        }
    }
}
function Save-ZincarLocalExport([string]$Source, [string]$Manifest) {
    try {
        $base = Get-ZincarCacheBase $true
        if (-not $base) { return $false }
        $cache = Join-Path $base 'windows-x86_64'
        if ((Test-ZincarLocalExport $cache $Manifest) -and
            (Get-FileHash -LiteralPath (Join-Path $Source 'SHA256SUMS')).Hash -eq
            (Get-FileHash -LiteralPath (Join-Path $cache 'SHA256SUMS')).Hash) { return $true }
        if (Test-Path -LiteralPath $cache) {
            $item = Get-Item -LiteralPath $cache -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
            $children = @(Get-ChildItem -LiteralPath $cache -Force)
            foreach ($child in $children) {
                if ($child.PSIsContainer -or ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $child.Name -cnotin $exportNames) { return $false }
            }
            foreach ($child in $children) { Remove-Item -LiteralPath $child.FullName -Force }
            [IO.Directory]::Delete($cache)
        }
        return (Copy-ZincarLocalExport $Source $cache $Manifest)
    } catch { return $false }
}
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

function Get-ZincarEnvPath([string]$Name) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrWhiteSpace($value)) { return $null }
    return $value.TrimEnd([char[]]@([char]92, [char]47))
}

function Find-ZincarWindowsClang {
    if ($env:CLANG) {
        if (Test-Path -LiteralPath $env:CLANG -PathType Leaf) {
            return (Resolve-Path -LiteralPath $env:CLANG).Path
        }
        $command = Get-Command $env:CLANG -ErrorAction SilentlyContinue
        if ($command -and $command.Path) { return $command.Path }
        return $null
    }
    $command = Get-Command clang.exe -ErrorAction SilentlyContinue
    if (-not $command) { $command = Get-Command clang -ErrorAction SilentlyContinue }
    if ($command -and $command.Path) { return $command.Path }
    $candidates = @()
    foreach ($base in @($env:ProgramFiles, (Get-ZincarEnvPath 'ProgramFiles(x86)'))) {
        if ($base) { $candidates += Join-Path $base 'LLVM\bin\clang.exe' }
    }
    if ($env:LOCALAPPDATA) { $candidates += Join-Path $env:LOCALAPPDATA 'Programs\LLVM\bin\clang.exe' }
    foreach ($rootDir in @('C:\msys64', 'C:\msys32', 'C:\tools\msys64', 'C:\tools\msys32')) {
        foreach ($sub in @('usr\bin', 'clang64\bin', 'ucrt64\bin', 'mingw64\bin')) {
            $candidates += Join-Path $rootDir "$sub\clang.exe"
        }
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

function Find-ZincarWindowsLld([string]$Clang) {
    if ($env:LLD_LINK) {
        if (Test-Path -LiteralPath $env:LLD_LINK -PathType Leaf) {
            return (Resolve-Path -LiteralPath $env:LLD_LINK).Path
        }
        $command = Get-Command $env:LLD_LINK -ErrorAction SilentlyContinue
        if ($command -and $command.Path) { return $command.Path }
        return $null
    }
    if ($Clang) {
        $adjacent = Join-Path (Split-Path -Parent $Clang) 'lld-link.exe'
        if (Test-Path -LiteralPath $adjacent -PathType Leaf) {
            return (Resolve-Path -LiteralPath $adjacent).Path
        }
    }
    $command = Get-Command lld-link.exe -ErrorAction SilentlyContinue
    if (-not $command) { $command = Get-Command lld-link -ErrorAction SilentlyContinue }
    if ($command -and $command.Path) { return $command.Path }
    return $null
}

function Get-ZincarWindowsMsvc {
    $candidates = [System.Collections.Generic.List[string]]::new()
    $vcInstall = Get-ZincarEnvPath 'VCToolsInstallDir'
    if ($vcInstall) { $candidates.Add($vcInstall) }
    foreach ($base in @((Get-ZincarEnvPath 'VSINSTALLDIR'), (Get-ZincarEnvPath 'VCINSTALLDIR'))) {
        if (-not $base) { continue }
        foreach ($sub in @('VC\Tools\MSVC', 'Tools\MSVC')) {
            $rootDir = Join-Path $base $sub
            if (-not (Test-Path -LiteralPath $rootDir -PathType Container)) { continue }
            foreach ($dir in @(Get-ChildItem -LiteralPath $rootDir -Directory -ErrorAction SilentlyContinue)) {
                $candidates.Add($dir.FullName)
            }
        }
    }
    foreach ($base in @($env:ProgramFiles, (Get-ZincarEnvPath 'ProgramFiles(x86)'))) {
        if (-not $base) { continue }
        $vsRoot = Join-Path $base 'Microsoft Visual Studio'
        if (-not (Test-Path -LiteralPath $vsRoot -PathType Container)) { continue }
        foreach ($year in @(Get-ChildItem -LiteralPath $vsRoot -Directory -ErrorAction SilentlyContinue)) {
            foreach ($edition in @(Get-ChildItem -LiteralPath $year.FullName -Directory -ErrorAction SilentlyContinue)) {
                $msvcRoot = Join-Path $edition.FullName 'VC\Tools\MSVC'
                if (-not (Test-Path -LiteralPath $msvcRoot -PathType Container)) { continue }
                foreach ($dir in @(Get-ChildItem -LiteralPath $msvcRoot -Directory -ErrorAction SilentlyContinue)) {
                    $candidates.Add($dir.FullName)
                }
            }
        }
    }
    $best = $null
    $bestVersion = $null
    foreach ($candidate in $candidates) {
        $include = Join-Path $candidate 'include'
        $library = Join-Path $candidate 'lib\x64'
        if (-not (Test-Path -LiteralPath $include -PathType Container) -or
            -not (Test-Path -LiteralPath $library -PathType Container)) { continue }
        $version = [version]'0.0'
        try { $version = [version](Split-Path -Leaf $candidate) } catch { }
        if ($null -eq $best -or $version -gt $bestVersion) {
            $best = $candidate
            $bestVersion = $version
        }
    }
    if ($null -eq $best) { return $null }
    return [pscustomobject]@{
        Include = Join-Path $best 'include'
        Lib = Join-Path $best 'lib\x64'
    }
}

function Get-ZincarWindowsSdk {
    $roots = [System.Collections.Generic.List[string]]::new()
    foreach ($name in @('WindowsSdkDir', 'UniversalCRTSdkDir')) {
        $value = Get-ZincarEnvPath $name
        if ($value) { $roots.Add($value) }
    }
    foreach ($base in @($env:ProgramFiles, (Get-ZincarEnvPath 'ProgramFiles(x86)'))) {
        if (-not $base) { continue }
        foreach ($version in @('10', '11')) {
            $rootDir = Join-Path $base "Windows Kits\$version"
            if (Test-Path -LiteralPath $rootDir -PathType Container) { $roots.Add($rootDir) }
        }
    }
    $best = $null
    $bestVersion = $null
    $bestInclude = $null
    $bestLib = $null
    foreach ($rootDir in $roots) {
        $includeRoot = Join-Path $rootDir 'Include'
        $libRoot = Join-Path $rootDir 'Lib'
        if (-not (Test-Path -LiteralPath $includeRoot -PathType Container) -or
            -not (Test-Path -LiteralPath $libRoot -PathType Container)) { continue }
        foreach ($includeDir in @(Get-ChildItem -LiteralPath $includeRoot -Directory -ErrorAction SilentlyContinue)) {
            $versionName = $includeDir.Name
            $ucrt = Join-Path $includeDir.FullName 'ucrt'
            $um = Join-Path $includeDir.FullName 'um'
            $shared = Join-Path $includeDir.FullName 'shared'
            $libVersion = Join-Path $libRoot $versionName
            $ucrtLib = Join-Path $libVersion 'ucrt\x64'
            $umLib = Join-Path $libVersion 'um\x64'
            if (-not (Test-Path -LiteralPath $ucrt -PathType Container) -or
                -not (Test-Path -LiteralPath $um -PathType Container) -or
                -not (Test-Path -LiteralPath $shared -PathType Container) -or
                -not (Test-Path -LiteralPath $ucrtLib -PathType Container) -or
                -not (Test-Path -LiteralPath $umLib -PathType Container)) { continue }
            $version = [version]'0.0'
            try { $version = [version]$versionName } catch { }
            if ($null -eq $best -or $version -gt $bestVersion) {
                $best = $rootDir
                $bestVersion = $version
                $bestInclude = @($ucrt, $um, $shared)
                $bestLib = @($ucrtLib, $umLib)
            }
        }
    }
    if ($null -eq $bestInclude -or $null -eq $bestLib) { return $null }
    return [pscustomobject]@{
        Include = $bestInclude
        Lib = $bestLib
    }
}

function Get-ZincarWindowsToolEnvironment {
    $include = @()
    if ($env:INCLUDE) {
        foreach ($part in ($env:INCLUDE -split ';')) {
            if (-not [string]::IsNullOrWhiteSpace($part)) { $include += $part }
        }
    }
    $library = @()
    if ($env:LIB) {
        foreach ($part in ($env:LIB -split ';')) {
            if (-not [string]::IsNullOrWhiteSpace($part)) { $library += $part }
        }
    }
    $msvc = Get-ZincarWindowsMsvc
    $sdk = Get-ZincarWindowsSdk
    if ($include.Count -eq 0) {
        if ($msvc) { $include += $msvc.Include }
        if ($sdk) { $include += @($sdk.Include) }
    }
    if ($library.Count -eq 0) {
        if ($msvc) { $library += $msvc.Lib }
        if ($sdk) { $library += @($sdk.Lib) }
    }
    if ($include.Count -eq 0 -or $library.Count -eq 0) {
        throw 'Windows x64 installation requires the Windows SDK and MSVC include/library paths (INCLUDE/LIB); install Visual Studio Build Tools with the C++ workload or set INCLUDE/LIB explicitly.'
    }
    return [pscustomobject]@{
        Include = ($include -join ';')
        Lib = ($library -join ';')
    }
}

function Get-ZincarWindowsPrerequisites {
    $clang = Find-ZincarWindowsClang
    if ($null -eq $clang) {
        throw 'Windows x64 installation requires Clang and Windows SDK support: clang.exe was not found on PATH, in standard LLVM locations, MSYS2, or CLANG.'
    }
    $lld = Find-ZincarWindowsLld $clang
    if ($null -eq $lld) {
        throw 'Windows x64 installation requires lld-link.exe beside Clang, on PATH, in standard LLVM locations, MSYS2, or LLD_LINK.'
    }
    $environment = Get-ZincarWindowsToolEnvironment
    return [pscustomobject]@{
        Clang = $clang
        Lld = $lld
        Include = $environment.Include
        Lib = $environment.Lib
    }
}

function ConvertTo-ZincarSlashPath([string]$Path) {
    return [IO.Path]::GetFullPath($Path).Replace([char]92, [char]47)
}

function Get-ZincarWindowsToolKey([string[]]$Paths) {
    $hashAlgorithm = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.MemoryStream]::new()
    try {
        foreach ($path in $Paths) {
            $digest = $hashAlgorithm.ComputeHash([IO.File]::ReadAllBytes($path))
            $stream.Write($digest, 0, $digest.Length)
        }
        $digest = $hashAlgorithm.ComputeHash($stream.ToArray())
        return ([BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant())
    }
    finally {
        $stream.Dispose()
        $hashAlgorithm.Dispose()
    }
}

function Install-ZincarWindowsTools([string]$Verified, [string]$Work, $Tools) {
    $runnerSource = Join-Path $root 'tools\jit_windows.c'
    $sourceItem = Get-Item -LiteralPath $runnerSource -Force
    if ($sourceItem.PSIsContainer -or ($sourceItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Expected a regular source file: tools/jit_windows.c'
    }
    $jitDir = Join-Path $Work 'jit'
    $tmpDir = Join-Path $jitDir 'tmp'
    [void][IO.Directory]::CreateDirectory($tmpDir)
    $objectFile = Join-Path $jitDir 'jit_windows.obj'
    $runnerFile = Join-Path $jitDir 'zincar-jit.exe'
    $oldInclude = $env:INCLUDE
    $oldLib = $env:LIB
    $oldTmp = $env:TMP
    $oldTemp = $env:TEMP
    try {
        $env:INCLUDE = $Tools.Include
        $env:LIB = $Tools.Lib
        $env:TMP = $tmpDir
        $env:TEMP = $tmpDir
        & $Tools.Clang --target=x86_64-pc-windows-msvc -O2 -Wall -Wextra -Werror -c (ConvertTo-ZincarSlashPath $runnerSource) -o (ConvertTo-ZincarSlashPath $objectFile)
        if ($LASTEXITCODE -ne 0) {
            throw "Windows JIT compilation failed with Clang at $($Tools.Clang); check Clang and the Windows SDK headers in INCLUDE."
        }
        & $Tools.Lld /entry:wmainCRTStartup /subsystem:console /Brepro /defaultlib:libcmt /defaultlib:oldnames ("/out:" + (ConvertTo-ZincarSlashPath $runnerFile)) (ConvertTo-ZincarSlashPath $objectFile)
        if ($LASTEXITCODE -ne 0) {
            throw "Windows JIT link failed with lld-link at $($Tools.Lld); check the MSVC and Windows SDK libraries in LIB."
        }
    }
    finally {
        if ($null -eq $oldInclude) { Remove-Item Env:INCLUDE -ErrorAction SilentlyContinue } else { $env:INCLUDE = $oldInclude }
        if ($null -eq $oldLib) { Remove-Item Env:LIB -ErrorAction SilentlyContinue } else { $env:LIB = $oldLib }
        if ($null -eq $oldTmp) { Remove-Item Env:TMP -ErrorAction SilentlyContinue } else { $env:TMP = $oldTmp }
        if ($null -eq $oldTemp) { Remove-Item Env:TEMP -ErrorAction SilentlyContinue } else { $env:TEMP = $oldTemp }
    }

    $toolNames = @('zincar1.exe', 'zincar-as.exe', 'zincar-jit.exe')
    $toolPaths = @((Join-Path $Verified 'zincar1.exe'), (Join-Path $Verified 'zincar-as.exe'), $runnerFile)
    $payload = [System.Collections.Generic.List[byte[]]]::new()
    for ($index = 0; $index -lt $toolPaths.Count; $index++) {
        $item = Get-Item -LiteralPath $toolPaths[$index] -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a regular installed tool: $($toolNames[$index])"
        }
        $bytes = [IO.File]::ReadAllBytes($item.FullName)
        if ($bytes.Length -eq 0) { throw "Empty Windows tool: $($toolNames[$index])" }
        $payload.Add($bytes)
    }
    $key = Get-ZincarWindowsToolKey $toolPaths
    $cache = Join-Path $root '.build\windows-x86_64'
    if (Test-Path -LiteralPath $cache) {
        $cacheItem = Get-Item -LiteralPath $cache -Force
        if (-not $cacheItem.PSIsContainer -or ($cacheItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Expected a local Windows cache directory.'
        }
    }
    else {
        [void][IO.Directory]::CreateDirectory($cache)
    }
    $release = Join-Path $cache $key
    if (Test-Path -LiteralPath $release) {
        $releaseItem = Get-Item -LiteralPath $release -Force
        if (-not $releaseItem.PSIsContainer -or ($releaseItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "damaged Windows tool cache: $release"
        }
        for ($index = 0; $index -lt $toolNames.Count; $index++) {
            $existing = Join-Path $release $toolNames[$index]
            if (-not (Test-Path -LiteralPath $existing -PathType Leaf)) { throw "damaged Windows tool cache: $existing" }
            if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($existing)) -cne [Convert]::ToBase64String($payload[$index])) {
                throw "damaged Windows tool cache: $existing"
            }
        }
    }
    else {
        $stage = Join-Path $cache ('.install-' + [Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($stage)
        try {
            for ($index = 0; $index -lt $toolNames.Count; $index++) {
                [IO.File]::WriteAllBytes((Join-Path $stage $toolNames[$index]), $payload[$index])
            }
            try {
                [IO.Directory]::Move($stage, $release)
            }
            catch {
                if (-not (Test-Path -LiteralPath $release -PathType Container)) { throw }
            }
        }
        finally {
            if (Test-Path -LiteralPath $stage) { Remove-Item -Recurse -Force -LiteralPath $stage }
        }
        for ($index = 0; $index -lt $toolNames.Count; $index++) {
            $existing = Join-Path $release $toolNames[$index]
            if (-not (Test-Path -LiteralPath $existing -PathType Leaf)) { throw "damaged Windows tool cache: $existing" }
            if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($existing)) -cne [Convert]::ToBase64String($payload[$index])) {
                throw "damaged Windows tool cache: $existing"
            }
        }
    }
    $current = Join-Path $cache 'current'
    $marker = Join-Path $cache ('.current-' + [Guid]::NewGuid().ToString('N'))
    [IO.File]::WriteAllText($marker, $key + "`r`n", [Text.Encoding]::ASCII)
    try {
        if (Test-Path -LiteralPath $current -PathType Leaf) {
            [IO.File]::Move($marker, $current, $true)
        }
        else {
            [IO.File]::Move($marker, $current)
        }
    }
    finally {
        if (Test-Path -LiteralPath $marker) { Remove-Item -Force -LiteralPath $marker }
    }
    return $release
}
try {
    $installTools = $null
    if ($Install) {
        $installTools = Get-ZincarWindowsPrerequisites
    }
    if (-not $ManifestOnly) {
        Write-Output 'Zincar native bootstrap (windows-x86_64)'
        Write-Output '  Checking and staging text sources...'
    }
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
    if (-not $ManifestOnly) { Write-Output "  Staged $count text inputs." }
    $paths = [string[]]@(Get-ChildItem -LiteralPath $staged -Recurse -File | ForEach-Object {
        [IO.Path]::GetRelativePath($staged, $_.FullName).Replace('\','/')
    })
    [Array]::Sort($paths, [StringComparer]::Ordinal)
    $sourceManifest = Join-Path $work 'SOURCE_SHA256SUMS'
    $sourceLines = foreach ($path in $paths) {
        "$((Get-FileHash -LiteralPath (Join-Path $staged $path) -Algorithm SHA256).Hash.ToLowerInvariant())  $path"
    }
    [IO.File]::WriteAllText($sourceManifest, ($sourceLines -join "`n") + "`n", $utf8)
    if ($ManifestOnly) {
        # Emit the exact LF-delimited manifest bytes, without pipeline re-encoding.
        $bytes = [IO.File]::ReadAllBytes($sourceManifest)
        $stdout = [Console]::OpenStandardOutput()
        $stdout.Write($bytes, 0, $bytes.Length)
        $stdout.Flush()
        return
    }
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
    $local = $Install -or $LocalToolchain -ne ''
    $usedLocal = $false
    if ($local) {
        if ($dest -eq '') { $dest = Join-Path $work 'verified' }
        $base = Get-ZincarCacheBase $false
        if ($base) {
            $snapshot = Join-Path $work 'reused'
            if (Copy-ZincarLocalExport (Join-Path $base 'windows-x86_64') $snapshot $sourceManifest) {
                if (-not (Copy-ZincarLocalExport $snapshot $dest $sourceManifest)) { throw 'Could not publish local export.' }
                $usedLocal = $true
                Write-Output '  Reused matching verified local compiler and assembler export (not a fresh cold replay).'
            }
        }
        if (-not $usedLocal) { Write-Output '  No matching verified local export; building from hex.' }
    }
    $native = Join-Path $staged 'bootstrap/native'
    $log = Join-Path $work 'build.log'
    # Stream real milestones while retaining full output for failures and verbose mode.
    $showProgress = { if ($VerboseOutput -or "$_" -match '^PASS:|^PRODUCTION SOURCE BRIDGE PASS:|^  Native root and restricted seed verified|^  Direct source bridge passed|^  Source rebuild passed:') { $_ } }
    try {
        if ($Audit) {
            Write-Output '  Replaying two independent cold roots...'
            & (Join-Path $native 'tests/replay_seed0_windows_x64.ps1') *>&1 | Tee-Object -FilePath $log | ForEach-Object $showProgress
        } elseif (-not $usedLocal) {
            Write-Output '  Rebuilding and checking the native compiler and assembler from hex (no cached tools)...'
            if ($dest -eq '') { $dest = Join-Path $work 'verified' }
            & (Join-Path $native 'build-native.ps1') -OutputDirectory $dest -InputManifest $sourceManifest *>&1 | Tee-Object -FilePath $log | ForEach-Object $showProgress
        }
    }
    catch {
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log | Write-Output }
        throw
    }
    if (-not $Audit -and $Toolchain -eq '' -and -not $NoCache -and -not $usedLocal) {
        if (Save-ZincarLocalExport $dest $sourceManifest) {
            Write-Output '  Retained verified local export for installation.'
        } else {
            Write-Output '  Verified successfully; local export could not be retained.'
        }
    }
    if ($Install) {
        $release = Install-ZincarWindowsTools $dest $work $installTools
        Write-Output "Installed verified Windows tools in $release"
    }
    elseif ($Toolchain -ne '' -or $LocalToolchain -ne '') {
        Write-Output '  Verified compiler and assembler export.'
        if ($VerboseOutput) { Write-Output "  Output: $dest" }
    }
    else { Write-Output '  Compiler and assembler fixed points verified; no tools installed.' }
    Write-Output "  Finished in $([Math]::Round($clock.Elapsed.TotalSeconds,2))s."
}
finally {
    Remove-Item -Recurse -Force -LiteralPath $work
}
