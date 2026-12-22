$ErrorActionPreference = 'Stop'
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64' -or
    -not $IsWindows) {
    throw 'Requires a native Windows x64 host and process'
}
$root = Join-Path $PSScriptRoot '../bootstrap/root/windows-x86_64/hex0.hex'
$root = (Resolve-Path -LiteralPath $root).Path
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-hex0-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    $literal = (([IO.File]::ReadAllText($root)) -replace '(?m)#.*$', '') -replace '\s', ''
    $image = Join-Path $work 'hex0.exe'
    [IO.File]::WriteAllBytes($image, [Convert]::FromHexString($literal))
    if ((Get-FileHash -LiteralPath $image -Algorithm SHA256).Hash -ne 'AC37280E6637F7051BDFA5D9E574F12B9E4421901A4BD70053C5139582370606') {
        throw 'Unexpected auditable hex0 image'
    }
    function Decode([string]$InputFile, [string]$OutputFile, [int]$Expected = 0) {
        $process = Start-Process -FilePath $image -RedirectStandardInput $InputFile -RedirectStandardOutput $OutputFile -Wait -PassThru
        if ($process.ExitCode -ne $Expected) {
            throw "hex0 exited $($process.ExitCode), expected $Expected"
        }
    }
    foreach ($generation in @(1,2)) {
        $rebuilt = Join-Path $work "hex0-$generation.exe"
        Decode $root $rebuilt
        if ((Get-FileHash -LiteralPath $image).Hash -ne (Get-FileHash -LiteralPath $rebuilt).Hash) {
            throw 'Root self-reproduction mismatch'
        }
        $image = $rebuilt
    }
    $inputFile = Join-Path $work 'input.hex'
    $outputFile = Join-Path $work 'output.bin'
    [IO.File]::WriteAllText($inputFile, "00 fF # ignored`n a 5`r`n", [Text.Encoding]::ASCII)
    Decode $inputFile $outputFile
    if ([Convert]::ToHexString([IO.File]::ReadAllBytes($outputFile)) -cne '00FFA5') {
        throw 'Incorrect mixed-case and whitespace decode'
    }
    $large = [byte[]]::new(262144)
    for ($i = 0; $i -lt $large.Length; $i++) { $large[$i] = [byte]($i -band 255) }
    $encoded = [Convert]::ToHexString($large)
    [IO.File]::WriteAllText($inputFile, $encoded, [Text.Encoding]::ASCII)
    Decode $inputFile $outputFile
    if ([Convert]::ToHexString([IO.File]::ReadAllBytes($outputFile)) -cne $encoded) {
        throw 'Incorrect large decode'
    }
    foreach ($invalid in @('0G','a', ($encoded + 'G'))) {
        [IO.File]::WriteAllText($inputFile, $invalid, [Text.Encoding]::ASCII)
        Decode $inputFile $outputFile 1
        if ((Get-Item -LiteralPath $outputFile).Length -ne 0) {
            throw 'Malformed input published output'
        }
    }
    Write-Output 'PASS: independent Windows native hex0 self-decoding and dynamic validation'
}
finally {
    Remove-Item -Recurse -Force -LiteralPath $work
}
