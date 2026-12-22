#!/bin/sh
# Development-only independent listing comparison. No assembled output is
# used by a cold bootstrap stage.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
shared=$(CDPATH= cd -- "$1" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
runtime="$root/bootstrap/stages/windows-x86_64/runtime/workspace.s"
seed="$root/bootstrap/root/windows-x86_64"
as --64 -o "$work/runtime.o" "$runtime"
objcopy -O binary -j .text "$work/runtime.o" "$work/runtime.raw"
cmp "$work/runtime.raw" "$shared/runtime-bytes.raw"
as --64 -o "$work/production.o" "$root/bootstrap/stages/windows-x86_64/runtime/production_io.s"
objcopy -O binary -j .text "$work/production.o" "$work/production.raw"
cmp "$work/production.raw" "$shared/production-io-bytes.raw"
cat "$seed/hex0.s" "$root/bootstrap/root/x86_64_common/hex0_core.s" "$seed/exit.s" > "$work/hex0.s"
sed '/^\.global /d' "$runtime" >> "$work/hex0.s"
as --64 -o "$work/hex0.o" "$work/hex0.s"
objcopy -O binary -j .text "$work/hex0.o" "$work/hex0.raw"
perl -ne 's/#.*//; for (split) { die "invalid root byte" unless /\A[0-9A-Fa-f]{2}\z/; print pack("H2", $_) }' "$seed/hex0.hex" > "$work/hex0.exe"
raw_size=$(wc -c < "$work/hex0.raw" | tr -d ' ')
dd if="$work/hex0.exe" bs=1 skip=1536 count="$raw_size" 2>/dev/null > "$work/hex0-from-literal.raw"
cmp "$work/hex0.raw" "$work/hex0-from-literal.raw"
echo 'PASS: independent Windows reference listing bytes match source-generated runtime and auditable root'
