@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined ZINCAR_WINDOWS_ARM64_CLANG for %%I in (clang.exe) do set "ZINCAR_WINDOWS_ARM64_CLANG=%%~$PATH:I"
if not defined ZINCAR_WINDOWS_ARM64_CLANG goto missing
if not exist "%ZINCAR_WINDOWS_ARM64_CLANG%" goto missing
if not exist "%~dp0zincar-jit-arm64.exe" goto incomplete
if not exist "%~dp0zincar1-x64.exe" goto incomplete
for %%I in ("%~dp0..\lib") do set "stdlib=%%~fI"
"%~dp0zincar-jit-arm64.exe" "%~dp0zincar1-x64.exe" "%ZINCAR_WINDOWS_ARM64_CLANG%" "%stdlib%" %*
exit /b %errorlevel%
:missing
echo This experimental Windows ARM64 kit needs native LLVM clang.exe on PATH or ZINCAR_WINDOWS_ARM64_CLANG. 1>&2
exit /b 2
:incomplete
echo Incomplete Windows ARM64 kit: runner and Windows x64 Zincar compiler are required. 1>&2
exit /b 2
