# Native Windows x64 toolchain discovery and publication helpers.
# Usage:
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 host-target
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 find-clang
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 find-lld CLANG
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 environment
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 build-jit WORK [SOURCE]
#   pwsh -NoProfile -File tools/windows-toolchain.ps1 publish-tools CACHE COMPILER ASSEMBLER [RUNNER]
param(
    [Parameter(Position = 0)][string]$Action = '',
    [Parameter(Position = 1)][string]$Arg1 = '',
    [Parameter(Position = 2)][string]$Arg2 = '',
    [Parameter(Position = 3)][string]$Arg3 = '',
    [Parameter(Position = 4)][string]$Arg4 = ''
)
$ErrorActionPreference = 'Stop'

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
            if ($null -eq $bestVersion -or $version -gt $bestVersion) {
                $bestVersion = $version
                $bestInclude = @($ucrt, $um, $shared)
                $bestLib = @($ucrtLib, $umLib)
            }
        }
    }
    if ($null -eq $bestInclude -or $null -eq $bestLib) { return $null }
    return [pscustomobject]@{ Include = $bestInclude; Lib = $bestLib }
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
    return [pscustomobject]@{ Include = ($include -join ';'); Lib = ($library -join ';') }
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

function ConvertTo-ZincarSlashPath([string]$Path) {
    return [IO.Path]::GetFullPath($Path).Replace([char]92, [char]47)
}

function Build-ZincarWindowsJit([string]$Work, [string]$SourceRoot) {
    $clang = Find-ZincarWindowsClang
    if ($null -eq $clang) {
        throw 'Windows x64 JIT source installation requires Clang and Windows SDK support: clang.exe was not found on PATH, in standard LLVM locations, MSYS2, or CLANG.'
    }
    $lld = Find-ZincarWindowsLld $clang
    if ($null -eq $lld) {
        throw 'Windows x64 JIT source installation requires lld-link.exe beside Clang, on PATH, in standard LLVM locations, MSYS2, or LLD_LINK.'
    }
    $environment = Get-ZincarWindowsToolEnvironment
    $source = Join-Path $SourceRoot 'tools\jit_windows.c'
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Windows JIT source file not found: $source"
    }
    $binDir = Join-Path $Work 'bin'
    [void][IO.Directory]::CreateDirectory($binDir)
    $out = Join-Path $binDir 'zincar-jit.exe'
    $tmp = Join-Path $Work ('.zincar-jit-' + [Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($tmp)
    $oldInclude = $env:INCLUDE
    $oldLib = $env:LIB
    $oldTmp = $env:TMP
    $oldTemp = $env:TEMP
    try {
        $env:INCLUDE = $environment.Include
        $env:LIB = $environment.Lib
        $env:TMP = $tmp
        $env:TEMP = $tmp
        $obj = Join-Path $tmp 'jit_windows.obj'
        & $clang --target=x86_64-pc-windows-msvc -O2 -Wall -Wextra -Werror -c (ConvertTo-ZincarSlashPath $source) -o (ConvertTo-ZincarSlashPath $obj)
        if ($LASTEXITCODE -ne 0) {
            throw "Windows JIT compilation failed with Clang at $clang; check Clang and the Windows SDK headers in INCLUDE."
        }
        & $lld /entry:wmainCRTStartup /subsystem:console /Brepro /defaultlib:libcmt /defaultlib:oldnames ("/out:" + (ConvertTo-ZincarSlashPath $out)) (ConvertTo-ZincarSlashPath $obj)
        if ($LASTEXITCODE -ne 0) {
            throw "Windows JIT link failed with lld-link at $lld; check the MSVC and Windows SDK libraries in LIB."
        }
    }
    finally {
        if ($null -eq $oldInclude) { Remove-Item Env:INCLUDE -ErrorAction SilentlyContinue } else { $env:INCLUDE = $oldInclude }
        if ($null -eq $oldLib) { Remove-Item Env:LIB -ErrorAction SilentlyContinue } else { $env:LIB = $oldLib }
        if ($null -eq $oldTmp) { Remove-Item Env:TMP -ErrorAction SilentlyContinue } else { $env:TMP = $oldTmp }
        if ($null -eq $oldTemp) { Remove-Item Env:TEMP -ErrorAction SilentlyContinue } else { $env:TEMP = $oldTemp }
        Remove-Item -Recurse -Force -LiteralPath $tmp -ErrorAction SilentlyContinue
    }
    return $out
}

function Publish-ZincarWindowsTools([string]$Cache, [string]$Compiler, [string]$Assembler, [string]$Runner) {
    $names = [System.Collections.Generic.List[string]]::new()
    $paths = [System.Collections.Generic.List[string]]::new()
    if ($Runner -ne '') {
        $names.Add('zincar1.exe'); $names.Add('zincar-as.exe'); $names.Add('zincar-jit.exe')
        $paths.Add($Compiler); $paths.Add($Assembler); $paths.Add($Runner)
    }
    else {
        $names.Add('zincar1.exe'); $names.Add('zincar-as.exe')
        $paths.Add($Compiler); $paths.Add($Assembler)
    }
    $payload = [System.Collections.Generic.List[byte[]]]::new()
    for ($index = 0; $index -lt $paths.Count; $index++) {
        $item = Get-Item -LiteralPath $paths[$index] -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "expected regular Windows tool: $($paths[$index])"
        }
        $bytes = [IO.File]::ReadAllBytes($item.FullName)
        if ($bytes.Length -eq 0) { throw "empty Windows tool: $($paths[$index])" }
        $payload.Add($bytes)
    }
    $key = Get-ZincarWindowsToolKey $paths
    if (Test-Path -LiteralPath $Cache) {
        $cacheItem = Get-Item -LiteralPath $Cache -Force
        if (-not $cacheItem.PSIsContainer -or ($cacheItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'expected a local Windows cache directory'
        }
    }
    else {
        [void][IO.Directory]::CreateDirectory($Cache)
    }
    $release = Join-Path $Cache $key
    if (Test-Path -LiteralPath $release) {
        $releaseItem = Get-Item -LiteralPath $release -Force
        if (-not $releaseItem.PSIsContainer -or ($releaseItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "damaged Windows tool cache: $release"
        }
        for ($index = 0; $index -lt $names.Count; $index++) {
            $existing = Join-Path $release $names[$index]
            if (-not (Test-Path -LiteralPath $existing -PathType Leaf)) { throw "damaged Windows tool cache: $existing" }
            $data = [IO.File]::ReadAllBytes($existing)
            if ([Convert]::ToBase64String($data) -cne [Convert]::ToBase64String($payload[$index])) {
                throw "damaged Windows tool cache: $existing"
            }
        }
    }
    else {
        $stage = Join-Path $Cache ('.install-' + [Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($stage)
        try {
            for ($index = 0; $index -lt $names.Count; $index++) {
                [IO.File]::WriteAllBytes((Join-Path $stage $names[$index]), $payload[$index])
            }
            try { [IO.Directory]::Move($stage, $release) }
            catch {
                if (-not (Test-Path -LiteralPath $release -PathType Container)) { throw }
            }
        }
        finally {
            if (Test-Path -LiteralPath $stage) { Remove-Item -Recurse -Force -LiteralPath $stage -ErrorAction SilentlyContinue }
        }
        for ($index = 0; $index -lt $names.Count; $index++) {
            $existing = Join-Path $release $names[$index]
            if (-not (Test-Path -LiteralPath $existing -PathType Leaf)) { throw "damaged Windows tool cache: $existing" }
            $data = [IO.File]::ReadAllBytes($existing)
            if ([Convert]::ToBase64String($data) -cne [Convert]::ToBase64String($payload[$index])) {
                throw "damaged Windows tool cache: $existing"
            }
        }
    }
    $current = Join-Path $Cache 'current'
    $marker = Join-Path $Cache ('.current-' + [Guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($marker, $key + "`r`n", [Text.Encoding]::ASCII)
        if (Test-Path -LiteralPath $current -PathType Leaf) {
            [IO.File]::Move($marker, $current, $true)
        }
        else {
            [IO.File]::Move($marker, $current)
        }
    }
    finally {
        if (Test-Path -LiteralPath $marker) { Remove-Item -Force -LiteralPath $marker -ErrorAction SilentlyContinue }
    }
    return $release
}

switch ($Action) {
    'host-target' {
        if ([Environment]::Is64BitProcess) { Write-Output 'windows-x86_64' }
        else { exit 1 }
    }
    'find-clang' {
        $clang = Find-ZincarWindowsClang
        if ($null -eq $clang) { exit 1 }
        Write-Output $clang
    }
    'find-lld' {
        $lld = Find-ZincarWindowsLld $Arg1
        if ($null -eq $lld) { exit 1 }
        Write-Output $lld
    }
    'environment' {
        $toolEnv = Get-ZincarWindowsToolEnvironment
        Write-Output (ConvertTo-Json -Compress -InputObject ([ordered]@{ include = $toolEnv.Include; lib = $toolEnv.Lib }))
    }
    'build-jit' {
        if ($Arg1 -eq '') { throw 'build-jit requires WORK' }
        $sourceRoot = if ($Arg2 -ne '') { $Arg2 } else { $Arg1 }
        Write-Output (Build-ZincarWindowsJit $Arg1 $sourceRoot)
    }
    'publish-tools' {
        if ($Arg1 -eq '' -or $Arg2 -eq '' -or $Arg3 -eq '') { throw 'publish-tools requires CACHE COMPILER ASSEMBLER' }
        Write-Output (Publish-ZincarWindowsTools $Arg1 $Arg2 $Arg3 $Arg4)
    }
    default { throw 'unknown action' }
}
