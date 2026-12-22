#!/bin/sh
# Neutral-dump C -> Zincar translator (Zincar implementation) tests.
#
# Requires the C++ adapter (zincar-cdump), the Zincar translator binary
# (zincar-ztr), clang-18 and a built ./bin/zincar.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
CDUMP=${CDUMP:-"$ROOT/.build/translate/zincar-cdump"}
ZTR=${ZTR:-"$ROOT/.build/translate/zincar-ztr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/ztr-zcr.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0
pass=0

ok() {
    if [ "$1" -eq 0 ]; then
        echo "PASS $2"
        pass=$((pass + 1))
    else
        echo "FAIL $2"
        fail=$((fail + 1))
    fi
}

if [ ! -x "$CDUMP" ]; then
    echo "FAIL adapter missing: $CDUMP"
    exit 1
fi
if [ ! -x "$ZTR" ]; then
    echo "FAIL translator missing: $ZTR"
    exit 1
fi
if [ ! -x "$ZINCAR" ]; then
    echo "FAIL zincar missing: $ZINCAR"
    exit 1
fi

# --- CLI surface -----------------------------------------------------------
"$ZTR" --version 2>&1 | grep -Fq 'neutral dump schema 1'
ok $? "zincar-ztr --version"
"$ZTR" --help 2>&1 | grep -Fq 'usage: zincar-ztr' &&
    "$ZTR" --help 2>&1 | grep -Fq -- '--entry NAME' &&
    "$ZTR" --help 2>&1 | grep -Fq -- '--license-file FILE' &&
    "$ZTR" --help 2>&1 | grep -Fq -- '--source-handoff' &&
    "$ZTR" --help 2>&1 | grep -Fq 'Scalar C float/double'
ok $? "zincar-ztr --help"
"$ZTR" --list-features 2>&1 | grep -Fq 'integer types' &&
    "$ZTR" --list-features 2>&1 | grep -Fq 'pointers' &&
    "$ZTR" --list-features 2>&1 | grep -Fq 'C float -> f32' &&
    "$ZTR" --list-features 2>&1 | grep -Fq 'long double' &&
    "$ZTR" --list-features 2>&1 | grep -Fq -- '--source-handoff'
ok $? "zincar-ztr --list-features"
"$CDUMP" --version 2>&1 | grep -Fq 'Clang' &&
    "$CDUMP" --help 2>&1 | grep -Fq 'usage: zincar-cdump'
ok $? "zincar-cdump --version/--help"

# Usage and malformed-input failures are loud, exit non-zero, write no output.
"$ZTR" >"$TMP/noargs.log" 2>&1
rc=$?
[ "$rc" -eq 2 ] && grep -Fq 'zincar-ztr:' "$TMP/noargs.log"
ok $? "usage error exits 2 with diagnostic"
printf 'not a dump\n' > "$TMP/bad.dump"
rm -f "$TMP/bad.zcr"
"$ZTR" "$TMP/bad.dump" --entry main -o "$TMP/bad.zcr" >"$TMP/bad.log" 2>&1
rc=$?
[ "$rc" -ne 0 ] && [ ! -e "$TMP/bad.zcr" ] && grep -Fq 'malformed' "$TMP/bad.log"
ok $? "malformed dump rejected without output"
"$ZTR" "$TMP/bad.dump" --entry main --module tmod >"$TMP/noout.log" 2>&1
[ $? -eq 2 ] && grep -Fq 'no output file' "$TMP/noout.log"
ok $? "missing -o exits 2"

# --- covered positive cases -------------------------------------------------
# Non-float integer/pointer/array/struct/control-flow cases; the three scalar
# float fixtures are exercised with IEEE reference flags below.
COVERED="array_initializers control_flow conversion_polish for_moving_bound for_preserve functions_globals int_arith loop_sequencing loop_writer loops_do memops multifile native_compound parameter_names pointers_arrays promotion_boundaries readable scalar_compound_values semantics_edges sequenced_assignments source_names source_polish strings_misc structs_enums switch_labels uint64_ops"

for name in $COVERED; do
    src="$ROOT/translate/tests/cases/$name.c"
    dir="$TMP/$name"
    mkdir -p "$dir"
    if ! "$CLANG" -std=c99 --target=x86_64-unknown-linux-gnu -O0 "$src" -o "$dir/ref" >"$dir/clang.log" 2>&1; then
        echo "FAIL $name: reference C compile failed"; head -5 "$dir/clang.log"; fail=$((fail + 1)); continue
    fi
    "$dir/ref"; rrc=$?
    if ! "$CDUMP" "$src" --target x86_64-unknown-linux-gnu -I "$ROOT/translate/tests/cases" -o "$dir/dump" >"$dir/cdump.log" 2>&1; then
        echo "FAIL $name: frontend adapter failed"; head -5 "$dir/cdump.log"; fail=$((fail + 1)); continue
    fi
    if ! "$ZTR" "$dir/dump" --entry main --module tmod -o "$dir/tmod.zcr" >"$dir/ztr.log" 2>&1; then
        echo "FAIL $name: translation failed"; head -5 "$dir/ztr.log"; fail=$((fail + 1)); continue
    fi
    if grep -Fq 'unsafe module tmod;' "$dir/tmod.zcr"; then :; else
        echo "FAIL $name: missing unsafe module header"; fail=$((fail + 1)); continue
    fi
    if grep -Fq 'ztr_' "$dir/tmod.zcr"; then
        invented=""
        for ident in $(grep -oE 'ztr_[A-Za-z0-9_]*' "$dir/tmod.zcr" | sort -u); do
            if ! grep -Fqw "$ident" "$src"; then invented=$ident; break; fi
        done
        if [ -n "$invented" ]; then
            echo "FAIL $name: invented identifier $invented"; fail=$((fail + 1)); continue
        fi
    fi
    "$ZTR" "$dir/dump" --entry main --module tmod -o "$dir/tmod2.zcr" >/dev/null 2>&1
    if ! cmp -s "$dir/tmod.zcr" "$dir/tmod2.zcr"; then
        echo "FAIL $name: nondeterministic output"; fail=$((fail + 1)); continue
    fi
    cat > "$dir/root.zcr" <<'EOR'
use tmod
fn main() i64 {
    unsafe { return tmod::main(); }
}
EOR
    if ! "$ZINCAR" build "$dir/root.zcr" --target=linux-x86_64 \
            --module-source "$dir/tmod.zcr" -o "$dir/zin" >"$dir/build.log" 2>&1; then
        echo "FAIL $name: Zincar compile failed"; head -10 "$dir/build.log"; fail=$((fail + 1)); continue
    fi
    "$dir/zin"; zrc=$?
    if [ "$zrc" -ne "$rrc" ]; then
        echo "FAIL $name: Zincar exited $zrc, C reference $rrc"; fail=$((fail + 1)); continue
    fi
    echo "PASS $name (neutral-dump translator)"
    pass=$((pass + 1))
done

# Representative optimized builds and the LLVM backend on the generated source.
for name in readable control_flow structs_enums conversion_polish; do
    dir="$TMP/$name"
    [ -f "$dir/tmod.zcr" ] || continue
    for cfg in "opt|--opt" "llvm|--backend=llvm"; do
        label=${cfg%%|*}
        flags=${cfg#*|}
        if [ "$label" = "llvm" ] && ! command -v clang >/dev/null 2>&1; then
            echo "SKIP $name ($label): clang unavailable"
            continue
        fi
        # shellcheck disable=SC2086
        if ! "$ZINCAR" build "$dir/root.zcr" --target=linux-x86_64 $flags \
                --module-source "$dir/tmod.zcr" -o "$dir/zin-$label" >"$dir/build-$label.log" 2>&1; then
            echo "FAIL $name ($label): Zincar compile failed"; head -10 "$dir/build-$label.log"; fail=$((fail + 1)); continue
        fi
        "$dir/zin-$label"; zrc=$?
        if [ "$zrc" -ne 0 ]; then
            echo "FAIL $name ($label): exited $zrc"; fail=$((fail + 1)); continue
        fi
        echo "PASS $name ($label)"; pass=$((pass + 1))
    done
done

# --- scalar float/double cases ---------------------------------------------
for src in "$ROOT/translate/tests/cases"/float_*.c; do
    name=$(basename "$src" .c)
    dir="$TMP/$name"
    mkdir -p "$dir"
    if ! "$CLANG" -std=c99 --target=x86_64-unknown-linux-gnu -O2 \
            -ffp-contract=off -fno-fast-math "$src" -o "$dir/ref" >"$dir/clang.log" 2>&1; then
        echo "FAIL $name (float): reference C compile failed"; head -5 "$dir/clang.log"; fail=$((fail + 1)); continue
    fi
    "$dir/ref"; rrc=$?
    if ! "$CDUMP" "$src" --target x86_64-unknown-linux-gnu \
            -I "$ROOT/translate/tests/cases" -o "$dir/dump" >"$dir/cdump.log" 2>&1; then
        echo "FAIL $name (float): frontend adapter failed"; head -5 "$dir/cdump.log"; fail=$((fail + 1)); continue
    fi
    if ! "$ZTR" "$dir/dump" --entry main --module tmod -o "$dir/tmod.zcr" >"$dir/ztr.log" 2>&1; then
        echo "FAIL $name (float): translation failed"; head -5 "$dir/ztr.log"; fail=$((fail + 1)); continue
    fi
    if ! grep -Fq 'unsafe module tmod;' "$dir/tmod.zcr" ||
       grep -Fq 'ztr_' "$dir/tmod.zcr"; then
        echo "FAIL $name (float): invalid module header or translator artifact"; fail=$((fail + 1)); continue
    fi
    if ! grep -Fq 'f32_from_bits(0x' "$dir/tmod.zcr"; then
        echo "FAIL $name (float): missing exact f32 literal"; fail=$((fail + 1)); continue
    fi
    "$ZTR" "$dir/dump" --entry main --module tmod -o "$dir/tmod2.zcr" >/dev/null 2>&1
    if ! cmp -s "$dir/tmod.zcr" "$dir/tmod2.zcr"; then
        echo "FAIL $name (float): nondeterministic output"; fail=$((fail + 1)); continue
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
                --module-source "$dir/tmod.zcr" -o "$dir/zin-$label" >"$dir/build-$label.log" 2>&1; then
            echo "FAIL $name (float, $label): Zincar compile failed"; head -10 "$dir/build-$label.log"; fail=$((fail + 1)); continue
        fi
        "$dir/zin-$label"; zrc=$?
        if [ "$zrc" -ne "$rrc" ]; then
            echo "FAIL $name (float, $label): Zincar exited $zrc, C reference $rrc"; fail=$((fail + 1)); continue
        fi
        echo "PASS $name ($label)"; pass=$((pass + 1))
    done
done

# --- readable source-shape checks ------------------------------------------
if "$ZTR" "$TMP/readable/dump" --entry sum_even --module readable -o "$TMP/readable-shape.zcr" >/dev/null 2>&1 &&
   grep -Fq 'for (var i: i64 = 1; i <= n; i = i + 1) {' "$TMP/readable-shape.zcr" &&
   grep -Fq 'if (i % 2 != 0) {' "$TMP/readable-shape.zcr" &&
   ! grep -Eq 'while \(1\)|ztr_' "$TMP/readable-shape.zcr" &&
   grep -Eq '^(pub )?fn sum_even\(n: i64\) i64 \{$' "$TMP/readable-shape.zcr"; then
    echo "PASS readable neutral-dump source shape"; pass=$((pass + 1))
else
    echo "FAIL readable neutral-dump source shape"; cat "$TMP/readable-shape.zcr" 2>/dev/null; fail=$((fail + 1))
fi

if "$ZTR" "$TMP/parameter_names/dump" --entry plain --entry written --entry addressed --entry reserved --module names -o "$TMP/names.zcr" >/dev/null 2>&1 &&
   grep -Fq 'fn plain(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'fn written(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'fn addressed(n: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'fn reserved(module_v: i64) i64' "$TMP/names.zcr" &&
   grep -Fq 'let n_local: *i64 = alloc(8);' "$TMP/names.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/names.zcr"; then
    echo "PASS neutral-dump parameter names"; pass=$((pass + 1))
else
    echo "FAIL neutral-dump parameter names"; cat "$TMP/names.zcr" 2>/dev/null; fail=$((fail + 1))
fi

# License and source comment preservation.
printf 'Sample License Line\nSecond line\n' > "$TMP/lic.txt"
if "$ZTR" "$TMP/multifile/dump" --entry main --module tmod --license-file "$TMP/lic.txt" \
        -o "$TMP/lic.zcr" >"$TMP/lic.log" 2>&1 &&
   grep -q '^// Sample License Line$' "$TMP/lic.zcr" &&
   grep -q '^// Second line$' "$TMP/lic.zcr" &&
   grep -q '^// keep this function comment across translation$' "$TMP/lic.zcr"; then
    echo "PASS neutral-dump license/comment preservation"; pass=$((pass + 1))
else
    echo "FAIL neutral-dump license/comment preservation"; cat "$TMP/lic.log" 2>/dev/null; fail=$((fail + 1))
fi

# Missing entry is diagnosed without writing output.
rm -f "$TMP/missing.zcr"
"$ZTR" "$TMP/int_arith/dump" --entry missing --module tmod -o "$TMP/missing.zcr" >"$TMP/missing.log" 2>&1
[ $? -ne 0 ] && [ ! -e "$TMP/missing.zcr" ] && grep -Fq "entry function 'missing'" "$TMP/missing.log"
ok $? "missing entry rejected without output"

# --- bit-exact scalar float differential checksum --------------------------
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
    if ! "$CDUMP" "$float_diff_src" --target x86_64-unknown-linux-gnu \
            -o "$TMP/float-diff.dump" >"$TMP/float-diff-cdump.log" 2>&1; then
        echo "FAIL float differential: frontend adapter failed"; head -10 "$TMP/float-diff-cdump.log"; fail=$((fail + 1))
    # shellcheck disable=SC2086
    elif ! "$ZTR" "$TMP/float-diff.dump" $entry_args --module tmod \
            -o "$TMP/float-diff-tmod.zcr" >"$TMP/float-diff-ztr.log" 2>&1; then
        echo "FAIL float differential: conversion failed"; head -20 "$TMP/float-diff-ztr.log"; fail=$((fail + 1))
    elif grep -Fq 'ztr_' "$TMP/float-diff-tmod.zcr"; then
        echo "FAIL float differential: generated source contains a ztr_ artifact"; fail=$((fail + 1))
    else
        sed "s/@EXPECTED@/0x${expected}/g" "$float_diff_root" > "$TMP/float-diff-root.zcr"
        if ! grep -Fq "0x${expected}u64" "$TMP/float-diff-root.zcr"; then
            echo "FAIL float differential: checksum substitution failed"; fail=$((fail + 1))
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
                    head -20 "$TMP/float-diff-build-$label.log"; fail=$((fail + 1)); continue
                fi
                "$TMP/float-diff-$label"; drc=$?
                if [ "$drc" -ne 0 ]; then
                    echo "FAIL float differential ($label): checksum $expected mismatch (exit $drc)"
                    fail=$((fail + 1)); continue
                fi
                echo "PASS float differential ($label): bits match C reference $expected"
                pass=$((pass + 1))
            done
        fi
    fi
else
    echo "FAIL float differential: reference compile/run failed"
    cat "$TMP/float-diff-c.log" 2>/dev/null
    cat "$TMP/float-diff-ref.err" 2>/dev/null
    fail=$((fail + 1))
fi

# Float generated-source shape: exact bit literals, explicit condition
# comparisons and no translator artifact names.
if "$ZTR" "$TMP/float_control/dump" --entry main --module float_shape \
        -o "$TMP/float-shape.zcr" >"$TMP/float-shape.log" 2>&1 &&
   grep -Fq 'f32_from_bits(0x' "$TMP/float-shape.zcr" &&
   grep -Fq 'f64_from_bits(0x' "$TMP/float-shape.zcr" &&
   grep -Eq 'if \(.* != f64_from_bits\(0x0000000000000000u64\)\)' "$TMP/float-shape.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/float-shape.zcr"; then
    echo "PASS float source shape"; pass=$((pass + 1))
else
    echo "FAIL float source shape"; cat "$TMP/float-shape.log" 2>/dev/null
    [ ! -f "$TMP/float-shape.zcr" ] || cat "$TMP/float-shape.zcr"
    fail=$((fail + 1))
fi

# --- source handoff metadata and renderer integration -----------------------
if "$ZTR" "$TMP/native_compound/dump" --entry main --module updates \
        -o "$TMP/handoff-raw.zcr" >"$TMP/handoff-raw.log" 2>&1 &&
   "$ZTR" "$TMP/native_compound/dump" --entry main --module updates \
        --source-handoff -o "$TMP/handoff-meta.zcr" >"$TMP/handoff-meta.log" 2>&1 &&
   "$ZTR" "$TMP/native_compound/dump" --entry main --module updates \
        --source-handoff -o "$TMP/handoff-replay.zcr" >/dev/null 2>&1 &&
   cmp -s "$TMP/handoff-meta.zcr" "$TMP/handoff-replay.zcr" &&
   [ "$(grep -Fc '// zincar-source-v1: update-i64' "$TMP/handoff-meta.zcr")" -eq 4 ] &&
   "$ZINCAR" build "$ROOT/tools/render-source.zcr" --safe --opt \
        --module-source "$ROOT/lib/line_reader.zcr" -o "$TMP/render-source" \
        >"$TMP/render-build.log" 2>&1 &&
   "$TMP/render-source" --portable < "$TMP/handoff-meta.zcr" > "$TMP/handoff-portable.zcr" &&
   cmp -s "$TMP/handoff-raw.zcr" "$TMP/handoff-portable.zcr" &&
   "$TMP/render-source" < "$TMP/handoff-meta.zcr" > "$TMP/handoff-modern.zcr" &&
   grep -Fq 'x += positive;' "$TMP/handoff-modern.zcr" &&
   grep -Fq 'x -= ' "$TMP/handoff-modern.zcr" &&
   grep -Fq 'x *= ' "$TMP/handoff-modern.zcr" &&
   grep -Fq 'x /= ' "$TMP/handoff-modern.zcr" &&
   ! grep -Fq '// zincar-source-v1:' "$TMP/handoff-modern.zcr"; then
    cat > "$TMP/handoff-root.zcr" <<'EOR'
use updates
fn main() i64 {
    unsafe { return updates::main(); }
}
EOR
    cp "$TMP/handoff-modern.zcr" "$TMP/updates.zcr"
    if "$ZINCAR" build "$TMP/handoff-root.zcr" --target=linux-x86_64 --safe \
            --module-source "$TMP/updates.zcr" -o "$TMP/handoff-bin" >"$TMP/handoff-build.log" 2>&1 &&
       "$TMP/handoff-bin"; then
        echo "PASS source-handoff metadata and renderer integration"; pass=$((pass + 1))
    else
        echo "FAIL source-handoff rendered module build/run"; head -20 "$TMP/handoff-build.log"; fail=$((fail + 1))
    fi
else
    echo "FAIL source-handoff metadata and renderer integration"
    cat "$TMP/handoff-meta.log" "$TMP/handoff-raw.log" "$TMP/render-build.log" 2>/dev/null
    fail=$((fail + 1))
fi

# --- vendor xxHash and FastLZ differential parity ---------------------------
# Both upstream libraries are translated directly from neutral dumps and must
# match the C reference harness on every configuration.
xx_ref="$TMP/xxhash-ref.txt"
if "$CLANG" -O2 -std=c99 -DXXH_NO_XXH3 -DXXH_NO_STREAM \
        -DXXH_FORCE_MEMORY_ACCESS=0 -DXXH_CPU_LITTLE_ENDIAN=1 -DNO_CLANG_BUILTIN \
        -I"$ROOT/vendor/xxhash/upstream" "$ROOT/vendor/xxhash/tests/diff_ref.c" \
        "$ROOT/vendor/xxhash/upstream/xxhash.c" -o "$TMP/xxhash-ref" \
        >"$TMP/xxhash-ref-build.log" 2>&1 &&
   "$TMP/xxhash-ref" > "$xx_ref" &&
   [ "$(wc -l < "$xx_ref" | tr -d ' ')" -eq 768 ] &&
   "$CDUMP" "$ROOT/vendor/xxhash/upstream/xxhash.c" --target x86_64-unknown-linux-gnu \
        -DXXH_NO_XXH3 -DXXH_NO_STREAM -DXXH_FORCE_MEMORY_ACCESS=0 \
        -DXXH_CPU_LITTLE_ENDIAN=1 -DNO_CLANG_BUILTIN \
        -I"$ROOT/vendor/xxhash/upstream" -o "$TMP/xxhash.dump" \
        >"$TMP/xxhash-cdump.log" 2>&1 &&
   "$ZTR" "$TMP/xxhash.dump" --entry XXH32 --entry XXH64 --module xxhash \
        -o "$TMP/xxhash-module.zcr" >"$TMP/xxhash-ztr.log" 2>&1 &&
   grep -Fq 'unsafe module xxhash;' "$TMP/xxhash-module.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/xxhash-module.zcr"; then
    sed "s#@ROOT@#$ROOT#g" "$ROOT/vendor/xxhash/tests/diff_zincar.zcr.in" > "$TMP/xxhash-diff.zcr"
    for cfg in "native-default|" "native-opt|--opt" "llvm-default|--backend=llvm" "llvm-opt|--backend=llvm --opt"; do
        label=${cfg%%|*}
        flags=${cfg#*|}
        case "$label" in
            llvm-*)
                if ! command -v clang >/dev/null 2>&1; then
                    echo "SKIP xxHash parity ($label): clang unavailable"
                    continue
                fi
                ;;
        esac
        # shellcheck disable=SC2086
        if ! "$ZINCAR" build "$TMP/xxhash-diff.zcr" --target=linux-x86_64 $flags \
                --module-source "$TMP/xxhash-module.zcr" -o "$TMP/xxhash-bin-$label" \
                >"$TMP/xxhash-build-$label.log" 2>&1; then
            echo "FAIL xxHash parity ($label): Zincar compile failed"
            head -20 "$TMP/xxhash-build-$label.log"; fail=$((fail + 1)); continue
        fi
        "$TMP/xxhash-bin-$label" > "$TMP/xxhash-out-$label.txt" 2>"$TMP/xxhash-run-$label.log"
        if [ $? -eq 0 ] && cmp -s "$xx_ref" "$TMP/xxhash-out-$label.txt"; then
            echo "PASS xxHash parity ($label, 768 cases)"; pass=$((pass + 1))
        else
            echo "FAIL xxHash parity ($label): differential output mismatch"; fail=$((fail + 1))
        fi
    done
else
    echo "FAIL xxHash neutral-dump translation or reference harness"
    head -20 "$TMP/xxhash-"*.log 2>/dev/null
    fail=$((fail + 1))
fi

fz_ref="$TMP/fastlz-ref.txt"
if "$CLANG" -O2 -std=c99 -DFASTLZ_USE_MEMMOVE=0 \
        -I"$ROOT/vendor/fastlz/upstream" "$ROOT/vendor/fastlz/tests/diff_ref.c" \
        "$ROOT/vendor/fastlz/upstream/fastlz.c" -o "$TMP/fastlz-ref" \
        >"$TMP/fastlz-ref-build.log" 2>&1 &&
   "$TMP/fastlz-ref" > "$fz_ref" 2>"$TMP/fastlz-ref.err" &&
   [ "$(wc -l < "$fz_ref" | tr -d ' ')" -eq 1298 ] &&
   "$CDUMP" "$ROOT/vendor/fastlz/upstream/fastlz.c" --target x86_64-unknown-linux-gnu \
        -DFASTLZ_USE_MEMMOVE=0 -I"$ROOT/vendor/fastlz/upstream" \
        -o "$TMP/fastlz.dump" >"$TMP/fastlz-cdump.log" 2>&1 &&
   "$ZTR" "$TMP/fastlz.dump" --entry fastlz_compress_level \
        --entry fastlz_decompress --entry fastlz_compress --module fastlz \
        -o "$TMP/fastlz-module.zcr" >"$TMP/fastlz-ztr.log" 2>&1 &&
   grep -Fq 'unsafe module fastlz;' "$TMP/fastlz-module.zcr" &&
   ! grep -Fq 'ztr_' "$TMP/fastlz-module.zcr"; then
    sed "s#@ROOT@#$ROOT#g" "$ROOT/vendor/fastlz/tests/diff_zincar.zcr.in" > "$TMP/fastlz-diff.zcr"
    for cfg in "native-default|" "native-opt|--opt" "llvm-default|--backend=llvm" "llvm-opt|--backend=llvm --opt"; do
        label=${cfg%%|*}
        flags=${cfg#*|}
        case "$label" in
            llvm-*)
                if ! command -v clang >/dev/null 2>&1; then
                    echo "SKIP FastLZ parity ($label): clang unavailable"
                    continue
                fi
                ;;
        esac
        # shellcheck disable=SC2086
        if ! "$ZINCAR" build "$TMP/fastlz-diff.zcr" --target=linux-x86_64 $flags \
                --module-source "$TMP/fastlz-module.zcr" -o "$TMP/fastlz-bin-$label" \
                >"$TMP/fastlz-build-$label.log" 2>&1; then
            echo "FAIL FastLZ parity ($label): Zincar compile failed"
            head -20 "$TMP/fastlz-build-$label.log"; fail=$((fail + 1)); continue
        fi
        "$TMP/fastlz-bin-$label" > "$TMP/fastlz-out-$label.txt" 2>"$TMP/fastlz-run-$label.log"
        if [ $? -eq 0 ] && cmp -s "$fz_ref" "$TMP/fastlz-out-$label.txt"; then
            echo "PASS FastLZ parity ($label, 1298 cases)"; pass=$((pass + 1))
        else
            echo "FAIL FastLZ parity ($label): differential output mismatch"; fail=$((fail + 1))
        fi
    done
else
    echo "FAIL FastLZ neutral-dump translation or reference harness"
    head -20 "$TMP/fastlz-"*.log 2>/dev/null
    fail=$((fail + 1))
fi

# --- unsupported cases ------------------------------------------------------
for src in "$ROOT"/translate/tests/unsupported/*.c; do
    name=$(basename "$src" .c)
    dir="$TMP/unsup-$name"
    mkdir -p "$dir"
    if ! "$CDUMP" "$src" --target x86_64-unknown-linux-gnu -o "$dir/dump" >"$dir/cdump.log" 2>&1; then
        if grep -q 'error:' "$dir/cdump.log"; then
            echo "PASS unsupported/$name (frontend rejected)"; pass=$((pass + 1))
        else
            echo "FAIL unsupported/$name: frontend failed without diagnostic"; fail=$((fail + 1))
        fi
        continue
    fi
    rm -f "$dir/out.zcr"
    "$ZTR" "$dir/dump" --entry main --module tmod -o "$dir/out.zcr" >"$dir/ztr.log" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ] || [ -e "$dir/out.zcr" ] || ! grep -q 'error:' "$dir/ztr.log"; then
        echo "FAIL unsupported/$name: must fail with error: and no output"; fail=$((fail + 1)); continue
    fi
    expect=""
    case "$name" in
        long_double) expect="long double" ;;
        float_array) expect="floating-point" ;;
        float_struct) expect="floating-point field" ;;
        float_pointer|float_pointer_cast) expect="pointers to floating-point" ;;
        float_address) expect="taking the address of floating-point" ;;
        float_global) expect="floating-point global" ;;
        float_libm) expect="external function 'sqrt'" ;;
        float_math_builtin) expect="external function '__builtin_sqrt'" ;;
        float_varargs) expect="variadic function" ;;
        float_complex) expect="complex" ;;
        float_nonstandard) expect="only C float and double" ;;
    esac
    if [ -n "$expect" ] && ! grep -Fq "$expect" "$dir/ztr.log"; then
        echo "FAIL unsupported/$name: missing diagnostic text: $expect"; cat "$dir/ztr.log"; fail=$((fail + 1)); continue
    fi
    echo "PASS unsupported/$name (neutral-dump translator)"; pass=$((pass + 1))
done

echo "neutral-dump translator tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
