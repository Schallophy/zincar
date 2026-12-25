#!/bin/sh
# Validate direct local-array address lowering and optimized SROA on the LLVM
# backend, on both the ordinary and optimized Zincar paths.
set -eu
compiler=$1
target=$2
clang_bin=${CLANG:-clang}
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-llvm-address.XXXXXX")
trap 'rm -rf "$work"' EXIT
for variant in default optimized; do
    set --
    if [ "$variant" = optimized ]; then set -- --opt; else set -- --no-opt; fi
    "$compiler" tests/fixtures/llvm-address.zcr "--target=$target" --emit=llvm --safe "$@" > "$work/$variant.ll"
    if [ "$variant" = default ]; then
        awk '
            index($0, "define ") == 1 && index($0, "@\"zero_words\"(") > 0 { body=1; found=1 }
            body && index($0, "store i64 0, ptr %a0") > 0 { zero=1 }
            body && index($0, "getelementptr i8, ptr %a0, i64 24") > 0 { gep=1 }
            body && /^}/ { body=0 }
            END { exit !(found && zero && gep) }' "$work/$variant.ll"
        awk '
            index($0, "define ") == 1 && index($0, "@\"explicit_words\"(") > 0 { body=1; found=1 }
            body && index($0, "getelementptr i8, ptr %a0, i64 0") > 0 { gep=1 }
            body && /^}/ { body=0 }
            END { exit !(found && gep) }' "$work/$variant.ll"
        "$clang_bin" -O3 -Wno-override-module -S -emit-llvm "$work/$variant.ll" -o "$work/$variant-opt.ll"
        for fn in zero_words explicit_words reset_in_loop pointer_helper; do
            awk -v name="$fn" '
                index($0, "define ") == 1 && (index($0, "@\"" name "\"(") > 0 || index($0, "@" name "(") > 0) { body=1; found=1; next }
                body && /^}/ { body=0 }
                body && / alloca / { bad=1 }
                END { exit !(found && !bad) }' "$work/$variant-opt.ll"
        done
    fi
    set --
    case "$target" in
        linux-x86_64) ;;
        macos-aarch64) set -- -nostartfiles -Wl,-e,_start ;;
        macos-x86_64) set -- -arch x86_64 ;;
        *) echo "Unsupported LLVM address test target: $target" >&2; exit 2 ;;
    esac
    for opt in 0 2 z; do
        "$clang_bin" "-O$opt" -Wno-override-module "$@" "$work/$variant.ll" -o "$work/$variant-O$opt"
        rc=0
        "$work/$variant-O$opt" > "$work/stdout" 2> "$work/stderr" || rc=$?
        if [ "$rc" != 42 ] || [ -s "$work/stdout" ] || [ -s "$work/stderr" ]; then
            echo "LLVM address lowering $variant -O$opt: FAIL (exit $rc)" >&2
            exit 1
        fi
    done
    echo "LLVM address lowering $variant: PASS"
done
