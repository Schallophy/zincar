#!/bin/sh
# Development oracle independent of the native cold chain.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cross=$(CDPATH= cd -- "$1" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
i="$root/bootstrap/root/macos-x86_64"
runtime="$root/bootstrap/stages/darwin/x86_64-runtime/workspace.s"
as --64 -o "$work/runtime.o" "$runtime"
objcopy -O binary -j .text "$work/runtime.o" "$work/runtime.raw"
cmp "$work/runtime.raw" "$cross/runtime-bytes.raw"
as --64 -o "$work/production.o" "$root/bootstrap/stages/darwin/x86_64-runtime/production_io.s"
objcopy -O binary -j .text "$work/production.o" "$work/production.raw"
cmp "$work/production.raw" "$cross/production-runtime.raw"
cat "$i/hex0.s" "$root/bootstrap/root/x86_64_common/hex0_core.s" "$i/exit.s" > "$work/hex0.s"
sed '/^\.global /d' "$runtime" >> "$work/hex0.s"
as --64 -o "$work/root.o" "$work/hex0.s"
objcopy -O binary -j .text "$work/root.o" "$work/root.raw"
perl -ne 's/#.*//; for(split){die "invalid root byte" unless /\A[0-9A-Fa-f]{2}\z/; print pack("H2",$_)}' "$i/hex0.hex" > "$work/root.pre"
n=$(wc -c < "$work/root.raw" | tr -d ' ')
dd if="$work/root.pre" bs=1 skip=696 count="$n" 2>/dev/null > "$work/literal.raw"
cmp "$work/root.raw" "$work/literal.raw"
echo 'PASS: Intel reference listing bytes match generated runtime and audited root'
