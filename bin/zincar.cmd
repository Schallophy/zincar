@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Run from the checkout or kit root containing rt\.
if /i "%~1"=="--help" goto global_help
if /i "%~1"=="-h" goto global_help
if /i "%~1"=="run" goto run
set "report="
set "checking="
set "inspecting="
set "query="
set "cabi="
set "abimode=--emit=coff-asm"
if /i "%~1"=="emit-c-abi" set "cabi=1"
if /i "%~1"=="stack-report" set "report=--stack-report"
if /i "%~1"=="check" set "checking=1"
if /i "%~1"=="inspect" (
    set "checking=1"
    set "inspecting=1"
)
if /i not "%~1"=="build" if not defined checking if not defined report if not defined cabi goto usage
if /i "%~2"=="--help" goto command_help
if /i "%~2"=="-h" goto command_help
if "%~2"=="" goto usage
set "src=%~2"
set "out=%~dpn2.exe"
set "optflag=--opt"
set "flags="
set "safety="
set "listed_flags="
set "listed_paths="
set "stack="
set "use_llvm="
set "llvm_o=-O2"
shift /1
shift /1
:options
if "%~1"=="" goto build
if defined inspecting (
    set "inspectarg=%~1"
    goto inspect_option
)
:ordinary_option
if /i "%~1"=="-o" if not defined cabi goto output
if /i "%~1"=="--opt" goto opt
if /i "%~1"=="--no-opt" goto no_opt
if /i "%~1"=="--safe" goto safe
if /i "%~1"=="--raw" goto raw
if defined cabi if /i "%~1"=="--backend" goto abi_backend_value
if defined cabi if /i "%~1"=="--target" goto abi_target_value
if defined cabi if /i "%~1"=="--backend=llvm" goto abi_llvm
if defined cabi if /i "%~1"=="--backend=native" goto abi_native
if defined cabi if /i "%~1"=="--target=windows-x86_64" goto abi_target
if /i "%~1"=="--module-source" goto module_source
if defined cabi goto usage
if /i "%~1"=="--backend=llvm" goto backend_llvm
if /i "%~1"=="--backend=native" goto backend_native
if /i "%~1"=="--backend" goto backend_value
if /i "%~1"=="--target=windows-x86_64" goto target_ok
if /i "%~1"=="--target" goto target_value
if /i "%~1"=="--stack-guard" goto guard
if /i "%~1"=="--stack" goto stack
goto usage
:inspect_option
if /i "%inspectarg%"=="--symbol" goto inspect_query_value
if /i "%inspectarg%"=="--callers" goto inspect_query_value
if /i "%inspectarg:~0,9%"=="--symbol=" goto inspect_query
if /i "%inspectarg:~0,10%"=="--callers=" goto inspect_query
goto ordinary_option
:inspect_query_value
if defined query goto usage
if "%~2"=="" goto usage
set query="%inspectarg%=%~2"
shift /1
shift /1
goto options
:inspect_query
if defined query goto usage
set query="%~1"
shift /1
goto options
:abi_backend_value
if /i "%~2"=="llvm" set "abimode=--emit=llvm"
if /i "%~2"=="native" set "abimode=--emit=coff-asm"
if /i not "%~2"=="llvm" if /i not "%~2"=="native" goto usage
goto abi_two_tokens
:abi_target_value
if /i not "%~2"=="windows-x86_64" goto usage
:abi_two_tokens
shift /1
goto abi_target
:abi_llvm
set "abimode=--emit=llvm"
goto abi_target
:abi_native
set "abimode=--emit=coff-asm"
:abi_target
shift /1
goto options
:opt
set "optflag=--opt"
set "llvm_o=-O2"
shift /1
goto options
:no_opt
set "optflag=--no-opt"
set "llvm_o=-O0"
shift /1
goto options
:backend_llvm
set "use_llvm=1"
shift /1
goto options
:backend_native
set "use_llvm="
shift /1
goto options
:backend_value
if /i "%~2"=="llvm" goto backend_value_llvm
if /i "%~2"=="native" goto backend_value_native
goto usage
:backend_value_llvm
set "use_llvm=1"
shift /1
shift /1
goto options
:backend_value_native
set "use_llvm="
shift /1
shift /1
goto options
:target_value
if /i not "%~2"=="windows-x86_64" goto usage
shift /1
:target_ok
shift /1
goto options
:safe
if "%safety%"=="raw" goto safety_conflict
if not defined safety set "flags=%flags% --safe"
set "safety=safe"
shift /1
goto options
:raw
if "%safety%"=="safe" goto safety_conflict
rem Raw is the compiler fallback mode; leave its cache and tool argv unchanged.
set "safety=raw"
shift /1
goto options
:safety_conflict
echo zincar: --safe and --raw are mutually exclusive 1>&2
exit /b 2
:module_source
if defined report goto usage
if "%~2"=="" goto usage
set listed_flags=%listed_flags% "--module-source=%~2"
set listed_paths=%listed_paths% "%~2"
shift /1
shift /1
goto options
:guard
if defined checking goto usage
if defined report goto usage
set "flags=%flags% --stack-guard"
shift /1
goto options
:stack
if defined checking goto usage
if defined stack goto usage
rem Treat the value as data. Only a validated decimal MiB or the fixed
rem "compiler"/"auto" words can be expanded into the compiler command line below.
setlocal EnableDelayedExpansion
set "arg=%~2"
if "!arg!"=="compiler" goto stackok
rem Win64 auto is parsed so the compiler can report the unproven OS boundary.
if "!arg!"=="auto" goto stackok
if not "!arg:~-3!"=="MiB" goto usage
set "digits=!arg:~0,-3!"
if not defined digits goto usage
if "!digits:~0,1!"=="0" goto usage
if not "!digits:~4!"=="" goto usage
rem An empty variable has different substitution semantics in Wine cmd.
set "bad=x!digits!"
for %%D in (0 1 2 3 4 5 6 7 8 9) do set "bad=!bad:%%D=!"
if not "!bad!"=="x" goto usage
if !digits! GTR 1024 goto usage
:stackok
endlocal & set "stack=--stack=%arg%"
shift /1
shift /1
goto options
:output
if defined checking goto usage
if defined report goto usage
if "%~2"=="" goto usage
set "out=%~2"
shift /1
shift /1
goto options
:run
for %%I in ("%~dp0..\lib") do set "stdlib=%%~fI"
set "tools=%~dp0"
set "cache=%~dp0..\.build\windows-x86_64"
if not exist "%cache%\current" goto run_selected
call :pin || goto missing
set "tools=%cache%\%generation%\"
:run_selected
if not exist "%tools%zincar-jit.exe" goto missing
if not exist "%tools%zincar1.exe" goto missing
if not exist "%tools%zincar-as.exe" goto missing
"%tools%zincar-jit.exe" "%tools%zincar1.exe" "%tools%zincar-as.exe" "%stdlib%" %*
exit /b %errorlevel%
:build
if not defined safety set "flags=%flags% --safe"
set "flags=%optflag%%flags%"
rem cmd's MOVE and DEL need native separators for output and sidecar paths.
set "out=%out:/=\%"
if not defined checking if not defined cabi if not defined report if exist "%out%\" goto usage
if not defined checking if defined listed_paths for %%O in ("%out%") do for %%I in (%listed_paths%) do if /i "%%~fI"=="%%~fO" goto listed_collision
rem Use the toolchain repository/kit library, not the project directory.
for %%I in ("%~dp0..\lib") do set "stdlib=%%~fI"
set "stdlib=%stdlib:\=/%"
rem A standalone kit keeps both tools beside this driver.
set "generation="
set "tools=%~dp0"
set "cache=%~dp0..\.build\windows-x86_64"
if not exist "%cache%\current" goto selected
call :pin || goto missing
set "tools=%cache%\%generation%\"
:selected
if not exist "%tools%zincar1.exe" goto missing
if defined cabi goto cabi_emit
if defined checking goto check_selected
if defined use_llvm goto llvm_emit
if not exist "%tools%zincar-as.exe" goto missing
if defined report goto report
set "receipt="
set "enablecache="
set "stamp=%out%.zincar-cache"
if defined listed_flags goto compile
if not defined generation goto compile
"%tools%zincar1.exe" --win-cache-check "%out%" "%stamp%" - "%tools%zincar-as.exe" "%generation%" "%CD%/" "%src%" "--stdlib-root=%stdlib%" %flags% %stack% >nul 2>nul
if "%errorlevel%"=="0" goto hit
if "%errorlevel%"=="3" set "enablecache=1"
goto compile
:listed_collision
echo zincar: -o points at a listed module source 1>&2
exit /b 2
:check_selected
if defined inspecting goto inspect_selected
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 --emit=ir "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" %flags% %listed_flags% >nul
exit /b %errorlevel%
:inspect_selected
if defined use_llvm goto usage
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 --inspect "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" %flags% %listed_flags% %query%
exit /b %errorlevel%
:cabi_emit
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 %abimode% "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" --c-abi %flags% %listed_flags%
exit /b %errorlevel%
:llvm_emit
set "buildtmp=%out%.%RANDOM%-%RANDOM%"
if exist "%buildtmp%.ll" exit /b 1
if exist "%buildtmp%.exe" exit /b 1
if exist "%buildtmp%.obj" exit /b 1
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 --emit=llvm "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" %flags% %listed_flags% >"%buildtmp%.ll"
if not "%errorlevel%"=="0" goto failed_llvm
set "clang="
if defined CLANG set "clang=%CLANG%"
if not defined clang if exist "%ProgramFiles%\LLVM\bin\clang.exe" set "clang=%ProgramFiles%\LLVM\bin\clang.exe"
if not defined clang call set "winpf86=%%ProgramFiles(x86)%%"
if not defined clang if exist "%winpf86%\LLVM\bin\clang.exe" set "clang=%winpf86%\LLVM\bin\clang.exe"
if not defined clang if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\Programs\LLVM\bin\clang.exe" set "clang=%LOCALAPPDATA%\Programs\LLVM\bin\clang.exe"
if not defined clang for %%C in (clang.exe) do if not "%%~$PATH:C"=="" set "clang=%%~$PATH:C"
if not defined clang if exist "C:\msys64\usr\bin\clang.exe" set "clang=C:\msys64\usr\bin\clang.exe"
if not defined clang if exist "C:\msys64\clang64\bin\clang.exe" set "clang=C:\msys64\clang64\bin\clang.exe"
if not defined clang if exist "C:\msys64\mingw64\bin\clang.exe" set "clang=C:\msys64\mingw64\bin\clang.exe"
if not defined clang if exist "C:\msys64\ucrt64\bin\clang.exe" set "clang=C:\msys64\ucrt64\bin\clang.exe"
if defined clang goto llvm_have_clang
echo zincar: --backend=llvm requires clang on PATH or in Program Files\LLVM\bin (or set CLANG) 1>&2
goto failed_llvm
:llvm_have_clang
set "lld="
if defined LLD_LINK set "lld=%LLD_LINK%"
if not defined lld for %%D in ("%clang%") do if exist "%%~dpDlld-link.exe" set "lld=%%~dpDlld-link.exe"
if not defined lld for %%L in (lld-link.exe) do if not "%%~$PATH:L"=="" set "lld=%%~$PATH:L"
if not defined lld if exist "%ProgramFiles%\LLVM\bin\lld-link.exe" set "lld=%ProgramFiles%\LLVM\bin\lld-link.exe"
if not defined lld if exist "C:\msys64\usr\bin\lld-link.exe" set "lld=C:\msys64\usr\bin\lld-link.exe"
if defined lld goto llvm_have_lld
echo zincar: --backend=llvm requires lld-link.exe beside clang or on PATH (or set LLD_LINK) 1>&2
goto failed_llvm
:llvm_have_lld
if not defined LIB call :llvm_setup_vsdev
if defined vsdev if exist "%vsdev%" call "%vsdev%" -arch=x64 -host_arch=x64 >nul 2>nul
if not defined LIB echo zincar: --backend=llvm requires the Windows SDK libraries (LIB/INCLUDE); set them explicitly or run from a Developer Command Prompt or install Visual Studio Build Tools 1>&2
rem MSYS2 Clang rejects backslash temporary paths; pass forward-slash paths.
for %%F in ("%buildtmp%.ll") do set "clang_ll=%%~fF"
for %%F in ("%buildtmp%.obj") do set "clang_obj=%%~fF"
for %%F in ("%buildtmp%.exe") do set "clang_out=%%~fF"
set "clang_ll=%clang_ll:\=/%"
set "clang_obj=%clang_obj:\=/%"
set "clang_out=%clang_out:\=/%"
"%clang%" --target=x86_64-pc-windows-msvc -Wno-override-module %llvm_o% -c "%clang_ll%" -o "%clang_obj%"
if "%errorlevel%"=="0" goto llvm_compiled
echo zincar: --backend=llvm Clang compilation failed with %clang% 1>&2
goto failed_llvm
:llvm_compiled
"%lld%" /entry:mainCRTStartup /subsystem:console /Brepro /defaultlib:libcmt /defaultlib:oldnames "/out:%clang_out%" "%clang_obj%"
if "%errorlevel%"=="0" goto llvm_linked
echo zincar: --backend=llvm lld-link failed with %lld%; check LIB and the Windows SDK 1>&2
goto failed_llvm
:llvm_linked
move /y "%buildtmp%.exe" "%out%" >nul
if not "%errorlevel%"=="0" goto failed_llvm
if exist "%buildtmp%.ll" del "%buildtmp%.ll"
if exist "%buildtmp%.obj" del "%buildtmp%.obj"
if exist "%buildtmp%.exe" del "%buildtmp%.exe"
exit /b 0
:failed_llvm
if exist "%buildtmp%.ll" del "%buildtmp%.ll"
if exist "%buildtmp%.obj" del "%buildtmp%.obj"
if exist "%buildtmp%.exe" del "%buildtmp%.exe"
exit /b 1
:compile
rem cmd.exe redirection is binary. Never publish a partial PE on failure.
set "buildtmp=%out%.%RANDOM%-%RANDOM%"
if exist "%buildtmp%.s" exit /b 1
if exist "%buildtmp%.exe" exit /b 1
if exist "%buildtmp%.receipt" exit /b 1
if exist "%buildtmp%.stamp" exit /b 1
if defined enablecache set receipt="--source-receipt=%buildtmp%.receipt"
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 --emit=coff-asm "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" %receipt% %flags% %stack% %listed_flags% >"%buildtmp%.s"
if not "%errorlevel%"=="0" goto failed
"%tools%zincar-as.exe" "%buildtmp%.s" --target=windows-x86_64 >"%buildtmp%.exe"
if not "%errorlevel%"=="0" goto failed
if defined enablecache if exist "%buildtmp%.receipt" "%tools%zincar1.exe" --win-cache-seal "%buildtmp%.exe" "%buildtmp%.stamp" "%buildtmp%.receipt" "%tools%zincar-as.exe" "%generation%" "%CD%/" "%src%" "--stdlib-root=%stdlib%" %flags% %stack% >nul 2>nul
if not "%errorlevel%"=="0" if exist "%buildtmp%.stamp" del "%buildtmp%.stamp"
move /y "%buildtmp%.exe" "%out%" >nul
if not "%errorlevel%"=="0" goto failed
if defined listed_flags if exist "%stamp%" del "%stamp%"
if exist "%buildtmp%.stamp" move /y "%buildtmp%.stamp" "%stamp%" >nul 2>nul
if exist "%buildtmp%.stamp" del "%buildtmp%.stamp"
if exist "%buildtmp%.receipt" del "%buildtmp%.receipt"
del "%buildtmp%.s"
exit /b 0
:hit
echo "%out%" is up to date
exit /b 0
:report
"%tools%zincar1.exe" "%src%" --target=windows-x86_64 "--stdlib-root=%stdlib%" "--source-cwd=%CD%/" %report% %flags% %stack%
exit /b %errorlevel%
:failed
if exist "%buildtmp%.receipt" del "%buildtmp%.receipt"
if exist "%buildtmp%.stamp" del "%buildtmp%.stamp"
if exist "%buildtmp%.s" del "%buildtmp%.s"
if exist "%buildtmp%.exe" del "%buildtmp%.exe"
exit /b 1
:pin
rem Read once, then use the same complete pair even if an install races us.
rem Never expand file contents as a command or path before validation.
setlocal EnableDelayedExpansion
set "id="
set /p "id=" <"!cache!\current" || exit /b 1
rem Keep the value defined while stripping hex digits. If it becomes empty
rem before f, CMD can expand the next substitution to literal text.
set "bad=x!id!"
for %%C in (0 1 2 3 4 5 6 7 8 9 a b c d e f) do set "bad=!bad:%%C=!"
set "bad=!bad:~1!"
if defined bad exit /b 1
if "!id:~63,1!"=="" exit /b 1
if not "!id:~64!"=="" exit /b 1
endlocal & set "generation=%id%"
exit /b 0
:missing
echo Run pwsh -NoProfile -File tools\bootstrap.ps1 -Install from the Windows checkout or use a complete kit. 1>&2
exit /b 1
:global_help
if not "%~2"=="" goto usage
if not "%2"=="" goto usage
goto help
:command_help
if not "%~3"=="" goto usage
if not "%3"=="" goto usage
:help
call :print_usage
exit /b 0
:usage
call :print_usage 1>&2
exit /b 2
:print_usage
echo Usage: zincar.cmd run [--native] source.zcr [--no-opt] [--safe^|--raw] -- [script args...]
echo Usage: zincar.cmd stack-report source.zcr [--no-opt] [--safe^|--raw] [--stack NMiB or compiler or auto]
echo Usage: zincar.cmd inspect source.zcr [--symbol=NAME ^| --callers=NAME] [--module-source PATH ...]
echo Usage: zincar.cmd check source.zcr [--no-opt] [--safe^|--raw] [--module-source PATH ...]
echo Usage: zincar.cmd build source.zcr [--module-source PATH ...] [-o program.exe] [--backend native or llvm] [--target=windows-x86_64] [--no-opt] [--safe^|--raw] [--stack-guard] [--stack NMiB or compiler or auto]
echo Usage: zincar.cmd emit-c-abi source.zcr [--backend native or llvm] [--no-opt] [--safe^|--raw]
echo        --safe / --raw  checked subset ^(default^) / raw mode; mutually exclusive
echo        -h, --help  show this help without building
exit /b 0
:llvm_setup_vsdev
set "vsdev="
if defined VSINSTALLDIR if exist "%VSINSTALLDIR%\Common7\Tools\VsDevCmd.bat" set "vsdev=%VSINSTALLDIR%\Common7\Tools\VsDevCmd.bat"
if defined vsdev goto :eof
call set "winpf86=%%ProgramFiles(x86)%%"
if defined winpf86 for /d %%Y in ("%winpf86%\Microsoft Visual Studio\*") do call :llvm_vsdev_year "%%~Y"
call set "winpf=%%ProgramFiles%%"
if not defined vsdev if defined winpf for /d %%Y in ("%winpf%\Microsoft Visual Studio\*") do call :llvm_vsdev_year "%%~Y"
goto :eof
:llvm_vsdev_year
if defined vsdev goto :eof
for %%E in (BuildTools Community Professional Enterprise Preview) do if not defined vsdev if exist "%~1\%%E\Common7\Tools\VsDevCmd.bat" set "vsdev=%~1\%%E\Common7\Tools\VsDevCmd.bat"
goto :eof
