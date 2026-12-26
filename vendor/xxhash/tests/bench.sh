#!/bin/sh
# Unified C vs Zincar benchmark for the converted xxHash scalar subset.
# Usage: bench.sh [ITERS] [LEN]
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
VENDOR=$(CDPATH= cd -- "$HERE/.." && pwd -P)
ROOT=$(CDPATH= cd -- "$VENDOR/../.." && pwd -P)
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
ITERS=${1:-20000}
LEN=${2:-65536}
REPS=${BENCH_REPS:-3}
ZBACKEND=${ZINCAR_BACKEND:-native}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/xxhash-bench-XXXXXX") || exit 1
trap 'rm -rf -- "$TMP"' EXIT INT TERM

"$CLANG" -O2 -std=c99 -DXXH_NO_XXH3 -DXXH_NO_STREAM \
    -DXXH_FORCE_MEMORY_ACCESS=0 -DXXH_CPU_LITTLE_ENDIAN=1 \
    -DNO_CLANG_BUILTIN -I"$VENDOR/upstream" \
    "$HERE/perf_ref.c" "$VENDOR/upstream/xxhash.c" -o "$TMP/perf_c"
check_compile() { :; }
cp "$VENDOR/src/xxhash.zcr" "$TMP/xxhash.zcr"
sed "s#@ROOT@#$ROOT#g" "$HERE/perf_zincar.zcr.in" > "$TMP/perf_zincar.zcr"
set -- "$ZINCAR" build "$TMP/perf_zincar.zcr" --target=linux-x86_64 --opt \
    --module-source "$TMP/xxhash.zcr"
[ "$ZBACKEND" = native ] || {
    [ "$ZBACKEND" = llvm ] || { echo "ZINCAR_BACKEND must be native or llvm" >&2; exit 2; }
    set -- "$@" --backend=llvm
}
set -- "$@" -o "$TMP/perf_z"
"$@"
for mode in 32 64; do
    c_out=$("$TMP/perf_c" "$mode" "$LEN" "$ITERS")
    z_out=$("$TMP/perf_z" "$mode" "$LEN" "$ITERS")
    [ "$c_out" = "$z_out" ] || {
        echo "FAIL checksum XXH$mode: C=$c_out Zincar=$z_out" >&2
        exit 1
    }
    echo "PASS XXH$mode checksum $c_out (iters=$ITERS len=$LEN reps=$REPS backend=$ZBACKEND)"
done
