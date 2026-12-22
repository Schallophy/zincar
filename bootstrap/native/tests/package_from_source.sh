#!/bin/sh
# Build the existing standalone package from the new cold root only.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
checkout="$work/checkout"
mkdir -p "$checkout/tools" "$checkout/bootstrap"
cp -R "$root/compiler" "$root/lib" "$root/rt" "$root/examples" "$checkout/"
cp -R "$root/bootstrap/native" "$checkout/bootstrap/"
cp "$root/LICENSE" "$checkout/"
cp "$root/tools/bootstrap.sh" "$root/tools/bootstrap.ps1" "$root/tools/package-native.sh" "$checkout/tools/"
for file in "$root"/tools/*.zcr "$root"/tools/*.c; do cp "$file" "$checkout/tools/"; done
cd "$checkout"
test ! -e bootstrap.lock && test ! -e seed && test ! -e .build
unset ZINCAR_TOOLS_DIR ZINCAR_C1 ZINCAR_AS ZINCAR_NATIVE_VERSION
if ZINCAR_C1=not-used sh tools/package-native.sh build --from-source "$work/rejected" > "$work/overrides.log" 2>&1; then
    echo 'Unexpected source bootstrap with installed compiler override' >&2
    exit 1
fi
grep -F 'cannot be combined with installed tool overrides' "$work/overrides.log"
sh tools/package-native.sh build --from-source "$work/dist"
set -- "$work"/dist/zincar-native-*
test "$#" -eq 1 && test -d "$1"
pkg=$1
grep -F '"bootstrap_kind": "native-source"' "$pkg/native-manifest.json"
grep -F '"compiler_anchor": "native-source-' "$pkg/native-manifest.json"
test -s "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS"
grep -F '  compiler/main.zcr' "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" >/dev/null
sh tools/package-native.sh verify "$pkg"
test ! -e .build && test ! -e bootstrap.lock
# Even a newly recomputed outer checksum must not hide a mismatch against
# the source manifest fingerprint recorded by the package builder.
printf '%s\n' 'modified source manifest' >> "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS"
if command -v sha256sum >/dev/null 2>&1; then
    digest=$(sha256sum "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" | awk '{print $1}')
else
    digest=$(shasum -a 256 "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" | awk '{print $1}')
fi
awk -v digest="$digest" '$2 == "BOOTSTRAP_SOURCE_SHA256SUMS" { print digest "  " $2; next } { print }' "$pkg/SHA256SUMS" > "$work/SHA256SUMS"
mv "$work/SHA256SUMS" "$pkg/SHA256SUMS"
if sh tools/package-native.sh verify "$pkg" > "$work/tampered.log" 2>&1; then
    echo 'Unexpected success for inconsistent bootstrap source manifest' >&2
    exit 1
fi
grep -F 'bootstrap source manifest fingerprint mismatch' "$work/tampered.log"
echo 'PASS: package from isolated native source root, without historical anchors'
