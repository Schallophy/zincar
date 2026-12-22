#!/bin/sh
# Reconstruct Intel Mach-O outputs from independent audited-source Linux
# compiler generations. Native Intel cold replay accepts them only as
# optional comparison artifacts.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
one=$1; two=$2; work=$3
mkdir -p "$work"
cd "$work"
c1="$root/bootstrap/stages/compile1"
seed="$root/bootstrap/stages/seed0"
image="$root/bootstrap/stages/darwin/image0"
native() { env -i PATH= "$@"; }
frame() (
    printf 'ZCR%s\n' "$1"
    shift
    for src in "$@"; do
        wc -c < "$src" | tr -d ' '
        cat "$src"
    done
)
frame 1 "$image/macho_image.zcr" "$image/main_intel.zcr" > packer-linux.frame
native "$one" < packer-linux.frame > image-linux
native "$two" < packer-linux.frame > image-linux-rebuilt
cmp image-linux image-linux-rebuilt
chmod 755 image-linux
cross() {
    name=$1
    shift
    frame I "$@" > "$name.frame"
    native "$one" < "$name.frame" > "$name.raw"
    native "$two" < "$name.frame" > "$name-again.raw"
    cmp "$name.raw" "$name-again.raw"
    native ./image-linux < "$name.raw" > "$name.pre"
    test -s "$name.pre"
}
for fixture in literal scalar control runtime primitives; do
    cross "$fixture" "$c1/a64_${fixture}_fixture.zcr"
done
cross compiler "$c1/compile1.zcr" "$c1/main.zcr"
cross image "$image/macho_image.zcr" "$image/main_intel.zcr"
cross seed "$seed/platform_darwin_x86.zcr" "$seed/backend_x86.zcr" "$seed/seed0.zcr" "$image/macho_image.zcr" "$seed/main_darwin_x86.zcr"
perl -ne '
    s/#.*//;
    for (split) {
        die "invalid seed byte" unless /\A[0-9A-Fa-f]{2}\z/;
        print pack("H2", $_);
    }
' "$seed/macos-x64.hex0" > seed-literal.pre
cmp seed.pre seed-literal.pre
printf 'ZCRJ\n' > seed-map.frame
tail -c +6 seed.frame >> seed-map.frame
native "$two" < seed-map.frame > seed-map.tsv
awk '/^# region / && $3 > 696 && $4 != "$strings" && $4 != "$padding" && $4 != "$metadata" { print $3-696 "\t" $4 }' "$seed/macos-x64.hex0" > seed-map-literal.tsv
cmp seed-map.tsv seed-map-literal.tsv
tail -c 484 compiler.raw > runtime-bytes.raw
tail -c 484 control.raw > control-runtime.raw
cmp runtime-bytes.raw control-runtime.raw
printf '%s\n' 'unsafe fn main() i64 { return sys_read(0, 0, 0) }' > rejected.zcr
frame I rejected.zcr > rejected.frame
rc=0; native "$one" < rejected.frame > rejected.raw || rc=$?
test "$rc" -ne 0 && test ! -s rejected.raw
for fixture in darwin_raw a64_large_frame; do
    frame T "$c1/${fixture}_fixture.zcr" > "$fixture.frame"
    native "$one" < "$fixture.frame" > "$fixture.raw"
    native "$two" < "$fixture.frame" > "$fixture-again.raw"
    cmp "$fixture.raw" "$fixture-again.raw"
    native ./image-linux < "$fixture.raw" > "$fixture.pre"
done
tail -c 340 a64_large_frame.raw > production-runtime.raw
echo 'PASS: Intel scalar cross images and single-seed source/region reproduction'
