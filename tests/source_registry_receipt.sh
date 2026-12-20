#!/usr/bin/env bash
# Raw compiler and assembler, then an unused work directory (absolute paths).
set -euo pipefail
cc=$1
assembler=$2
work=$3
mkdir "$work"
cd "$work"

cat > entry.zcr <<'ZCR'
use arithmetic
fn main() i64 { return arithmetic::answer(); }
ZCR
cat > arithmetic.zcr <<'ZCR'
/* The loader must hash these original bytes before stripping comments. */
module arithmetic
use base
pub fn answer() i64 { return base::amount() + 2; }
ZCR
cat > base.zcr <<'ZCR'
module base
import "leaf.zcr";
pub fn amount() i64 { return leaf::n(); }
ZCR
cat > leaf.zcr <<'ZCR'
module leaf
pub fn n() i64 { return 40; }
ZCR
cat > unused.zcr <<'ZCR'
module unused
unparsed unused module body!
ZCR

modules=(--module-source=unused.zcr --module-source=base.zcr
         --module-source=arithmetic.zcr --module-source=leaf.zcr)
compile() {
    "$cc" entry.zcr --target=linux-x86_64 --safe "--source-receipt=$1" "${modules[@]}"
}
digest() {
    local hex
    # Independent implementation of the existing receipt digest.
    hex=$(sha256sum "$1" | cut -d' ' -f1)
    printf '%b' "$(sed 's/../\\x&/g' <<<"$hex")"
}
expected_receipt() {
    local file
    for file in entry.zcr arithmetic.zcr base.zcr leaf.zcr unused.zcr; do
        printf '%s' "$file"
        dd if=/dev/zero bs=1 count=$((1024 - ${#file})) status=none
        digest "$file"
    done > expected.records
    { printf '\005\000\000\000\000\000\000\000'; digest expected.records; cat expected.records; } > expected.receipt
}
expected_receipt
compile first.receipt > app.cas
compile again.receipt > again.cas
cmp first.receipt expected.receipt
cmp first.receipt again.receipt
cmp app.cas again.cas
"$assembler" app.cas --target=linux-x86_64 > app
chmod +x app
status=0
./app || status=$?
test "$status" -eq 42
printf 'Five exact root-first receipt records and independent digests match; native exit 42\n'

# Exercise the unmodified receipt admission implementation with relative
# source identities. This is the consumer logic on Linux, not Windows CI.
key=("$assembler" receipt-regression "" entry.zcr "${modules[@]}")
"$cc" --win-cache-seal app app.stamp first.receipt "${key[@]}"
"$cc" --win-cache-check app app.stamp first.receipt "${key[@]}"
cache_miss() {
    local rc=0
    "$cc" --win-cache-check app app.stamp first.receipt "${key[@]}" || rc=$?
    test "$rc" -eq 3
}
for file in leaf.zcr unused.zcr; do
    cp "$file" "$file.original"
    printf '// edited after build\n' >> "$file"
    cache_miss
    mv "$file.original" "$file"
    "$cc" --win-cache-check app app.stamp first.receipt "${key[@]}"
done
printf 'Truncated' > invalid.receipt
status=0
"$cc" --win-cache-seal app not-issued.stamp invalid.receipt "${key[@]}" || status=$?
test "$status" -eq 3 && test ! -e not-issued.stamp
printf 'Unmodified receipt admission accepts exact inputs and rejects stale or incomplete inputs\n'

# A registry error fails before any receipt or machine output.
cp base.zcr duplicate.zcr
# Explicit duplicate invocation: neither the receipt nor an image may be emitted.
status=0
"$cc" entry.zcr --target=linux-x86_64 --safe --source-receipt=bad.receipt \
    "${modules[@]}" --module-source=duplicate.zcr > bad.cas 2> bad.err || status=$?
test "$status" -eq 1 && test ! -e bad.receipt && test ! -s bad.cas
grep -q 'duplicate listed module' bad.err

# A graph above the existing wire budget may compile, but must not emit an
# incomplete receipt. Entry, three used modules, and 61 unused = 65 records.
rm duplicate.zcr
overflow=()
for ((i = 0; i < 60; i++)); do
    name="extra_$i"
    printf 'module %s\n' "$name" > "$name.zcr"
    overflow+=("--module-source=$name.zcr")
done
"$cc" entry.zcr --target=linux-x86_64 --safe --source-receipt=boundary.receipt \
    "${modules[@]}" "${overflow[@]:0:59}" > boundary.cas

test "$(wc -c < boundary.receipt)" -eq "$((40 + 64 * 1056))"

cmp app.cas boundary.cas
"$cc" entry.zcr --target=linux-x86_64 --safe --source-receipt=overflow.receipt \
    "${modules[@]}" "${overflow[@]}" > overflow.cas
test ! -e overflow.receipt
cmp app.cas overflow.cas
printf 'Duplicate registry rejects and the receipt-capacity overflow publishes no partial receipt\n'
