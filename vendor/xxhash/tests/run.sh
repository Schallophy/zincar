#!/bin/sh
# xxHash conversion verification:
#  1. deterministic conversion reproduces committed baseline/
#  2. replaying patches reproduces committed src/
#  3. converted Zincar source compiles with the pinned Zincar compiler
#  4. C reference and Zincar implementation match on 768 differential cases
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
VENDOR=$(cd "$HERE/.." && pwd)
ROOT=$(cd "$VENDOR/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/xxhash-tests.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0

check() { if [ "$1" -eq 0 ]; then echo "PASS $2"; else echo "FAIL $2"; fail=$((fail+1)); fi; }

"$VENDOR/convert.sh" "$TMP/baseline.zcr" "$ZTR" >"$TMP/convert.log" 2>&1
check $? "convert xxHash scalar subset"
cmp -s "$TMP/baseline.zcr" "$VENDOR/baseline/xxhash.zcr"
check $? "baseline is byte-identical (deterministic)"

"$VENDOR/../tools/text-patch.sh" apply "$VENDOR/baseline/xxhash.zcr" \
    "$VENDOR/patches/0001-upstream-provenance.patch" "$TMP/src.zcr"
cmp -s "$TMP/src.zcr" "$VENDOR/src/xxhash.zcr"
check $? "patched baseline reproduces src/xxhash.zcr"

# Compile C reference.
"$CLANG" -O2 -std=c99 -DXXH_NO_XXH3 -DXXH_NO_STREAM \
    -DXXH_FORCE_MEMORY_ACCESS=0 -DXXH_CPU_LITTLE_ENDIAN=1 -DNO_CLANG_BUILTIN \
    -I"$VENDOR/upstream" "$HERE/diff_ref.c" "$VENDOR/upstream/xxhash.c" \
    -o "$TMP/diff_ref" >"$TMP/cc.log" 2>&1
check $? "build C reference harness"
"$TMP/diff_ref" > "$TMP/ref.txt"; check $? "run C reference harness"

# Compile converted Zincar module in an isolated directory.
cp "$VENDOR/src/xxhash.zcr" "$TMP/xxhash.zcr"
sed "s#@ROOT@#$ROOT#g" "$HERE/diff_zincar.zcr.in" > "$TMP/diff_zincar.zcr"
"$ZINCAR" build "$TMP/diff_zincar.zcr" --target=linux-x86_64 --opt \
    --module-source "$TMP/xxhash.zcr" -o "$TMP/diff_zincar" >"$TMP/zc.log" 2>&1
check $? "compile converted xxHash with Zincar"
"$TMP/diff_zincar" > "$TMP/zincar.txt"; check $? "run Zincar harness"
cmp -s "$TMP/ref.txt" "$TMP/zincar.txt"
check $? "768 differential hash cases match C reference"

if [ "$fail" -ne 0 ]; then
    echo "xxHash tests: $fail failure(s)"
    [ -s "$TMP/zc.log" ] && head -20 "$TMP/zc.log"
    exit 1
fi
echo "xxHash tests: all passed"
