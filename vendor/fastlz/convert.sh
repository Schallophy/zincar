#!/bin/sh
# Reproducible C -> Zincar conversion of the pinned FastLZ library.
# Usage: convert.sh OUTPUT.zcr [ZINCARTR_BIN]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:?usage: convert.sh OUTPUT.zcr [zincartr]}
ZTR=${2:-"$HERE/../../.build/translate/zincartr"}
[ -x "$ZTR" ] || { echo "convert.sh: converter not built: $ZTR" >&2; exit 1; }
exec "$ZTR" "$HERE/upstream/fastlz.c" \
    --entry fastlz_compress_level --entry fastlz_decompress --entry fastlz_compress \
    --module fastlz \
    --target x86_64-unknown-linux-gnu \
    --license-file "$HERE/LICENSE" \
    -I"$HERE/upstream" \
    -DFASTLZ_USE_MEMMOVE=0 \
    -o "$OUT"
