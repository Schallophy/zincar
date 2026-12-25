# Installed Windows x64 single-file run

From the Zincar source directory on Windows x64, with Python, Clang, and a
Windows SDK available for installation:

```cmd
python -I -B tools\bootstrap.py --install
bin\zincar.cmd run example.zcr -- "argument with spaces"
```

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
or a binary-only distribution.
