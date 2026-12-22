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
for fixture in literal scalar control; do
    native ./image0 "$payloads/$fixture.raw" "$fixture.pre"
    sign "$fixture.pre" "$fixture"
    status=0
    native "./$fixture" || status=$?
    test "$status" -eq 42
done
echo 'PASS: native macOS arm64 execution of three source-generated scalar programs'
