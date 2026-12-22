#!/bin/sh
# Native cold replay shared by the two Darwin targets.
set -eu
export LC_ALL=C
arch=$1
shift
if [ "$(uname -s):$(uname -m)" != "Darwin:$arch" ]; then
    echo "Requires native Darwin $arch" >&2
    exit 2
fi
if [ "$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || printf 0)" = 1 ]; then
    echo 'Rosetta does not satisfy native cold replay' >&2
    exit 2
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
seed="$root/bootstrap/stages/seed0"
c1="$root/bootstrap/stages/compile1"
image="$root/bootstrap/stages/darwin/image0"
case "$arch" in
    arm64)
        hx="$root/bootstrap/root/macos-aarch64/hex0.hex"
        hx_hash=51a1cc0cbd6a1127ecd57ebabc5689082f0921306878bf7faf2995a28590cc58
        literal="$seed/macos-arm64.hex0"
        seed_hash=b2019502e31f8476f34a777da6867297d52731cd96e4dae8fd9d09714d6d491e
        transport=A; audit=D; image_main=main_arm.zcr
        fixtures='literal scalar control runtime primitives large_frame'
        ;;
    x86_64)
        hx="$root/bootstrap/root/macos-x86_64/hex0.hex"
        hx_hash=f01a8bb984265485737054db947cd41edf02ad53b6a2d4856dc739b3753429c4
        literal="$seed/macos-x64.hex0"
        seed_hash=6d57487d8a8cffd411227176b3169ba5dfba4e16dc1aa8f7723ae3860b09412b
        transport=I; audit=J; image_main=main_intel.zcr
        fixtures='literal scalar control runtime primitives'
        ;;
    *) echo 'Unsupported Darwin architecture' >&2; exit 2 ;;
esac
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
    for s in "$@"; do wc -c < "$s" | tr -d ' '; cat "$s"; done
)
seed_frame() {
    if [ "$arch" = arm64 ]; then
        frame "$1" "$seed/backend_a64.zcr" "$seed/seed0.zcr" "$image/macho_image.zcr" "$seed/main_darwin_arm64.zcr"
    else
        frame "$1" "$seed/platform_darwin_x86.zcr" "$seed/backend_x86.zcr" "$seed/seed0.zcr" "$image/macho_image.zcr" "$seed/main_darwin_x86.zcr"
    fi
}
decode() {
    if [ "$arch" = arm64 ]; then native ./hex0 "$1" "$2"
    else native ./hex0 < "$1" > "$2"; fi
}
package() {
    { printf 'ZCRP\n'; cat "$2"; } | native "$1" > "$3"
}
reject() {
    printf '%s\n' "$1" > invalid.zcr
    frame "$transport" invalid.zcr > invalid.frame
    rc=0; native ./seed0 < invalid.frame > rejected.pre || rc=$?
    test "$rc" -ne 0 && test ! -s rejected.pre
}

replay() (
    mkdir "$work/$1"
    cd "$work/$1"
    perl -ne 's/#.*//; for(split) { die "invalid root byte" unless /\A[0-9A-Fa-f]{2}\z/; print pack("H2",$_) or die "write: $!" } close STDOUT or die "write: $!" if eof' "$hx" > hex0.pre
    check hex0.pre "$hx_hash"
    sign hex0.pre hex0
    decode "$hx" hex0-rebuilt.pre
    cmp hex0.pre hex0-rebuilt.pre
    decode "$literal" seed.pre
    check seed.pre "$seed_hash"
    sign seed.pre seed0
    printf '%s\n' '  Native root and restricted seed verified'
    frame "$transport" "$c1/compile1.zcr" "$c1/main.zcr" > self.frame
    native ./seed0 < self.frame > compiler1.pre
    sign compiler1.pre compiler1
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
    seed_frame "$transport" > seed.frame
    native "$cc" < seed.frame > seed-rebuilt.raw
    package ./seed0 seed-rebuilt.raw seed-rebuilt.pre
    cmp seed.pre seed-rebuilt.pre
    seed_frame "$audit" > seed-map.frame
    native "$cc" < seed-map.frame > seed-map.tsv
    awk '/^# region / && $3 > 696 && $4 != "$strings" && $4 != "$padding" && $4 != "$metadata" { print $3-696 "\t" $4 }' "$literal" > seed-map-literal.tsv
    cmp seed-map.tsv seed-map-literal.tsv
    frame "$transport" "$image/macho_image.zcr" "$image/$image_main" > image.frame
    native "$cc" < image.frame > image.raw
    package ./seed0 image.raw image.pre
    sign image.pre image0
    native ./image0 < compiler2.raw > repacked.pre
    cmp compiler2.pre repacked.pre
    echo 'PASS: native single-seed compiler and image writer fixed points'
    if [ -z "${ZINCAR_NATIVE_EXPORT:-}" ]; then
        for fixture in $fixtures; do
            frame "$transport" "$c1/a64_${fixture}_fixture.zcr" > fixture.frame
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
            test "$rc" -eq 42 || { echo "$fixture exited $rc" >&2; exit 1; }
        done
        # Exercise exact page boundaries and a large image using the new
        # source-built image writer, not any historical packaging executable.
        page=4096
        [ "$arch" != arm64 ] || page=16384
        size=$(wc -c < literal.raw | tr -d ' ')
        boundary=$(( ((696 + size + page - 1) / page) * page ))
        remaining=$((boundary - 696 - size))
        for n in "$remaining" "$((remaining + 1))" 1048576; do
            cp literal.raw padded.raw
            if [ "$n" -gt 0 ]; then head -c "$n" /dev/zero >> padded.raw; fi
            native ./image0 < padded.raw > "page-$n.pre"
            sign "page-$n.pre" page-program
            rc=0; native ./page-program || rc=$?
            test "$rc" -eq 42
            expected=$(( ((696 + size + n + page - 1) / page) * page + 64 ))
            test "$(wc -c < "page-$n.pre" | tr -d ' ')" -eq "$expected"
        done
        if [ "$arch" = arm64 ]; then
            rc=0; native ./hex0 || rc=$?
            test "$rc" -eq 2
            printf '00 0\n' > malformed.hex
            rc=0; decode malformed.hex rejected || rc=$?
            test "$rc" -eq 1
        fi
        reject 'fn main() i64 { let x: i64 = 1 x = 2 return x }'
        reject 'fn main() i64 { var x: i64 = 1 }'
        reject 'fn main() i64 { if 1 { let x: i64 = 2 } return x }'
        reject 'fn main() i64 { return 9223372036854775808 }'
        reject 'fn main() i64 { return -9223372036854775809 }'
        reject 'fn main() i64 { return 1 / 2 }'
        reject 'import "legacy.zcr" fn main() i64 { return 1 }'
        reject 'include "legacy.zcr" fn main() i64 { return 1 }'
        reject 'fn main() i64 { return missing(1) }'
        reject 'fn f() i64 { return 1 } fn f() i64 { return 2 } fn main() i64 { return f() }'
        reject 'use nonexistent fn main() i64 { return 2 }'
        printf 'module sample\nfn hidden() i64 { return 42 }\npub fn open() i64 { return hidden() }\n' > sample.zcr
        for bad in 'fn main() i64 { return sample::open() }' 'use sample
fn main() i64 { return sample::hidden() }'; do
            printf '%s\n' "$bad" > bad.zcr
            frame "$transport" sample.zcr bad.zcr > bad.frame
            rc=0; native ./seed0 < bad.frame > rejected.pre || rc=$?
            test "$rc" -ne 0 && test ! -s rejected.pre
        done
        printf 'use sample\nfn main() i64 { return sample::open() }\n' > valid.zcr
        frame "$transport" sample.zcr valid.zcr > valid.frame
        native ./seed0 < valid.frame > visible.pre
        sign visible.pre visible
        rc=0; native ./visible || rc=$?
        test "$rc" -eq 42
        if [ "$arch" = x86_64 ]; then
            cat "$literal" > malformed.hex
            printf G >> malformed.hex
            rc=0; decode malformed.hex rejected || rc=$?
            test "$rc" -eq 1 && test ! -s rejected
        fi
    fi
    sh "$root/tests/production_macos.sh" "$(pwd)/compiler2" "$(pwd)/image0" "$root/../.." "$(pwd)/production"
)
replay first
if [ -n "${ZINCAR_NATIVE_EXPORT:-}" ]; then
    cp "$work/first/production/fixed/main3" "$ZINCAR_NATIVE_EXPORT/zincar1"
    cp "$work/first/production/fixed/as1" "$ZINCAR_NATIVE_EXPORT/zincar-as"
    exit 0
fi
replay second
for f in hex0.pre seed.pre compiler1.pre compiler2.raw compiler2.pre compiler3.raw compiler4.raw seed-rebuilt.pre seed-map.tsv image.pre runtime.out production/fixed/main1.pre production/fixed/as1.pre; do
    cmp "$work/first/$f" "$work/second/$f"
done
for fixture in $fixtures; do cmp "$work/first/$fixture.raw" "$work/second/$fixture.raw"; done
for image in "$work/first"/page-*.pre; do cmp "$image" "$work/second/${image##*/}"; done
if [ "$#" -gt 0 ]; then
    cross=$(CDPATH= cd -- "$1" && pwd -P)
    if [ "$arch" = arm64 ]; then
        cmp "$work/first/compiler2.raw" "$cross/compiler-a64.raw"
        cmp "$work/first/seed.pre" "$cross/seed0-arm.pre"
        for fixture in $fixtures; do cmp "$work/first/$fixture.raw" "$cross/$fixture.raw"; done
    else
        cmp "$work/first/compiler2.pre" "$cross/compiler.pre"
        cmp "$work/first/seed.pre" "$cross/seed.pre"
        cmp "$work/first/image.pre" "$cross/image.pre"
        cmp "$work/first/control.raw" "$cross/control.raw"
        cmp "$work/first/production/fixed/main1.pre" "$cross/production/main.pre"
        cmp "$work/first/production/fixed/as1.pre" "$cross/production/as.pre"
    fi
    echo 'PASS: independent native and Linux-cross Darwin output matches'
fi
echo 'PASS: two independent native Darwin complete cold replays, zero historical anchors'
