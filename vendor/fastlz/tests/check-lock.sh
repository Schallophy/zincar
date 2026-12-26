#!/bin/sh
# Verify the FastLZ provenance manifest against the committed source artifacts.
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
upstream_sha() {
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
grep -Fq 'url = "https://github.com/ariya/FastLZ"' "$LOCK"
grep -Eq '^commit = "[0-9a-f]{40}"$' "$LOCK"
grep -Fq 'license = "MIT"' "$LOCK" && grep -Fq 'license_file = "LICENSE"' "$LOCK"
grep -Fq 'entries = ["fastlz_compress_level", "fastlz_decompress", "fastlz_compress"]' "$LOCK"
grep -Fq '"FASTLZ_USE_MEMMOVE=0"' "$LOCK"
grep -Fq 'module = "fastlz"' "$LOCK"
grep -Fq 'unsafe module' "$LOCK"
grep -Fq 'compiler_dependency_on_clang = "none ' "$LOCK"

check_hash LICENSE "$(upstream_sha LICENSE)"
check_hash upstream/fastlz.c "$(upstream_sha fastlz.c)"
check_hash upstream/fastlz.h "$(upstream_sha fastlz.h)"
check_hash baseline/fastlz.zcr "$(section_sha baseline)"
check_hash src/fastlz.zcr "$(section_sha output)"
cmp -s "$ROOT/baseline/fastlz.zcr" "$ROOT/src/fastlz.zcr"
[ "$(find "$ROOT/patches" -name '*.patch' -type f | wc -l | tr -d ' ')" = 0 ]

grep -Fq 'unsafe module fastlz;' "$ROOT/src/fastlz.zcr"
for name in fastlz_compress_level fastlz_decompress fastlz_compress; do
    grep -Eq "^pub fn $name\\(" "$ROOT/src/fastlz.zcr"
done
grep -Fq 'fn fastlz_memmove(' "$ROOT/src/fastlz.zcr"
grep -Fq 'fn flz_readu32(' "$ROOT/src/fastlz.zcr"
! grep -Fq 'ztr_' "$ROOT/src/fastlz.zcr"
grep -Fq '.trunc_u32()' "$ROOT/src/fastlz.zcr"
grep -Fq '.trunc_u8()' "$ROOT/src/fastlz.zcr"
echo "PASS lock provenance, compiler contract and generated entries"
