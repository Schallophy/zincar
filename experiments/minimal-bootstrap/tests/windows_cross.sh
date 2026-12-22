#!/bin/sh
# Cross-emit real Zincar sources using two independently built scalar
# compiler generations. This does not claim native Windows self-hosting.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
one=$1; two=$2; image=$3; work=$4
mkdir -p "$work"
cd "$work"
c1="$root/bootstrap/stages/compile1"
p="$root/bootstrap/stages/windows-x86_64/image0"
native() { env -i PATH= "$@"; }
frame() {
    printf 'ZCRW\n'
    for unit in "$@"; do
        wc -c < "$unit" | tr -d ' '
        cat "$unit"
    done
}
cross() {
    name=$1
    shift
    frame "$@" > "$name.frame"
    native "$one" < "$name.frame" > "$name.raw"
    native "$two" < "$name.frame" > "$name-again.raw"
    cmp "$name.raw" "$name-again.raw"
    native "$image" < "$name.raw" > "$name.exe"
    test -s "$name.exe"
}
for fixture in literal scalar control runtime primitives; do
    cross "$fixture" "$c1/a64_${fixture}_fixture.zcr"
done
cross compiler "$c1/compile1.zcr" "$c1/main.zcr"
cross image "$p/image0.zcr" "$p/main.zcr"
# Reject unimplemented OS primitives instead of emitting Linux syscalls.
printf '%s\n' 'unsafe fn main() i64 { return sys_read(0, 0, 0) }' > invalid.zcr
frame invalid.zcr > invalid.frame
rc=0; native "$one" < invalid.frame > rejected.raw || rc=$?
test "$rc" -ne 0 && test ! -s rejected.raw
# The existing shared runtime is a single audited suffix of both the
# compiler and a fixture without literal string data.
tail -c 637 compiler.raw > runtime-bytes.raw
tail -c 637 control.raw > control-runtime.raw
cmp runtime-bytes.raw control-runtime.raw
echo 'PASS: shared x86-64 source compiler and checked Windows workspace cross output'
seed="$root/bootstrap/stages/seed0"
frame "$seed/platform_windows.zcr" "$seed/backend_x86.zcr" "$seed/seed0.zcr" "$p/image0.zcr" "$seed/main_windows.zcr" > seed.frame
native "$one" < seed.frame > seed.raw
native "$two" < seed.frame > seed-again.raw
cmp seed.raw seed-again.raw
native "$image" < seed.raw > seed.exe
perl -ne '
    s/#.*//;
    for (split) {
        die "invalid seed hex" unless /\A[0-9A-Fa-f]{2}\z/;
        print pack("H2", $_);
    }
' "$seed/windows-x64.hex0" > seed-literal.exe
cmp seed.exe seed-literal.exe
printf 'ZCRM\n' > seed-map.frame
tail -c +6 seed.frame >> seed-map.frame
native "$two" < seed-map.frame > seed-map.tsv
awk '/^# region / && $3 > 1536 && $4 != "$strings" && $4 != "$padding" { print $3-1536 "\t" $4 }' "$seed/windows-x64.hex0" > seed-map-literal.tsv
cmp seed-map.tsv seed-map-literal.tsv
echo 'PASS: portable Windows seed reproduced from shared frontend and audited region map'
# Exercise the expanded internal production transport without introducing
# extra intermediate anchors. Native execution is checked independently.
for fixture in windows_raw a64_large_frame; do
    frame "$c1/${fixture}_fixture.zcr" > extended.frame
    printf 'ZCRX\n' > "$fixture-x.frame"
    tail -c +6 extended.frame >> "$fixture-x.frame"
    native "$one" < "$fixture-x.frame" > "$fixture-x.raw"
    native "$two" < "$fixture-x.frame" > "$fixture-x-again.raw"
    cmp "$fixture-x.raw" "$fixture-x-again.raw"
    native "$image" < "$fixture-x.raw" > "$fixture-x.exe"
done
tail -c 1680 windows_raw-x.raw > production-io-bytes.raw
echo 'PASS: extended Windows raw ABI and activation arenas cross-generated'
