#!/bin/sh
# experiments/clbg/run.sh — build, verify and time the CLBG batch.
#
# POSIX shell only. No GPU, no network, no Python. Everything is written into
# a temporary directory that is removed on exit (including on failure).
#
# Usage:
#   sh experiments/clbg/run.sh
#
# Knobs (environment):
#   CLBG_OFFICIAL=1   also run the official sizes once: nbody N=50000000,
#                     mandelbrot N=16000, fasta N=25000000 and binarytrees N=21
#                     against the C reference. This adds several minutes on a
#                     typical x86-64 machine. The three stdin-driven tasks use
#                     the FASTA N=1000 correctness fixture on every run.
#   CLBG_RAW=1        additionally build nbody with --opt --raw and verify the
#                     same N=1000 output, as a raw-mode parity check.
#   CC=clang          C compiler for the references (default: cc).
#   ZINCAR=...        Zincar launcher (default: ./bin/zincar).
#
# The timing table uses scaled sizes so five interleaved runs stay practical.
# Official-size results for the small-output programs are recorded separately
# by CLBG_OFFICIAL=1. See README.md for why, plus the nbody output note.

set -eu

case "$0" in
    */*) here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) ;;
    *) here=$(pwd) ;;
esac
root=$(CDPATH= cd -- "$here/../.." && pwd)
cd "$root"

ZINCAR=${ZINCAR:-./bin/zincar}
CC=${CC:-cc}
OFFICIAL=${CLBG_OFFICIAL:-0}
RAW=${CLBG_RAW:-0}

tmp=$(mktemp -d "${TMPDIR:-/tmp}/clbg.XXXXXX")
cleanup() { rm -rf "$tmp"; }
trap cleanup EXIT HUP INT TERM

say() { printf '%s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }

# --- build ----------------------------------------------------------------

say "== building (temp dir: $tmp)"

build_zincar() { # name, mode-flag (or empty)
    name=$1
    mode=$2
    out="$tmp/$name.z"
    if [ -n "$mode" ]; then
        # shellcheck disable=SC2086
        "$ZINCAR" build --opt $mode "experiments/clbg/$name.zcr" \
            --module-source experiments/clbg/clbg_util.zcr -o "$out" \
            || fail "zincar build $name.zcr ($mode)"
    else
        "$ZINCAR" build --opt "experiments/clbg/$name.zcr" \
            --module-source experiments/clbg/clbg_util.zcr -o "$out" \
            || fail "zincar build $name.zcr"
    fi
}

build_c() { # name, extra flags
    name=$1
    # shellcheck disable=SC2086
    "$CC" -O2 -o "$tmp/$name.c" "experiments/clbg/c/$name.c" -lm $2 \
        || fail "$CC -O2 $name.c"
}

build_zincar nbody ""
build_zincar spectralnorm ""
build_zincar fannkuchredux ""
build_zincar mandelbrot ""
build_zincar fasta ""
build_zincar binarytrees ""
build_zincar pidigits ""
build_zincar reversecomplement ""
build_zincar knucleotide ""
build_zincar regexredux ""
if [ "$RAW" = "1" ]; then
    build_zincar nbody "--raw" && mv "$tmp/nbody.z" "$tmp/nbody.raw" \
        && build_zincar nbody ""
fi

build_c nbody ""
build_c spectralnorm ""
build_c fannkuchredux ""
build_c mandelbrot ""
build_c fasta ""
build_c binarytrees ""
build_c pidigits ""
build_c reversecomplement ""
build_c knucleotide ""
build_c regexredux ""

say "   built 10 Zincar programs and 10 C references"

# --- correctness ----------------------------------------------------------

say ""
say "== correctness"

printf '%s\n' "-0.169075164" "-0.169087605" > "$tmp/nbody.expected"
printf '%s\n' "1.274224153" > "$tmp/spectralnorm.expected"
printf '%s\n' "3968050" "Pfannkuchen(12) = 65" > "$tmp/fannkuchredux.expected"

# nbody: the published output file is for N=1000. Verify the exact text, and
# verify that the C reference agrees at the same size.
CLBG_N=1000 "$tmp/nbody.z" > "$tmp/nbody.1000.out" || fail "nbody N=1000 exit"
cmp -s "$tmp/nbody.1000.out" "$tmp/nbody.expected" \
    || fail "nbody N=1000 does not match the published output"
"$tmp/nbody.c" 1000 > "$tmp/nbody.c.1000.out"
cmp -s "$tmp/nbody.1000.out" "$tmp/nbody.c.1000.out" \
    || fail "nbody N=1000 differs from the C reference"
say "   nbody          N=1000       exact published text + C match"

# spectralnorm: official N, official output text.
CLBG_N=5500 "$tmp/spectralnorm.z" > "$tmp/spectralnorm.out" \
    || fail "spectralnorm N=5500 exit"
cmp -s "$tmp/spectralnorm.out" "$tmp/spectralnorm.expected" \
    || fail "spectralnorm N=5500 does not match the official output"
"$tmp/spectralnorm.c" 5500 > "$tmp/spectralnorm.c.out"
cmp -s "$tmp/spectralnorm.out" "$tmp/spectralnorm.c.out" \
    || fail "spectralnorm N=5500 differs from the C reference"
say "   spectralnorm   N=5500       exact official text + C match"

# fannkuchredux: official N, both official lines.
"$tmp/fannkuchredux.z" > "$tmp/fannkuchredux.out" \
    || fail "fannkuchredux N=12 exit"
cmp -s "$tmp/fannkuchredux.out" "$tmp/fannkuchredux.expected" \
    || fail "fannkuchredux N=12 does not match the official output"
"$tmp/fannkuchredux.c" 12 > "$tmp/fannkuchredux.c.out"
cmp -s "$tmp/fannkuchredux.out" "$tmp/fannkuchredux.c.out" \
    || fail "fannkuchredux N=12 differs from the C reference"
say "   fannkuchredux  N=12         both official lines + C match"

# mandelbrot: byte-for-byte PBM against the C reference at small sizes.
for n in 7 200 1000; do
    CLBG_N=$n "$tmp/mandelbrot.z" > "$tmp/mandelbrot.$n.out" \
        || fail "mandelbrot N=$n exit"
    "$tmp/mandelbrot.c" "$n" > "$tmp/mandelbrot.c.$n.out"
    cmp -s "$tmp/mandelbrot.$n.out" "$tmp/mandelbrot.c.$n.out" \
        || fail "mandelbrot N=$n differs from the C reference"
    bytes=$(wc -c < "$tmp/mandelbrot.$n.out" | tr -d ' ')
    say "   mandelbrot     N=$n PBM identical ($bytes bytes)"
done

# fasta: byte-for-byte exact output against C at small sizes (including line
# wrapping boundaries) and one larger streaming sequence.
for n in 1 59 60 61 1000 100000; do
    CLBG_N=$n "$tmp/fasta.z" > "$tmp/fasta.$n.out" || fail "fasta N=$n exit"
    "$tmp/fasta.c" "$n" > "$tmp/fasta.c.$n.out"
    cmp -s "$tmp/fasta.$n.out" "$tmp/fasta.c.$n.out" \
        || fail "fasta N=$n differs from the C reference"
done
say "   fasta          N=1..100000 exact text + C match"

# binarytrees: exact tree checksums against the C reference.
for n in 1 4 10; do
    CLBG_N=$n "$tmp/binarytrees.z" > "$tmp/binarytrees.$n.out" \
        || fail "binarytrees N=$n exit"
    "$tmp/binarytrees.c" "$n" > "$tmp/binarytrees.c.$n.out"
    cmp -s "$tmp/binarytrees.$n.out" "$tmp/binarytrees.c.$n.out" \
        || fail "binarytrees N=$n differs from the C reference"
done
say "   binarytrees    N=1,4,10   exact checksums + C match"

# pidigits: official N=10000 text against the C reference, plus partial lines.
CLBG_N=10000 "$tmp/pidigits.z" > "$tmp/pidigits.out" || fail "pidigits N=10000 exit"
"$tmp/pidigits.c" 10000 > "$tmp/pidigits.c.out"
cmp -s "$tmp/pidigits.out" "$tmp/pidigits.c.out" \
    || fail "pidigits N=10000 differs from the C reference"
for n in 1 10 11 100; do
    CLBG_N=$n "$tmp/pidigits.z" > "$tmp/pidigits.$n.out" \
        || fail "pidigits N=$n exit"
    "$tmp/pidigits.c" "$n" > "$tmp/pidigits.c.$n.out"
    cmp -s "$tmp/pidigits.$n.out" "$tmp/pidigits.c.$n.out" \
        || fail "pidigits N=$n differs from the C reference"
done
say "   pidigits       N=10000      exact text + C match"

# Input-driven tasks: the published outputs correspond to the FASTA
# generator's N=1000 fixture (10245 input bytes, 10000 sequence bases).
"$tmp/fasta.c" 1000 > "$tmp/input.fa" || fail "fasta.c N=1000 fixture"
cat > "$tmp/knucleotide.expected" <<'EOF'
T 31.520
A 29.600
C 19.480
G 19.400

AT 9.922
TT 9.602
TA 9.402
AA 8.402
GA 6.321
TC 6.301
TG 6.201
GT 6.041
CT 5.961
AG 5.841
CA 5.461
AC 5.441
CC 4.041
CG 4.021
GC 3.701
GG 3.341

54	GGT
24	GGTA
4	GGTATT
0	GGTATTTTAATT
0	GGTATTTTAATTTATAGT
EOF
"$tmp/knucleotide.z" < "$tmp/input.fa" > "$tmp/knucleotide.out" \
    || fail "knucleotide official fixture exit"
"$tmp/knucleotide.c" < "$tmp/input.fa" > "$tmp/knucleotide.c.out"
cmp -s "$tmp/knucleotide.out" "$tmp/knucleotide.expected" \
    || fail "knucleotide does not match the published output"
cmp -s "$tmp/knucleotide.out" "$tmp/knucleotide.c.out" \
    || fail "knucleotide differs from the C reference"
say "   knucleotide    N=1000       exact published text + C match"

cat > "$tmp/regexredux.expected" <<'EOF'
agggtaaa|tttaccct 1
[cgt]gggtaaa|tttaccc[acg] 0
a[act]ggtaaa|tttacc[agt]t 0
ag[act]gtaaa|tttac[agt]ct 0
agg[act]taaa|ttta[agt]cct 1
aggg[acg]aaa|ttt[cgt]ccct 0
agggt[cgt]aa|tt[acg]accct 0
agggta[cgt]a|t[acg]taccct 0
agggtaa[cgt]|[acg]ttaccct 2

10245
10000
5262
EOF
"$tmp/regexredux.z" < "$tmp/input.fa" > "$tmp/regexredux.out" \
    || fail "regexredux official fixture exit"
"$tmp/regexredux.c" < "$tmp/input.fa" > "$tmp/regexredux.c.out"
cmp -s "$tmp/regexredux.out" "$tmp/regexredux.expected" \
    || fail "regexredux does not match the published output"
cmp -s "$tmp/regexredux.out" "$tmp/regexredux.c.out" \
    || fail "regexredux differs from the C reference"
say "   regexredux     N=1000       exact published text + C match"

"$tmp/reversecomplement.z" < "$tmp/input.fa" > "$tmp/reversecomplement.out" \
    || fail "reversecomplement official fixture exit"
"$tmp/reversecomplement.c" < "$tmp/input.fa" > "$tmp/reversecomplement.c.out"
cmp -s "$tmp/reversecomplement.out" "$tmp/reversecomplement.c.out" \
    || fail "reversecomplement differs from the C reference"
rev_hash=$(sha256sum "$tmp/reversecomplement.out" | cut -d' ' -f1)
[ "$rev_hash" = "549dcdcc7df2685145e6cbdfd682469bd9c12ff1beec93c270f8ba447acd4855" ] \
    || fail "reversecomplement N=1000 does not match the published output"
say "   reversecomp    N=1000       published hash + C match"

# Larger input-driven fixtures cover record growth and all count/replace passes.
"$tmp/fasta.c" 100000 > "$tmp/input.100000.fa" \
    || fail "fasta.c N=100000 fixture"
for n in 1 59 60 61; do
    "$tmp/fasta.c" "$n" > "$tmp/input.$n.fa" || fail "fasta.c N=$n fixture"
    "$tmp/reversecomplement.c" < "$tmp/input.$n.fa" > "$tmp/reverse.c.$n"
    "$tmp/reversecomplement.z" < "$tmp/input.$n.fa" > "$tmp/reverse.z.$n" \
        || fail "reversecomplement N=$n exit"
    cmp -s "$tmp/reverse.z.$n" "$tmp/reverse.c.$n" \
        || fail "reversecomplement N=$n differs from the C reference"
done
"$tmp/reversecomplement.c" < "$tmp/input.100000.fa" > "$tmp/reverse.c.100000"
"$tmp/reversecomplement.z" < "$tmp/input.100000.fa" > "$tmp/reverse.z.100000" \
    || fail "reversecomplement N=100000 exit"
cmp -s "$tmp/reverse.z.100000" "$tmp/reverse.c.100000" \
    || fail "reversecomplement N=100000 differs from the C reference"
"$tmp/knucleotide.c" < "$tmp/input.100000.fa" > "$tmp/knucleotide.c.100000"
"$tmp/knucleotide.z" < "$tmp/input.100000.fa" > "$tmp/knucleotide.z.100000" \
    || fail "knucleotide N=100000 exit"
cmp -s "$tmp/knucleotide.z.100000" "$tmp/knucleotide.c.100000" \
    || fail "knucleotide N=100000 differs from the C reference"
"$tmp/regexredux.c" < "$tmp/input.100000.fa" > "$tmp/regexredux.c.100000"
"$tmp/regexredux.z" < "$tmp/input.100000.fa" > "$tmp/regexredux.z.100000" \
    || fail "regexredux N=100000 exit"
cmp -s "$tmp/regexredux.z.100000" "$tmp/regexredux.c.100000" \
    || fail "regexredux N=100000 differs from the C reference"
say "   input tasks    N=1..100000 growth/replacement + C match"

# Bad overrides must be rejected with a nonzero exit and a stderr message.
for bad in 0 abc 12x ""; do
    if CLBG_N="$bad" "$tmp/mandelbrot.z" > /dev/null 2> "$tmp/bad.err"; then
        fail "mandelbrot accepted CLBG_N='$bad'"
    fi
    [ -s "$tmp/bad.err" ] || fail "mandelbrot rejected CLBG_N='$bad' without a message"
done
if CLBG_N=999999999 "$tmp/spectralnorm.z" > /dev/null 2> "$tmp/bad.err"; then
    fail "spectralnorm accepted CLBG_N above its maximum"
fi
[ -s "$tmp/bad.err" ] || fail "spectralnorm over-max rejection had no message"
if CLBG_N=25000001 "$tmp/fasta.z" > /dev/null 2> "$tmp/bad.err"; then
    fail "fasta accepted CLBG_N above its maximum"
fi
[ -s "$tmp/bad.err" ] || fail "fasta over-max rejection had no message"
if CLBG_N=22 "$tmp/binarytrees.z" > /dev/null 2> "$tmp/bad.err"; then
    fail "binarytrees accepted CLBG_N above its maximum"
fi
[ -s "$tmp/bad.err" ] || fail "binarytrees over-max rejection had no message"
if CLBG_N=10001 "$tmp/pidigits.z" > /dev/null 2> "$tmp/bad.err"; then
    fail "pidigits accepted CLBG_N above its maximum"
fi
[ -s "$tmp/bad.err" ] || fail "pidigits over-max rejection had no message"
say "   CLBG_N         malformed/zero/over-max rejected with stderr"

if [ "$RAW" = "1" ]; then
    CLBG_N=1000 "$tmp/nbody.raw" > "$tmp/nbody.raw.out" \
        || fail "raw nbody N=1000 exit"
    cmp -s "$tmp/nbody.raw.out" "$tmp/nbody.expected" \
        || fail "raw nbody N=1000 does not match the published output"
    say "   nbody --raw    N=1000       same published text"
fi

# --- official-size cross-checks (optional) --------------------------------

if [ "$OFFICIAL" = "1" ]; then
    say ""
    say "== official sizes against the C reference (one run each)"
    "$tmp/nbody.z" > "$tmp/nbody.50m.out" || fail "nbody official N exit"
    "$tmp/nbody.c" 50000000 > "$tmp/nbody.c.50m.out"
    cmp -s "$tmp/nbody.50m.out" "$tmp/nbody.c.50m.out" \
        || fail "nbody official N differs from the C reference"
    say "   nbody N=50000000 output: $(tr '\n' ' ' < "$tmp/nbody.50m.out")"

    "$tmp/mandelbrot.z" > "$tmp/mandelbrot.16000.out" \
        || fail "mandelbrot official N exit"
    "$tmp/mandelbrot.c" 16000 > "$tmp/mandelbrot.c.16000.out"
    cmp -s "$tmp/mandelbrot.16000.out" "$tmp/mandelbrot.c.16000.out" \
        || fail "mandelbrot official N differs from the C reference"
    say "   mandelbrot N=16000 sha256: $(sha256sum "$tmp/mandelbrot.16000.out" | cut -d' ' -f1)"
    say "   mandelbrot N=16000 bytes:  $(wc -c < "$tmp/mandelbrot.16000.out" | tr -d ' ')"

    fz=$( "$tmp/fasta.z" | sha256sum | cut -d' ' -f1 )
    fc=$( "$tmp/fasta.c" 25000000 | sha256sum | cut -d' ' -f1 )
    [ "$fz" = "$fc" ] || fail "fasta official N differs from the C reference"
    say "   fasta N=25000000 sha256:   $fz"

    CLBG_N=21 "$tmp/binarytrees.z" > "$tmp/binarytrees.21.out" \
        || fail "binarytrees official N exit"
    "$tmp/binarytrees.c" 21 > "$tmp/binarytrees.c.21.out"
    cmp -s "$tmp/binarytrees.21.out" "$tmp/binarytrees.c.21.out" \
        || fail "binarytrees official N differs from the C reference"
    say "   binarytrees N=21 exact checksums + C match"
else
    say ""
    say "   (official-size runs skipped; set CLBG_OFFICIAL=1 for nbody/mandelbrot/fasta/binarytrees)"
fi

# --- timing ---------------------------------------------------------------

say ""
say "== timing (5 interleaved runs each, /usr/bin/time -f '%U %S %M')"

NBODY_N=${CLBG_NBODY_N:-2000000}
SPECTRAL_N=${CLBG_SPECTRAL_N:-1000}
FANNKUCH_N=${CLBG_FANNKUCH_N:-10}
MANDELBROT_N=${CLBG_MANDELBROT_N:-2000}
FASTA_N=${CLBG_FASTA_N:-500000}
BINARYTREES_N=${CLBG_BINARYTREES_N:-15}
PIDIGITS_N=${CLBG_PIDIGITS_N:-5000}
INPUT_N=${CLBG_INPUT_N:-500000}
say "   sizes: nbody=$NBODY_N spectralnorm=$SPECTRAL_N fannkuchredux=$FANNKUCH_N mandelbrot=$MANDELBROT_N fasta=$FASTA_N binarytrees=$BINARYTREES_N pidigits=$PIDIGITS_N input=$INPUT_N"
"$tmp/fasta.c" "$INPUT_N" > "$tmp/input.timing.fa" \
    || fail "fasta.c N=$INPUT_N timing fixture"

time_one() { # log, command...
    log=$1
    shift
    /usr/bin/time -f '%U %S %M' -o "$tmp/.one" "$@" > /dev/null
    cat "$tmp/.one" >> "$log"
}

# Programs that read CLBG_N must exec into the measured child. Wrapping them in
# `env VAR=value prog` makes /usr/bin/time report the env process's own RSS
# (a few hundred KiB), which hides the program's real footprint.
time_z() { # log, env assignment, program
    log=$1
    assign=$2
    prog=$3
    /usr/bin/time -f '%U %S %M' -o "$tmp/.one" sh -c "$assign exec \"\$0\"" "$prog" > /dev/null
    cat "$tmp/.one" >> "$log"
}

time_input() { # log, stdin file, program
    log=$1
    input=$2
    prog=$3
    /usr/bin/time -f '%U %S %M' -o "$tmp/.one" sh -c 'exec "$2" < "$1"' sh "$input" "$prog" > /dev/null
    cat "$tmp/.one" >> "$log"
}

median() {
    sort -n | awk '
        { v[NR] = $1 }
        END {
            if (NR == 0) { print "0.000"; exit }
            if (NR % 2 == 1) { printf "%.3f\n", v[(NR + 1) / 2] }
            else { printf "%.3f\n", (v[NR / 2] + v[NR / 2 + 1]) / 2 }
        }'
}

: > "$tmp/nbody.z.t"
: > "$tmp/nbody.c.t"
: > "$tmp/spectralnorm.z.t"
: > "$tmp/spectralnorm.c.t"
: > "$tmp/fannkuchredux.z.t"
: > "$tmp/fannkuchredux.c.t"
: > "$tmp/mandelbrot.z.t"
: > "$tmp/mandelbrot.c.t"
: > "$tmp/fasta.z.t"
: > "$tmp/fasta.c.t"
: > "$tmp/binarytrees.z.t"
: > "$tmp/binarytrees.c.t"
: > "$tmp/pidigits.z.t"
: > "$tmp/pidigits.c.t"
: > "$tmp/reversecomplement.z.t"
: > "$tmp/reversecomplement.c.t"
: > "$tmp/knucleotide.z.t"
: > "$tmp/knucleotide.c.t"
: > "$tmp/regexredux.z.t"
: > "$tmp/regexredux.c.t"

i=0
while [ "$i" -lt 5 ]; do
    time_z "$tmp/nbody.z.t" "CLBG_N=$NBODY_N" "$tmp/nbody.z"
    time_one "$tmp/nbody.c.t" "$tmp/nbody.c" "$NBODY_N"
    time_z "$tmp/spectralnorm.z.t" "CLBG_N=$SPECTRAL_N" "$tmp/spectralnorm.z"
    time_one "$tmp/spectralnorm.c.t" "$tmp/spectralnorm.c" "$SPECTRAL_N"
    time_z "$tmp/fannkuchredux.z.t" "CLBG_N=$FANNKUCH_N" "$tmp/fannkuchredux.z"
    time_one "$tmp/fannkuchredux.c.t" "$tmp/fannkuchredux.c" "$FANNKUCH_N"
    time_z "$tmp/mandelbrot.z.t" "CLBG_N=$MANDELBROT_N" "$tmp/mandelbrot.z"
    time_one "$tmp/mandelbrot.c.t" "$tmp/mandelbrot.c" "$MANDELBROT_N"
    time_z "$tmp/fasta.z.t" "CLBG_N=$FASTA_N" "$tmp/fasta.z"
    time_one "$tmp/fasta.c.t" "$tmp/fasta.c" "$FASTA_N"
    time_z "$tmp/binarytrees.z.t" "CLBG_N=$BINARYTREES_N" "$tmp/binarytrees.z"
    time_one "$tmp/binarytrees.c.t" "$tmp/binarytrees.c" "$BINARYTREES_N"
    time_z "$tmp/pidigits.z.t" "CLBG_N=$PIDIGITS_N" "$tmp/pidigits.z"
    time_one "$tmp/pidigits.c.t" "$tmp/pidigits.c" "$PIDIGITS_N"
    time_input "$tmp/reversecomplement.z.t" "$tmp/input.timing.fa" "$tmp/reversecomplement.z"
    time_input "$tmp/reversecomplement.c.t" "$tmp/input.timing.fa" "$tmp/reversecomplement.c"
    time_input "$tmp/knucleotide.z.t" "$tmp/input.timing.fa" "$tmp/knucleotide.z"
    time_input "$tmp/knucleotide.c.t" "$tmp/input.timing.fa" "$tmp/knucleotide.c"
    time_input "$tmp/regexredux.z.t" "$tmp/input.timing.fa" "$tmp/regexredux.z"
    time_input "$tmp/regexredux.c.t" "$tmp/input.timing.fa" "$tmp/regexredux.c"
    i=$((i + 1))
done

cpu_median() { awk '{ print $1 + $2 }' "$1" | median; }
rss_median() { awk '{ print $3 }' "$1" | median; }

say ""
printf '%-14s %10s %10s %10s %10s %10s %10s\n' \
    task N z_cpu c_cpu z_rss c_rss ratio
printf '%-14s %10s %10s %10s %10s %10s %10s\n' \
    -------------- ---------- ---------- ---------- ---------- ---------- ----------

timing_row() { # task, N, zincar log, c log
    zc=$(cpu_median "$3")
    cc=$(cpu_median "$4")
    zr=$(rss_median "$3")
    cr=$(rss_median "$4")
    awk -v t="$1" -v n="$2" -v zc="$zc" -v cc="$cc" -v zr="$zr" -v cr="$cr" '
        BEGIN {
            r = (cc > 0) ? zc / cc : 0
            printf "%-14s %10d %10.3f %10.3f %10d %10d %8.2f\n",
                   t, n, zc, cc, zr, cr, r
        }'
}

timing_row nbody "$NBODY_N" "$tmp/nbody.z.t" "$tmp/nbody.c.t"
timing_row spectralnorm "$SPECTRAL_N" "$tmp/spectralnorm.z.t" "$tmp/spectralnorm.c.t"
timing_row fannkuchredux "$FANNKUCH_N" "$tmp/fannkuchredux.z.t" "$tmp/fannkuchredux.c.t"
timing_row mandelbrot "$MANDELBROT_N" "$tmp/mandelbrot.z.t" "$tmp/mandelbrot.c.t"
timing_row fasta "$FASTA_N" "$tmp/fasta.z.t" "$tmp/fasta.c.t"
timing_row binarytrees "$BINARYTREES_N" "$tmp/binarytrees.z.t" "$tmp/binarytrees.c.t"
timing_row pidigits "$PIDIGITS_N" "$tmp/pidigits.z.t" "$tmp/pidigits.c.t"
timing_row reversecomp "$INPUT_N" "$tmp/reversecomplement.z.t" "$tmp/reversecomplement.c.t"
timing_row knucleotide "$INPUT_N" "$tmp/knucleotide.z.t" "$tmp/knucleotide.c.t"
timing_row regexredux "$INPUT_N" "$tmp/regexredux.z.t" "$tmp/regexredux.c.t"

say ""
say "z_cpu/c_cpu = median (user+sys) CPU seconds, z_rss/c_rss = median max RSS KB,"
say "ratio = Zincar CPU seconds / C CPU seconds. Local reproduction only."

say ""
say "== done (temp dir removed)"
