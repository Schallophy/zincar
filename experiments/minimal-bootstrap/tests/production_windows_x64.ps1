param(
    [Parameter(Mandatory=$true)][string]$Minimal,
    [Parameter(Mandatory=$true)][string]$Image,
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Work
)
$ErrorActionPreference = 'Stop'
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64' -or
    -not $IsWindows) {
    throw 'Requires native Windows x64'
}
$Source = (Resolve-Path -LiteralPath $Source).Path
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$c1 = Join-Path $root 'bootstrap/stages/compile1'
$bridge = Join-Path $root 'bootstrap/stages/production_bridge'
$support = Join-Path $root 'bootstrap/stages/production_bridge/bootstrap_support.zcr'
$target = '--target=windows-x86_64'
New-Item -ItemType Directory -Force -Path $Work | Out-Null
$Work = (Resolve-Path -LiteralPath $Work).Path
$empty = Join-Path $Work 'empty'
[IO.File]::WriteAllBytes($empty, [byte[]]@())

# Binary streams and the native OS argument list preserve exact bytes and
# spaces/non-ASCII paths independently of PowerShell textual pipelines.
function Run-Program([string]$Exe, [string[]]$Arguments, [string]$InputFile, [string]$OutputFile, [int]$Expected = 0) {
    $info = [Diagnostics.ProcessStartInfo]::new($Exe)
    $info.UseShellExecute = $false
    $info.WorkingDirectory = $Source
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.StandardInputEncoding = [Text.UTF8Encoding]::new($false)
    foreach ($arg in $Arguments) { $info.ArgumentList.Add($arg) }
    $inputStream = [IO.File]::OpenRead($InputFile)
    $outputStream = [IO.File]::Create($OutputFile)
    try {
        $child = [Diagnostics.Process]::Start($info)
        try {
            $readTask = $child.StandardOutput.BaseStream.CopyToAsync($outputStream)
            $writeTask = $inputStream.CopyToAsync($child.StandardInput.BaseStream)
            $writeTask.GetAwaiter().GetResult()
            $child.StandardInput.Close()
            $readTask.GetAwaiter().GetResult()
            $child.WaitForExit()
            if ($child.ExitCode -ne $Expected) {
                throw "$Exe exited $($child.ExitCode), expected $Expected"
            }
        }
        finally { $child.Dispose() }
    }
    finally {
        $inputStream.Dispose()
        $outputStream.Dispose()
    }
}
function Assert-Same([string]$One, [string]$Two) {
    if ((Get-Item -LiteralPath $One).Length -ne (Get-Item -LiteralPath $Two).Length -or
        (Get-FileHash -LiteralPath $One).Hash -ne (Get-FileHash -LiteralPath $Two).Hash) {
        throw "Different build bytes: $One and $Two"
    }
}
function Write-Frame([string]$Path, [string[]]$Sources) {
    $stream = [IO.File]::Create($Path)
    try {
        $head = [Text.Encoding]::ASCII.GetBytes("ZCRX`n")
        $stream.Write($head, 0, $head.Length)
        foreach ($unit in $Sources) {
            $bytes = [IO.File]::ReadAllBytes($unit)
            $size = [Text.Encoding]::ASCII.GetBytes("$($bytes.Length)`n")
            $stream.Write($size, 0, $size.Length)
            $stream.Write($bytes, 0, $bytes.Length)
        }
    }
    finally { $stream.Dispose() }
}
function Build-Raw([string]$Name, [string[]]$Sources) {
    $frame = Join-Path $Work "$Name.frame"
    $raw = Join-Path $Work "$Name.raw"
    $exe = Join-Path $Work "$Name.exe"
    Write-Frame $frame $Sources
    Run-Program $Minimal @() $frame $raw
    Run-Program $Image @() $raw $exe
}
Build-Raw 'source-units' @($support, (Join-Path $c1 'asm_input.zcr'), (Join-Path $bridge 'source_units.zcr'))
Build-Raw 'normalize' @((Join-Path $bridge 'normalize_body.zcr'))

# A Unicode path, raw file I/O and normalized file metadata from the
# actual native raw ABI; large activation-owned workspace also replays.
Build-Raw 'raw-fixture' @((Join-Path $c1 'windows_raw_fixture.zcr'))
$fixtureFile = Join-Path $Work ('path with spaces-' + [char]0x6D4B + [char]0x8BD5 + '.bin')
Run-Program (Join-Path $Work 'raw-fixture.exe') @($fixtureFile) $empty (Join-Path $Work 'raw-fixture.out') 42
if (Test-Path -LiteralPath $fixtureFile) { throw 'Raw fixture did not release its temporary input' }
Build-Raw 'large-frame' @((Join-Path $c1 'a64_large_frame_fixture.zcr'))
Run-Program (Join-Path $Work 'large-frame.exe') @() $empty (Join-Path $Work 'large-frame.out') 42

$units = Join-Path $Work 'source-units.exe'
$normalize = Join-Path $Work 'normalize.exe'
foreach ($unit in @('main','as')) {
    $packed = Join-Path $Work "$unit-units.zcr"
    $loops = Join-Path $Work "$unit-loops.zcr"
    $returns = Join-Path $Work "$unit-returns.zcr"
    $modern = Join-Path $Work "$unit-modern.zcr"
    Run-Program $units @("compiler/$unit.zcr") $empty $packed
    Run-Program $normalize @('l') $packed $loops
    Run-Program $normalize @('r') $loops $returns
    if ($unit -eq 'main') { Run-Program $normalize @('t') $returns $modern }
    else { Copy-Item -LiteralPath $returns -Destination $modern }
    Build-Raw $unit @($modern)
}
Write-Output 'PASS: Windows native direct production source bridge'
$fixed = Join-Path $Work 'fixed'
New-Item -ItemType Directory -Force -Path $fixed | Out-Null
$cc = Join-Path $Work 'main.exe'
$as = Join-Path $Work 'as.exe'
function Compile-Unit([string]$Compiler, [string]$Name, [string]$Output) {
    $argv = @("compiler/$Name.zcr", $target, '--stack=compiler')
    $modules = Join-Path $Source "compiler/$Name.modules"
    if (Test-Path -LiteralPath $modules) {
        foreach ($module in [IO.File]::ReadAllLines($modules)) {
            if ($module -ne '') { $argv += "--module-source=$module" }
        }
    }
    Run-Program $Compiler $argv $empty $Output
}
$asCas = Join-Path $fixed 'as1.cas'
$as1 = Join-Path $fixed 'as1.exe'
Compile-Unit $cc 'as' $asCas
Run-Program $as @($asCas,$target) $empty $as1
$as = $as1
foreach ($gen in @(1,2,3)) {
    $cas = Join-Path $fixed "main$gen.cas"
    $exe = Join-Path $fixed "main$gen.exe"
    Compile-Unit $cc 'main' $cas
    Run-Program $as @($cas,$target) $empty $exe
    if ($gen -gt 1) {
        Assert-Same $cas (Join-Path $fixed 'main1.cas')
        Assert-Same $exe (Join-Path $fixed 'main1.exe')
    }
    $cc = $exe
}
$as2Cas = Join-Path $fixed 'as2.cas'
$as2 = Join-Path $fixed 'as2.exe'
Compile-Unit $cc 'as' $as2Cas
Run-Program $as @($as2Cas,$target) $empty $as2
Assert-Same $as $as2
foreach ($name in @('fib','samples','result')) {
    $cas = Join-Path $fixed "$name.cas"
    $exe = Join-Path $fixed "$name.exe"
    Run-Program $cc @("examples/$name.zcr",$target) $empty $cas
    Run-Program $as @($cas,$target) $empty $exe
    $expected = if ($name -eq 'fib') { 55 } else { 42 }
    Run-Program $exe @() $empty (Join-Path $fixed "$name.out") $expected
}
Write-Output 'PASS: native Windows production compiler three-generation and assembler fixed points'
