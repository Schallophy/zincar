#!/bin/sh
# Feature-level C -> Zincar translation tests.
# Requires: clang-18 (reference C compiler), the built zincartr converter,
# and a built zincar compiler (./bin/zincar from tools/bootstrap.py --install).
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/ztr-tests.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0
pass=0

for src in "$ROOT/translate/tests/cases"/*.c; do
    name=$(basename "$src" .c)
    dir="$TMP/$name"
    mkdir -p "$dir"
    if ! "$CLANG" -std=c99 --target=x86_64-unknown-linux-gnu -O0 "$src" -o "$dir/ref" >"$dir/clang.log" 2>&1; then
        echo "FAIL $name: reference C compile failed"; cat "$dir/clang.log"; fail=$((fail+1)); continue
    fi
    "$dir/ref"; rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "FAIL $name: reference C exited $rc"; fail=$((fail+1)); continue
    fi
    if ! "$ZTR" "$src" --entry main --module tmod -o "$dir/tmod.zcr" >"$dir/ztr.log" 2>&1; then
        echo "FAIL $name: conversion failed"; cat "$dir/ztr.log"; fail=$((fail+1)); continue
    fi
    if grep -Fq 'ztr_' "$dir/tmod.zcr"; then
        invented=""
        for ident in $(grep -oE 'ztr_[A-Za-z0-9_]*' "$dir/tmod.zcr" | sort -u); do
            if ! grep -Fqw "$ident" "$src"; then
                invented=$ident
                break
            fi
        done
        if [ -n "$invented" ]; then
            echo "FAIL $name: generated source contains translator-invented $invented"; fail=$((fail+1)); continue
        fi
    fi
    cat > "$dir/root.zcr" <<'EOR'
use tmod
fn main() i64 {
    unsafe { return tmod::main(); }
}
EOR
    if ! "$ZINCAR" build "$dir/root.zcr" --target=linux-x86_64 \
            --module-source "$dir/tmod.zcr" -o "$dir/zin" >"$dir/zincar.log" 2>&1; then
        echo "FAIL $name: Zincar compile failed"; head -20 "$dir/zincar.log"; fail=$((fail+1)); continue
    fi
    "$dir/zin"; zrc=$?
    if [ "$zrc" -ne 0 ]; then
        echo "FAIL $name: Zincar program exited $zrc"; fail=$((fail+1)); continue
    fi
    echo "PASS $name"
    pass=$((pass+1))
done

# Scalar float/double cases: reference uses IEEE round-to-nearest without
# contraction or fast-math; translated modules run on native and LLVM
# default/--opt configurations where the LLVM host clang is available.
for src in "$ROOT/translate/tests/cases"/float_*.c; do
    name=$(basename "$src" .c)
    dir="$TMP/float-$name"
    mkdir -p "$dir"
    if ! "$CLANG" -std=c99 --target=x86_64-unknown-linux-gnu -O2 \
            -ffp-contract=off -fno-fast-math "$src" -o "$dir/ref" >"$dir/clang.log" 2>&1; then
        echo "FAIL $name (float): reference C compile failed"; head -20 "$dir/clang.log"; fail=$((fail+1)); continue
    fi
    "$dir/ref"; rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "FAIL $name (float): reference C exited $rc"; fail=$((fail+1)); continue
    fi
    if ! "$ZTR" "$src" --entry main --module tmod -o "$dir/tmod.zcr" >"$dir/ztr.log" 2>&1; then
        echo "FAIL $name (float): conversion failed"; head -20 "$dir/ztr.log"; fail=$((fail+1)); continue
    fi
    if grep -Fq 'ztr_' "$dir/tmod.zcr"; then
        echo "FAIL $name (float): generated source contains a ztr_ artifact"; fail=$((fail+1)); continue
    fi
    cat > "$dir/root.zcr" <<'EOR'
use tmod
fn main() i64 {
    unsafe { return tmod::main(); }
}
EOR
    for cfg in "native-default|" "native-opt|--opt" "llvm-default|--backend=llvm" "llvm-opt|--backend=llvm --opt"; do
        label=${cfg%%|*}
        flags=${cfg#*|}
        case "$label" in
            llvm-*)
                if ! command -v clang >/dev/null 2>&1; then
                    echo "SKIP $name (float, $label): clang unavailable"
                    continue
                fi
                ;;
        esac
        # shellcheck disable=SC2086
        if ! "$ZINCAR" build "$dir/root.zcr" --target=linux-x86_64 $flags \
                --module-source "$dir/tmod.zcr" -o "$dir/zin-$label" \
                >"$dir/build-$label.log" 2>&1; then
            echo "FAIL $name (float, $label): Zincar compile failed"
            head -20 "$dir/build-$label.log"; fail=$((fail+1)); continue
        fi
        "$dir/zin-$label"; zrc=$?
        if [ "$zrc" -ne 0 ]; then
            echo "FAIL $name (float, $label): Zincar program exited $zrc"; fail=$((fail+1)); continue
        fi
        echo "PASS $name (float, $label)"
        pass=$((pass+1))
    done
done

# Bit-exact float differential checksum against the C reference, exercising
# f32_to_bits/f64_to_bits output across literals, arithmetic, conversions,
# comparisons/NaN truthiness, signed zero, subnormals and control flow.
float_diff_src="$ROOT/translate/tests/float/differential.c"
float_diff_root="$ROOT/translate/tests/float/root.zcr.in"
float_diff_entries="diff_f32_arith diff_f64_arith diff_f32_pred diff_f64_pred diff_f32_select diff_f64_select diff_float_short_circuit diff_float_while_count diff_float_do_count diff_float_for_count diff_f32_from_i64 diff_f64_from_i64 diff_f32_from_u64 diff_f64_from_u64 diff_f32_to_i64 diff_f64_to_i64 diff_f32_to_u64 diff_f64_to_u64 diff_f32_from_f64 diff_f64_from_f32 diff_f32_truth diff_f64_truth diff_f32_bool_cast diff_f64_bool_cast diff_f32_constant diff_f64_constant"
if "$CLANG" -std=c99 -O2 -ffp-contract=off -fno-fast-math -DFLOAT_REF_MAIN \
        --target=x86_64-unknown-linux-gnu "$float_diff_src" \
        -o "$TMP/float-diff-ref" >"$TMP/float-diff-c.log" 2>&1 &&
   "$TMP/float-diff-ref" >"$TMP/float-diff-expected.txt" 2>"$TMP/float-diff-ref.err" &&
   [ "$(wc -l < "$TMP/float-diff-expected.txt" | tr -d ' ')" -eq 1 ] &&
   grep -Eq '^[0-9a-f]{16}$' "$TMP/float-diff-expected.txt"; then
    expected=$(cat "$TMP/float-diff-expected.txt")
    entry_args=""
    for entry in $float_diff_entries; do entry_args="$entry_args --entry $entry"; done
    # shellcheck disable=SC2086
    if ! "$ZTR" "$float_diff_src" $entry_args --module tmod \
            -o "$TMP/float-diff-tmod.zcr" >"$TMP/float-diff-ztr.log" 2>&1; then
        echo "FAIL float differential: conversion failed"; head -20 "$TMP/float-diff-ztr.log"; fail=$((fail+1))
    elif grep -Fq 'ztr_' "$TMP/float-diff-tmod.zcr"; then
        echo "FAIL float differential: generated source contains a ztr_ artifact"; fail=$((fail+1))
    else
        sed "s/@EXPECTED@/0x${expected}/g" "$float_diff_root" > "$TMP/float-diff-root.zcr"
        if ! grep -Fq "0x${expected}u64" "$TMP/float-diff-root.zcr"; then
            echo "FAIL float differential: checksum substitution failed"; fail=$((fail+1))
        else
            for cfg in "native-default|" "native-opt|--opt" "llvm-default|--backend=llvm" "llvm-opt|--backend=llvm --opt"; do
                label=${cfg%%|*}
                flags=${cfg#*|}
                case "$label" in
                    llvm-*)
                        if ! command -v clang >/dev/null 2>&1; then
                            echo "SKIP float differential ($label): clang unavailable"
                            continue
                        fi
                        ;;
                esac
                # shellcheck disable=SC2086
                if ! "$ZINCAR" build "$TMP/float-diff-root.zcr" --target=linux-x86_64 $flags \
                        --module-source "$TMP/float-diff-tmod.zcr" \
                        -o "$TMP/float-diff-$label" >"$TMP/float-diff-build-$label.log" 2>&1; then
                    echo "FAIL float differential ($label): Zincar compile failed"
                    head -20 "$TMP/float-diff-build-$label.log"; fail=$((fail+1)); continue
                fi
                "$TMP/float-diff-$label"; drc=$?
                if [ "$drc" -ne 0 ]; then
                    echo "FAIL float differential ($label): checksum $expected mismatch (exit $drc)"
                    fail=$((fail+1)); continue
                fi
                echo "PASS float differential ($label): bits match C reference $expected"
                pass=$((pass+1))
            done
        fi
    fi
else
    echo "FAIL float differential: reference compile/run failed"
    cat "$TMP/float-diff-c.log" 2>/dev/null
    cat "$TMP/float-diff-ref.err" 2>/dev/null
    fail=$((fail+1))
fi

# Float generated-source shape: exact bit literals, explicit condition
# comparisons and no translator artifact names.
if "$ZTR" "$ROOT/translate/tests/cases/float_control.c" --entry main --module float_shape \
        -o "$TMP/float-shape.zcr" >"$TMP/float-shape.log" 2>&1 &&
   grep -Fq 'f32_from_bits(0x' "$TMP/float-shape.zcr" &&
   grep -Fq 'f64_from_bits(0x' "$TMP/float-shape.zcr" &&
   grep -Eq 'if \(.* != f64_from_bits\(0x0000000000000000u64\)\)' "$TMP/float-shape.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/float-shape.zcr"; then
    echo "PASS float source shape"; pass=$((pass+1))
else
    echo "FAIL float source shape"; cat "$TMP/float-shape.log"
    [ ! -f "$TMP/float-shape.zcr" ] || cat "$TMP/float-shape.zcr"
    fail=$((fail+1))
fi

# Float CLI feature summary and help text advertise the supported subset.
if "$ZTR" --list-features 2>&1 | grep -Fq 'C float -> f32' &&
   "$ZTR" --list-features 2>&1 | grep -Fq 'long double' &&
   "$ZTR" --help 2>&1 | grep -Fq 'Scalar C float/double'; then
    echo "PASS float CLI feature list"; pass=$((pass+1))
else
    echo "FAIL float CLI feature list"; fail=$((fail+1))
fi
# Constant arrays use native literals without changing fallback initialization.
if "$ZTR" "$ROOT/translate/tests/cases/array_initializers.c" --entry main --module arrays \
        -o "$TMP/arrays.zcr" >"$TMP/arrays.log" 2>&1 &&
   grep -Fq 'dense: [3]i8 = [5, -7, 127];' "$TMP/arrays.zcr" &&
   grep -Fq 'converted: [3]u8 = [1, 255, 17];' "$TMP/arrays.zcr" &&
   grep -Fq 'truth: [2]bool = [false, true];' "$TMP/arrays.zcr" &&
   grep -Fq 'partial: [4]i32 = [9, 6, 0, 0];' "$TMP/arrays.zcr" &&
   grep -Fq 'designated: [6]u8 = [0, 255, 0, 0, 1, 0];' "$TMP/arrays.zcr" &&
   grep -Fq 'omitted: [4]bool = [false, false, true, false];' "$TMP/arrays.zcr" &&
   grep -Fq 'sparse_large: [33]i32 = [];' "$TMP/arrays.zcr" &&
   grep -Fq 'sparse_effect: [5]i32 = [];' "$TMP/arrays.zcr" &&
   grep -Fq 'effect: [2]i32 = [];' "$TMP/arrays.zcr"; then
    echo "PASS native constant array literals"; pass=$((pass+1))
else
    echo "FAIL native constant array literals"; cat "$TMP/arrays.log"
    [ ! -f "$TMP/arrays.zcr" ] || cat "$TMP/arrays.zcr"
    fail=$((fail+1))
fi

# Typed enum constants keep their C enum integer type and avoid redundant
# truncation at matching destinations.
if "$ZTR" "$ROOT/translate/tests/cases/structs_enums.c" --entry main --module enums \
        -o "$TMP/enums.zcr" >"$TMP/enums.log" 2>&1 &&
   grep -Fq 'pub const RED: u32 = 1;' "$TMP/enums.zcr" &&
   grep -Fq 'pub const BLUE: u32 = 6;' "$TMP/enums.zcr" &&
   grep -Fq 'var c: u32 = self::BLUE;' "$TMP/enums.zcr" &&
   ! grep -Eq 'self::(RED|GREEN|BLUE)\.trunc_|(-9223372036854775807 - 1)' "$TMP/enums.zcr"; then
    echo "PASS typed enum constants"; pass=$((pass+1))
else
    echo "FAIL typed enum constants"; cat "$TMP/enums.log"
    [ ! -f "$TMP/enums.zcr" ] || cat "$TMP/enums.zcr"
    fail=$((fail+1))
fi

# Run the independent owned-source materializer contract.
if ZTR="$ZTR" ZINCAR="$ZINCAR" CLANG="$CLANG" sh "$ROOT/translate/tests/source-handoff.sh"; then
    echo "PASS Zincar source materialization"; pass=$((pass+1))
else
    echo "FAIL Zincar source materialization"; fail=$((fail+1))
fi

# Side-effecting subscripts are evaluated once in compound assignments, while
# constant indexes and direct statement assignments stay compact.
if "$ZTR" "$ROOT/translate/tests/cases/sequenced_assignments.c" --entry main --module tmod \
        -o "$TMP/sequenced.zcr" >"$TMP/sequenced.log" 2>&1 &&
   grep -Eq 'let idx[0-9]+: i64 = self::next\(\);' "$TMP/sequenced.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/sequenced.zcr"; then
    echo "PASS side-effecting subscript temporaries"; pass=$((pass+1))
else
    echo "FAIL side-effecting subscript temporaries"; cat "$TMP/sequenced.log"
    [ ! -f "$TMP/sequenced.zcr" ] || cat "$TMP/sequenced.zcr"
    fail=$((fail+1))
fi

# C labels sharing one body use a single native Zincar case list.
if "$ZTR" "$ROOT/translate/tests/cases/switch_labels.c" --entry main --module shared_labels \
        -o "$TMP/shared-labels.zcr" >"$TMP/shared-labels.log" 2>&1 &&
   grep -Fq 'case 1, 2, 3 {' "$TMP/shared-labels.zcr" &&
   grep -Fq 'case 4, 6 {' "$TMP/shared-labels.zcr"; then
    echo "PASS shared switch label source"; pass=$((pass+1))
else
    echo "FAIL shared switch label source"; cat "$TMP/shared-labels.log"
    [ ! -f "$TMP/shared-labels.zcr" ] || cat "$TMP/shared-labels.zcr"
    fail=$((fail+1))
fi

# Source-shape assertions complement the runtime checks in readable.c.
# Do not freeze formatting, local spellings, or the entire generated file.
if "$ZTR" "$ROOT/translate/tests/cases/readable.c" --entry sum_even --module readable \
        -o "$TMP/readable.zcr" >"$TMP/readable.log" 2>&1 &&
   grep -Eq 'for [(]var i: i64 = 1; i <= [[:alnum:]_]+; i = ' "$TMP/readable.zcr" &&
   grep -Eq 'if [(].* != 0[)]' "$TMP/readable.zcr" &&
   ! grep -Eq '(ztr_i64|ztr_set_|while [(]1[)]|[)] != 0[)] != 0)' "$TMP/readable.zcr"; then
    echo "PASS readable scalar source"; pass=$((pass+1))
else
    echo "FAIL readable scalar source"; cat "$TMP/readable.log"
    [ ! -f "$TMP/readable.zcr" ] || cat "$TMP/readable.zcr"
    fail=$((fail+1))
fi

# Parameter names are part of readable output, not a reason to change C semantics.
if "$ZTR" "$ROOT/translate/tests/cases/parameter_names.c" --entry plain --entry written \
        --entry addressed --entry reserved --module names -o "$TMP/names.zcr" >"$TMP/names.log" 2>&1 &&
   grep -Fq 'pub fn plain(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'pub fn written(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'pub fn addressed(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'pub fn reserved(module_v: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'var n_local_v: i64 = n;' "$TMP/names.zcr" &&
   grep -Fq 'let n_local: *i64 = alloc(8);' "$TMP/names.zcr" &&
   ! grep -Fq 'zarg_' "$TMP/names.zcr"; then
    echo "PASS readable parameter names"; pass=$((pass+1))
else
    echo "FAIL readable parameter names"; cat "$TMP/names.log"
    [ ! -f "$TMP/names.zcr" ] || cat "$TMP/names.zcr"
    fail=$((fail+1))
fi

# Exercise both native for and while fallback through the same output.
if "$ZTR" "$ROOT/translate/tests/cases/for_preserve.c" --entry main --module loops \
        -o "$TMP/for-source.zcr" >"$TMP/for-source.log" 2>&1 &&
   grep -Fq 'for (var i: i64 = 1; i <= n; i = i + 1)' "$TMP/for-source.zcr" &&
   grep -Fq 'for (step = 0; step < 4; step = step + 1)' "$TMP/for-source.zcr" &&
   grep -Fq 'for (;;) {' "$TMP/for-source.zcr" &&
   grep -Fq 'while (1) {' "$TMP/for-source.zcr"; then
    echo "PASS native for and fallback source"; pass=$((pass+1))
else
    echo "FAIL native for and fallback source"; cat "$TMP/for-source.log"
    [ ! -f "$TMP/for-source.zcr" ] || cat "$TMP/for-source.zcr"
    fail=$((fail+1))
fi

# C source identifiers beginning with ztr_ are preserved verbatim.
if "$ZTR" "$ROOT/translate/tests/cases/source_names.c" --entry main --module source_names \
        -o "$TMP/source-names.zcr" >"$TMP/source-names.log" 2>&1 &&
   grep -Fq 'ztr_base' "$TMP/source-names.zcr" &&
   grep -Fq 'ztr_add' "$TMP/source-names.zcr" &&
   grep -Fq 'ztr_local' "$TMP/source-names.zcr" &&
   grep -Fq 'ztr_sum' "$TMP/source-names.zcr" &&
   ! grep -Eq 'ztr_base_c|ztr_add_c|ztr_local_v|ztr_sum_v' "$TMP/source-names.zcr"; then
    echo "PASS source names starting with ztr_ are preserved"; pass=$((pass+1))
else
    echo "FAIL source names starting with ztr_ are preserved"; cat "$TMP/source-names.log"
    [ ! -f "$TMP/source-names.zcr" ] || cat "$TMP/source-names.zcr"
    fail=$((fail+1))
fi

# Native safe u64 builtins replace the removed prelude helpers.
if "$ZTR" "$ROOT/translate/tests/cases/uint64_ops.c" --entry main --module u64ops \
        -o "$TMP/u64ops.zcr" >"$TMP/u64ops.log" 2>&1 &&
   grep -Fq 'ushr64(' "$TMP/u64ops.zcr" &&
   grep -Fq 'ushr64(max, 1)' "$TMP/u64ops.zcr" &&
   grep -Fq 'ushr64(high, 31)' "$TMP/u64ops.zcr" &&
   grep -Fq 'ushr64(max, sh)' "$TMP/u64ops.zcr" &&
   ! grep -Fq '& 9223372036854775807' "$TMP/u64ops.zcr" &&
   grep -Fq 'udiv64(' "$TMP/u64ops.zcr" &&
   grep -Fq 'urem64(' "$TMP/u64ops.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/u64ops.zcr" &&
   ! grep -Eq 'fn ztr_(ushr64|udiv64|urem64)|helperCall' "$TMP/u64ops.zcr"; then
    echo "PASS native u64 builtins"; pass=$((pass+1))
else
    echo "FAIL native u64 builtins"; cat "$TMP/u64ops.log"
    [ ! -f "$TMP/u64ops.zcr" ] || cat "$TMP/u64ops.zcr"
    fail=$((fail+1))
fi

# Constant macro guards, do/while(0), identity operations, conversion
# composition and negative literals produce readable source without dropping
# side effects or required C conversions. Runtime behavior is covered by
# source_polish.c and conversion_polish.c.
if "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry macro_loop \
        --module polish -o "$TMP/macro-loop.zcr" >"$TMP/macro-loop.log" 2>&1 &&
   grep -Fq 'while (i < n) {' "$TMP/macro-loop.zcr" &&
   grep -Fq 'bytes_local[0] * 3' "$TMP/macro-loop.zcr" &&
   ! grep -Eq 'while [(]1[)]|(^|[^[:alnum:]_])0 (==|!=) 0' "$TMP/macro-loop.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry once_continue \
        --module polish -o "$TMP/once-continue.zcr" >"$TMP/once-continue.log" 2>&1 &&
   grep -Eq 'if [(]first[0-9]+ == 0[)]' "$TMP/once-continue.zcr" &&
   grep -Fq 'break;' "$TMP/once-continue.zcr" &&
   ! grep -Eq '(^|[^[:alnum:]_])0 (==|!=) 0' "$TMP/once-continue.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry once_break_outer \
        --module polish -o "$TMP/once-break.zcr" >"$TMP/once-break.log" 2>&1 &&
   grep -Fq 'while (1) {' "$TMP/once-break.zcr" &&
   grep -Fq 'break;' "$TMP/once-break.zcr" &&
   ! grep -Eq '(^|[^[:alnum:]_])0 (==|!=) 0' "$TMP/once-break.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry once_nested_loop \
        --module polish -o "$TMP/once-nested.zcr" >"$TMP/once-nested.log" 2>&1 &&
   grep -Fq 'for (var i: i32 = 0; i < n; i = ' "$TMP/once-nested.zcr" &&
   ! grep -Fq 'while (1) {' "$TMP/once-nested.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry once_switch \
        --module polish -o "$TMP/once-switch.zcr" >"$TMP/once-switch.log" 2>&1 &&
   grep -Fq 'switch (v) {' "$TMP/once-switch.zcr" &&
   ! grep -Fq 'while (1) {' "$TMP/once-switch.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry truth_builtins \
        --module polish -o "$TMP/truth-builtins.zcr" >"$TMP/truth-builtins.log" 2>&1 &&
   grep -Fq 'if (x > 0) {' "$TMP/truth-builtins.zcr" &&
   grep -Fq 'if (!(x == -1)) {' "$TMP/truth-builtins.zcr" &&
   ! grep -Fq '!!' "$TMP/truth-builtins.zcr" &&
   ! grep -Fq '__builtin_expect' "$TMP/truth-builtins.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry truth_expect_cond \
        --module polish -o "$TMP/truth-expect.zcr" >"$TMP/truth-expect.log" 2>&1 &&
   grep -Fq 'if (x != 0) {' "$TMP/truth-expect.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry do_cond_side_effect \
        --module polish -o "$TMP/do-side.zcr" >"$TMP/do-side.log" 2>&1 &&
   grep -Fq 'while (1) {' "$TMP/do-side.zcr" &&
   ! grep -Eq '(^|[^[:alnum:]_])0 (==|!=) 0' "$TMP/do-side.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry constant_loops \
        --module polish -o "$TMP/constant-loops.zcr" >"$TMP/constant-loops.log" 2>&1 &&
   grep -Fq 'for (var i: i32 = 0;; i = ' "$TMP/constant-loops.zcr" &&
   grep -Fq 'while (1) {' "$TMP/constant-loops.zcr" &&
   ! grep -Eq '(^|[^[:alnum:]_])1 != 0|(^|[^[:alnum:]_])0 != 0|while [(]0[)]' "$TMP/constant-loops.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/source_polish.c" --entry empty_blocks \
        --module polish -o "$TMP/empty-blocks.zcr" >"$TMP/empty-blocks.log" 2>&1 &&
   grep -Fq 'return 0;' "$TMP/empty-blocks.zcr" &&
   ! grep -Eq '^[[:space:]]+(if|while|for) ' "$TMP/empty-blocks.zcr"; then
    echo "PASS constant folding and loop cleanup"; pass=$((pass+1))
else
    echo "FAIL constant folding and loop cleanup"
    cat "$TMP/macro-loop.log" "$TMP/once-continue.log" "$TMP/once-break.log" \
        "$TMP/once-nested.log" "$TMP/once-switch.log" "$TMP/truth-builtins.log" \
        "$TMP/truth-expect.log" "$TMP/do-side.log" "$TMP/constant-loops.log" \
        "$TMP/empty-blocks.log" 2>/dev/null
    fail=$((fail+1))
fi

if "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry identity_one \
        --module polish -o "$TMP/identity.zcr" >"$TMP/identity.log" 2>&1 &&
   grep -Fq 'return x;' "$TMP/identity.zcr" &&
   ! grep -Fq '.trunc_' "$TMP/identity.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry identity_many \
        --module polish -o "$TMP/identity-many.zcr" >"$TMP/identity-many.log" 2>&1 &&
   grep -Fq 'var f: u32 = x;' "$TMP/identity-many.zcr" &&
   ! grep -Eq 'seed \+ 0|x - 0|x \* 1|x \| 0|x \^ 0|x << 0|x >> 0|x / 1|x & 0xffffffff' "$TMP/identity-many.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry negative_literal \
        --module polish -o "$TMP/negative.zcr" >"$TMP/negative.log" 2>&1 &&
   grep -Fq 'return -7;' "$TMP/negative.zcr" &&
   ! grep -Fq '(0 - ' "$TMP/negative.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry high_add \
        --module polish -o "$TMP/high-add.zcr" >"$TMP/high-add.log" 2>&1 &&
   grep -Fq 'return x + 0xFFFFFFFFFFFFFFFFu64;' "$TMP/high-add.zcr" &&
   ! grep -Fq '.trunc_u64()' "$TMP/high-add.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry high_sub \
        --module polish -o "$TMP/high-sub.zcr" >"$TMP/high-sub.log" 2>&1 &&
   grep -Fq 'return x - 0xFFFFFFFFFFFFFFFFu64;' "$TMP/high-sub.zcr" &&
   ! grep -Fq '.trunc_u64()' "$TMP/high-sub.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry high_mul \
        --module polish -o "$TMP/high-mul.zcr" >"$TMP/high-mul.log" 2>&1 &&
   grep -Fq 'return x * 0x9E3779B185EBCA87u64;' "$TMP/high-mul.zcr" &&
   ! grep -Fq '.trunc_u64()' "$TMP/high-mul.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry negate_min \
        --module polish -o "$TMP/negate-min.zcr" >"$TMP/negate-min.log" 2>&1 &&
   grep -Fq 'return 9223372036854775808u64;' "$TMP/negate-min.zcr" &&
   ! grep -Eq '\.trunc_u64\(\)|-9223372036854775807 - 1' "$TMP/negate-min.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry chain_cast \
        --module polish -o "$TMP/chain.zcr" >"$TMP/chain.log" 2>&1 &&
   grep -Fq 'return (a + b).trunc_u8();' "$TMP/chain.zcr" &&
   ! grep -Fq 'trunc_i32' "$TMP/chain.zcr" &&
   "$ZTR" "$ROOT/translate/tests/cases/conversion_polish.c" --entry conversions_must_stay \
        --module polish -o "$TMP/required.zcr" >"$TMP/required.log" 2>&1 &&
   grep -Fq '300.trunc_u8()' "$TMP/required.zcr" &&
   grep -Fq '(u + 1).trunc_u32()' "$TMP/required.zcr" &&
   grep -Fq '(s / 2).trunc_i32()' "$TMP/required.zcr" &&
   grep -Fq '(s >> 1).trunc_i32()' "$TMP/required.zcr" &&
   grep -Fq '(u + 3).trunc_u32() != 0' "$TMP/required.zcr" &&
   grep -Fq 'var high: u64 = 0x8000000000000000u64;' "$TMP/required.zcr" &&
   ! grep -Eq '\.trunc_u64\(\)|-9223372036854775807 - 1' "$TMP/required.zcr"; then
    echo "PASS conversion and literal cleanup"; pass=$((pass+1))
else
    echo "FAIL conversion and literal cleanup"
    cat "$TMP/identity.log" "$TMP/identity-many.log" "$TMP/negative.log" \
        "$TMP/high-add.log" "$TMP/high-sub.log" "$TMP/high-mul.log" \
        "$TMP/chain.log" "$TMP/required.log" 2>/dev/null
    fail=$((fail+1))
fi

# Determinism: two runs must produce identical bytes for integer and float input.
det_ok=1
for det_src in "$ROOT/translate/tests/cases/int_arith.c" \
               "$ROOT/translate/tests/cases/float_arith.c"; do
    "$ZTR" "$det_src" --entry main --module tmod -o "$TMP/d1.zcr" >/dev/null 2>&1
    "$ZTR" "$det_src" --entry main --module tmod -o "$TMP/d2.zcr" >/dev/null 2>&1
    if ! cmp -s "$TMP/d1.zcr" "$TMP/d2.zcr"; then
        det_ok=0
    fi
done
if [ "$det_ok" -eq 1 ]; then
    echo "PASS determinism (integer and float)"; pass=$((pass+1))
else
    echo "FAIL determinism: outputs differ"; fail=$((fail+1))
fi


# License and comment preservation check.
printf 'Sample License Line\nSecond line\n' > "$TMP/lic.txt"
"$ZTR" "$ROOT/translate/tests/cases/multifile.c" --entry main --module tmod \
    --license-file "$TMP/lic.txt" -o "$TMP/lic.zcr" >"$TMP/lic.log" 2>&1
rc=$?
grep -q '^// Sample License Line$' "$TMP/lic.zcr" && \
grep -q '^// keep this function comment across translation' "$TMP/lic.zcr" && [ "$rc" -eq 0 ]
check=$?
if [ "$check" -eq 0 ]; then echo "PASS license/comment preservation"; pass=$((pass+1)); else echo "FAIL license/comment preservation"; fail=$((fail+1)); fi

# Unsupported inputs must fail loudly and must not create an output file.
for src in "$ROOT/translate/tests/unsupported"/*.c; do
    name=$(basename "$src" .c)
    out="$TMP/$name.zcr"
    rm -f "$out"
    if "$ZTR" "$src" --entry main --module tmod -o "$out" >"$TMP/$name.log" 2>&1; then
        echo "FAIL unsupported/$name: conversion unexpectedly succeeded"; fail=$((fail+1)); continue
    fi
    if [ -e "$out" ]; then
        echo "FAIL unsupported/$name: output file was written despite failure"; fail=$((fail+1)); continue
    fi
    if ! grep -q "error:" "$TMP/$name.log"; then
        echo "FAIL unsupported/$name: no diagnostic emitted"; fail=$((fail+1)); continue
    fi
    expect=""
    case "$name" in
        long_double) expect="long double" ;;
        float_array) expect="floating-point" ;;
        float_struct) expect="floating-point field" ;;
        float_pointer) expect="pointers to floating-point" ;;
        float_pointer_cast) expect="pointers to floating-point" ;;
        float_address) expect="taking the address of floating-point" ;;
        float_global) expect="floating-point global" ;;
        float_libm) expect="external function 'sqrt'" ;;
        float_math_builtin) expect="external function '__builtin_sqrt'" ;;
        float_varargs) expect="variadic function" ;;
        float_complex) expect="complex" ;;
        float_fenv|float_fenv_round) expect="floating-point environment, rounding-mode" ;;
        float_nonstandard) expect="only C float and double" ;;
        float_fpcontract) expect="contraction or fast-math" ;;
    esac
    if [ -n "$expect" ] && ! grep -Fq "$expect" "$TMP/$name.log"; then
        echo "FAIL unsupported/$name: missing diagnostic text: $expect"
        cat "$TMP/$name.log"; fail=$((fail+1)); continue
    fi
    echo "PASS unsupported/$name"; pass=$((pass+1))
done

# Deterministic randomized differential tests against the Clang reference.
if command -v python3 >/dev/null 2>&1; then
    ZTR="$ZTR" ZINCAR="$ZINCAR" CLANG="$CLANG" \
        python3 "$ROOT/translate/tests/random_diff.py" \
        --seed "${ZTR_RANDOM_SEED:-20261219}" --count "${ZTR_RANDOM_CASES:-8}"
    rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "PASS randomized differential tests"; pass=$((pass+1))
    else
        echo "FAIL randomized differential tests"; fail=$((fail+1))
    fi
fi

# Experimental Zincar neutral-dump translator subset (additive until parity).
if [ -x "$ROOT/.build/translate/zincar-ztr" ]; then
    if CDUMP="$ROOT/.build/translate/zincar-cdump" ZTR="$ROOT/.build/translate/zincar-ztr" \
       ZINCAR="$ZINCAR" CLANG="$CLANG" sh "$ROOT/translate/tests/ztr.sh"; then
        echo "PASS neutral-dump translator suite"; pass=$((pass+1))
    else
        echo "FAIL neutral-dump translator suite"; fail=$((fail+1))
    fi
else
    echo "SKIP neutral-dump translator suite (build .build/translate/zincar-ztr to run)"
fi

echo "translate tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
