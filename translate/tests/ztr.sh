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
    "$ZTR" --help 2>&1 | grep -Fq -- '--license-file FILE'
ok $? "zincar-ztr --help"
"$ZTR" --list-features 2>&1 | grep -Fq 'integer types' &&
    "$ZTR" --list-features 2>&1 | grep -Fq 'pointers' &&
    "$ZTR" --list-features 2>&1 | grep -Fq 'floating point'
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
# These are the Phase 1 integer/pointer/array/struct/control-flow cases.
# Float cases and future unsupported features remain outside this subset.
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
