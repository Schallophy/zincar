#!/bin/sh
# Verify that ordinary source exceeds the former live label-count ceiling.
set -eu
compiler=$1
assembler=$2
case $compiler in /*) ;; *) compiler=$PWD/$compiler ;; esac
case $assembler in /*) ;; *) assembler=$PWD/$assembler ;; esac
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-label-growth.XXXXXX")
trap 'rm -rf "$work"' EXIT
cd "$work"
branches=6827
labels=$((branches * 3))
# A dynamic seed prevents closed-world constant propagation from
# legitimately folding the branch cascade before it reaches the assembler.
awk -v branches="$branches" 'BEGIN {
    print "use std.args"
    for (first = 0; first < branches; first += 64) {
        printf "fn toggle%d(seed: i64) i64 { var x = seed;\n", int(first / 64)
        for (i = first; i < branches && i < first + 64; i++)
            print "if (x != 0) { x = 0; } else { x = 1; }"
        print "return x; }"
    }
    print "fn main() i64 { var x = args::count() & 1;"
    for (first = 0; first < branches; first += 64)
        printf "x = toggle%d(x);\n", int(first / 64)
    printf "return 42 + x - %d; }\n", (branches + 1) % 2
}' > branches.zcr
# Account for argument startup labels independently without weakening the
# exact branch count or assembler symbol-growth assertions.
printf '%s\n' 'use std.args' 'fn main() i64 { var x = args::count() & 1; return 42 + x; }' > args-only.zcr
"$compiler" args-only.zcr --target=linux-x86_64 --embedded-std --capacity-usage > args-usage
overhead=$(awk 'NF == 8 && $8 == "-" {print $7; valid++} END {exit (valid != 1)}' args-usage)
"$compiler" branches.zcr --target=linux-x86_64 --embedded-std --capacity-usage > usage
awk -v n="$((labels + overhead))" 'NF == 8 && $7 == n && $8 == "-" { valid++ } END { exit (valid != 1) }' usage
"$compiler" branches.zcr --target=linux-x86_64 --embedded-std --emit=ir > branches.ir
awk -v n="$labels" '
    /^fn / { fn = $2 }
    /^L[1-9][0-9]*:$/ { if (!fn || seen[fn, $1]++) invalid = 1; count++ }
    END { exit (invalid || count != n) }
' branches.ir
"$compiler" branches.zcr --target=linux-x86_64 --embedded-std > branches.cas
"$assembler" branches.cas --target=linux-x86_64 --capacity-report > assembler-usage
awk -v n="$labels" '$1 == "symbol_slots" && $2 > n && $3 == "-" { valid++ } END { exit (valid != 1) }' assembler-usage
"$assembler" branches.cas --target=linux-x86_64 > branches
chmod +x branches
status=0
./branches > stdout 2> stderr || status=$?
test "$status" -eq 42
test ! -s stdout
test ! -s stderr
status=0
./branches argument > stdout 2> stderr || status=$?
test "$status" -eq 43
test ! -s stdout
test ! -s stderr
printf 'Capacity fixture: %s generated labels (above former live cap), native execution returned 42 and 43\n' "$labels"
