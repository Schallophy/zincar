@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Run from a fresh, writable kit created by tools/prepare-windows.sh.
if exist probe\ goto fail
if not exist bin\zincar1.exe goto fail
echo [1] Cross-built PE images: stdout, exit codes, metadata
hello.exe >hello.out
if not "%errorlevel%"=="0" goto fail
fc /b tests\hello.out hello.out >nul || goto fail
fib.exe
if not "%errorlevel%"=="55" goto fail
stat.exe
if not "%errorlevel%"=="0" goto fail

echo [2] Win64 arguments, environment, redirection, 40 MiB frame under a 48 MiB reserve and UTF-8 paths
set "ZINCAR_PROBE=space and=equals"
probe.exe "two words" "" tail <tests\input 2>err.out
if not "%errorlevel%"=="0" goto fail
fc /b tests\err.out err.out >nul || goto fail
echo old>destination
rename.exe "old name" destination
if not "%errorlevel%"=="9" goto fail
if exist "old name" goto fail
fc /b tests\move.out destination >nul || goto fail

echo [3] Native compiler, assembler and CLI
set "check=build and run native hello"
call bin\zincar.cmd build examples\hello.zcr --raw -o "native hello.exe"
if not "%errorlevel%"=="0" goto fail
fc /b hello.exe "native hello.exe" >nul || goto fail
"native hello.exe" >native.out
if not "%errorlevel%"=="0" goto fail
fc /b tests\hello.out native.out >nul || goto fail
set "check=build checked rename"
call bin\zincar.cmd build examples/rename.zcr --safe -o safe.exe
if not "%errorlevel%"=="0" goto fail
fc /b rename.exe safe.exe >nul || goto fail
set "check=build optimized fib"
call bin\zincar.cmd build examples/fib.zcr --opt -o opt.exe
if not "%errorlevel%"=="0" goto fail
fc /b fib.exe opt.exe >nul || goto fail
set "check=reject unsupported fork and preserve previous output"
echo fn main() { return sys_fork(); }>unsupported.zcr
call bin\zincar.cmd build unsupported.zcr --raw -o opt.exe 2>unsupported.err
if not "%errorlevel%"=="1" goto fail
findstr /c:"syscall fork is not supported" unsupported.err >nul || goto fail
fc /b fib.exe opt.exe >nul || goto fail

set "check=build and compare 48 MiB probe"
call bin\zincar.cmd build tests/windows_probe.zcr --raw --stack 48MiB -o custom-probe.exe
if not "%errorlevel%"=="0" goto fail
fc /b probe.exe custom-probe.exe >nul || goto fail
set "check=reject zero stack reserve"
call bin\zincar.cmd build tests/windows_probe.zcr --raw --stack 0MiB -o custom-probe.exe 2>nul
if not "%errorlevel%"=="2" goto fail
set "check=reject out-of-range reserve and preserve 48 MiB probe"
call bin\zincar.cmd build tests/windows_probe.zcr --raw --stack 1025MiB -o custom-probe.exe 2>nul
if not "%errorlevel%"=="2" goto fail
fc /b probe.exe custom-probe.exe >nul || goto fail
set "check="

echo [4] Native second-generation compiler and assembler
set "check=read live compiler module registry"
if "%~1"=="--validated-live-modules" goto supplied_live_modules
call :read_live_modules || goto fail
goto build_second_generation
:supplied_live_modules
rem The cold/pilot driver validates the staged registry and supplies the same inputs used to build bin\zincar1.exe.
if not defined ZINCAR_TEST_LIVE_CLI_MODULES goto fail
if not defined ZINCAR_TEST_LIVE_RAW_MODULES goto fail
if not defined ZINCAR_TEST_LIVE_AS_CLI_MODULES goto fail
if not defined ZINCAR_TEST_LIVE_AS_RAW_MODULES goto fail
set "live_cli_modules=%ZINCAR_TEST_LIVE_CLI_MODULES%"
set "live_raw_modules=%ZINCAR_TEST_LIVE_RAW_MODULES%"
set "as_cli_modules=%ZINCAR_TEST_LIVE_AS_CLI_MODULES%"
:build_second_generation
set "check=build and compare native second-generation compiler"
call bin\zincar.cmd build compiler/main.zcr --raw --stack compiler %live_cli_modules% -o c2.exe
if not "%errorlevel%"=="0" goto fail
fc /b bin\zincar1.exe c2.exe >nul || goto fail
set "check=build and compare native second-generation assembler"
call bin\zincar.cmd build compiler/as.zcr --raw --stack compiler %as_cli_modules% -o a2.exe
if not "%errorlevel%"=="0" goto fail
fc /b bin\zincar-as.exe a2.exe >nul || goto fail

echo [5] Native third generation
set "check=build and compare native third-generation compiler"
c2.exe compiler/main.zcr --target=windows-x86_64 --stack=compiler %live_raw_modules% >c3.cas
if not "%errorlevel%"=="0" goto fail
a2.exe c3.cas --target=windows-x86_64 >c3.exe
if not "%errorlevel%"=="0" goto fail
fc /b c2.exe c3.exe >nul || goto fail
set "check=run native third-generation compiler"
c3.exe examples/hello.zcr --target=windows-x86_64 >again.cas
if not "%errorlevel%"=="0" goto fail
a2.exe again.cas --target=windows-x86_64 >again.exe
if not "%errorlevel%"=="0" goto fail
fc /b hello.exe again.exe >nul || goto fail
again.exe >again.out
if not "%errorlevel%"=="0" goto fail
fc /b tests\hello.out again.out >nul || goto fail
c3.exe examples/result.zcr --target=windows-x86_64 --safe >result.cas
if not "%errorlevel%"=="0" goto fail
a2.exe result.cas --target=windows-x86_64 >result.exe
if not "%errorlevel%"=="0" goto fail
result.exe
if not "%errorlevel%"=="42" goto fail
echo Payload enum compiled by c3 returned 42
echo Large PE: build on Windows, read relocated data, and exit via IAT
set "check=locate LF assembly fixture"
if not exist "tests\fixtures\large-pe.s" goto fail
set "check=assemble large PE from the LF fixture"
a2.exe "tests\fixtures\large-pe.s" --target=windows-x86_64 >large-pe.exe
if not "%errorlevel%"=="0" goto fail
set "check=validate measured PE file size"
if not exist large-pe.exe goto fail
for %%I in (large-pe.exe) do if %%~zI LEQ 7000000 goto fail
for %%I in (large-pe.exe) do echo Large PE bytes: %%~zI
set "check=execute large PE and require exit 42"
large-pe.exe
if not "%errorlevel%"=="42" goto fail
echo WINDOWS-LARGE-PE PASS (exit 42)
set "check=directory enumeration"
echo [6] Directory enumeration: UTF-8, refill, short reads, EOF and junctions
c3.exe tests/windows_dir.zcr --target=windows-x86_64 --safe >dir.cas
if not "%errorlevel%"=="0" goto fail
a2.exe dir.cas --target=windows-x86_64 >directory-probe.exe
if not "%errorlevel%"=="0" goto fail
if exist no-junction goto fail
mkdir dir-target || goto fail
mkdir dir-links || goto fail
mklink /J dir-links\shortcut "%CD%\dir-target" >nul
if exist dir-links\shortcut\ goto checkdir
if defined GITHUB_ACTIONS goto fail
echo SKIP: filesystem does not support junctions
echo skipped>no-junction
:checkdir
directory-probe.exe
if not "%errorlevel%"=="0" goto fail
echo WINDOWS-DIR PASS
echo WINDOWS-NATIVE PASS
exit /b 0
:fail
echo WINDOWS-NATIVE FAIL, last status %errorlevel%
if defined check echo Failed assertion group: %check%
exit /b 1

:read_live_modules
setlocal EnableDelayedExpansion
set "cli_modules="
set "raw_modules="
set "as_cli_modules="
set /a module_count=0
call :read_one_manifest compiler\main.modules cli_modules raw_modules main_count || exit /b 1
call :read_one_manifest compiler\as.modules as_cli_modules unused_modules as_count || exit /b 1
endlocal & set "live_cli_modules=%cli_modules%" & set "live_raw_modules=%raw_modules%" & set "as_cli_modules=%as_cli_modules%" & exit /b 0
:read_one_manifest
setlocal EnableDelayedExpansion
set "manifest=%~1"
set "one_cli="
set "one_raw="
set /a module_count=0
findstr.exe /r /v /x "compiler/[a-z0-9_][a-z0-9_]*[.]zcr" "%manifest%" >nul
if not "!errorlevel!"=="1" exit /b 1
for /f "delims=" %%M in ('findstr.exe /r /x "compiler/[a-z0-9_][a-z0-9_]*[.]zcr" "%manifest%"') do (
    set /a module_count+=1
    set "module_path=%%M"
    if not "!module_path:~1023,1!"=="" exit /b 1
    if !module_count! gtr 512 exit /b 1
    if not exist "!module_path!" exit /b 1
    set "one_cli=!one_cli! --module-source %%M"
    set "one_raw=!one_raw! --module-source=%%M"
    rem cmd.exe permits 8191 characters; reserve space for the fixed invocation.
    if not "!one_cli:~8000,1!"=="" (
        echo Compiler module arguments exceed the cmd.exe test invocation budget.
        exit /b 1
    )
)
if !module_count! lss 1 exit /b 1
endlocal & set "%~2=%one_cli%" & set "%~3=%one_raw%" & exit /b 0
