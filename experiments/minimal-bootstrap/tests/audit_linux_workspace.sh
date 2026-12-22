#!/bin/sh
# Development listing check; neither assembler nor objcopy is a cold input.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
seed="$root/bootstrap/stages/seed0/linux-x64.hex0"
listing="$root/bootstrap/stages/linux-x86_64/runtime/workspace.s"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
as --64 -o "$work/workspace.o" "$listing"
objcopy -O binary -j .text "$work/workspace.o" "$work/workspace.raw"
perl -ne 's/#.*//; for(split){die "invalid byte" unless /\A[0-9A-Fa-f]{2}\z/; print pack("H2",$_)}' "$seed" > "$work/seed"
offset=$(awk '/^# region / && $4 == "$rt" { print $3 }' "$seed")
test -n "$offset"
size=$(wc -c < "$work/workspace.raw" | tr -d ' ')
dd if="$work/seed" bs=1 skip="$offset" count="$size" 2>/dev/null > "$work/seed-workspace.raw"
cmp "$work/workspace.raw" "$work/seed-workspace.raw"
echo 'PASS: independent Linux workspace listing matches restricted seed'
