# Nova alignment: daily scripts and diagnostics

Run from the repository root:

```sh
python3 -I -B experiments/nova-daily-scripts/acceptance.py
```

This uses the actual `zincar build` and `zincar check` entry points from outside
the source directory, boots the repository toolchain if needed, and keeps
executables and inputs in a temporary directory. A first run can populate the
checkout's normal tool cache. Set `TMPDIR` to an existing writable directory
with spare room if necessary. Verified on native Linux x86-64; this does not
claim other-platform or JIT parity.

## What already works

Both plain and optimized **checked** builds run the existing examples without
an `unsafe` block in application code. This is not a claim that the frontend
defaults to checked mode.

| Workload | Success | Failure |
| --- | --- | --- |
| Argument join | Empty argv, empty argument, spaces, literal `--`, Unicode | Invalid byte argv on POSIX exits 2 with no partial stdout |
| Line filter | File and stdin, exact binary output after a split CRLF, unchanged input file | Oversize physical line 3 exits 1, preserving earlier output and stopping before later records |
| JSONL edit | Stdin; update only top-level `active` while preserving nested values, number spelling and leading/trailing space | Named file; malformed record 2 exits 1, preserving earlier output and reporting a UTF-8 **byte** column |

Compiler rejections check filename, source line and diagnostic topic, not
absolute paths or exact prose. Reassigning an unknown name with `=`, running
two statements together without a separator, and invoking a raw memory
primitive outside an explicit unsafe context are all rejected under
`--safe` and `--safe --opt`. The raw operation already gives an actionable
`unsafe { ... }` hint.

## Gaps to improve, not pinned as desired behavior

- A missing import currently reports `absent.zcr:1: error: cannot read file`
  rather than pointing to line 2 of the importing source. The probe prints
  the observed diagnostic and requires rejection and the missing name; it
  deliberately allows the source location to improve.
- Undefined assignment names could suggest an existing similarly named
  binding when unambiguous, or `:=` when a declaration is intended.
  Same-line parsing errors could suggest a line break as well as `;`.
  The current tests do not claim those hints already exist.

Run this alongside the broader existing tests, not instead of them. No
compiler behavior, golden files, default safety policy, or CI was changed.
