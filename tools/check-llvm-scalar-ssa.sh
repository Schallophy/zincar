#!/bin/sh
# Validate small scalar expressions on the ordinary and optimized LLVM paths.
set -eu
compiler=$1
target=$2
clang_bin=${CLANG:-clang}
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-scalar-ssa.XXXXXX")
trap 'rm -rf "$work"' EXIT
for variant in default optimized; do
    set --
    if [ "$variant" = optimized ]; then set -- --opt; fi
    "$compiler" tests/fixtures/scalar-ssa.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/$variant.ll"
    if [ "$variant" = default ]; then
        for fn in arithmetic calls constants; do
            awk -v name="$fn" '$0 ~ "^define .*@\"" name "\"\\(" { found=1; body=1 } body && /%t[0-9]+_s = alloca/ { spilled=1 } /^}/ { body=0 } END { exit !(found && !spilled) }' "$work/$variant.ll"
        done
    fi
    set --
    case "$target" in
        linux-x86_64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-aarch64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-x86_64) set -- -arch x86_64 ;;
        *) echo "Unsupported LLVM scalar test target: $target" >&2; exit 2 ;;
    esac
    "$clang_bin" -O0 -Wno-override-module "$@" "$work/$variant.ll" -o "$work/$variant"
    rc=0
    "$work/$variant" > "$work/stdout" 2> "$work/stderr" || rc=$?
    test "$rc" = 42 && test ! -s "$work/stdout" && test ! -s "$work/stderr"
    echo "LLVM scalar SSA $variant: PASS"
done
