# Windows ARM64 single-file execution readiness

This prototype does **not** change the installed command, bootstrap selector
or supported-platform matrix. It is not ARM64EC and the x64 runner is
unchanged without the explicit test-build macro.

* The compiler's standard ARM64 COFF assembly goes to clang's integrated
  assembler over stdin. The assembler emits one COFF translation unit to
  stdout. The scoped linker consumes it entirely in memory; it supports
  only the generated ADRP/ADD/LDR address fixups and RVA unwind records,
  with the ARM64 runtime's existing Windows DLL imports. No lld-link, temp
  assembly/object/import libraries or output PE files are required.
* The experimental native runner only accepts classic ARM64 PE, fixed section
  roles and checked RVA extents. It deliberately rejects base relocations,
  TLS and other unsupported tables. The entire image moves as a unit, so
  ADRP/branch displacements and image-relative unwind data remain valid.
  The runner resolves the existing runtime's imports, keeps writable data
  non-executable, flushes the instruction cache, registers the ARM64 unwind
  table and runs the entry on a separate stack. It reuses the Windows
  command-line quoting, console control and fault handling.
* The test-only bridge accepts a size-prefixed fixture through stdin, leaving
  trailing stdin bytes to the compiled script. This is not the public
  protocol: a future installed runner must use separate compiler/image
  pipes so the script receives its original stdin handle unchanged.

Local verification (with LLVM clang and lld-link on PATH or the existing
`ZINCAR_WINDOWS_ARM64_CLANG` / `ZINCAR_WINDOWS_ARM64_LLD` overrides):

```console
python -I -B tests/jit_windows_arm64.py
```

This compares structural acceptance of both linker profiles, checks repeatable
output and rejection of unsupported image formats, and on macOS reruns the
in-memory producer with file writes denied. The independent AOT fixture is
used only by the test and can write scratch files.

On native Windows ARM64 with native Python/LLVM and the Windows SDK, run:

```console
python -I -B tests/jit_windows_arm64.py --native
```

That test builds the probe, verifies its native PE machine, and executes
both AOT-source and streamed-link fixture images in memory with Unicode
and empty arguments, binary stdin/stdout, stderr, a 128 KiB probed stack
frame and exit code checks. This still requires actual hosted results; the
macOS cross-build of the probe is not execution. Production installation,
end-to-end no-write enforcement and console/fault regression require a
separate native acceptance step before enabling the command.
