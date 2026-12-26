# Formatting Zincar source

`tools/fmt.zcr` is a deterministic, idempotent `.zcr` source formatter written
in Zincar. It changes only whitespace and line layout: token bytes, comments,
strings, f-strings and line-initial directives keep their original contents
and order. It does not intentionally rewrite expressions or add or remove
semicolons. As new syntax is introduced, parser and behavioral regression
tests are needed to catch whitespace-sensitive changes.

The previously whitespace-compressed compiler sources (`parser`,
`backend_arm64`, `owned_bytes`, `generics`, `owned_file` and `propagate`)
have been reformatted with this tool. The formatter does **not** claim that
every source file in this repository is formatted yet; other files are
normalized incrementally rather than in one unrelated bulk diff.

## Build and run

The standalone native `zincar` on Linux x86-64, macOS arm64 and Windows
x86-64 includes the formatter in the executable:

```sh
zincar fmt --check lib/utf8.zcr
zincar fmt --write path/to/file.zcr
```

The checkout launcher (`./bin/zincar`) does not expose this subcommand.
From a checkout, use the shell wrapper below or build the standalone
formatter directly:

```sh
./bin/zincar build tools/fmt.zcr -o .build/zincar-fmt
./.build/zincar-fmt --check lib/utf8.zcr
```

`tools/fmt.sh` is a small POSIX shell wrapper that builds the same executable
into `.build/zincar-fmt` when needed and runs it from the caller's working
directory:

```sh
./tools/fmt.sh --write path/to/file.zcr
./tools/fmt.sh --check lib tools
```

The tool is written in Zincar. Entry glue (`tools/fmt_cli.zcr` on POSIX,
`tools/fmt_cli_core.zcr` with platform wrappers on Windows) uses
`tools/fmt_core.zcr` for scanning and layout. Windows directory and exclusive
file operations use pure-Zincar Win32 FFI in `tools/fmt_io_windows.zcr`.

## Command line

```
zincar-fmt [--check|--write|--diff] [--eol=auto|lf|crlf] [PATH...]
```

| Invocation | Behavior |
| --- | --- |
| no paths | read standard input, write formatted source to standard output |
| `PATH` | format one explicit file to standard output (or `-` for standard input) |
| `--check` | do not write; print one path per file that would change (sorted, one per line); exit 1 if any differ |
| `--diff` | do not write; print a `---`/`+++`/`@@` preview with `-`/`+` lines and up to three context lines; exit 1 if any differ |
| `--write` | format files in place; unchanged files are not rewritten; requires paths |
| `--backup` | with `--write`, atomically save each changed original as `PATH.bak` before replacing it |
| `--eol=MODE` | force output line endings outside comments to `lf` or `crlf`; `auto` (default) detects per file. `--eol MODE` is also accepted |
| directory path | with `--check`, `--write` or `--diff`, recurse over regular `.zcr` files in deterministic sorted order; hidden entries (names starting `.`) and symlinks are skipped |
| explicit non-`.zcr` file | formatted as an explicit file argument; directory walks only select `.zcr` |

`--check`, `--write` and `--diff` are mutually exclusive. `--write` cannot be
used with standard input (`-` or no paths). Multiple inputs without one of
those modes are rejected. `--help` prints usage and exits 0.

Exit status:

- `0`: success, or `--check`/`--diff` found no differences
- `1`: `--check` or `--diff` found at least one file that needs formatting
- `2`: usage error, refused frozen path, I/O error, or malformed input

## Frozen paths

The formatter never formats the frozen inputs: `seed/`, `seed0/`, `cc/`,
`asm0/`, `bootstrap/**`, and a legacy `bootstrap.lock` if present.

- An explicit path inside a frozen tree (or `bootstrap.lock`) is refused with
  exit 2.
- A recursive walk skips frozen subtrees, including when a checkout root is
  recognised by its native `tools/bootstrap.sh` entry (or historical lock).
- Relative paths outside a recognised checkout are also checked by their
  first lexical component.
- Existing parent directories are resolved to their physical location before
  the guard is applied, so a directory symlink cannot hide a frozen subtree.
  Explicit symlink files and entries whose type cannot be established are
  refused; recursive walks skip symlinks and unknown entry types. Path checks
  fail closed when resolution fails. As with ordinary path-based file tools,
  do not mutate directory paths concurrently with a formatter run.

## Style rules

- Indentation is four spaces per brace nesting level. Lines continued inside
  an open `(` or `[` get one additional four-space continuation level.
- Statement semicolons outside `for (...)` headers start a new line; block
  braces expand to a new line with the closing brace aligned to its opening
  level. Empty blocks stay `{}`. Nonempty record values whose first field is
  `name: value` stay inline as `Type { field: value, ... }`.
- `struct` and `enum` declarations place comma-separated fields/variants one
  per line at the declaration indentation.
- `if`/`while`/`for`/`switch`/`match` and function signatures use `if (cond) {`
  and `fn name(...) {`; `} else {` and `else if` stay on one line.
- Binary, comparison, logical and assignment operators have spaces on both
  sides. Commas have no space before and one space after. Colons in
  annotations/fields have no space before and one after.
- Postfix `.`, `?`, member/index punctuation, `::` module paths, `..` ranges
  and generic angle brackets (`Option<T>`) are kept tight.
- Unary `-`, `!`, `~` and pointer/unary `*`/`&` attach to their operand
  (`-1`, `*u8`, `&x`); binary `*` and `&` keep surrounding spaces.
- Single-line block comments and trailing line comments keep their exact
  text; a trailing comment stays on the code line. Multiline block comments
  are emitted byte-for-byte from the source. F-strings and string literals
  are atomic tokens and are not reformatted internally.
- At most one blank line is preserved between tokens; leading and trailing
  blank lines are removed, and a nonempty file ends with one line ending.
  Whitespace-only input formats to an empty file.

Because Zincar allows optional semicolons when a newline terminates a
statement, existing line breaks are preserved (except the canonical joins for
`} else` and `else if`). The formatter adds breaks after statement semicolons,
around expanded braces, and after struct/enum fields, but does not collapse
existing multiline calls, arrays or expressions. Long lines are not wrapped
automatically and expressions are not reordered.

## Safety and idempotence guarantees

- **Whitespace only.** Outside strings, f-strings and comments the formatter
  removes, inserts or normalizes whitespace bytes only. Every token and comment
  is written from its original source slice in order.
- **Lexical validation before output.** The scanner validates string and
  f-string escapes, rejects raw newlines in strings/f-strings, rejects
  unterminated strings, f-strings and block comments, validates integer literal
  suffixes, and checks delimiter balance. The retired `:=` short declaration is
  rejected with a format error; use `let` or `var`. Malformed input exits 2 with a
  `path:line:column` diagnostic and produces no output. This is a conservative
  scanner, not a complete parser; grammar or semantic errors that still have
  balanced delimiters are left for the compiler to report.
- **Atomic in-place writes.** Output is fully built in memory first. `--write`
  formats and validates every target before writing any of them, so a format
  error leaves all targets untouched. Each changed file is written to a
  sibling temporary, closed, `chmod`'d to the original permission bits
  (`0777` plus special bits from `stat`), and published by atomic rename.
  Unchanged files are not rewritten. With `--backup`, each changed file's
  original bytes are first published to `PATH.bak` with the same mode; a
  backup failure stops that file before the formatted replacement is written.
- **Line endings.** By default the formatter detects CRLF versus LF from
  existing whitespace line endings (CRLF when CRLF gaps outnumber LF gaps;
  otherwise LF, which is also the default for single-line files). `--eol=lf`
  or `--eol=crlf` overrides that choice and emits the selected ending outside
  comments. Multiline block comment bytes are preserved as written.
- **Idempotence.** Formatting already-formatted output produces byte-identical
  output. The test suite checks this for all inline fixtures, the compressed
  compiler-source corpus and copied active files.

## Tests

The pure-Zincar suite `tests/fmt.zcr` is registered in `tests/runner.zcr` as
`fmt`:

```sh
./bin/zincar test fmt
```

It covers inline fixtures for functions, control flow, loops, `switch`,
`match`, structs, enums, comments, f-strings, operators, generics, multiline
arrays/calls, CRLF and optional-semicolon input; stdin/stdout and `--check`
behavior; `--write` permissions, CRLF preservation, directory recursion and
atomic no-partial-write behavior; malformed input rejection; the frozen-path
guard; and a corpus including compressed `compiler/` sources and active
`lib/`, `tools/` and `examples/` files copied to scratch. Token-sequence
preservation is checked by comparing a whitespace-insensitive skeleton that
keeps all bytes inside strings, f-strings and comments. No golden snapshot
files are used.

The suite also builds the production parser and compares its AST output before
and after formatting standalone examples, including newline-terminated
statements. This is a differential regression test, not a runtime parser
check or a proof of equivalence for every input; formatter token re-scanning
alone cannot establish equivalence where whitespace affects syntax.
