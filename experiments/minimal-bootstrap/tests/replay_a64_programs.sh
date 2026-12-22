#!/bin/sh
# Native execution of scalar source bodies emitted by the Linux root.
# No prebuilt compiler or generated machine-code fixture is kept here.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in Darwin:arm64) ;; *) echo 'Requires native macOS arm64' >&2; exit 2 ;; esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
payloads=$(CDPATH= cd -- "$1" && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
native() { env -i PATH= "$@"; }
sign() {
    cp "$1" "$2"
    chmod 755 "$2"
    /usr/bin/codesign --force --sign - --timestamp=none "$2"
    /usr/bin/codesign --verify --strict "$2"
}
cd "$work"
perl -ne 's/#.*//; for (split) { die "invalid hexadecimal byte\n" unless /\A[0-9a-fA-F]{2}\z/; print pack("H2", $_) or die "write: $!\n" } close STDOUT or die "write: $!\n" if eof' "$root/bootstrap/root/macos-aarch64/hex0.hex" > hex0.pre
sign hex0.pre hex0
native ./hex0 "$root/bootstrap/stages/macos-aarch64/hex1/hex1.hex" hex1.pre
sign hex1.pre hex1
native ./hex1 "$root/bootstrap/stages/macos-aarch64/image0/image0.hex1" image0.pre
sign image0.pre image0
for fixture in literal scalar control primitives large_frame; do
    native ./image0 "$payloads/$fixture.raw" "$fixture.pre"
    sign "$fixture.pre" "$fixture"
    status=0
    native "./$fixture" || status=$?
    test "$status" -eq 42
done
echo 'PASS: native macOS arm64 execution of three source-generated scalar programs'

# Native checked workspace semantics, including growth through two
# allocation boundaries, EOF and invalid offsets/values.
native ./image0 "$payloads/runtime.raw" runtime.pre
sign runtime.pre runtime
status=0
printf 'A' | native ./runtime > runtime.out || status=$?
test "$status" -eq 42
printf 'B87654321abcdefghiC' | cmp - runtime.out

# Rebuild the actual shared compiler twice on Apple Silicon using the
# exact source units from this checkout. The Linux-produced first body is
# only a temporary cross-seed for this test, not the native cold root.
c1="$root/bootstrap/stages/compile1"
frame() {
    printf 'ZCRA\n'
    for src in "$@"; do
        wc -c < "$src" | tr -d ' '
        cat "$src"
    done
}
frame "$c1/compile1.zcr" "$c1/main.zcr" > self-source
native ./image0 "$payloads/compiler-a64.raw" compiler1.pre
sign compiler1.pre compiler1
native ./compiler1 < self-source > compiler2.raw
cmp "$payloads/compiler-a64.raw" compiler2.raw
native ./image0 compiler2.raw compiler2.pre
sign compiler2.pre compiler2
native ./compiler2 < self-source > compiler3.raw
cmp compiler2.raw compiler3.raw
# The native compiler must also produce the exact scalar fixture emitted
# by the independent Linux root.
frame "$c1/a64_control_fixture.zcr" > control-source
native ./compiler2 < control-source > native-control.raw
cmp "$payloads/control.raw" native-control.raw
echo 'PASS: native macOS arm64 compiler two-generation fixed point and runtime contract'

# Also prove the independent native cold route before comparing its
# output with the temporary Linux artifact.
sh "$root/tests/replay_seed0_macos_arm64.sh" "$payloads"
