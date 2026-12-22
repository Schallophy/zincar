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
    rg -n --pcre2 '\p{Han}' .

The second command lists what the map did not cover. Translate the remaining
items by hand (new Linux-only diagnostics, new comments), keeping:

- control flow, exit codes, identifiers, flags, IR/syscall names and paths
  unchanged;
- one physical line per original line where possible — inline token, AST and
  diagnostic assertions may embed source line numbers;
- identical wording in `cc/`, `seed/` and `compiler/` for the same diagnostic.

Diagnostics and output expectations are inline in the test suites; there are no
generated golden snapshot files to regenerate. Update the expected assertions in
the affected test program when wording or positions intentionally change, then
run the affected suites and the full strict suite:

    ./bin/zincar test lex parse loader codegen selfhost driver front asm macho target syscalls zincaras -j 1
    ./bin/zincar test
    ./bin/zincar test --cached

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

Update only values described as *current*; hashes marked "at the early optimization milestones"
are historical records and must stay.
