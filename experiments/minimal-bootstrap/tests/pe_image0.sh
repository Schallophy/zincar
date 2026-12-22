#!/bin/sh
# Called with two already-built independent scalar compiler generations.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
one=$1; two=$2; work=$3
mkdir -p "$work"
cd "$work"
p="$root/bootstrap/stages/windows-x86_64/image0"
frame() {
    printf 'ZCR1\n'
    for s in "$@"; do
        wc -c < "$s" | tr -d ' '
        cat "$s"
    done
}
frame "$p/image0.zcr" "$p/main.zcr" > source
env -i PATH= "$one" < source > writer1
env -i PATH= "$two" < source > writer2
cmp writer1 writer2
chmod 755 writer1 writer2

check_word() {
    actual=$(dd if="$1" bs=1 skip="$2" count="$3" 2>/dev/null | od -An -tx1 | tr -d ' \n')
    test "$actual" = "$4"
}
# Ordinary x86-64 entry: mov ecx,42; sub rsp,40; call [rip+ExitProcess].
# The fixed IAT slot is 0x10f8, next instruction RVA 0x200f.
printf "\271\052\000\000\000\110\203\354\050\377\025\351\360\377\377\314" > small.raw
# Binary data includes embedded zero bytes and crosses the legacy decoder's
# 64 KiB limit. Image construction must not have a similar capacity ceiling.
cp small.raw large.raw
dd if=/dev/zero bs=1024 count=257 2>/dev/null >> large.raw
printf '\377\012\045' >> large.raw
for name in small large; do
    env -i PATH= ./writer1 < "$name.raw" > "$name.exe"
    env -i PATH= ./writer2 < "$name.raw" > "$name-again.exe"
    cmp "$name.exe" "$name-again.exe"
    n=$(wc -c < "$name.raw" | tr -d ' ')
    raw=$(( (n + 511) / 512 * 512 ))
    test "$(wc -c < "$name.exe" | tr -d ' ')" -eq "$((1536 + raw))"
    check_word "$name.exe" 0 2 4d5a
    check_word "$name.exe" 60 4 40000000
    check_word "$name.exe" 64 8 5045000064860200
    check_word "$name.exe" 88 2 0b02
    check_word "$name.exe" 104 4 00200000
    check_word "$name.exe" 364 4 400000c0
    check_word "$name.exe" 404 4 20000060
    dd if="$name.exe" bs=1 skip=1536 count="$n" 2>/dev/null > extracted.raw
    cmp "$name.raw" extracted.raw
done
rc=0; env -i PATH= ./writer1 </dev/null > rejected || rc=$?
test "$rc" -eq 1 && test ! -s rejected
echo 'PASS: shared-source PE32+ writer and variable-length payloads'
