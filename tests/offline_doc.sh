#!/bin/sh
set -eu
repo=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-doc-test.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM

"$repo/tools/build-doc.sh"
mkdir "$work/bin" "$work/empty"
cp "$repo/.build/zincar-doc" "$work/bin/zincar-doc"
(
    cd "$work/empty"
    PATH="$work/bin" zincar-doc > "$work/intro"
    PATH="$work/bin" zincar-doc --list > "$work/topics"
    PATH="$work/bin" zincar-doc reference > "$work/reference"
    PATH="$work/bin" zincar-doc stdlib > "$work/stdlib"
    PATH="$work/bin" zincar-doc std.io > "$work/stdio"
    PATH="$work/bin" zincar-doc script > "$work/script"
    PATH="$work/bin" zincar-doc platform > "$work/platform"
    status=0
    PATH="$work/bin" zincar-doc ref > "$work/error-out" 2> "$work/error" || status=$?
    test "$status" -eq 2
    test ! -s "$work/error-out"
    status=0
    PATH="$work/bin" zincar-doc ../../etc/passwd > "$work/path-out" 2> "$work/path-error" || status=$?
    test "$status" -eq 2
    test ! -s "$work/path-out"
    test -z "$(ls -A)"
)
cmp "$repo/docs/quickstart.md" "$work/intro"
cmp "$repo/spec/v0.md" "$work/reference"
cmp "$repo/spec/stdlib.md" "$work/stdlib"
cmp "$repo/docs/jit-run.md" "$work/script"
cmp "$repo/spec/platform.md" "$work/platform"
grep -Fx '  intro' "$work/topics"
grep -Fx '  reference' "$work/topics"
grep -Fx "  std.io" "$work/topics"
grep -Fx "## std.io::println" "$work/stdio"
grep -Fx "pub fn println(text: str) i64" "$work/stdio"
grep -Fx "Append one LF; preserve any existing newline. Return 0 or a negative I/O error." "$work/stdio"
grep -Fx "pub unsafe fn close_raw(fd: i64) i64" "$work/stdio"
test "$(grep -c "^## std\.io::" "$work/stdio")" -eq "$(grep -c "^pub .*fn " "$repo/lib/stdio.zcr")"
grep -Fx 'Unknown documentation topic. Run zincar-doc --list.' "$work/error"
cmp "$work/error" "$work/path-error"

if test "$(uname -s)" = Darwin && test -x /usr/bin/sandbox-exec; then
    /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny file-write*)(deny network*)' \
        "$work/bin/zincar-doc" intro | cmp "$repo/docs/quickstart.md" -
fi

# Use a synthetic locale to exercise fresh, stale, and absent entries.
{
    printf '%s\t%s\t%s\n' 'std.io::println' 'Append one LF; preserve any existing newline. Return 0 or a negative I/O error.\n' 'Synthetic fresh description.\nSecond line.\n'
    printf '%s\t%s\t%s\n' 'std.io::eprintln' 'Earlier English prose.\n' 'Synthetic stale description.\n'
    printf '%s\t%s\t%s\n' 'std.io::write_all' 'Write the entire byte view. Return the byte count or a negative error.\n' 'Another fresh description.\n'
} > "$work/catalog.tsv"
"$repo/tools/build-doc.sh" zz-TEST "$work/catalog.tsv"
cp "$repo/.build/zincar-doc" "$work/bin/zincar-doc"
cp "$work/catalog.tsv" "$work/mutation-catalog.tsv"
rm "$work/catalog.tsv"
(
    cd "$work/empty"
    PATH="$work/bin" zincar-doc std.io > "$work/localized-default"
    PATH="$work/bin" zincar-doc --locale en std.io > "$work/explicit-en"
    PATH="$work/bin" zincar-doc --locale zz-TEST std.io > "$work/localized"
    PATH="$work/bin" zincar-doc --locale zz-TEST intro > "$work/localized-intro"
    status=0
    PATH="$work/bin" zincar-doc --locale qq std.io > "$work/no-locale-out" 2> "$work/no-locale-error" || status=$?
    test "$status" -eq 2
    test ! -s "$work/no-locale-out"
    test -z "$(ls -A)"
)
cmp "$work/stdio" "$work/localized-default"
cmp "$work/stdio" "$work/explicit-en"
cmp "$work/intro" "$work/localized-intro"
grep -Fx 'Synthetic fresh description.' "$work/localized"
grep -Fx 'Second line.' "$work/localized"
if grep -F 'Synthetic stale description.' "$work/localized"; then exit 1; fi
if grep -F 'Append one LF; preserve any existing newline.' "$work/localized"; then exit 1; fi
grep -Fx 'Write text and one LF to standard error. Return zero or a negative error.' "$work/localized"
grep -Fx 'Read up to the length of the buffer. Return the byte count, zero at EOF, or a negative error.' "$work/localized"
grep -E '^## |^pub ' "$work/stdio" > "$work/english-signatures"
grep -E '^## |^pub ' "$work/localized" > "$work/localized-signatures"
cmp "$work/english-signatures" "$work/localized-signatures"
grep -Fx 'Documentation locale is not installed.' "$work/no-locale-error"
# Compare default English against the compiler's independent human-facing dump.
"$repo/bin/zincar" build "$repo/compiler/astdump.zcr" --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-ast" "$repo/tools/doc-io-api.zcr" --public-api io "$repo/lib" > "$work/independent-english"
cmp "$work/stdio" "$work/independent-english"

if test "$(uname -s)" = Darwin && test -x /usr/bin/sandbox-exec; then
    /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny file-write*)(deny network*)' \
        "$work/bin/zincar-doc" --locale zz-TEST std.io | cmp "$work/localized" -
fi

# Rebuild only the catalog-linked page from a changed source tree, without
# editing the checkout. Only the changed item's previously fresh text expires.
mkdir "$work/mutated"
cp -R "$repo/lib" "$repo/rt" "$work/mutated"
sed 's/Append one LF; preserve any existing newline\./Append one line feed without removing existing ones./' \
    "$repo/lib/stdio.zcr" > "$work/mutated/lib/stdio.zcr"
"$work/zincar-ast" "$repo/tools/doc-io-api.zcr" --public-api-records io "$work/mutated/lib" > "$work/mutated.index"
"$repo/bin/zincar" build "$repo/tools/doc-embed.zcr" -o "$work/doc-embed"
"$work/doc-embed" "$work/mutated.index" zz-TEST "$work/mutation-catalog.tsv" \
    intro "$repo/docs/quickstart.md" > "$work/doc_pages.zcr"
"$repo/bin/zincar" build "$repo/tools/doc.zcr" --module-source "$work/doc_pages.zcr" -o "$work/bin/zincar-doc"
(
    cd "$work/empty"
    PATH="$work/bin" zincar-doc --locale zz-TEST std.io > "$work/mutated-localized"
)
grep -Fx 'Append one line feed without removing existing ones. Return 0 or a negative I/O error.' "$work/mutated-localized"
grep -Fx 'Another fresh description.' "$work/mutated-localized"
grep -Fx 'Read up to the length of the buffer. Return the byte count, zero at EOF, or a negative error.' "$work/mutated-localized"
if grep -F 'Synthetic fresh description.' "$work/mutated-localized"; then exit 1; fi
grep -E '^## |^pub ' "$work/mutated-localized" > "$work/mutated-signatures"
cmp "$work/english-signatures" "$work/mutated-signatures"
