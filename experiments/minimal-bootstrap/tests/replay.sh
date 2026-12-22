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
    frame "$support" "$c1/asm_input.zcr" "$c1/compile1.zcr" "$c1/source_driver.zcr" > driver-set
    native ./compile2 < driver-set > self-driver
    chmod 755 self-driver
    native ./self-driver "$c1/main.zcr" --module-source "$c1/compile1.zcr" > rebuilt-compiler
    cmp compile2 rebuilt-compiler
    native ./self-driver "$c1/source_driver.zcr" --module-source "$support" --module-source "$c1/asm_input.zcr" --module-source "$c1/compile1.zcr" > rebuilt-driver
    cmp self-driver rebuilt-driver
    # Cross-generated scalar bodies must match between the initial source
    # compiler and both independently self-built generations.
    for fixture in literal scalar control runtime; do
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
    printf 'fn main() i64 { return 4 / 2 }\n' > unsupported.zcr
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
)
replay first
replay second
for f in hex0 hex1 as0 as1 compile0 compile1 compile2 compile3 compile4 self-driver literal.raw scalar.raw control.raw runtime.raw compiler-a64.raw production/source-units production/normalize-body production/main-modern.zcr production/as-modern.zcr production/compiler production/assembler production/main/main production/main/as; do
    cmp "$work/first/$f" "$work/second/$f"
done
if [ -n "${ZINCAR_BOOTSTRAP_A64_OUTPUT:-}" ]; then
    mkdir -p "$ZINCAR_BOOTSTRAP_A64_OUTPUT"
    cp "$work/first/literal.raw" "$work/first/scalar.raw" "$work/first/control.raw" "$work/first/runtime.raw" "$work/first/compiler-a64.raw" "$ZINCAR_BOOTSTRAP_A64_OUTPUT/"
fi
echo 'PASS: two independent cold replays, no historical source anchors'
