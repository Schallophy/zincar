param([Parameter(Mandatory=$true)][string]$Images)
$ErrorActionPreference = 'Stop'
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64' -or
    -not $IsWindows) {
    throw 'Requires a native Windows x64 host and process'
}
$Images = (Resolve-Path -LiteralPath $Images).Path
$work = Join-Path ([System.IO.Path]::GetTempPath()) ("zincar-win-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null

function Run-Native([string]$Exe, [string]$InputFile, [string]$OutputFile, [int]$Expected = 0) {
    $process = Start-Process -FilePath $Exe -RedirectStandardInput $InputFile -RedirectStandardOutput $OutputFile -Wait -PassThru
    if ($process.ExitCode -ne $Expected) {
        throw "$Exe exited $($process.ExitCode), expected $Expected"
    }
}

function Assert-Same([string]$First, [string]$Second) {
    if ((Get-Item -LiteralPath $First).Length -ne (Get-Item -LiteralPath $Second).Length -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $First).Hash -ne (Get-FileHash -Algorithm SHA256 -LiteralPath $Second).Hash) {
        throw "Different build products: $First and $Second"
    }
}

try {
    $empty = Join-Path $work 'empty'
    $single = Join-Path $work 'input-a'
    $runtimeOutput = Join-Path $work 'runtime.out'
    [IO.File]::WriteAllBytes($empty, [byte[]]@())
    [IO.File]::WriteAllBytes($single, [byte[]]@(65))
    foreach ($name in @('literal','scalar','control','primitives')) {
        Run-Native (Join-Path $Images "$name.exe") $empty (Join-Path $work "$name.out") 42
    }
    Run-Native (Join-Path $Images 'runtime.exe') $single $runtimeOutput 42
    if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($runtimeOutput)) -cne 'B87654321abcdefghiC') {
        throw 'Incorrect runtime output'
    }

    $compiler = Join-Path $Images 'compiler.exe'
    $packer = Join-Path $Images 'image.exe'
    $source = Join-Path $Images 'compiler.frame'
    $packerSource = Join-Path $Images 'image.frame'
    foreach ($generation in @(1,2,3)) {
        $raw = Join-Path $work "compiler-$generation.raw"
        $exe = Join-Path $work "compiler-$generation.exe"
        Run-Native $compiler $source $raw
        Assert-Same $raw (Join-Path $Images 'compiler.raw')
        Run-Native $packer $raw $exe
        Assert-Same $exe (Join-Path $Images 'compiler.exe')
        $compiler = $exe
        # The same compiler also rebuilds the source-written PE writer.
        $packerRaw = Join-Path $work "image-$generation.raw"
        $packerExe = Join-Path $work "image-$generation.exe"
        Run-Native $compiler $packerSource $packerRaw
        Assert-Same $packerRaw (Join-Path $Images 'image.raw')
        Run-Native $packer $packerRaw $packerExe
        Assert-Same $packerExe (Join-Path $Images 'image.exe')
        $packer = $packerExe
    }
    # Exercise a source fixture built by the last native generation.
    $raw = Join-Path $work 'control-rebuilt.raw'
    $exe = Join-Path $work 'control-rebuilt.exe'
    Run-Native $compiler (Join-Path $Images 'control.frame') $raw
    Assert-Same $raw (Join-Path $Images 'control.raw')
    Run-Native $packer $raw $exe
    Run-Native $exe $empty (Join-Path $work 'control-rebuilt.out') 42
    Write-Output 'PASS: native Windows shared compiler and PE writer three-generation fixed points'
}
finally {
    Remove-Item -Recurse -Force -LiteralPath $work
}
