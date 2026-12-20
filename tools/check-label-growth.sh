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
awk -v branches="$branches" 'BEGIN {
    for (first = 0; first < branches; first += 64) {
        printf "fn toggle%d(seed: i64) i64 { var x = seed;\n", int(first / 64)
        for (i = first; i < branches && i < first + 64; i++)
            print "if (x != 0) { x = 0; } else { x = 1; }"
        print "return x; }"
    }
    print "fn main() i64 { var x = 0;"
    for (first = 0; first < branches; first += 64)
        printf "x = toggle%d(x);\n", int(first / 64)
    printf "return 42 + x - %d; }\n", branches % 2
}' > branches.zcr
"$compiler" branches.zcr --target=linux-x86_64 --capacity-usage > usage
awk -v n="$labels" 'NF == 8 && $7 == n && $8 == "-" { valid++ } END { exit (valid != 1) }' usage
"$compiler" branches.zcr --target=linux-x86_64 --emit=ir > branches.ir
awk -v n="$labels" '
    /^fn / { fn = $2 }
    /^L[1-9][0-9]*:$/ { if (!fn || seen[fn, $1]++) invalid = 1; count++ }
    END { exit (invalid || count != n) }
' branches.ir
"$compiler" branches.zcr --target=linux-x86_64 > branches.cas
"$assembler" branches.cas --target=linux-x86_64 --capacity-report > assembler-usage
awk -v n="$labels" '$1 == "symbol_slots" && $2 > n && $3 == "-" { valid++ } END { exit (valid != 1) }' assembler-usage
"$assembler" branches.cas --target=linux-x86_64 > branches
chmod +x branches
status=0
./branches > stdout 2> stderr || status=$?
test "$status" -eq 42 && test ! -s stdout && test ! -s stderr
printf 'Capacity fixture: %s generated labels (above former live cap), native execution returned 42\n' "$labels"
