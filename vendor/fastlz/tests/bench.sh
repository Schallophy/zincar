#!/bin/sh
# Unified C vs Zincar benchmark for the converted FastLZ library.
# Usage: bench.sh [ITERS] [LEN]
# Env:
#   BENCH_REPS=5                repetitions per variant/mode (median/min/variance)
#   BENCH_MODES="1 2 3 4"       1=compress-L1 2=compress-L2 3=decompress-L1 4=decompress-L2
#   BENCH_LLVM_EXTRA=1          add LLVM no-IR-opt -O2 and IR-opt -O1/-O3 rows
#   ZINCAR_BACKEND / CLANG etc. are not used; every variant is built explicitly.
# Same input buffer, entry API, iteration count and checksum for every build.
# Wall time is measured externally with CLOCK_REALTIME (date +%s%N); peak RSS
# is recorded when /usr/bin/time is available.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
VENDOR=$(cd "$HERE/.." && pwd)
ROOT=$(cd "$VENDOR/../.." && pwd)
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
ITERS=${1:-500}
LEN=${2:-65536}
REPS=${BENCH_REPS:-5}
MODES=${BENCH_MODES:-"1 2 3 4"}
LLVM_EXTRA=${BENCH_LLVM_EXTRA:-1}
TIME_BIN=/usr/bin/time
TMP=$(mktemp -d "${TMPDIR:-/tmp}/fastlz-bench.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail() { echo "bench.sh: $*" >&2; exit 1; }

now_ns() { date +%s%N; }
ns_to_ms() { awk -v ns="$1" 'BEGIN { printf "%.1f\n", ns / 1000000.0 }'; }
ns_to_s() { awk -v ns="$1" 'BEGIN { printf "%.6f\n", ns / 1000000000.0 }'; }

[ -x "$ZINCAR" ] || fail "zincar not found: $ZINCAR"
[ -x "$CLANG" ] || fail "C reference compiler not found: $CLANG"
command -v clang >/dev/null 2>&1 || fail "clang executable is required for the LLVM backend (PATH)"

echo "FastLZ benchmark: iters=$ITERS len=$LEN reps=$REPS modes=\"$MODES\""
echo "host: $(uname -srm)"
echo "cpu: $(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | sed 's/^[^:]*: //' || uname -m)"
echo "cpus: $(nproc 2>/dev/null || echo '?')"
echo "c_reference: $("$CLANG" --version | head -1)"
echo "llvm_backend_clang: $(clang --version | head -1)"
echo "zincar: $ZINCAR"

# Build the C reference once.
t0=$(now_ns)
if ! "$CLANG" -O2 -std=c99 -DFASTLZ_USE_MEMMOVE=0 \
        -I"$VENDOR/upstream" "$HERE/perf_ref.c" "$VENDOR/upstream/fastlz.c" \
        -o "$TMP/bin_c" >"$TMP/build_c.log" 2>&1; then
    cat "$TMP/build_c.log" >&2
    fail "C reference build failed"
fi
t1=$(now_ns)
printf '%s\n' "$(ns_to_ms $((t1 - t0)))" > "$TMP/compile_c"

# Build converted module harness variants.
cp "$VENDOR/src/fastlz.zcr" "$TMP/fastlz.zcr" || fail "cannot copy module source"
sed "s#@ROOT@#$ROOT#g" "$HERE/perf_zincar.zcr.in" > "$TMP/perf.zcr"

build_variant() {
    name=$1
    shift
    t0=$(now_ns)
    if ! "$ZINCAR" build "$TMP/perf.zcr" --target=linux-x86_64 "$@" \
            --module-source "$TMP/fastlz.zcr" -o "$TMP/bin_$name" \
            >"$TMP/build_$name.log" 2>&1; then
        cat "$TMP/build_$name.log" >&2
        fail "Zincar build failed for $name"
    fi
    t1=$(now_ns)
    printf '%s\n' "$(ns_to_ms $((t1 - t0)))" > "$TMP/compile_$name"
}

build_variant native-default
build_variant native-opt --opt
build_variant llvm-default --backend=llvm
build_variant llvm-opt --backend=llvm --opt
VARIANTS="c native-default native-opt llvm-default llvm-opt"
if [ "$LLVM_EXTRA" = "1" ]; then
    build_variant llvm-noopt-O2 --backend=llvm --llvm-O=2
    build_variant llvm-opt-O1 --backend=llvm --opt --llvm-O=1
    build_variant llvm-opt-O3 --backend=llvm --opt --llvm-O=3
    VARIANTS="$VARIANTS llvm-noopt-O2 llvm-opt-O1 llvm-opt-O3"
fi

variant_label() {
    case "$1" in
        c) echo "C-clang18-O2" ;;
        native-default) echo "Zincar-native-default" ;;
        native-opt) echo "Zincar-native-opt" ;;
        llvm-default) echo "Zincar-LLVM-default" ;;
        llvm-opt) echo "Zincar-LLVM-opt" ;;
        llvm-noopt-O2) echo "Zincar-LLVM-noIRopt-O2" ;;
        llvm-opt-O1) echo "Zincar-LLVM-opt-O1" ;;
        llvm-opt-O3) echo "Zincar-LLVM-opt-O3" ;;
        *) echo "$1" ;;
    esac
}
mode_label() {
    case "$1" in
        1) echo "compress-L1" ;;
        2) echo "compress-L2" ;;
        3) echo "decompress-L1" ;;
        4) echo "decompress-L2" ;;
        *) echo "mode$1" ;;
    esac
}

time_available=0
if [ -x "$TIME_BIN" ]; then
    time_available=1
fi

for mode in $MODES; do
    case "$mode" in
        1|2|3|4) ;;
        *) fail "unknown benchmark mode: $mode" ;;
    esac
    c_median=""
    c_min=""
    c_var=""
    c_thr=""
    echo ""
    echo "=== mode=$mode ($(mode_label "$mode")) iters=$ITERS len=$LEN reps=$REPS ==="
    printf '%-25s %9s %10s %10s %10s %10s %10s %8s %8s %s\n' \
        "variant" "bytes" "compile_ms" "median_s" "min_s" "var_s2" "MiB_per_s" "rel_C" "rss_kb" "checksum"
    for name in $VARIANTS; do
        bin="$TMP/bin_$name"
        [ -x "$bin" ] || fail "missing benchmark binary: $name"
        times="$TMP/times_${mode}_${name}"
        : > "$times"
        expected="$TMP/expected_${mode}_${name}"
        rss_max=0
        r=1
        while [ "$r" -le "$REPS" ]; do
            outfile="$TMP/out.tmp"
            errfile="$TMP/err.tmp"
            rssfile="$TMP/rss.tmp"
            : > "$rssfile"
            if [ "$time_available" -eq 1 ]; then
                t0=$(now_ns)
                "$TIME_BIN" -f "%M" -o "$rssfile" "$bin" "$mode" "$LEN" "$ITERS" \
                    >"$outfile" 2>"$errfile"
                rc=$?
                t1=$(now_ns)
            else
                t0=$(now_ns)
                "$bin" "$mode" "$LEN" "$ITERS" >"$outfile" 2>"$errfile"
                rc=$?
                t1=$(now_ns)
            fi
            [ "$rc" -eq 0 ] || { cat "$errfile" >&2; fail "$name mode=$mode failed (exit $rc)"; }
            out=$(cat "$outfile")
            [ -n "$out" ] || fail "$name mode=$mode produced empty output"
            if [ "$name" = "c" ] && [ "$r" -eq 1 ]; then
                printf '%s\n' "$out" > "$TMP/expected_$mode"
            fi
            printf '%s\n' "$out" > "$expected"
            cmp -s "$TMP/expected_$mode" "$expected" ||
                fail "checksum mismatch: $(variant_label "$name") mode=$mode got '$out' want '$(cat "$TMP/expected_$mode")'"
            ns_to_s $((t1 - t0)) >> "$times"
            if [ "$time_available" -eq 1 ]; then
                rss=$(cat "$rssfile")
                [ -n "$rss" ] || rss=0
                if [ "$rss" -gt "$rss_max" ]; then rss_max=$rss; fi
            fi
            r=$((r + 1))
        done
        stats=$(sort -n "$times" | awk '
            { a[NR] = $1 }
            END {
                n = NR;
                min = a[1];
                med = (n % 2 == 1) ? a[(n + 1) / 2] : (a[n / 2] + a[n / 2 + 1]) / 2;
                sum = 0;
                for (i = 1; i <= n; i++) sum += a[i];
                mean = sum / n;
                var = 0;
                for (i = 1; i <= n; i++) { d = a[i] - mean; var += d * d; }
                var /= n;
                printf "%.6f %.6f %.8f", med, min, var;
            }')
        set -- $stats
        med=$1
        min=$2
        var=$3
        bytes_mib=$(awk -v len="$LEN" -v it="$ITERS" 'BEGIN { printf "%.6f", (len * it) / 1048576.0 }')
        thr=$(awk -v b="$bytes_mib" -v m="$med" 'BEGIN { if (m > 0) printf "%.2f", b / m; else printf "0.00" }')
        if [ "$name" = "c" ]; then
            c_median=$med
            c_min=$min
            c_var=$var
            c_thr=$thr
            rel="1.000"
        else
            rel=$(awk -v c="$c_median" -v m="$med" 'BEGIN { if (m > 0) printf "%.3f", c / m; else printf "0.000" }')
        fi
        if [ "$time_available" -eq 1 ]; then
            rss_out=$rss_max
        else
            rss_out="-"
        fi
        bin_bytes=$(wc -c < "$bin" | tr -d ' ')
        compile_ms=$(cat "$TMP/compile_$name")
        checksum=$(printf '%s' "$out" | tr ' ' '/')
        printf '%-25s %9d %10s %10.6f %10.6f %10.8f %10s %8s %8s %s\n' \
            "$(variant_label "$name")" "$bin_bytes" "$compile_ms" "$med" "$min" "$var" \
            "$thr" "$rel" "$rss_out" "$checksum"
    done
done
