#!/bin/sh
# Local development cache only: the independent cold audit never consumes this.
set -eu
export LC_ALL=C
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) target=linux-x86_64; suffix=; hash=sha256sum ;;
    Darwin:arm64) target=macos-aarch64; suffix=.aarch64; hash=shasum ;;
    Darwin:x86_64) target=macos-x86_64; suffix=.macos; hash=shasum ;;
    *) exit 2 ;;
esac
mode=${1:-}
receipt=".build/native-checkout.$target.sha256"
manifest=".build/native-checkout.$target.sources"
case "$mode" in
    check) [ "$#" = 1 ] || exit 2; [ -f "$receipt" ] && [ ! -L "$receipt" ] || exit 1 ;;
    record) [ "$#" = 2 ] || exit 2; [ -f "$2" ] && [ ! -L "$2" ] || exit 1 ;;
    *) exit 2 ;;
esac
[ -d .build ] && [ ! -L .build ] && [ -d .build/test ] && [ ! -L .build/test ] || exit 1
work=$(mktemp -d .build/.native-receipt.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
if [ "$mode" = record ]; then
    cp "$2" "$work/sources"
    sh tools/bootstrap.sh --verify-sources "$work/sources"
    # Publish the source manifest before the receipt that authenticates it.
    mv -f "$work/sources" "$manifest"
else
    sh tools/bootstrap.sh --verify-sources "$manifest"
fi
set -- "$manifest" bin/zincar tools/tool_policy.py tools/checkout-bootstrap-cache.sh
for tool in ".build/zincar1$suffix" ".build/zincar1.base$suffix" ".build/zincar-as$suffix" \
            .build/test/zincar1 .build/test/zincar-as .build/test/zincar-be; do
    [ -s "$tool" ] && [ -x "$tool" ] && [ ! -L "$tool" ] || exit 1
    set -- "$@" "$tool" "$tool.origin"
done
for path do
    [ -f "$path" ] && [ ! -L "$path" ] || exit 1
done
case "$hash" in
    sha256sum) sha256sum "$@" > "$work/receipt" ;;
    shasum) shasum -a 256 "$@" > "$work/receipt" ;;
esac
if [ "$mode" = record ]; then
    mv -f "$work/receipt" "$receipt"
else
    cmp -s "$work/receipt" "$receipt"
fi
