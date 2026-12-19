#!/bin/sh
# Reproducible C -> Zincar conversion of the pinned xxHash scalar subset.
# Usage: convert.sh OUTPUT.zcr [ZINCARTR_BIN]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:?usage: convert.sh OUTPUT.zcr [zincartr]}
ZTR=${2:-"$HERE/../../.build/translate/zincartr"}
[ -x "$ZTR" ] || { echo "convert.sh: converter not built: $ZTR" >&2; exit 1; }
exec "$ZTR" "$HERE/upstream/xxhash.c" \
    --entry XXH32 --entry XXH64 \
    --module xxhash \
    --target x86_64-unknown-linux-gnu \
    --license-file "$HERE/LICENSE" \
    -I"$HERE/upstream" \
    -DXXH_NO_XXH3 \
    -DXXH_NO_STREAM \
    -DXXH_FORCE_MEMORY_ACCESS=0 \
    -DXXH_CPU_LITTLE_ENDIAN=1 \
    -DNO_CLANG_BUILTIN \
    -o "$OUT"
