# Exercise the installed Windows x64 CLI with real native processes and Clang.
# Run after tools/bootstrap.ps1 -Install. All test writes are in a scratch checkout.
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'Installed acceptance requires native Windows x64 and PowerShell 7.'
}
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$work = Join-Path ([IO.Path]::GetTempPath()) ('zincar-installed-' + [Guid]::NewGuid().ToString('N'))
$tools = @('zincar1.exe', 'zincar-as.exe', 'zincar-jit.exe')
$utf8 = [Text.UTF8Encoding]::new($false, $true)
$target = '--target=x86_64-pc-windows-msvc'
$pwsh = (Get-Process -Id $PID).Path

function Invoke-Program([string]$Program, [string[]]$Arguments, [string]$Directory = $work, [int]$Timeout = 120) {
    $settings = [Diagnostics.ProcessStartInfo]::new()
    $settings.FileName = $Program
    $settings.WorkingDirectory = $Directory
    $settings.UseShellExecute = $false
    $settings.RedirectStandardOutput = $true
    $settings.RedirectStandardError = $true
    foreach ($argument in $Arguments) { $settings.ArgumentList.Add($argument) }
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $settings
    $outStream = [IO.MemoryStream]::new()
    $errStream = [IO.MemoryStream]::new()
    try {
        if (-not $process.Start()) { throw "Cannot start $Program" }
        $stdoutTask = $process.StandardOutput.BaseStream.CopyToAsync($outStream)
        $stderrTask = $process.StandardError.BaseStream.CopyToAsync($errStream)
        if (-not $process.WaitForExit($Timeout * 1000)) {
            $process.Kill($true)
            $process.WaitForExit()
            throw "Timed out: $Program $($Arguments -join ' ')"
        }
        [void]$stdoutTask.GetAwaiter().GetResult()
        [void]$stderrTask.GetAwaiter().GetResult()
        return [pscustomobject]@{
            ExitCode = $process.ExitCode
            Stdout = $outStream.ToArray()
            Stderr = $errStream.ToArray()
        }
    }
    finally {
        $process.Dispose()
        $outStream.Dispose()
        $errStream.Dispose()
    }
}

function Require-Status($Result, [int]$Expected, [string]$Label) {
    if ($Result.ExitCode -ne $Expected) {
        $out = [Text.Encoding]::UTF8.GetString($Result.Stdout)
        $err = [Text.Encoding]::UTF8.GetString($Result.Stderr)
        throw "$Label exit $($Result.ExitCode), expected ${Expected}.`n$out`n$err"
    }
}

function Require-Success([string]$Program, [string[]]$Arguments, [string]$Directory = $work) {
    $result = Invoke-Program $Program $Arguments $Directory
    Require-Status $result 0 "$Program $($Arguments -join ' ')"
    $result
}

function Invoke-Driver([string[]]$Arguments) {
    # Every test uses relative fixture paths in the scratch checkout. Bypass
    # PowerShell redirection entirely so assembly and executable output bytes
    # are never decoded before assertions or Clang consumes them.
    Invoke-Program $env:ComSpec (@('/d','/v:off','/c','bin\zincar.cmd') + $Arguments)
}

function Require-Bytes([byte[]]$Actual, [byte[]]$Expected, [string]$Label) {
    if ([Convert]::ToBase64String($Actual) -cne [Convert]::ToBase64String($Expected)) {
        throw "$Label byte mismatch ($($Actual.Length) versus $($Expected.Length) bytes)"
    }
}

function Get-Generation([string]$Directory) {
    $cache = Join-Path $Directory '.build/windows-x86_64'
    $tag = [IO.File]::ReadAllText((Join-Path $cache 'current')).Trim()
    if ($tag -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid installed generation tag' }
    $stream = [IO.MemoryStream]::new()
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        foreach ($name in $tools) {
            $bytes = [IO.File]::ReadAllBytes((Join-Path (Join-Path $cache $tag) $name))
            if ($bytes.Length -eq 0) { throw "Empty installed tool: $name" }
            $digest = $sha.ComputeHash($bytes)
            $stream.Write($digest, 0, $digest.Length)
        }
        $key = [BitConverter]::ToString($sha.ComputeHash($stream.ToArray())).Replace('-','').ToLowerInvariant()
        if ($key -cne $tag) { throw 'Installed generation does not match its content key' }
        $tag
    }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Verify-Hello([string]$Output) {
    $result = Invoke-Driver @('build','examples/hello-checked.zcr','--safe','-o',$Output)
    Require-Status $result 0 "build $Output"
    $result = Invoke-Program (Join-Path $work $Output) @()
    Require-Status $result 0 "run $Output"
    Require-Bytes $result.Stdout ($utf8.GetBytes("hello, zincar`n")) $Output
}

function Verify-CAbi([string]$Source, [string]$CSource, [string]$Name, [string[]]$Modules = @()) {
    foreach ($backend in @('native','llvm')) {
        foreach ($opt in @('--no-opt','--opt')) {
            $level = if ($opt -eq '--opt') { '-O2' } else { '-O0' }
            $mode = if ($opt -eq '--opt') { 'opt' } else { 'plain' }
            $tag = "$Name-$backend-$mode"
            $extension = if ($backend -eq 'native') { '.s' } else { '.ll' }
            $sourceOutput = "out/$tag$extension"
            $obj = "out/$tag.obj"
            $exe = "out/$tag.exe"
            $emitted = Invoke-Driver (@('emit-c-abi',$Source,'--safe','--backend',$backend,$opt) + $Modules)
            Require-Status $emitted 0 "emit-c-abi $tag"
            if ($emitted.Stdout.Length -eq 0) { throw "$tag yielded empty output" }
            [IO.File]::WriteAllBytes((Join-Path $work $sourceOutput), $emitted.Stdout)
            [void](Require-Success $clang @($target,$level,'-c',$sourceOutput,'-o',$obj))
            [void](Require-Success $clang @($target,'-O2','-fuse-ld=lld',$CSource,$obj,'-o',$exe))
            $result = Invoke-Program (Join-Path $work $exe) @()
            Require-Status $result 0 "linked C ABI $tag"
            Require-Bytes $result.Stdout ([byte[]]@()) "linked C ABI stdout $tag"
            Write-Host "Windows installed C ABI: $tag PASS"
        }
    }
}

$oldInclude = $env:INCLUDE
$oldLib = $env:LIB
$oldClang = $env:CLANG
$oldLld = $env:LLD_LINK
$oldPath = $env:PATH
try {
    [void][IO.Directory]::CreateDirectory($work)
    # Copy just the declared source directories, launcher, and verified
    # content-addressed generation; never copy other checkout cache entries.
    foreach ($name in @('compiler','lib','rt','examples','bin','bootstrap','tools')) {
        Copy-Item -LiteralPath (Join-Path $root $name) -Destination $work -Recurse
    }
    Copy-Item -LiteralPath (Join-Path $root 'tests/fixtures/c-abi') -Destination $work -Recurse
    Copy-Item -LiteralPath (Join-Path $root "tests/fixtures/windows-io-policy.zcr") -Destination $work
    [void][IO.Directory]::CreateDirectory((Join-Path $work 'out'))
    $tag = Get-Generation $root
    $cache = Join-Path $work '.build/windows-x86_64'
    [void][IO.Directory]::CreateDirectory($cache)
    Copy-Item -LiteralPath (Join-Path (Join-Path $root '.build/windows-x86_64') $tag) -Destination $cache -Recurse
    [IO.File]::WriteAllText((Join-Path $cache 'current'), "$tag`r`n", [Text.Encoding]::ASCII)
    if ((Get-Generation $work) -cne $tag) { throw 'Installed generation copy mismatch' }
    foreach ($name in $tools) {
        if (Test-Path -LiteralPath (Join-Path $work "bin/$name")) {
            throw "Installed tool leaked into source bin: $name"
        }
    }
    # Use the same tool discovery as the Windows installer. Do not silently
    # skip hosted contracts on a missing compiler or SDK.
    $toolScript = Join-Path $work 'tools/windows-toolchain.ps1'
    $clangResult = Require-Success $pwsh @('-NoProfile','-File',$toolScript,'find-clang')
    $clang = $utf8.GetString($clangResult.Stdout).Trim()
    $lldResult = Require-Success $pwsh @('-NoProfile','-File',$toolScript,'find-lld',$clang)
    $lld = $utf8.GetString($lldResult.Stdout).Trim()
    $environmentResult = Require-Success $pwsh @('-NoProfile','-File',$toolScript,'environment')
    $toolEnvironment = $utf8.GetString($environmentResult.Stdout) | ConvertFrom-Json
    $env:INCLUDE = $toolEnvironment.include
    $env:LIB = $toolEnvironment.lib
    $env:CLANG = $clang
    $env:LLD_LINK = $lld
    $env:PATH = (Split-Path -Parent $lld) + ';' + $oldPath
    $version = Require-Success $clang @('--version')
    Write-Host ($utf8.GetString($version.Stdout).Trim())

    Verify-Hello 'out/hello.exe'
    foreach ($backend in @('native','llvm')) {
        foreach ($opt in @('--no-opt','--opt')) {
            $exe = "out/hello-$backend-$($opt.TrimStart('-')).exe"
            $result = Invoke-Driver @('build','examples/hello-checked.zcr','--safe','--backend',$backend,$opt,'-o',$exe)
            Require-Status $result 0 "build $exe"
            $result = Invoke-Program (Join-Path $work $exe) @()
            Require-Status $result 0 "run $exe"
            Require-Bytes $result.Stdout ($utf8.GetBytes("hello, zincar`n")) $exe
        }
    }
    foreach ($runFlags in @('default','native')) {
        $arguments = if ($runFlags -eq 'native') {
            @('run','--native','examples/hello-checked.zcr')
        } else {
            @('run','examples/hello-checked.zcr')
        }
        $result = Invoke-Driver $arguments
        Require-Status $result 0 "installed run $runFlags"
        Require-Bytes $result.Stdout ($utf8.GetBytes("hello, zincar`n")) "run $runFlags"
    }
    Write-Host 'Windows installed build/run: native and LLVM, checked plain/opt, JIT and native run PASS'

    foreach ($opt in @("--no-opt","--opt")) {
        Require-Status (Invoke-Driver @("build","windows-io-policy.zcr","--safe",$opt,"--module-source","tools/windows_io_policy.zcr","-o","out/windows-io-policy.exe")) 0 "build Windows I/O policy $opt"
        Require-Status (Invoke-Program (Join-Path $work "out/windows-io-policy.exe") @()) 0 "Windows I/O policy $opt"
    }
    Write-Host "Windows I/O policy: error mappings and file metadata PASS"

    foreach ($name in @('windows_positions','pointers','fncast','cstructs','aggregates','extended','float_bridge','ffi_smoke','ffi_out','strings')) {
        Verify-CAbi "c-abi/$name.zcr" "c-abi/$name.c" $name
    }
    Verify-CAbi "c-abi/windows_file_ops.zcr" "c-abi/windows_file_ops.c" "windows-file-ops" @('--module-source',"tools/windows_file_ops.zcr",'--module-source',"tools/windows_io_policy.zcr")
    Verify-CAbi "c-abi/windows_host_clock.zcr" "c-abi/windows_host_clock.c" "windows-host-clock" @('--module-source',"tools/windows_host_clock.zcr")
    Verify-CAbi "c-abi/windows_host_io.zcr" "c-abi/windows_host_io.c" "windows-host-io" @('--module-source',"tools/windows_host_io.zcr",'--module-source',"tools/windows_io_policy.zcr")
    # strings.c compares final linked bytes, including terminating NULs and
    # Unicode followed by hex digits, quotes, and backslashes.
    $modules = @()
    foreach ($name in @('left','right','leaf','ffi_shared','ffi_peer')) {
        $modules += @('--module-source',"c-abi/modules/$name.zcr")
    }
    Verify-CAbi 'c-abi/modules/named.zcr' 'c-abi/modules/modules.c' 'named' $modules
    Verify-CAbi 'c-abi/modules/ffi_entry.zcr' 'c-abi/modules/ffi_modules.c' 'ffi_entry' $modules
    $result = Invoke-Driver (@('build','c-abi/modules/ordinary.zcr','--safe','-o','out/ordinary.exe') + $modules)
    Require-Status $result 0 'build ordinary modules'
    Require-Status (Invoke-Program (Join-Path $work 'out/ordinary.exe') @()) 42 'ordinary modules'
    Write-Host 'Windows named modules: native/LLVM C ABI and ordinary CLI PASS'

    # An ordinary rejected source must never replace the last good output.
    $helloPath = Join-Path $work 'out/hello.exe'
    $previousHello = [IO.File]::ReadAllBytes($helloPath)
    [IO.File]::WriteAllText((Join-Path $work 'broken.zcr'), "fn main() i64 { return missing; }`n", $utf8)
    $bad = Invoke-Driver @('build','broken.zcr','--safe','-o','out/hello.exe')
    if ($bad.ExitCode -eq 0) { throw 'Invalid input was accepted' }
    Require-Bytes ([IO.File]::ReadAllBytes($helloPath)) $previousHello 'previous executable'
    Verify-Hello 'out/hello.exe'
    Require-Bytes ([IO.File]::ReadAllBytes($helloPath)) $previousHello 'rebuilt executable'
    # A failed ordinary source rebuild must leave the verified installation
    # usable. Only the disposable source copy changes; no live tools are edited.
    $compilerSource = Join-Path $work 'compiler/main.zcr'
    $original = [IO.File]::ReadAllBytes($compilerSource)
    try {
        [IO.File]::WriteAllText($compilerSource, "fn broken(`n", $utf8)
        $failed = Invoke-Program $pwsh @('-NoProfile','-File','tools/bootstrap.ps1','-Install') $work 240
        if ($failed.ExitCode -eq 0) { throw 'Installer accepted an incomplete compiler source' }
        $diagnostic = [Text.Encoding]::UTF8.GetString($failed.Stdout) + [Text.Encoding]::UTF8.GetString($failed.Stderr)
        if (-not $diagnostic.Contains('Rebuilding and checking the native compiler and assembler')) {
            throw "Installer did not reach the compiler rebuild phase: $diagnostic"
        }
        if ((Get-Generation $work) -cne $tag) { throw 'Failed rebuild changed the installed generation' }
        Verify-Hello 'out/hello.exe'
        Require-Bytes ([IO.File]::ReadAllBytes($helloPath)) $previousHello 'existing installation after failed rebuild'
    }
    finally { [IO.File]::WriteAllBytes($compilerSource, $original) }
    $recovered = Invoke-Program $pwsh @('-NoProfile','-File','tools/bootstrap.ps1','-Install') $work 240
    Require-Status $recovered 0 'reinstall restored sources'
    if ((Get-Generation $work) -cne $tag) { throw 'Reinstallation did not recover the original verified generation' }
    Verify-Hello 'out/hello.exe'
    Require-Bytes ([IO.File]::ReadAllBytes($helloPath)) $previousHello 'recovered installation'
    if ((Get-Generation $root) -cne $tag) { throw 'Acceptance changed the original installed toolchain' }
    Write-Host 'Windows installed recovery: rejected source, preserved output, recovered generation PASS'
    Write-Host 'WINDOWS INSTALLED ACCEPTANCE PASS'
}
finally {
    $env:INCLUDE = $oldInclude
    $env:LIB = $oldLib
    $env:CLANG = $oldClang
    $env:LLD_LINK = $oldLld
    $env:PATH = $oldPath
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
