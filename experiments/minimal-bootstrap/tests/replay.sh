#!/bin/sh
# Auditable Linux x86-64 root and production source replay.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in Linux:x86_64) ;; *) echo 'Requires native Linux x86-64' >&2; exit 2 ;; esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
production=$(CDPATH= cd -- "${1:-$root/../..}" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
native() { timeout 120s env -i PATH= "$@"; }
check() { printf '%s  %s\n' "$2" "$1" | sha256sum -c --status; }
frame() {
    frame_target 1 "$@"
}
frame_target() {
    printf 'ZCR%s\n' "$1"
    shift
    for src in "$@"; do
        wc -c < "$src" | tr -d ' '
        cat "$src"
    done
}
replay() (
    mkdir "$work/$1"; cd "$work/$1"
    # The only bootstrap byte loader; no host compiler/assembler/linker.
    perl -ne '
        s/#.*//;
        for (split) {
            die "$ARGV:$.: invalid hex byte\n" unless /\A[0-9A-Fa-f]{2}\z/;
            print pack("H2", $_) or die "write: $!\n";
        }
        close STDOUT or die "write: $!\n" if eof;
    ' "$root/bootstrap/root/x86_64-linux/hex0.hex" > hex0
    chmod 755 hex0
    check hex0 a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798
    native ./hex0 "$root/bootstrap/stages/hex1/hex1.hex" hex1
    check hex1 02aedd8acbd305eb04fb904c3b11e34b272128d2c6e5c243a82f6004e4cef241
    native ./hex1 "$root/bootstrap/stages/as1/as1.hex1" as1
    check as1 10914a05bec38f8eee267b4c3ad7aac38f6f800b1cd830054481fb9219424e60
    native ./as1 "$root/bootstrap/stages/compile0/compile0.as1" compile0
    check compile0 74ae2529845a31a4dc7f23152e59d68b378a12942535cb43f7ada5c0d069e103
    # as0 is independently checked, not an extra production intermediate.
    native ./hex1 "$root/bootstrap/stages/assembler/as0.hex1" as0
    check as0 dc795955b0ecc16918f006904b13bd0d19f049eede2ea511bbd489e2c897857f
    printf 'mov eax, 60\nmov edi, 42\nsyscall\n' > example.cas
    native ./as0 example.cas as0-example
    native ./as1 example.cas as1-example
    cmp as0-example as1-example
    rc=0; native ./as0-example || rc=$?; test "$rc" -eq 42
    c1="$root/bootstrap/stages/compile1"
    support="$root/bootstrap/stages/compile0/fixtures/bootstrap_support.zcr"
    native ./compile0 "$c1/compile1.zcr" < "$c1/main.zcr" > compile1
    chmod 755 compile1
    frame "$c1/compile1.zcr" "$c1/main.zcr" > self-set
    native ./compile1 < self-set > compile2
    chmod 755 compile2
    native ./compile2 < self-set > compile3
    chmod 755 compile3
    native ./compile3 < self-set > compile4
    cmp compile2 compile3; cmp compile3 compile4
    sh "$root/tests/pe_image0.sh" "$(pwd)/compile2" "$(pwd)/compile3" "$(pwd)/pe-image"
    sh "$root/tests/windows_cross.sh" "$(pwd)/compile2" "$(pwd)/compile3" "$(pwd)/pe-image/writer1" "$(pwd)/win-cross"
    sh "$root/tests/darwin_intel_cross.sh" "$(pwd)/compile2" "$(pwd)/compile3" "$(pwd)/intel-cross"
    frame "$support" "$c1/asm_input.zcr" "$c1/compile1.zcr" "$c1/source_driver.zcr" > driver-set
    native ./compile2 < driver-set > self-driver
    chmod 755 self-driver
    native ./self-driver "$c1/main.zcr" --module-source "$c1/compile1.zcr" > rebuilt-compiler
    cmp compile2 rebuilt-compiler
    native ./self-driver "$c1/source_driver.zcr" --module-source "$support" --module-source "$c1/asm_input.zcr" --module-source "$c1/compile1.zcr" > rebuilt-driver
    cmp self-driver rebuilt-driver
    # Cross-generated scalar bodies must match between the initial source
    # compiler and both independently self-built generations.
    for fixture in literal scalar control runtime primitives large_frame; do
        frame_target A "$c1/a64_${fixture}_fixture.zcr" > a64-set
        native ./compile1 < a64-set > "$fixture.raw"
        native ./compile2 < a64-set > a64-rebuilt.raw
        cmp "$fixture.raw" a64-rebuilt.raw
        native ./compile3 < a64-set > a64-rebuilt.raw
        cmp "$fixture.raw" a64-rebuilt.raw
        test -s "$fixture.raw"
    done
    frame_target A "$c1/compile1.zcr" "$c1/main.zcr" > a64-self-set
    native ./compile1 < a64-self-set > compiler-a64.raw
    native ./compile2 < a64-self-set > compiler-a64-rebuilt.raw
    cmp compiler-a64.raw compiler-a64-rebuilt.raw
    native ./compile3 < a64-self-set > compiler-a64-rebuilt.raw
    cmp compiler-a64.raw compiler-a64-rebuilt.raw
    # Rebuild the literal native seed from its restricted portable source.
    seed="$root/bootstrap/stages/seed0"
    frame_target A "$seed/backend_a64.zcr" "$seed/seed0.zcr" "$seed/main.zcr" > seed-set
    native ./compile1 < seed-set > seed0.raw
    native ./compile2 < seed-set > seed0-rebuilt.raw
    cmp seed0.raw seed0-rebuilt.raw
    native ./compile3 < seed-set > seed0-rebuilt.raw
    cmp seed0.raw seed0-rebuilt.raw
    check seed0.raw ec179683e6bc30fa8948972d4fc21f9b79196e90dbd45bd99a3b768ae8af1e36
    # Both native hex decoders accept the literal seed bytes.
    native ./hex0 "$seed/arm64-darwin.hex1" seed0-from-hex.raw
    cmp seed0.raw seed0-from-hex.raw
    frame_target D "$seed/backend_a64.zcr" "$seed/seed0.zcr" "$seed/main.zcr" > seed-map-set
    native ./compile3 < seed-map-set > seed0-map.tsv
    awk '/^# region / && $3 != 0 { print $3 "\t" $4 }' "$seed/arm64-darwin.hex1" > seed0-comment-map.tsv
    cmp seed0-map.tsv seed0-comment-map.tsv
    # Both generated raw bodies end in the identical checked runtime.
    tail -c 536 seed0.raw > seed-runtime.raw
    tail -c 536 compiler-a64.raw > compiler-runtime.raw
    cmp seed-runtime.raw compiler-runtime.raw
    printf 'fn main() i64 { return get64(0) }\n' > unsupported.zcr
    frame_target A unsupported.zcr > a64-set
    rc=0; native ./compile1 < a64-set > rejected-a64 || rc=$?
    test "$rc" -ne 0 && test ! -s rejected-a64
    # Negative source acceptance and an actual executable from the self-host.
    printf '%s\n' 'fn main() { return 42 }' > invalid.zcr
    rc=0; native ./self-driver invalid.zcr > rejected || rc=$?
    test "$rc" -eq 1 && test ! -s rejected
    printf '%s\n' 'fn main() i64 { return 42 }' > valid.zcr
    native ./self-driver valid.zcr > valid
    chmod 755 valid
    rc=0; native ./valid || rc=$?; test "$rc" -eq 42
    bash "$root/tests/production.sh" "$(pwd)/self-driver" "$production" "$(pwd)/production"
    sh "$root/tests/production_cross.sh" "$(pwd)/production/main/main" "$(pwd)/production/main/as" "$production" "$(pwd)/win-production" --target=windows-x86_64 exe
    sh "$root/tests/production_cross.sh" "$(pwd)/production/main/main" "$(pwd)/production/main/as" "$production" "$(pwd)/intel-production" --target=macos-x86_64 pre
)
replay first
replay second
for f in hex0 hex1 as0 as1 compile0 compile1 compile2 compile3 compile4 pe-image/writer1 pe-image/small.exe pe-image/large.exe self-driver literal.raw scalar.raw control.raw runtime.raw primitives.raw large_frame.raw compiler-a64.raw seed0.raw seed0-map.tsv production/source-units production/normalize-body production/main-modern.zcr production/as-modern.zcr production/compiler production/assembler production/main/main production/main/as; do
    cmp "$work/first/$f" "$work/second/$f"
done
if [ -n "${ZINCAR_BOOTSTRAP_A64_OUTPUT:-}" ]; then
    mkdir -p "$ZINCAR_BOOTSTRAP_A64_OUTPUT"
    cp "$work/first/literal.raw" "$work/first/scalar.raw" "$work/first/control.raw" "$work/first/runtime.raw" "$work/first/primitives.raw" "$work/first/large_frame.raw" "$work/first/compiler-a64.raw" "$ZINCAR_BOOTSTRAP_A64_OUTPUT/"
fi
for file in "$work/first/win-cross/"*; do
    cmp "$file" "$work/second/win-cross/${file##*/}"
done
for file in "$work/first/win-production/"*; do
    cmp "$file" "$work/second/win-production/${file##*/}"
done
for file in "$work/first/intel-cross/"*; do
    cmp "$file" "$work/second/intel-cross/${file##*/}"
done
for file in "$work/first/intel-production/"*; do
    cmp "$file" "$work/second/intel-production/${file##*/}"
done
if [ -n "${ZINCAR_BOOTSTRAP_INTEL_OUTPUT:-}" ]; then
    mkdir -p "$ZINCAR_BOOTSTRAP_INTEL_OUTPUT"
    cp "$work/first/intel-cross/"*.pre "$work/first/intel-cross/"*.raw "$ZINCAR_BOOTSTRAP_INTEL_OUTPUT/"
    mkdir -p "$ZINCAR_BOOTSTRAP_INTEL_OUTPUT/production"
    cp "$work/first/intel-production/"* "$ZINCAR_BOOTSTRAP_INTEL_OUTPUT/production/"
fi
if [ -n "${ZINCAR_BOOTSTRAP_WIN_OUTPUT:-}" ]; then
    mkdir -p "$ZINCAR_BOOTSTRAP_WIN_OUTPUT"
    cp "$work/first/pe-image/small.exe" "$work/first/pe-image/large.exe" "$ZINCAR_BOOTSTRAP_WIN_OUTPUT/"
    mkdir -p "$ZINCAR_BOOTSTRAP_WIN_OUTPUT/shared"
    cp "$work/first/win-cross/"*.exe "$work/first/win-cross/"*.raw "$work/first/win-cross/"*.frame "$ZINCAR_BOOTSTRAP_WIN_OUTPUT/shared/"
    mkdir -p "$ZINCAR_BOOTSTRAP_WIN_OUTPUT/shared/production"
    cp "$work/first/win-production/"*.exe "$work/first/win-production/"*.cas "$ZINCAR_BOOTSTRAP_WIN_OUTPUT/shared/production/"
fi
echo 'PASS: two independent cold replays, no historical source anchors'
