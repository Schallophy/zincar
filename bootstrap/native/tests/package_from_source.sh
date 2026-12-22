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
if [ -n "${ZINCAR_ENTRY_EXPECTED_MANIFEST:-}" ]; then
    cmp "$ZINCAR_ENTRY_EXPECTED_MANIFEST" "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS"
    echo "PASS: package carries the independently verified source identity"
fi
grep -F '  compiler/main.zcr' "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" >/dev/null
mkdir -p "$work/install/bin" "$work/conflict/bin" "$work/installed-run"
sh tools/package-native.sh install "$pkg" "$work/install/bin"
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) name=zincar.exe ;;
    *) name=zincar ;;
esac
cmp "$pkg/bin/$name" "$work/install/bin/$name"
test "$(ls -A "$work/install/bin")" = "$name"
printf 'fn main() i64 { return 42; }\n' > "$work/installed-run/probe.zcr"
(
    cd "$work/installed-run"
    rc=0; PATH="$work/install/bin" "$name" run probe.zcr || rc=$?
    test "$rc" -eq 42
)
sh tools/package-native.sh install "$pkg" "$work/install/bin"
test "$(ls -A "$work/install/bin")" = "$name"
printf '%s\n' 'existing unrelated file' > "$work/conflict/bin/$name"
if sh tools/package-native.sh install "$pkg" "$work/conflict/bin" > "$work/conflict.log" 2>&1; then
    echo 'Unexpected install over an unrelated file' >&2
    exit 1
fi
grep -F 'installation would replace a different file' "$work/conflict.log"
grep -Fx 'existing unrelated file' "$work/conflict/bin/$name"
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

# The direct source install command uses the same package/verification path
# but must remove the transient package and publish only the executable.
mkdir -p "$work/direct/bin" "$work/direct-scratch"
if TMPDIR="$work/direct-scratch" sh tools/package-native.sh install --from-source "$work/missing-directory" > "$work/direct-invalid.log" 2>&1; then
    echo 'Unexpected direct installation to a missing directory' >&2
    exit 1
fi
grep -F 'installation directory must already exist' "$work/direct-invalid.log"
test -z "$(ls -A "$work/direct-scratch")"
TMPDIR="$work/direct-scratch" sh tools/package-native.sh install --from-source "$work/direct/bin"
test -z "$(ls -A "$work/direct-scratch")"
test "$(ls -A "$work/direct/bin")" = "$name"
cmp "$work/install/bin/$name" "$work/direct/bin/$name"
(
    cd "$work/installed-run"
    rc=0; PATH="$work/direct/bin" "$name" run probe.zcr || rc=$?
    test "$rc" -eq 42
)
test ! -e .build && test ! -e bootstrap.lock
echo 'PASS: direct source install leaves only the verified executable'
