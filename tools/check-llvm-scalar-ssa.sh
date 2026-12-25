#!/bin/sh
# Validate small scalar expressions and inline hints on the ordinary and
# optimized LLVM paths.
set -eu
compiler=$1
target=$2
clang_bin=${CLANG:-clang}
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-scalar-ssa.XXXXXX")
trap 'rm -rf "$work"' EXIT
for variant in default optimized; do
    set --
    if [ "$variant" = optimized ]; then set -- --opt; else set -- --no-opt; fi
    "$compiler" tests/fixtures/scalar-ssa.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/$variant.ll"
    if [ "$variant" = default ]; then
        for fn in arithmetic calls constants; do
            awk -v name="$fn" '$0 ~ "^define .*@\"" name "\"\\(" { found=1; body=1 } body && /%t[0-9]+_s = alloca/ { spilled=1 } /^}/ { body=0 } END { exit !(found && !spilled) }' "$work/$variant.ll"
        done
    fi
    "$compiler" tests/fixtures/llvm-inline.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/$variant-inline.ll"
    if [ "$variant" = default ]; then
        for fn in tiny_add tiny_apply tiny_rec; do
            awk -v name="$fn" '
                index($0, "define ") == 1 && index($0, "@\"" name "\"(") > 0 {
                    found=1
                    if (index($0, " alwaysinline") > 0) ok=1
                }
                END { exit !(found && ok) }' "$work/$variant-inline.ll"
        done
        awk '
            index($0, "define ") == 1 && index($0, "@\"wide_sum\"(") > 0 {
                found=1
                if (index($0, " inlinehint") > 0 && index($0, " alwaysinline") == 0) ok=1
            }
            END { exit !(found && ok) }' "$work/$variant-inline.ll"
    fi
    set --
    case "$target" in
        linux-x86_64) ;;
        macos-aarch64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-x86_64) set -- -arch x86_64 ;;
        *) echo "Unsupported LLVM scalar test target: $target" >&2; exit 2 ;;
    esac
    "$clang_bin" -O0 -Wno-override-module "$@" "$work/$variant.ll" -o "$work/$variant"
    rc=0
    "$work/$variant" > "$work/stdout" 2> "$work/stderr" || rc=$?
    if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
        echo "LLVM scalar SSA $variant: FAIL (exit $rc)" >&2
        exit 1
    fi
    echo "LLVM scalar SSA $variant: PASS"
    for opt in 0 2 z; do
        out="$work/$variant-inline-O$opt"
        "$clang_bin" "-O$opt" -Wno-override-module "$@" "$work/$variant-inline.ll" -o "$out"
        rc=0
        "$out" > "$work/stdout" 2> "$work/stderr" || rc=$?
        if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
            echo "LLVM inline hints $variant -O$opt: FAIL (exit $rc)" >&2
            exit 1
        fi
    done
    echo "LLVM inline hints $variant: PASS"
done
root=$(cd "$(dirname "$0")/.." && pwd)
for variant in default optimized; do
    set --
    if [ "$variant" = optimized ]; then set -- --opt; else set -- --no-opt; fi
    "$compiler" "$root/tests/fixtures/scalar-conversions.zcr" "--target=$target" \
        --emit=llvm --safe "$@" "--stdlib-root=$root/lib" > "$work/conversions-$variant.ll"
    set --
    case "$target" in
        linux-x86_64) ;;
        macos-aarch64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-x86_64) set -- -arch x86_64 ;;
        *) echo "Unsupported target: $target" >&2; exit 2 ;;
    esac
    for opt in 0 2 z; do
        out="$work/conversions-$variant-O$opt"
        "$clang_bin" "-O$opt" -Wno-override-module "$@" "$work/conversions-$variant.ll" -o "$out"
        rc=0
        "$out" > "$work/stdout" 2> "$work/stderr" || rc=$?
        if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
            echo "LLVM scalar conversions $variant -O$opt: FAIL (exit $rc)" >&2
            exit 1
        fi
    done
    echo "LLVM scalar conversions $variant: PASS"
done
