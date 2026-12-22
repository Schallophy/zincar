param([Parameter(Mandatory=$true)][string]$Images)
$ErrorActionPreference = 'Stop'
if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64' -or
    [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64' -or
    -not $IsWindows) {
    throw 'Requires a native Windows x64 host and process'
}
foreach ($name in @('small', 'large')) {
    $path = Join-Path $Images "$name.exe"
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing source-built image: $path"
    }
    $process = Start-Process -FilePath $path -Wait -PassThru
    if ($process.ExitCode -ne 42) {
        throw "$name native exit: $($process.ExitCode), expected 42"
    }
}
Write-Output 'PASS: native Windows x64 loader, imports and variable-length PE images'
