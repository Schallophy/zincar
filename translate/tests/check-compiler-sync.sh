#!/bin/sh
# Verify that the translator targets the current compiler mainline:
#  - the Clang frontend pin is the tested 18.1.3 release;
#  - the current compiler implements and tests `unsafe module`;
#  - a freshly converted module uses `unsafe module` and compiles/runs under
#    --safe with an explicit unsafe call site, and is rejected without one.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/ztr-sync.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0
pass=0
ok() { if [ "$1" -eq 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }

"$ZTR" --version > "$TMP/version.log" 2>&1
ok $? "converter --version runs"
grep -q "Clang 18.1.3" "$TMP/version.log"; ok $? "converter pins Clang 18.1.3"

grep -q "UNSAFE MODULE PASS" "$ROOT/tests/local_module_use.py"; ok $? "four-platform acceptance covers unsafe module boundaries"
"$ZINCAR" test safe > "$TMP/safe.log" 2>&1
ok $? "current compiler safe suite passes (unsafe module behavior)"

cat > "$TMP/sync.c" <<'EOC'
#include <stdint.h>
typedef enum { SYNC_A = 0, SYNC_B = 1 } SyncMode;
unsigned int mix(unsigned int x) {
    return (x << 5) | (x >> 27);
}
unsigned int pick(SyncMode m) {
    return (unsigned int)m;
}
uint64_t high_sync(uint64_t x) {
    return x + 0xFFFFFFFFFFFFFFFFULL + 0x8000000000000000ULL;
}
unsigned int probe(uint32_t x) {
    uint32_t a[3] = {2u, 4u, 8u};
    uint64_t q = ((uint64_t)(x + 3u) << 32) | x;
    uint32_t out = 0;
    switch (a[1]) {
    case 4u: out = (uint32_t)(q / 1ull) + x; break;
    default: out = 0; break;
    }
    if ((uint32_t)(q / 3ull) == 0u) out += 1u;
    if ((uint64_t)out < (uint64_t)(x + 3u)) out += 1u;
    return out + (x * 31u);
}
int main(void) { return (int)probe(3u); }
EOC
"$ZTR" "$TMP/sync.c" --entry mix --entry pick --entry high_sync --entry probe \
    --module syncmod -o "$TMP/syncmod.zcr" > "$TMP/ztr.log" 2>&1
ok $? "translate sync sample (current mainline constructs)"
grep -q "^unsafe module syncmod;$" "$TMP/syncmod.zcr"; ok $? "generated module uses unsafe module header"
grep -q "udiv64(" "$TMP/syncmod.zcr" &&
    ! grep -q "ztr_" "$TMP/syncmod.zcr" &&
    grep -q "\.trunc_" "$TMP/syncmod.zcr" &&
    grep -q "pub const SYNC_B: u32 = 1;" "$TMP/syncmod.zcr" &&
    grep -q "0xFFFFFFFFFFFFFFFFu64" "$TMP/syncmod.zcr" &&
    grep -q "0x8000000000000000u64" "$TMP/syncmod.zcr" &&
    ! grep -Fq "(-9223372036854775807 - 1)" "$TMP/syncmod.zcr" &&
    ! grep -Eq "\(-[0-9]+\)\.trunc_u64\(\)" "$TMP/syncmod.zcr"
ok $? "generated module uses native u64 builtins, typed constants/literals and explicit truncation without ztr_ names"
if grep -q "^unsafe fn " "$TMP/syncmod.zcr"; then
    ok 1 "generated module does not repeat unsafe fn"
else
    ok 0 "generated module does not repeat unsafe fn"
fi

cat > "$TMP/root_safe.zcr" <<'EOZ'
use syncmod
fn main() i64 {
    var m: i32 = 0;
    var p: i32 = 0;
    var h: u64 = 0;
    var e: u32 = 0;
    unsafe {
        m = syncmod::mix(3).trunc_i32();
        p = syncmod::probe(3).trunc_i32();
        h = syncmod::high_sync(0);
        e = syncmod::pick(syncmod::SYNC_B);
    }
    if (m != 96) { return 1; }
    if (p != 99) { return 2; }
    if (h != 0x7FFFFFFFFFFFFFFFu64) { return 3; }
    if (e != 1u32) { return 4; }
    return 0;
}
EOZ
"$ZINCAR" build "$TMP/root_safe.zcr" --target=linux-x86_64 --safe --module-source "$TMP/syncmod.zcr" -o "$TMP/sync_safe" > "$TMP/build.log" 2>&1
ok $? "current compiler builds generated module constructs under --safe"
"$TMP/sync_safe"; rc=$?
[ "$rc" -eq 0 ]; ok $? "generated module returns expected values (exit 0)"

# The installed compiler and the translator must agree on the emitted header
# and feature surface: a stale generated source that no longer compiles with
# the current compiler is caught above, and the vendored library must be a
# fresh conversion of the current translator (checked in vendor/xxhash/tests/run.sh).
"$ZTR" "$TMP/sync.c" --entry mix --entry pick --entry high_sync --entry probe \
    --module syncmod -o "$TMP/syncmod2.zcr" > "$TMP/ztr2.log" 2>&1 &&
    cmp -s "$TMP/syncmod.zcr" "$TMP/syncmod2.zcr"
ok $? "converter output for the current compiler is deterministic"

cat > "$TMP/root_unsafe.zcr" <<'EOZ'
use syncmod
fn main() i64 {
    return syncmod::mix(3);
}
EOZ
if "$ZINCAR" build "$TMP/root_unsafe.zcr" --target=linux-x86_64 --safe --module-source "$TMP/syncmod.zcr" -o "$TMP/sync_bad" > "$TMP/reject.log" 2>&1; then
    ok 1 "exported function is still unsafe for callers"
else
    grep -q "unsafe context" "$TMP/reject.log"; ok $? "caller without unsafe is rejected with unsafe-context diagnostic"
fi

cat > "$TMP/sync_float.c" <<'EOC'
double mixf(float x, double y, unsigned long long u) {
    double a = (double)x + y * 0.5 + (double)(float)(int)u;
    a += (double)u;
    if (a > 0.0) { a = -a; }
    return a;
}
int main(void) { return mixf(1.0f, 2.0, 4ull) < 0.0 ? 0 : 1; }
EOC
"$ZTR" "$TMP/sync_float.c" --entry main --module syncfloat -o "$TMP/syncfloat.zcr" > "$TMP/ztrf.log" 2>&1
ok $? "translate scalar float/double sample"
grep -q "f32_from_bits(" "$TMP/syncfloat.zcr" &&
    grep -q "f64_from_bits(" "$TMP/syncfloat.zcr" &&
    grep -q "f64_from_f32(" "$TMP/syncfloat.zcr" &&
    grep -q "f32_from_i64(" "$TMP/syncfloat.zcr" &&
    grep -q "self::u64_to_f64(" "$TMP/syncfloat.zcr" &&
    ! grep -q "ztr_" "$TMP/syncfloat.zcr"
ok $? "generated float module uses ordinary f32/f64 builtins without ztr_ names"
cat > "$TMP/root_float.zcr" <<'EOZ'
use syncfloat
fn main() i64 {
    unsafe { return syncfloat::main(); }
}
EOZ
"$ZINCAR" build "$TMP/root_float.zcr" --target=linux-x86_64 --safe --module-source "$TMP/syncfloat.zcr" -o "$TMP/sync_float" > "$TMP/build_float.log" 2>&1
ok $? "current compiler builds generated float module under --safe"
"$TMP/sync_float"; rc=$?
[ "$rc" -eq 0 ]; ok $? "generated float module returns expected value (exit 0)"

echo "compiler sync check: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
