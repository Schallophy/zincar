#!/bin/sh
# Verify the xxHash provenance manifest against the committed source artifacts.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
ROOT=$(CDPATH= cd -- "$HERE/.." && pwd -P)
LOCK="$ROOT/vendor.lock"
HASH=sha256sum
command -v sha256sum >/dev/null 2>&1 || HASH="shasum -a 256"

file_sha() { $HASH "$1" | cut -d ' ' -f 1 | tr -d '\r'; }
check_hash() {
    rel=$1 digest=$2
    printf '%s\n' "$digest" | grep -Eq '^[0-9a-f]{64}$' || { echo "FAIL invalid digest: $rel" >&2; exit 1; }
    [ -f "$ROOT/$rel" ] || { echo "FAIL missing: $rel" >&2; exit 1; }
    [ "$(file_sha "$ROOT/$rel")" = "$digest" ] || { echo "FAIL hash: $rel" >&2; exit 1; }
    echo "PASS lock hash $rel"
}
entry_sha() {
    sed -n "s|^ *\"$1 sha256=\([0-9a-f][0-9a-f]*\)\",\{0,1\}$|\1|p" "$LOCK" | head -n 1
}
section_sha() {
    awk -v section="$1" '
        $0 == "[" section "]" { inside = 1; next }
        inside && /^\[/ { exit }
        inside && /^sha256 = "/ {
            value = $0
            sub(/^sha256 = "/, "", value)
            sub(/".*$/, "", value)
            print value
            exit
        }
    ' "$LOCK"
}
grep -Fq 'url = "https://github.com/Cyan4973/xxHash"' "$LOCK"
grep -Eq '^commit = "[0-9a-f]{40}"$' "$LOCK"
grep -Fq 'license = "BSD-2-Clause"' "$LOCK" && grep -Fq 'license_file = "LICENSE"' "$LOCK"
grep -Fq 'entries = ["XXH32", "XXH64"]' "$LOCK"
grep -Fq 'unsafe module' "$LOCK"
grep -Fq 'compiler_dependency_on_clang = "none ' "$LOCK"

check_hash LICENSE "$(entry_sha LICENSE)"
check_hash upstream/xxhash.c "$(entry_sha xxhash.c)"
check_hash upstream/xxhash.h "$(entry_sha xxhash.h)"
check_hash patches/0001-upstream-provenance.patch "$(entry_sha patches/0001-upstream-provenance.patch)"
check_hash baseline/xxhash.zcr "$(section_sha baseline)"
check_hash src/xxhash.zcr "$(section_sha output)"
[ "$(find "$ROOT/patches" -name '*.patch' -type f | wc -l | tr -d ' ')" = 1 ]

grep -Fq 'unsafe module xxhash;' "$ROOT/src/xxhash.zcr"
grep -Eq '^pub fn XXH32\(' "$ROOT/src/xxhash.zcr"
grep -Eq '^pub fn XXH64\(' "$ROOT/src/xxhash.zcr"
! grep -Fq 'ztr_' "$ROOT/src/xxhash.zcr"
grep -Eq '^pub const XXH_unaligned: u32 = 1;$' "$ROOT/src/xxhash.zcr"
grep -Fq '0xFFFFFFFFFFFFFFFFu64' "$ROOT/src/xxhash.zcr" || grep -Fq '11400714785074694791u64' "$ROOT/src/xxhash.zcr"
! grep -Fq '(-9223372036854775807 - 1)' "$ROOT/src/xxhash.zcr"
grep -Fq '.trunc_u32()' "$ROOT/src/xxhash.zcr"
echo "PASS lock provenance, compiler contract and generated entries"
