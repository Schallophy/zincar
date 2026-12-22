#!/bin/sh
# Experimental source-only native compiler/assembler export.
# Audit replays remain separate from the normal single-platform build.
set -eu
export LC_ALL=C
if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: sh build-native.sh NEW_OUTPUT_DIRECTORY' >&2
    exit 2
fi
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) replay=tests/replay.sh; host=linux ;;
    Darwin:arm64) replay=tests/replay_seed0_macos_arm64.sh; host=darwin ;;
    Darwin:x86_64) replay=tests/replay_seed0_macos_x86_64.sh; host=darwin ;;
    *) printf '%s\n' 'Native export is not yet verified on this host; use its audit replay.' >&2; exit 2 ;;
esac
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
parent=$(CDPATH= cd -- "$(dirname -- "$1")" && pwd -P)
dest="$parent/$(basename -- "$1")"
if [ -e "$dest" ] || [ -L "$dest" ]; then
    printf '%s\n' 'Output directory already exists.' >&2
    exit 2
fi
stage=$(mktemp -d "$parent/.zincar-native.XXXXXX")
trap 'if [ -n "$stage" ]; then rm -rf -- "$stage"; fi' EXIT
trap 'exit 1' HUP INT TERM
start=$(date +%s)
printf '%s\n' 'Zincar source bootstrap' '  Building and verifying the native toolchain...'
ZINCAR_NATIVE_EXPORT="$stage" sh "$root/$replay"
test -s "$stage/zincar1" && test -x "$stage/zincar1"
test -s "$stage/zincar-as" && test -x "$stage/zincar-as"
if [ -n "${ZINCAR_NATIVE_INPUT_MANIFEST:-}" ]; then
    cp "$ZINCAR_NATIVE_INPUT_MANIFEST" "$stage/SOURCE_SHA256SUMS"
fi
if [ "$host" = linux ]; then
    (cd "$stage"; sha256sum zincar1 zincar-as > SHA256SUMS
        if [ -f SOURCE_SHA256SUMS ]; then sha256sum SOURCE_SHA256SUMS >> SHA256SUMS; fi)
    # GNU mv can atomically publish the entire verified pair without replacement.
    mv -T --no-clobber "$stage" "$dest"
    if [ -e "$stage" ]; then
        printf '%s\n' 'Output directory appeared during the build; nothing was replaced.' >&2
        exit 2
    fi
    stage=
else
    /usr/bin/codesign --verify --strict "$stage/zincar1"
    /usr/bin/codesign --verify --strict "$stage/zincar-as"
    (cd "$stage"; shasum -a 256 zincar1 zincar-as > SHA256SUMS
        if [ -f SOURCE_SHA256SUMS ]; then shasum -a 256 SOURCE_SHA256SUMS >> SHA256SUMS; fi)
    # BSD mv cannot express a no-replace directory rename. Reserve a
    # new private directory first and publish the checksum marker last.
    mkdir -m 700 "$dest" || { echo 'Output directory appeared during the build; nothing was replaced.' >&2; exit 2; }
    if ! (cp -p "$stage/zincar1" "$stage/zincar-as" "$dest/" &&
          if [ -f "$stage/SOURCE_SHA256SUMS" ]; then cp "$stage/SOURCE_SHA256SUMS" "$dest/"; fi &&
          cp "$stage/SHA256SUMS" "$dest/" &&
          cd "$dest" && shasum -a 256 -c --status SHA256SUMS); then
        echo 'Publication failed; no verified output is available.' >&2
        rm -f -- "$dest/zincar1" "$dest/zincar-as" "$dest/SHA256SUMS" "$dest/SOURCE_SHA256SUMS"
        rmdir "$dest" || :
        exit 1
    fi
    chmod 755 "$dest"
fi
printf '  Verified compiler and assembler: %s\n' "$dest"
printf '  Completed in %ss\n' "$(($(date +%s) - start))"
