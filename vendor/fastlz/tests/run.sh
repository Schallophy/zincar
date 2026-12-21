#!/bin/sh
# FastLZ conversion verification:
#  1. deterministic conversion reproduces committed baseline/
#  2. committed src/ equals baseline/ (no persistent manual patches)
#  3. C reference and converted Zincar source match on 1298 differential cases
#     across native/LLVM default/--opt builds
#  4. fixed portable vectors produce the expected checksums
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
VENDOR=$(cd "$HERE/.." && pwd)
ROOT=$(cd "$VENDOR/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/fastlz-tests.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0
pass=0

check() {
    if [ "$1" -eq 0 ]; then
        echo "PASS $2"
        pass=$((pass+1))
    else
        echo "FAIL $2"
        fail=$((fail+1))
    fi
}

"$VENDOR/convert.sh" "$TMP/baseline.zcr" "$ZTR" >"$TMP/convert.log" 2>&1
check $? "convert FastLZ full library"
cmp -s "$TMP/baseline.zcr" "$VENDOR/baseline/fastlz.zcr"
check $? "baseline is byte-identical (deterministic)"
cmp -s "$VENDOR/baseline/fastlz.zcr" "$VENDOR/src/fastlz.zcr"
check $? "committed src is the unpatched conversion baseline"

# Reproduce the baseline from only upstream/, LICENSE and convert.sh outside Git.
mkdir -p "$TMP/repro/upstream"
cp "$VENDOR/upstream/fastlz.c" "$VENDOR/upstream/fastlz.h" "$TMP/repro/upstream/"
cp "$VENDOR/LICENSE" "$TMP/repro/LICENSE"
cp "$VENDOR/convert.sh" "$TMP/repro/convert.sh"
( cd "$TMP/repro" && sh convert.sh "$TMP/repro/fastlz.zcr" "$ZTR" ) >>"$TMP/convert.log" 2>&1
check $? "reproduce conversion outside Git from upstream/LICENSE/convert.sh"
cmp -s "$TMP/repro/fastlz.zcr" "$VENDOR/baseline/fastlz.zcr"
check $? "offline reproduction is byte-identical to committed baseline"

# Compile and run the C reference harness.
"$CLANG" -O2 -std=c99 -DFASTLZ_USE_MEMMOVE=0 \
    -I"$VENDOR/upstream" "$HERE/diff_ref.c" "$VENDOR/upstream/fastlz.c" \
    -o "$TMP/diff_ref" >"$TMP/cc.log" 2>&1
check $? "build C reference harness"
"$TMP/diff_ref" > "$TMP/ref.txt" 2>"$TMP/ref.err"
check $? "run C reference harness"
lines=$(wc -l < "$TMP/ref.txt" | tr -d ' ')
[ "$lines" -eq 1298 ]
check $? "C reference emitted 1298 differential/edge lines"

# Compile and run the converted module in an isolated directory.
cp "$VENDOR/src/fastlz.zcr" "$TMP/fastlz.zcr"
sed "s#@ROOT@#$ROOT#g" "$HERE/diff_zincar.zcr.in" > "$TMP/diff_zincar.zcr"

run_variant() {
    name=$1
    shift
    "$ZINCAR" build "$TMP/diff_zincar.zcr" --target=linux-x86_64 "$@" \
        --module-source "$TMP/fastlz.zcr" -o "$TMP/diff_$name" >"$TMP/build_$name.log" 2>&1
    check $? "compile converted FastLZ harness ($name)"
    if [ -x "$TMP/diff_$name" ]; then
        "$TMP/diff_$name" > "$TMP/out_$name.txt" 2>"$TMP/run_$name.log"
        check $? "run Zincar harness ($name)"
        cmp -s "$TMP/ref.txt" "$TMP/out_$name.txt"
        check $? "1298 differential/edge cases match C reference ($name)"
    else
        check 1 "run Zincar harness ($name)"
        check 1 "1298 differential/edge cases match C reference ($name)"
    fi
}

run_variant native-default
run_variant native-opt --opt
if command -v clang >/dev/null 2>&1; then
    run_variant llvm-default --backend=llvm
    run_variant llvm-opt --backend=llvm --opt
else
    echo "FAIL clang executable is required for the LLVM backend checks"
    fail=$((fail+1))
fi

# Compile and run fixed portable checksums.
"$ZINCAR" build "$HERE/portable.zcr" --target=linux-x86_64 --opt \
    --module-source "$TMP/fastlz.zcr" -o "$TMP/portable" >"$TMP/portable.log" 2>&1
check $? "compile portable fixed-vector harness"
if [ -x "$TMP/portable" ]; then
    "$TMP/portable"
    rc=$?
    [ "$rc" -eq 42 ]
    check $? "portable fixed vectors match pinned C reference (exit 42)"
else
    check 1 "portable fixed vectors match pinned C reference (exit 42)"
fi

if [ "$fail" -ne 0 ]; then
    echo "FastLZ tests: $fail failure(s), $pass passed"
    for log in "$TMP"/*.log; do
        [ -s "$log" ] && { echo "--- $log"; head -20 "$log"; }
    done
    exit 1
fi
echo "FastLZ tests: all $pass passed"
