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
