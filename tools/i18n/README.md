# English rebaseline tooling

These scripts were used to turn the repository's Chinese documentation,
comments and natural-language messages into English. They are kept so the
same rebaseline can be repeated after a merge brings in new Chinese text.

## Contents

- `string_map.json` — exact Chinese string fragments -> English. The map is
  applied per string literal (never to comments), longest fragment first, so
  the same Chinese diagnostic becomes the same English bytes in `cc/`,
  `seed/`, `compiler/` and the test harnesses.
- `apply_string_map.py` — rewrites string literals in `.py`, `.zcr`, `.c`,
  `.cas`, `.sh` and `.toml` files. Idempotent: already-English strings are
  left alone. Comments are untouched.
- `check_structure.py` — verifies that only comments, docstrings and string
  values changed: compares the working tree with a git base revision with
  comments stripped and string values masked, and reports line-count drift.

## Re-running after a merge

    uv run --python 3.12 python tools/i18n/apply_string_map.py
    rg -n --pcre2 '\p{Han}' -g '!tests/golden/**' .

The second command lists what the map did not cover. Translate the remaining
items by hand (new Linux-only diagnostics, new comments), keeping:

- control flow, exit codes, identifiers, flags, IR/syscall names and paths
  unchanged;
- one physical line per original line where possible — the lexer/parser
  goldens embed source line numbers;
- identical wording in `cc/`, `seed/` and `compiler/` for the same diagnostic.

Then regenerate goldens and re-run the suite:

    ./bin/zincar test lex parse loader codegen selfhost driver front asm macho target --update -j 1
    ./bin/zincar test
    ./bin/zincar test --cached

Some goldens are compared without an `UPDATE` branch and must be refreshed by
hand from the tool's actual output:

- `tests/golden/front/err/inc.err`, `outer.err`
- `tests/golden/macho/x86_64/err/unknown_target.err`
- `tests/golden/syscalls/{open3,sixth-ir,sixth-be}.err`
- `tests/golden/zincaras/*/err/*.err` (only on a Linux host, where that suite runs)

## Verifying a batch of edits

    git add -A
    python3 tools/i18n/check_structure.py <base-rev>

`0 failures` means every change is confined to comments/docstrings/string
values and line counts are intact. Warnings are line-count drift, which is
allowed only when you intend to move source line numbers.

## Refreshing baselines

After the text stabilises, rebuild and update the hashes quoted in
`README.md`, `MAC.md`, `ARCHITECTURE.md` and `spec/`:

    bin/zincar run tools/baseline_hashes.zcr --raw -- "$PATH"

Update only values described as *current*; hashes marked "at Phase 2a/2b"
are historical records and must stay.
