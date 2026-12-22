#!/bin/sh
# Independent Apple Silicon cold replay. Nothing from a Linux job is
# required; the optional artifact comparison is performed after replay.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in Darwin:arm64) ;; *) echo 'Requires native macOS arm64' >&2; exit 2 ;; esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
seed="$root/bootstrap/stages/seed0"
c1="$root/bootstrap/stages/compile1"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
native() { env -i PATH= "$@"; }
check() { printf '%s  %s\n' "$2" "$1" | shasum -a 256 -c --status; }
sign() {
    cp "$1" "$2"
    chmod 755 "$2"
    /usr/bin/codesign --force --sign - --timestamp=none "$2"
    /usr/bin/codesign --verify --strict "$2"
}
frame() {
    printf 'ZCR%s\n' "$1"
    shift
    for src in "$@"; do
        wc -c < "$src" | tr -d ' '
        cat "$src"
    done
}
reject() {
    printf '%s\n' "$1" > invalid.zcr
    frame A invalid.zcr > invalid.set
    rc=0; native ./seed0 < invalid.set > rejected.raw || rc=$?
    test "$rc" -ne 0 && test ! -s rejected.raw
}
replay() (
    mkdir "$work/$1"
    cd "$work/$1"
    # Literal byte loader; no host compiler/assembler/linker.
    perl -ne 's/#.*//; for (split) { die "invalid hexadecimal byte\n" unless /\A[0-9a-fA-F]{2}\z/; print pack("H2", $_) or die "write: $!\n" } close STDOUT or die "write: $!\n" if eof' "$root/bootstrap/root/macos-aarch64/hex0.hex" > hex0.pre
    check hex0.pre 51a1cc0cbd6a1127ecd57ebabc5689082f0921306878bf7faf2995a28590cc58
    sign hex0.pre hex0
    native ./hex0 "$root/bootstrap/stages/macos-aarch64/hex1/hex1.hex" hex1.pre
    check hex1.pre cff62ffdda4449776c4184c1151ff4786477f974f4e2827e0425cbbb7ab88d45
    sign hex1.pre hex1
    native ./hex1 "$root/bootstrap/stages/macos-aarch64/image0/image0.hex1" image0.pre
    check image0.pre b8d57d4d564250cf0d0684591f8e2360f9a43ef2e178fd7ca6183ab873af21e5
    sign image0.pre image0
    native ./hex1 "$seed/arm64-darwin.hex1" seed0.raw
    check seed0.raw ec179683e6bc30fa8948972d4fc21f9b79196e90dbd45bd99a3b768ae8af1e36
    native ./image0 seed0.raw seed0.pre
    sign seed0.pre seed0

    # The only compiler in the first invocation is the restricted native
    # seed, and the source is the real shared compiler (not a snapshot).
    frame A "$c1/compile1.zcr" "$c1/main.zcr" > self-source
    native ./seed0 < self-source > compiler1.raw
    native ./image0 compiler1.raw compiler1.pre
    sign compiler1.pre compiler1
    native ./compiler1 < self-source > compiler2.raw
    native ./image0 compiler2.raw compiler2.pre
    sign compiler2.pre compiler2
    native ./compiler2 < self-source > compiler3.raw
    cmp compiler2.raw compiler3.raw
    native ./image0 compiler3.raw compiler3.pre
    cmp compiler2.pre compiler3.pre

    # Close the source-to-seed proof in the opposite direction. Check
    # both source-derived function offsets and the identical runtime.
    frame A "$seed/backend_a64.zcr" "$seed/seed0.zcr" "$seed/main.zcr" > seed-source
    native ./compiler1 < seed-source > seed0-rebuilt.raw
    cmp seed0.raw seed0-rebuilt.raw
    native ./compiler2 < seed-source > seed0-rebuilt.raw
    cmp seed0.raw seed0-rebuilt.raw
    frame D "$seed/backend_a64.zcr" "$seed/seed0.zcr" "$seed/main.zcr" > seed-map-source
    native ./compiler2 < seed-map-source > seed0-map.tsv
    awk '/^# region / && $3 != 0 { print $3 "\t" $4 }' "$seed/arm64-darwin.hex1" > seed0-comment-map.tsv
    cmp seed0-map.tsv seed0-comment-map.tsv
    tail -c 536 seed0.raw > seed-runtime.raw
    tail -c 536 compiler2.raw > compiler-runtime.raw
    cmp seed-runtime.raw compiler-runtime.raw

    common_image="$root/bootstrap/stages/darwin/image0"
    frame A "$common_image/macho_image.zcr" "$common_image/main_arm.zcr" > common-image-source
    native ./compiler2 < common-image-source > common-image.raw
    native ./image0 common-image.raw common-image.pre
    sign common-image.pre common-image
    native ./common-image < compiler2.raw > common-repacked.pre
    cmp compiler2.pre common-repacked.pre

    # Exercise native compiler output from all three ordinary fixtures
    # and the checked workspace fixture, without any cross-built inputs.
    for fixture in literal scalar control runtime primitives large_frame; do
        frame A "$c1/a64_${fixture}_fixture.zcr" > fixture-source
        native ./compiler2 < fixture-source > "$fixture.raw"
        native ./image0 "$fixture.raw" "$fixture.pre"
        sign "$fixture.pre" "$fixture"
        rc=0
        if [ "$fixture" = runtime ]; then
            printf 'A' | native "./$fixture" > runtime.out || rc=$?
            printf 'B87654321abcdefghiC' | cmp - runtime.out
        else
            native "./$fixture" || rc=$?
        fi
        test "$rc" -eq 42
    done

    # The seed is deliberately restricted, with no silent fallback to
    # legacy syntax, unsafe operations, unchecked binding or integer wrap.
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
        frame A sample.zcr bad.zcr > bad.set
        rc=0; native ./seed0 < bad.set > rejected.raw || rc=$?
        test "$rc" -ne 0 && test ! -s rejected.raw
    done
    printf 'use sample\nfn main() i64 { return sample::open() }\n' > valid.zcr
    frame A sample.zcr valid.zcr > valid.set
    native ./seed0 < valid.set > visible.raw
    native ./image0 visible.raw visible.pre
    sign visible.pre visible
    rc=0; native ./visible || rc=$?
    test "$rc" -eq 42
    sh "$root/tests/production_macos_arm64.sh" "$(pwd)/compiler2" "$(pwd)/image0" "$root/../.." "$(pwd)/production"
)
replay first
replay second
for f in hex0.pre hex1.pre image0.pre seed0.raw seed0.pre compiler1.raw compiler1.pre compiler2.raw compiler2.pre compiler3.raw seed0-rebuilt.raw seed0-map.tsv literal.raw scalar.raw control.raw runtime.raw primitives.raw large_frame.raw production/fixed/main1.pre production/fixed/as1.pre; do
    cmp "$work/first/$f" "$work/second/$f"
done
# Optional independent-route consistency comparison. The entire native
# proof above succeeds even when this directory does not exist.
if [ "$#" -gt 0 ]; then
    payloads=$(CDPATH= cd -- "$1" && pwd -P)
    cmp "$work/first/compiler2.raw" "$payloads/compiler-a64.raw"
    for fixture in literal scalar control runtime primitives large_frame; do
        cmp "$work/first/$fixture.raw" "$payloads/$fixture.raw"
    done
    echo 'PASS: independent Linux and macOS compiler output matches'
fi
echo 'PASS: two independent Apple Silicon cold replays, seed reproduced from source'
wc -c "$work/first/seed0.raw" "$work/first/compiler2.raw"
