# Installed Windows x64 single-file run

From the Zincar source directory on Windows x64, with Python and a native
Clang/lld toolchain (found on PATH, in standard LLVM locations, or in MSYS2)
plus the Windows SDK (from Visual Studio Build Tools or a Developer Command
Prompt), install the checkout tools:

```powershell
pwsh -NoProfile -File tools\bootstrap.ps1 -Install
bin\zincar.cmd run example.zcr -- "argument with spaces"
```

This Windows checkout installer is Python-free: PowerShell 7 performs the
native source verification, compiles the JIT runner with Clang/lld-link and
publishes the atomically selected generation under `.build/windows-x86_64/`.
The installer discovers Clang, lld-link, PowerShell 7 and the standard
Visual Studio/Windows Kits include and library directories when they are not
already exposed in the environment. A missing prerequisite is reported before
installation modifies the previous generation. If the toolchain lives outside
the standard locations, set `CLANG`, `LLD_LINK`, `PWSH`, `INCLUDE`/`LIB`,
`VSINSTALLDIR` (or `VCToolsInstallDir`) or `WindowsSdkDir` explicitly.
`bin\zincar.cmd --backend=llvm` also honors `CLANG`, `LLD_LINK`,
`INCLUDE`/`LIB` and `VSINSTALLDIR`. If
compilation or linking fails after preflight, the diagnostic names the failing
phase, tool path and expected include/library environment.

The CMD launcher uses one pinned generation of the installed compiler,
assembler, and `zincar-jit.exe`. It works from a different working directory
through the installed `zincar.cmd`. An older two-tool generation can still
`build`; `run` tells you to reinstall rather than building tools on demand.

Default `run` compiles through the native Windows x64 backend and streams
assembly and executable bytes through anonymous pipes. The runner accepts
the Zincar assembler's PE format, resolves the ordinary Win64 runtime imports,
and maps code RX and data RW after copying/fixing the generated image. Script
execution is in the runner process, separate from CMD. Stdin/stdout/stderr are
the user's original streams. Compilation, assembly, and the default runner
produce no temporary assembly, executable, or cache files. Files explicitly
written by the script are not restricted.

`--safe` (checked subset, the default) or `--raw` (unchecked mode), optimization
(on by default; `--no-opt` disables it and `--opt` remains accepted), and
`--stack=NMiB|compiler` work on both run modes. Do not combine `--safe`
and `--raw`. Put script arguments with either spelling after `--`.
`--native` opts into a temporary executable handled by the OS loader, and
permits native stack options such as `--stack-guard`. The default runner does
not fall back silently to a file or LLVM. Use CMD quoting for shell-sensitive
arguments. Bare `run` does not infer a project or a script.

This is source installation inside the checkout, not a global PATH installer
or a binary-only distribution. `bin\zincar.cmd` also builds `--backend=llvm`
outputs by compiling to an object and linking with `lld-link` against the
Windows SDK, so it does not depend on a one-step Clang temporary file. The
CLI discovers Clang/lld, PowerShell 7 and Visual Studio/Windows Kits paths in
the standard locations used by the installer.
