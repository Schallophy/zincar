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

# Determinism: two runs must produce identical bytes.
src="$ROOT/translate/tests/cases/int_arith.c"
"$ZTR" "$src" --entry main --module tmod -o "$TMP/d1.zcr" >/dev/null 2>&1
"$ZTR" "$src" --entry main --module tmod -o "$TMP/d2.zcr" >/dev/null 2>&1
if cmp -s "$TMP/d1.zcr" "$TMP/d2.zcr"; then
    echo "PASS determinism"; pass=$((pass+1))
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

echo "translate tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
