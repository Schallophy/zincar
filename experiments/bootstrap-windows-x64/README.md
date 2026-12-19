# Windows x64 minimal bootstrap root (P1 experiment)

This experiment is separate from the default build and frozen anchors. It does
not build the Zincar compiler or retire the existing seed. It demonstrates the
entry path a future Windows Zincar seed can use:

| Executed stage | Text input | Result |
| --- | --- | --- |
| Initial materialization (test driver only) | `hex0.hex` | Native x64 `hex0.exe` |
| `hex0.exe` | `hex1.hex` | Native x64 `hex1.exe` |
| `hex1.exe` | `as0.hex1` | Native x64 `as0.exe` |
| `as0.exe` | `example.s` | Native x64 PE32+ console program |
| Resulting program | None | `hello, win-x64\n` on stdout and exit 42 |

The tools take bytes on stdin and write bytes on stdout. The Windows command

```powershell
python -I -B tests/windows_hex_root.py --require-native -v
```

creates a disposable directory, converts only the initial hex bytes itself,
then invokes each generated PE via the normal Windows loader. Python is the
test driver, not a later compiler or assembler. No SDK, Python interpreter,
C compiler, linker, existing Zincar program, or Wine is invoked by the
generated stages. If using a development runner, report it separately from
the command above. Native validation is required before calling this an
accepted Windows route. A development run may use `--runner wine64`
where available; this cannot satisfy `--require-native`.

## What to audit

- `hex0.hex` contains only auditable hex bytes. `hex0` accepts hex pairs,
  whitespace between pairs, and whole-line or trailing `#` comments between
  pairs. It limits input to 65,536 bytes and emits no bytes for malformed input.
- `hex1` adds `:name` label definitions and `@name` signed, little-endian
  rel32 fixups from the end of each four-byte field. Names are 1–8 ASCII
  letters, digits, or underscores and are case-sensitive. It allows up to
  32 labels and 32 references. The `@read` in `as0.hex1` resolves a real
  call to the stage's input routine, rather than an unused test label.
- `as0` accepts a small subset of GNU-style Intel-syntax x64 assembly: the
  directives and instructions in `example.s`, `jmp label`, and labels with
  the above bounds. Lines may use LF or CRLF; indentation and trailing spaces
  are ignored, but instruction spelling and internal spacing match the
  table in `as0.s`. `mov ecx,` and `mov r8d,` take signed decimal
  imm32 values. The table's imports are ordinary Win32 functions. Strings
  support `\n`, `\r`, `\t`, `\0`, `\\`, and `\"`. The PE entry
  label must be `_start` at the start of text. No alternate spelling,
  expression evaluator, general relocation/linker, CAS syntax, or unsupported
  instruction is silently accepted.
- Both decoders and the assembler reject invalid input with status 1 and no
  output. I/O errors use status 2; an output stream can already have accepted
  bytes if a later write fails. The programs tolerate short reads/writes.
- `pe.inc` is a compact [PE32+](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format)
  layout with RX text and non-executable writable data, zero timestamps, and
  a conventional position-independent image with an empty base-relocation
  block (two ABSOLUTE padding entries). No platform policy, system settings,
  or signing enforcement is changed. The Windows loader, kernel, and the
  five named KERNEL32 imports are inside the platform trust boundary.
  `boot_io.inc` documents the [Win64 calling convention](https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention)
  used for stdin/stdout/exit.
- `hex0.s`, `hex1.s`, `as0.s`, and their `.inc` files are
  **non-normative audit listings**, not bootstrap inputs and not needed to
  run the chain. For an independent development cross-check, GNU
  `as --64 -o stage.o stage.s` followed by
  `objcopy -O binary -j .text stage.o stage.exe` assembles the listing
  with no linker. The resulting PE should match the same stage rebuilt
  from the normative text.

The bootstrap executables are 5,120 bytes each, including the 512-byte
header, a 4,096-byte text region shared with a template in `as0`, and a
512-byte raw import/data region. This is a deliberately bounded first
stage, not a claim of minimum byte count. The executable digests are
pinned by the test; no binary executables are tracked in Git.

Next milestone: compile a genuine Windows x64 Zincar bridge, then show a
full from-source compiler build against the existing self-hosted chain.
