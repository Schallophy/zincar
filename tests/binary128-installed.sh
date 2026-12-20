#!/bin/sh
# Run from the chosen native installation root, not the workflow checkout.
set -eu
if [ "$#" -ne 1 ]; then echo 'usage: sh tests/binary128-installed.sh TARGET' >&2; exit 2; fi
target=$1
case "$target" in
    macos-aarch64)
        test -s .build/jit-tools.json
        test -x .build/zincar1.aarch64
        test -x .build/zincar-as.aarch64
        test -x .build/jitc.macos-aarch64
        test -x .build/jit_runner.macos-aarch64
        ;;
    linux-x86_64)
        test -s .build/jit-linux-tools.json
        test -x .build/zincar1
        test -x .build/zincar-as
        ;;
    macos-x86_64)
        test -x .build/zincar1.macos
        test -x .build/zincar-as.macos
        ;;
    *) echo "Unsupported native matrix entry: $target" >&2; exit 2 ;;
esac
if [ -n "${GITHUB_SHA:-}" ]; then test "$(git rev-parse HEAD)" = "$GITHUB_SHA"; fi
test -x ./bin/zincar
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/zincar-f128-ci.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
native=0
jit=0
while read -r mode case extra; do
    test -z "$extra"
    case "$case" in ''|*[!a-z0-9-]*) exit 2 ;; esac
    case "$mode" in native|both) ;; *) exit 2 ;; esac
    source="experiments/binary128/$case.zcr"
    test -f "$source"
    output="$work/$case"
    printf 'binary128 %s native --safe --opt: %s\n' "$target" "$case"
    ./bin/zincar build "$source" --safe --opt -o "$output"
    test -x "$output"
    "$output"
    native=$((native + 1))
    if [ "$mode" = both ]; then
        printf 'binary128 %s JIT --safe: %s\n' "$target" "$case"
        ./bin/zincar run "$source" --safe
        printf 'binary128 %s JIT --safe --opt: %s\n' "$target" "$case"
        ./bin/zincar run "$source" --safe --opt
        jit=$((jit + 2))
    fi
done < tests/binary128-installed.cases
test "$native" -gt 0
test "$jit" -gt 0
printf 'BINARY128 INSTALLED PASS %s: %s native + %s JIT\n' "$target" "$native" "$jit"
