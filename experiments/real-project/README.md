# zjq — zincar real-CLI experiment

A JSON query / formatter written in zincar (`.zcr`), plus a C reference
implementation that behaves identically. The goal is to stress the language and toolchain with a real program, not to build a big product.

```sh
# build from the repo root
./bin/zincar build experiments/real-project/zjq.zcr --raw \
    --module-source experiments/real-project/jsonparse.zcr \
    --module-source experiments/real-project/jsonchars.zcr -o /tmp/zjq

# pretty by default; -c compact; -q takes a path; omit FILE or pass - to read stdin
printf '{"a":[1,{"b":"x"}]}' | /tmp/zjq
printf '{"a":[1,{"b":"x"}]}' | /tmp/zjq -c -q '.a[1].b'

# fast integration smoke: module import, two working directories, stdin and a Unicode filename
python3 tests/zjq_smoke.py

# differential comparison: compile both sides, run 259 cases, compare stdout/stderr/exit codes byte by byte
# run from the repository root; the driver enters experiments/real-project itself
bin/zincar run experiments/real-project/run_compare.zcr --raw -- "$PATH"            # full
bin/zincar run experiments/real-project/run_compare.zcr --raw -- --quick "$PATH"    # skip big inputs
```
On Windows x64, from the checkout root:

```bat
python -I -B tools/bootstrap.py --install
bin\zincar.cmd build experiments/real-project/zjq.zcr --raw ^
    --module-source experiments/real-project/jsonparse.zcr ^
    --module-source experiments/real-project/jsonchars.zcr -o zjq.exe
zjq.exe --help
```

The Windows CI runs the same JSON checks using that installed toolchain.

For tools that need the tree, `jsonparse::parse(input, arena)` is a raw
(`unsafe`) API. Supply a separate, writable, eight-byte-aligned arena and
keep both buffers alive and unchanged while reading `Ok(root)`. The
module does no file or terminal I/O. `Err(offset, message)` carries a byte
offset and diagnostic; there is no output pointer or nullable root to check.

`zjsonlint` needs only the verdict. It passes a bounded input slice to
`jsonparse::validate(input)`, which owns its temporary arena and returns
`Valid()` or `Invalid(offset, message)`. No tree pointer leaves that call.
The smoke tests build the validator with `--safe` on POSIX and Windows:

```sh
./bin/zincar build experiments/real-project/zjsonlint.zcr --safe \
    --module-source experiments/real-project/jsonparse.zcr \
    --module-source experiments/real-project/jsonchars.zcr -o /tmp/zjsonlint
/tmp/zjsonlint experiments/real-project/corpus/valid/array.json
```

On Windows use `bin\zincar.cmd build` with the same source and `--safe`,
and an `.exe` output. Success is silent (exit 0), invalid input returns 1,
and usage or input I/O errors return 2.

This checks the validator's slice and enum usage, not the whole JSON
parser. The parser's arena and pointers are trusted implementation code.
The CLI also uses explicit `unsafe` blocks for the startup ABI and
diagnostics; neither the default build mode nor `zjq` changes.

Supported objects: object / array / string (with `\uXXXX` and surrogate pairs) / integers /
true / false / null. **Floats and exponents are not supported** (they report `floats are not supported`),
numbers are emitted as they appear in the input, and strings are re-escaped canonically after decoding. Path syntax: `.a.b`,
`.a[0].b`, `[0]`; an empty path or `.` means the root. Keys in a path cannot contain `.` or `[`,
and empty keys are not addressable yet — that is the boundary of this query syntax subset, not a boundary of JSON parsing.

| exit code | meaning |
|---|---|
| 0 | success |
| 1 | JSON parse error |
| 2 | usage / read-file / path-syntax error |
| 3 | path not found |

## Files

| path | contents |
|---|---|
| `zjq.zcr` | CLI, serialization and path queries |
| `jsonparse.zcr` | Shared parser and result types |
| `zjsonlint.zcr` | Independent JSON file validator using the same parser |
| `jsonchars.zcr` | Named module for shared character rules |
| `ref.c` | single-file C99 reference implementation, no third-party libraries |
| `corpus/valid` | 20 valid corpus files (nesting, escapes, Unicode, surrogate pairs, depth 200/256, 141 KiB document) |
| `corpus/invalid` | 22 invalid corpus files (syntax errors, invalid escapes, control characters, too deep, out of subset) |
| `run_compare.zcr` | compiles both sides + byte-for-byte differential comparison on 259 cases |
| `FINDINGS.md` | language / toolchain observations, minimal reproductions, performance data |
| `probes/` | the minimal reproductions and differential fuzz script referenced by FINDINGS |

`run_compare.zcr` also generates the 262144 / 262145-byte boundary inputs at run time; those two files
are not written into corpus.

## zscan: a portable recursive text search

```sh
./bin/zincar build experiments/real-project/zscan.zcr --safe -o /tmp/zscan
/tmp/zscan 'example text' PATH_TO_DIRECTORY
python3 -I -B tests/zscan_smoke.py
```

Windows x64 uses `bin\zincar.cmd build experiments/real-project/zscan.zcr
--safe -o zscan.exe` after installing the source-built compiler.

`zscan TEXT DIR` searches for a literal, case-sensitive byte sequence in
regular files ending in lowercase `.txt`. Empty text matches every readable
eligible file. It emits each matching path once, using `/` as the directory
separator relative to `DIR`. Paths sort by their complete byte strings, not
by a platform's locale or directory enumeration order. There are no patterns,
text decoding, or regexes. The file search reads in chunks and carries the
matched prefix across chunk boundaries; it does not load a whole file.

Exit status is 0 for any matches, 1 with no output for no matches, and 2 for
a usage, I/O or capacity failure, with a diagnostic on stderr. Reads stop
at the first match per file. Scanning failures produce no partial match
list: paths are collected before any results are written. A failing stdout
write can still leave partial output. Limits are 4,096 bytes of search text,
paths fitting in a 4,096-byte buffer including NUL, and 64 directory levels
below the root. Matching paths grow in reusable `lib/pathlist.zcr` storage
as far as available mapping resources allow. A matching path
with CR or LF is rejected because the output is one path per line.

This uses normalized directory entry types: only confirmed directories and
regular files are opened below the supplied root. Symlinks, Windows reparse
entries reported as links, unknown types and special files are skipped.
The root itself is the path supplied by the user, resolved normally by the OS;
ancestor components and mount points are not restricted. This tool is for
ordinary local directories, not a sandbox for trees being changed during
the scan. Its checked slices, bounded buffers and status checks do not
eliminate the trusted runtime operations needed for argv, directory handles
or NUL-terminated path strings.
