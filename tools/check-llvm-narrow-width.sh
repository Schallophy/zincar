#!/bin/sh
# Validate generic narrow-integer width lowering on the ordinary and optimized
# LLVM paths: u32 arithmetic/wrapping/rotate, signed i32 shifts/comparisons,
# u8/u16 truncation, promotion and memory traffic, and mixed u32/i64 boundaries.
set -eu
compiler=$1
target=$2
clang_bin=${CLANG:-clang}
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-llvm-narrow.XXXXXX")
trap 'rm -rf "$work"' EXIT
for variant in default optimized; do
    set --
    if [ "$variant" = optimized ]; then set -- --opt; else set -- --no-opt; fi
    "$compiler" tests/fixtures/llvm-narrow-width.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/$variant.ll"
    "$compiler" tests/fixtures/compound-widths.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/compound-$variant.ll"
    if [ "$variant" = default ]; then
        awk '
            index($0, "define ") == 1 && index($0, "@\"rot13\"(") > 0 { body=1; found=1 }
            body && / shl i32 / { shl32=1 }
            body && / lshr i32 / { shr32=1 }
            body && / or i32 / { or32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && shl32 && shr32 && or32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"wrap32\"(") > 0 { body=1; found=1 }
            body && / add i32 / { add32=1 }
            body && / mul i32 / { mul32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && add32 && mul32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"signed_shift\"(") > 0 { body=1; found=1 }
            body && / icmp slt i32 / { cmp32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && cmp32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"signed_const\"(") > 0 { body=1; found=1 }
            body && / ashr i32 / { ashr32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && ashr32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"signed_cmp\"(") > 0 { body=1; found=1 }
            body && / icmp slt i32 / { slt32=1 }
            body && / icmp sge i32 / { sge32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && slt32 && sge32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"u32_cmp\"(") > 0 { body=1; found=1 }
            body && / icmp ult i32 / { ult32=1 }
            body && / icmp ugt i32 / { ugt32=1 }
            body && /^}/ { body=0 }
            END { exit !(found && ult32 && ugt32) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"u8_u16_mem\"(") > 0 { body=1; found=1 }
            body && / load i8/ { l8=1 }
            body && / store i8/ { s8=1 }
            body && / load i16/ { l16=1 }
            body && / store i16/ { s16=1 }
            body && /^}/ { body=0 }
            END { exit !(found && l8 && s8 && l16 && s16) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"narrow_conv\"(") > 0 { body=1; found=1 }
            body && / trunc i64 .* to i8/ { t8=1 }
            body && / trunc i64 .* to i16/ { t16=1 }
            body && / add i16 / { a16=1 }
            body && /^}/ { body=0 }
            END { exit !(found && t8 && t16 && a16) }' "$work/$variant.ll"
        if grep -q 'and i64 .*4294967295' "$work/$variant.ll"; then
            echo "LLVM narrow width $variant: 64-bit truncation mask survived" >&2
            exit 1
        fi
    fi
    set --
    case "$target" in
        linux-x86_64) ;;
        macos-aarch64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-x86_64) set -- -arch x86_64 ;;
        *) echo "Unsupported LLVM narrow width test target: $target" >&2; exit 2 ;;
    esac
    for opt in 0 2 z; do
        "$clang_bin" "-O$opt" -Wno-override-module "$@" "$work/$variant.ll" -o "$work/$variant-O$opt"
        rc=0
        "$work/$variant-O$opt" > "$work/stdout" 2> "$work/stderr" || rc=$?
        if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
            echo "LLVM narrow width $variant -O$opt: FAIL (exit $rc)" >&2
            exit 1
        fi
        "$clang_bin" "-O$opt" -Wno-override-module "$@" "$work/compound-$variant.ll" -o "$work/compound-$variant-O$opt"
        rc=0
        "$work/compound-$variant-O$opt" > "$work/stdout" 2> "$work/stderr" || rc=$?
        if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
            echo "LLVM compound width $variant -O$opt: FAIL (exit $rc)" >&2
            exit 1
        fi
    done
    echo "LLVM narrow width $variant: PASS"
done
