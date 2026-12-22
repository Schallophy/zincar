#!/bin/sh
# Native source-only entry acceptance; run in the dedicated bootstrap audit.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) target=linux-x86_64 ;;
    Darwin:arm64) target=macos-aarch64 ;;
    Darwin:x86_64) target=macos-x86_64 ;;
    *) echo 'Requires a supported native POSIX host' >&2; exit 2 ;;
esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
checkout="$work/checkout"
mkdir -p "$checkout/tools" "$checkout/bootstrap" "$checkout/.build"
cp -R "$root/compiler" "$root/lib" "$root/rt" "$root/examples" "$checkout/"
cp -R "$root/bootstrap/native" "$checkout/bootstrap/"
cp "$root/tools/bootstrap.sh" "$root/tools/bootstrap.ps1" "$checkout/tools/"
printf '%s\n' 'cached tool must not be consumed or changed' > "$checkout/.build/zincar1"
reject() {
    rc=0; sh "$checkout/tools/bootstrap.sh" > "$work/rejected.log" 2>&1 || rc=$?
    [ "$rc" -ne 0 ] && grep -F "$1" "$work/rejected.log"
}
printf '\000\001' > "$checkout/compiler/invalid.zcr"
reject 'Expected UTF-8 text'
rm "$checkout/compiler/invalid.zcr"
ln -s /dev/null "$checkout/compiler/invalid.zcr"
reject 'Source trees must not contain symbolic links'
rm "$checkout/compiler/invalid.zcr"
printf '%s\n' '/absolute-source.zcr' > "$checkout/compiler/invalid.modules"
reject 'Invalid module path'
rm "$checkout/compiler/invalid.modules"
sh "$checkout/tools/bootstrap.sh" --toolchain "$work/verified"
grep -Fx 'cached tool must not be consumed or changed' "$checkout/.build/zincar1"
test "$(find "$checkout/.build" -type f | wc -l | tr -d ' ')" -eq 1
if [ "$target" = linux-x86_64 ]; then
    (cd "$work/verified"; sha256sum -c SHA256SUMS)
else
    (cd "$work/verified"; shasum -a 256 -c SHA256SUMS)
fi
test -s "$work/verified/SOURCE_SHA256SUMS"
grep -F '  compiler/main.zcr' "$work/verified/SOURCE_SHA256SUMS" >/dev/null
grep -F '  tools/bootstrap.sh' "$work/verified/SOURCE_SHA256SUMS" >/dev/null
grep -F '  tools/bootstrap.ps1' "$work/verified/SOURCE_SHA256SUMS" >/dev/null
if grep -F '  .build/' "$work/verified/SOURCE_SHA256SUMS" >/dev/null; then
    echo 'Cache file in staged source manifest' >&2
    exit 1
fi
(
    cd "$checkout"
    "$work/verified/zincar1" examples/fib.zcr "--target=$target" > "$work/fib.cas"
    "$work/verified/zincar-as" "$work/fib.cas" "--target=$target" > "$work/fib"
)
chmod 755 "$work/fib"
if [ "$target" != linux-x86_64 ]; then
    /usr/bin/codesign --verify --strict "$work/fib" 2>/dev/null ||
        /usr/bin/codesign --force --sign - --timestamp=none "$work/fib"
fi
rc=0; "$work/fib" || rc=$?
test "$rc" -eq 55
rc=0; sh "$checkout/tools/bootstrap.sh" --toolchain "$work/verified" > "$work/existing.log" 2>&1 || rc=$?
test "$rc" -eq 2
if [ -n "${ZINCAR_ENTRY_EXPECTED_MANIFEST:-}" ]; then
    cmp "$work/verified/SOURCE_SHA256SUMS" "$ZINCAR_ENTRY_EXPECTED_MANIFEST"
    echo 'PASS: native source manifest matches independent Linux input inventory'
fi
if [ -n "${ZINCAR_ENTRY_MANIFEST_OUT:-}" ]; then
    test ! -e "$ZINCAR_ENTRY_MANIFEST_OUT"
    cp "$work/verified/SOURCE_SHA256SUMS" "$ZINCAR_ENTRY_MANIFEST_OUT"
fi
echo 'PASS: text-only native entry, existing output protection and actual exported compiler'
