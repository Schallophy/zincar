param([string]$Images = '', [string]$ExportDirectory = '')
$ErrorActionPreference = 'Stop'
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64' -or
    -not $IsWindows) {
    throw 'Requires a native Windows x64 host and process'
}
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$seed = Join-Path $root 'bootstrap/stages/seed0'
$stages = Join-Path $root 'bootstrap/stages'
$compilerSources = @((Join-Path $stages 'compile1/compile1.zcr'), (Join-Path $stages 'compile1/main.zcr'))
$seedSources = @(
    (Join-Path $seed 'platform_windows.zcr'),
    (Join-Path $seed 'backend_x86.zcr'),
    (Join-Path $seed 'seed0.zcr'),
    (Join-Path $stages 'windows-x86_64/image0/image0.zcr'),
    (Join-Path $seed 'main_windows.zcr')
)
$imageSources = @(
    (Join-Path $stages 'windows-x86_64/image0/image0.zcr'),
    (Join-Path $stages 'windows-x86_64/image0/main.zcr')
)
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-win-seed-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null

function Run-Native([string]$Exe, [string]$InputFile, [string]$OutputFile, [int]$Expected = 0) {
    $process = Start-Process -FilePath $Exe -RedirectStandardInput $InputFile -RedirectStandardOutput $OutputFile -Wait -PassThru
    if ($process.ExitCode -ne $Expected) { throw "$Exe exited $($process.ExitCode), expected $Expected" }
}
function Assert-Same([string]$One, [string]$Two) {
    if ((Get-Item -LiteralPath $One).Length -ne (Get-Item -LiteralPath $Two).Length -or
        (Get-FileHash -LiteralPath $One).Hash -ne (Get-FileHash -LiteralPath $Two).Hash) {
        throw "Different bytes: $One and $Two"
    }
}
function Write-StreamBytes([IO.Stream]$Stream, [byte[]]$Bytes) {
    $Stream.Write($Bytes, 0, $Bytes.Length)
}
function Write-Frame([string]$Path, [string]$Target, [string[]]$Sources) {
    $stream = [IO.File]::Create($Path)
    try {
        Write-StreamBytes $stream ([Text.Encoding]::ASCII.GetBytes("ZCR$Target`n"))
        foreach ($source in $Sources) {
            $bytes = [IO.File]::ReadAllBytes($source)
            Write-StreamBytes $stream ([Text.Encoding]::ASCII.GetBytes("$($bytes.Length)`n"))
            Write-StreamBytes $stream $bytes
        }
    }
    finally { $stream.Dispose() }
}
function Package([string]$Tool, [string]$Raw, [string]$Exe, [string]$Frame) {
    $stream = [IO.File]::Create($Frame)
    try {
        Write-StreamBytes $stream ([Text.Encoding]::ASCII.GetBytes("ZCRP`n"))
        Write-StreamBytes $stream ([IO.File]::ReadAllBytes($Raw))
    }
    finally { $stream.Dispose() }
    Run-Native $Tool $Frame $Exe
}
function Replay([string]$Dir) {
    New-Item -ItemType Directory -Path $Dir | Out-Null
    # The only initial materialization is the auditable hex0 literal.
    $rootHex = Join-Path $root 'bootstrap/root/windows-x86_64/hex0.hex'
    $hex = ([IO.File]::ReadAllText($rootHex) -replace '(?m)#.*$', '') -replace '\s', ''
    $hex0 = Join-Path $Dir 'hex0.exe'
    [IO.File]::WriteAllBytes($hex0, [Convert]::FromHexString($hex))
    if ((Get-FileHash -LiteralPath $hex0).Hash -ne 'AC37280E6637F7051BDFA5D9E574F12B9E4421901A4BD70053C5139582370606') {
        throw 'Unexpected Windows hex0 root'
    }
    $seedHex = Join-Path $seed 'windows-x64.hex0'
    $seedExe = Join-Path $Dir 'seed.exe'
    Run-Native $hex0 $seedHex $seedExe
    if ((Get-FileHash -LiteralPath $seedExe).Hash -ne 'B036E903DDC5C0B6A9D9C13F90CEAE874AD2E1C6C61B96FD7F8DB119142E9B56') {
        throw 'Unexpected Windows seed image'
    }
    # The native hex0-derived seed reads the actual shared compiler source
    # and emits an executable directly. No cross-produced compiler input.
    $sourceFrame = Join-Path $Dir 'compiler.frame'
    Write-Frame $sourceFrame 'W' $compilerSources
    $compiler1 = Join-Path $Dir 'compiler1.exe'
    Run-Native $seedExe $sourceFrame $compiler1
    $compiler = $compiler1
    $packageFrame = Join-Path $Dir 'package.frame'
    foreach ($generation in @(2,3,4)) {
        $raw = Join-Path $Dir "compiler$generation.raw"
        $exe = Join-Path $Dir "compiler$generation.exe"
        Run-Native $compiler $sourceFrame $raw
        Package $seedExe $raw $exe $packageFrame
        if ($generation -gt 2) {
            Assert-Same $raw (Join-Path $Dir 'compiler2.raw')
            Assert-Same $exe (Join-Path $Dir 'compiler2.exe')
        }
        $compiler = $exe
    }
    # The compiler also reproduces its own literal seed from the shared
    # frontend and target adapters, plus the source-written PE packer.
    $seedFrame = Join-Path $Dir 'seed.frame'
    $seedRaw = Join-Path $Dir 'seed-rebuilt.raw'
    $seedRebuilt = Join-Path $Dir 'seed-rebuilt.exe'
    Write-Frame $seedFrame 'W' $seedSources
    Run-Native $compiler $seedFrame $seedRaw
    Package $seedExe $seedRaw $seedRebuilt $packageFrame
    Assert-Same $seedExe $seedRebuilt

    $mapFrame = Join-Path $Dir 'seed-map.frame'
    $mapFile = Join-Path $Dir 'seed-map.tsv'
    Write-Frame $mapFrame 'M' $seedSources
    Run-Native $compiler $mapFrame $mapFile
    $expected = [Collections.Generic.List[string]]::new()
    foreach ($line in [IO.File]::ReadLines($seedHex)) {
        if ($line -match '^# region (\d+) (\S+)$') {
            $offset = [int]$Matches[1]
            $name = $Matches[2]
            if ($offset -gt 1536 -and $name -notin @('$strings','$padding')) {
                $expected.Add("$($offset - 1536)`t$name")
            }
        }
    }
    if ([IO.File]::ReadAllText($mapFile) -cne (($expected -join "`n") + "`n")) {
        throw 'Seed function map does not match literal annotations'
    }
    $imageFrame = Join-Path $Dir 'image.frame'
    $imageRaw = Join-Path $Dir 'image.raw'
    $imageExe = Join-Path $Dir 'image.exe'
    Write-Frame $imageFrame 'W' $imageSources
    Run-Native $compiler $imageFrame $imageRaw
    Package $seedExe $imageRaw $imageExe $packageFrame
    $repacked = Join-Path $Dir 'repacked.exe'
    Run-Native $imageExe (Join-Path $Dir 'compiler2.raw') $repacked
    Assert-Same $repacked (Join-Path $Dir 'compiler2.exe')

    $empty = Join-Path $Dir 'empty'
    $one = Join-Path $Dir 'single-a'
    [IO.File]::WriteAllBytes($empty, [byte[]]@())
    [IO.File]::WriteAllBytes($one, [byte[]]@(65))
    foreach ($fixture in @('literal','scalar','control','runtime','primitives')) {
        $frame = Join-Path $Dir "$fixture.frame"
        $raw = Join-Path $Dir "$fixture.raw"
        $exe = Join-Path $Dir "$fixture.exe"
        Write-Frame $frame 'W' @((Join-Path $stages "compile1/a64_${fixture}_fixture.zcr"))
        Run-Native $compiler $frame $raw
        Run-Native $imageExe $raw $exe
        $data = if ($fixture -eq 'runtime') { $one } else { $empty }
        $output = Join-Path $Dir "$fixture.out"
        Run-Native $exe $data $output 42
        if ($fixture -eq 'runtime' -and [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($output)) -cne 'B87654321abcdefghiC') {
            throw 'Runtime fixture returned incorrect bytes'
        }
    }
    Write-Output 'PASS: Windows hex0-derived seed, three compiler generations, seed and image writer reproduction'
    & (Join-Path $PSScriptRoot "production_windows_x64.ps1") -Minimal $compiler -Image $imageExe -Source (Join-Path $root "../..") -Work (Join-Path $Dir "production")
}
try {
    $first = Join-Path $work 'first'
    $second = Join-Path $work 'second'
    Replay $first
    if ($ExportDirectory -ne '') {
        Copy-Item -LiteralPath (Join-Path $first 'production/fixed/main3.exe') -Destination (Join-Path $ExportDirectory 'zincar1.exe')
        Copy-Item -LiteralPath (Join-Path $first 'production/fixed/as1.exe') -Destination (Join-Path $ExportDirectory 'zincar-as.exe')
        return
    }
    Replay $second
    foreach ($name in @('hex0.exe','seed.exe','compiler1.exe','compiler2.raw','compiler2.exe','compiler3.raw','compiler4.raw','seed-rebuilt.exe','seed-map.tsv','image.exe','control.exe','runtime.out')) {
        Assert-Same (Join-Path $first $name) (Join-Path $second $name)
    }
    foreach ($name in @("main1.exe","as1.exe","main1.cas","as1.cas")) {
        Assert-Same (Join-Path $first "production/fixed/$name") (Join-Path $second "production/fixed/$name")
    }
    if ($Images -ne '') {
        Assert-Same (Join-Path $first 'compiler2.exe') (Join-Path $Images 'compiler.exe')
        Assert-Same (Join-Path $first 'seed.exe') (Join-Path $Images 'seed.exe')
        Assert-Same (Join-Path $first 'image.exe') (Join-Path $Images 'image.exe')
        Assert-Same (Join-Path $first "production/fixed/main1.exe") (Join-Path $Images "production/main.exe")
        Assert-Same (Join-Path $first "production/fixed/as1.exe") (Join-Path $Images "production/as.exe")
        Write-Output 'PASS: independent Windows and Linux-cross native compiler/seed bytes match'
    }
    Write-Output 'PASS: two independent native Windows x64 cold replays, zero historical anchors'
}
finally { Remove-Item -Recurse -Force -LiteralPath $work }
