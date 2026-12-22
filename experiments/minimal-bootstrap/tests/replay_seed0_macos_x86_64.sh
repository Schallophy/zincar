#!/bin/sh
# Independent Intel Mac cold replay. No Rosetta, installed Zincar, host
# compiler or assembler. The normal OS code-signing tool signs images.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in
    Darwin:x86_64) ;;
    *) echo 'Requires native Intel macOS' >&2; exit 2 ;;
esac
if [ "$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || printf 0)" = 1 ]; then
    echo 'Rosetta does not satisfy the Intel cold replay' >&2; exit 2
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
seed="$root/bootstrap/stages/seed0"
c1="$root/bootstrap/stages/compile1"
image="$root/bootstrap/stages/darwin/image0"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
native() { /usr/bin/env -i PATH= "$@"; }
check() { printf '%s  %s\n' "$2" "$1" | shasum -a 256 -c --status; }
sign() {
    cp "$1" "$2"
    chmod 755 "$2"
    /usr/bin/codesign --force --sign - --timestamp=none "$2" 2>/dev/null
    /usr/bin/codesign --verify --strict "$2"
}
frame() (
    printf 'ZCR%s\n' "$1"
    shift
    for s in "$@"; do
        wc -c < "$s" | tr -d ' '
        cat "$s"
    done
)
package() {
    { printf 'ZCRP\n'; cat "$2"; } | native "$1" > "$3"
}

replay() (
    mkdir "$work/$1"
    cd "$work/$1"
    # The literal hex0 is the only initial host byte materialization.
    perl -ne '
        s/#.*//;
        for (split) {
            die "invalid root byte" unless /\A[0-9A-Fa-f]{2}\z/;
            print pack("H2", $_);
        }
    ' "$root/bootstrap/root/macos-x86_64/hex0.hex" > hex0.pre
    check hex0.pre f01a8bb984265485737054db947cd41edf02ad53b6a2d4856dc739b3753429c4
    sign hex0.pre hex0
    printf "%s\n" "  Audited Intel root signed; replaying literal"
    native ./hex0 < "$root/bootstrap/root/macos-x86_64/hex0.hex" > hex0-rebuilt.pre
    cmp hex0.pre hex0-rebuilt.pre
    printf "%s\n" "  Hex decoder self-reproduction passed"
    native ./hex0 < "$seed/macos-x64.hex0" > seed.pre
    check seed.pre 6d57487d8a8cffd411227176b3169ba5dfba4e16dc1aa8f7723ae3860b09412b
    sign seed.pre seed0
    printf "%s\n" "  Restricted Intel seed decoded; compiling shared compiler"
    # A single source-based seed builds the shared compiler directly.
    frame I "$c1/compile1.zcr" "$c1/main.zcr" > self.frame
    native ./seed0 < self.frame > compiler1.pre
    sign compiler1.pre compiler1
    printf "%s\n" "  Shared compiler built; checking fixed points"
    cc=./compiler1
    for gen in 2 3 4; do
        native "$cc" < self.frame > "compiler$gen.raw"
        package ./seed0 "compiler$gen.raw" "compiler$gen.pre"
        sign "compiler$gen.pre" "compiler$gen"
        cc="./compiler$gen"
        if [ "$gen" -gt 2 ]; then
            cmp compiler2.raw "compiler$gen.raw"
            cmp compiler2.pre "compiler$gen.pre"
        fi
    done
    # Reproduce the literal seed and its review map from the actual source.
    frame I "$seed/platform_darwin_x86.zcr" "$seed/backend_x86.zcr" "$seed/seed0.zcr" "$image/macho_image.zcr" "$seed/main_darwin_x86.zcr" > seed.frame
    native "$cc" < seed.frame > seed-rebuilt.raw
    package ./seed0 seed-rebuilt.raw seed-rebuilt.pre
    cmp seed.pre seed-rebuilt.pre
    printf "%s\n" "  Restricted seed reproduced from shared sources"
    frame J "$seed/platform_darwin_x86.zcr" "$seed/backend_x86.zcr" "$seed/seed0.zcr" "$image/macho_image.zcr" "$seed/main_darwin_x86.zcr" > seed-map.frame
    native "$cc" < seed-map.frame > seed-map.tsv
    awk '/^# region / && $3 > 696 && $4 != "$strings" && $4 != "$padding" && $4 != "$metadata" { print $3-696 "\t" $4 }' "$seed/macos-x64.hex0" > seed-map-literal.tsv
    cmp seed-map.tsv seed-map-literal.tsv
    # Rebuild the shared source-based Mach-O writer and use it directly.
    frame I "$image/macho_image.zcr" "$image/main_intel.zcr" > image.frame
    native "$cc" < image.frame > image.raw
    package ./seed0 image.raw image.pre
    sign image.pre image0
    native ./image0 < compiler2.raw > repacked.pre
    cmp compiler2.pre repacked.pre
    for fixture in literal scalar control runtime primitives; do
        frame I "$c1/a64_${fixture}_fixture.zcr" > fixture.frame
        native "$cc" < fixture.frame > "$fixture.raw"
        native ./image0 < "$fixture.raw" > "$fixture.pre"
        sign "$fixture.pre" "$fixture"
        rc=0
        if [ "$fixture" = runtime ]; then
            printf A | native "./$fixture" > runtime.out || rc=$?
            printf 'B87654321abcdefghiC' | cmp - runtime.out
        else
            native "./$fixture" || rc=$?
        fi
        test "$rc" -eq 42
    done
    # Dynamic root decoding must not publish any bad trailing input.
    cat "$seed/macos-x64.hex0" > malformed.hex
    printf G >> malformed.hex
    rc=0; native ./hex0 < malformed.hex > rejected || rc=$?
    test "$rc" -eq 1 && test ! -s rejected
    echo 'PASS: native Intel Mac single-seed compiler and image writer fixed points'
    sh "$root/tests/production_macos.sh" "$(pwd)/compiler2" "$(pwd)/image0" "$root/../.." "$(pwd)/production"
)
replay first
replay second
for f in hex0.pre seed.pre compiler1.pre compiler2.raw compiler2.pre compiler3.raw compiler4.raw seed-rebuilt.pre seed-map.tsv image.pre control.pre runtime.out production/fixed/main1.pre production/fixed/as1.pre; do
    cmp "$work/first/$f" "$work/second/$f"
done
if [ "$#" -gt 0 ]; then
    cross=$(CDPATH= cd -- "$1" && pwd -P)
    cmp "$work/first/compiler2.pre" "$cross/compiler.pre"
    cmp "$work/first/seed.pre" "$cross/seed.pre"
    cmp "$work/first/image.pre" "$cross/image.pre"
    cmp "$work/first/control.raw" "$cross/control.raw"
    cmp "$work/first/production/fixed/main1.pre" "$cross/production/main.pre"
    cmp "$work/first/production/fixed/as1.pre" "$cross/production/as.pre"
    echo 'PASS: independent Intel native and Linux-cross scalar output matches'
fi
echo 'PASS: two independent native Intel Mac complete cold replays, zero historical anchors'
