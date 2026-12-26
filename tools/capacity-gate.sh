#!/bin/sh
# Exercise native compiler/assembler capacity reports and growth boundaries.
# Usage: sh tools/capacity-gate.sh TARGET COMPILER ASSEMBLER
set -eu
. "$(dirname "$0")/gate-lib.sh"

[ "$#" -eq 3 ] || gate_fail "usage: capacity-gate.sh TARGET COMPILER ASSEMBLER"
TARGET=$1
COMPILER=$2
ASSEMBLER=$3
FLAG="--target=$TARGET"
MIB=1048576
TOKEN_CAP=167936
SINGLE_MAX=524288
CWORK=$(mktemp -d "./.zincar-capacity-XXXXXX")
cleanup() { rm -rf -- "$CWORK"; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
W=$CWORK

compile_ok() {
    co_src=$1 co_target=$2 co_out=$3 co_err=$4
    shift 4
    if "$COMPILER" "$co_src" "--target=$co_target" "$@" >"$co_out" 2>"$co_err"; then
        return 0
    fi
    co_rc=$?
    cat "$co_err" >&2
    gate_fail "capacity compile failed ($co_rc): $co_src $co_target $*"
}

assemble_ok() {
    ao_cas=$1 ao_target=$2 ao_out=$3 ao_err=$4
    shift 4
    if "$ASSEMBLER" "$ao_cas" "--target=$ao_target" "$@" >"$ao_out" 2>"$ao_err"; then
        return 0
    fi
    ao_rc=$?
    cat "$ao_err" >&2
    gate_fail "capacity assemble failed ($ao_rc): $ao_cas $*"
}

field() { awk -v n="$2" 'NR==1 { print $n }' "$1"; }
row_field() { awk -v key="$2" -v col="$3" '$1 == key { print $col; found = 1; exit } END { if (!found) exit 1 }' "$1"; }

check_usage_file() {
    cu_file=$1
    awk 'NR == 1 { if ($0 !~ /^[0-9]+ - [0-9]+ - [0-9]+ ([0-9]+|-) [0-9]+ ([0-9]+|-)$/) exit 1; ok = 1 } END { exit(ok ? 0 : 1) }' "$cu_file" ||
        gate_fail "invalid live capacity report: $(cat "$cu_file")"
}

check_ir_report() {
    ci_file=$1
    [ "$(sed -n '1p' "$ci_file")" = "zincar-ir-capacity-v1" ] || gate_fail "invalid IR capacity report header"
    ci_row=$(row_field "$ci_file" lowering_arena_bytes 2) || gate_fail "missing lowering arena row"
    ci_lim=$(row_field "$ci_file" lowering_arena_bytes 3) || gate_fail "missing lowering arena limit"
    [ "$ci_row" -gt 0 ] && [ "$ci_row" -lt "$ci_lim" ] && [ $((ci_row % 8)) = 0 ] ||
        gate_fail "invalid aligned compiler IR watermark: $ci_row/$ci_lim"
    IR_USED=$ci_row IR_LIMIT=$ci_lim
}

asm_report() {
    # asm_report CAS TARGET REPORT [ASSEMBLER FLAGS...]
    ar_cas=$1 ar_target=$2 ar_report=$3
    shift 3
    assemble_ok "$ar_cas" "$ar_target" "$ar_report" "$GATE_WORK_UNUSED" --capacity-report "$@"
    awk '
        NR == 1 { if ($0 != "zincar-assembler-capacity-v1") exit 1; next }
        {
            if (NF != 3 || $1 !~ /^[a-z_]+$/ || $2 !~ /^[0-9]+$/ || ($3 != "-" && $3 !~ /^[0-9]+$/)) exit 1
            if (seen[$1]++) exit 1
            if ($3 != "-" && $2 + 0 > $3 + 0) exit 1
        }
        END { if (NR == 0) exit 1 }
    ' "$ar_report" || gate_fail "invalid assembler capacity report"
    ar_in=$(row_field "$ar_report" input_bytes 2) || gate_fail "missing input_bytes metric"
    [ "$ar_in" = "$(wc -c < "$ar_cas" | tr -d ' ')" ] || gate_fail "assembler report did not count all input bytes"
    ar_labels=$(awk '{ gsub(/^[ \t]+|[ \t]+$/, ""); if ($0 ~ /^[A-Za-z_.][A-Za-z0-9_.]*:$/) print $0 }' "$ar_cas" | sort -u | wc -l | tr -d ' ')
    ar_slots=$(row_field "$ar_report" symbol_slots 2) || gate_fail "missing symbol_slots"
    [ "$ar_labels" -gt 0 ] && [ "$ar_slots" = "$ar_labels" ] ||
        gate_fail "assembler symbol occupancy mismatch: $ar_slots != $ar_labels"
    assemble_ok "$ar_cas" "$ar_target" "$GATE_WORK_IMG" "$GATE_WORK_UNUSED" "$@"
    ar_img=$(row_field "$ar_report" image_bytes 2) || gate_fail "missing image_bytes"
    [ "$ar_img" = "$(wc -c < "$GATE_WORK_IMG" | tr -d ' ')" ] ||
        gate_fail "assembler image_bytes differs from emitted binary"
    if [ "$ar_target" = windows-x86_64 ]; then
        row_field "$ar_report" import_slots 2 >/dev/null || gate_fail "Windows report missing import_slots"
    else
        if awk '$1 == "import_slots" { found = 1 } END { exit(found ? 0 : 1) }' "$ar_report"; then
            gate_fail "non-Windows report has import_slots"
        fi
    fi
    ASM_REPORT=$ar_report
}

# Run one compiled fixture on the matching host and require exit 42 with no output.
run_fixture() {
    rf_src=$1 rf_target=$2 rf_name=$3
    shift 3
    rf_flags=
    case " $* " in *" --opt "*|*" --no-opt "*) ;; *) rf_flags="--no-opt" ;; esac
    # shellcheck disable=SC2086
    compile_ok "$rf_src" "$rf_target" "$W/$rf_name.cas" "$GATE_WORK_UNUSED" $rf_flags "$@"
    assemble_ok "$W/$rf_name.cas" "$rf_target" "$W/$rf_name.img" "$GATE_WORK_UNUSED"
    rf_exe="$W/$rf_name"
    [ "$rf_target" = windows-x86_64 ] && rf_exe="$rf_exe.exe"
    cp "$W/$rf_name.img" "$rf_exe"
    chmod 755 "$rf_exe"
    if "$rf_exe" > "$GATE_WORK_UNUSED.out" 2> "$GATE_WORK_UNUSED.err"; then rf_rc=0; else rf_rc=$?; fi
    [ "$rf_rc" = 42 ] && [ ! -s "$GATE_WORK_UNUSED.out" ] && [ ! -s "$GATE_WORK_UNUSED.err" ] || {
        cat "$GATE_WORK_UNUSED.err" >&2
        gate_fail "$rf_name: capacity executable returned $rf_rc, stdout=$(cat "$GATE_WORK_UNUSED.out")"
    }
}

TMPG=$(mktemp -d "${TMPDIR:-/tmp}/zincar-cap-XXXXXX")
trap 'rm -rf -- "$CWORK" "$TMPG"' EXIT
trap 'exit 1' HUP INT TERM
GATE_WORK_UNUSED="$TMPG/out"
GATE_WORK_IMG="$TMPG/img"
mkdir -p "$TMPG"
GATE_WORK="$TMPG"

# Live compiler capacity and IR arena reports.
set --
while IFS= read -r mod; do [ -n "$mod" ] || continue; set -- "$@" "$mod"; done <<EOF
$(sh tools/tool-policy.sh --live-main-module-args)
EOF
compile_ok "compiler/main.zcr" "$TARGET" "$W/cap.out" "$TMPG/err" --capacity-usage "$@"
check_usage_file "$W/cap.out"
labels=$(field "$W/cap.out" 7); label_lim=$(field "$W/cap.out" 8)
tokens=$(field "$W/cap.out" 3); ast=$(field "$W/cap.out" 5); ast_lim=$(field "$W/cap.out" 6)
[ "$label_lim" = "-" ] && [ "$labels" -gt 0 ] || gate_fail "unexpected generated label limit: $labels/$label_lim"
[ "$ast_lim" = "-" ] && [ "$ast" -gt 0 ] || gate_fail "invalid live dynamic AST report: $ast/$ast_lim"
printf 'Compiler capacity: %s generated IR labels (shared arena)\n' "$labels"
printf 'Compiler capacity: live lexer tokens %s (dynamic)\n' "$tokens"
printf 'Compiler capacity: live AST nodes %s (dynamic)\n' "$ast"

compile_ok "compiler/main.zcr" "$TARGET" "$W/ir.out" "$TMPG/err" --ir-arena-usage "$@"
check_ir_report "$W/ir.out"
used=$IR_USED budget=$IR_LIMIT
printf 'Compiler capacity: IR lowering arena %s/%s bytes\n' "$used" "$budget"

printf 'fn main() i64 { return 42; }\n' > "$W/report.zcr"
compile_ok "$W/report.zcr" "$TARGET" "$W/tiny.out" "$TMPG/err" --ir-arena-usage
check_ir_report "$W/tiny.out"
[ "$IR_USED" -gt 0 ] && [ "$IR_USED" -lt "$used" ] || gate_fail "IR report did not distinguish tiny module"

for t in linux-x86_64 macos-x86_64 macos-aarch64 windows-x86_64; do
    tf="--target=$t"
    compile_ok "$W/report.zcr" "$t" "$W/report.cas" "$TMPG/err"
    asm_report "$W/report.cas" "$t" "$W/report.rep"
done

# Ordinary label growth.
compile_ok "$W/report.zcr" "$TARGET" "$W/seed.cas" "$TMPG/err"
cp "$W/seed.cas" "$W/grow.cas"
awk 'BEGIN { for (i = 0; i < 2048; i++) printf "growth_fixture_%d:\n", i }' >> "$W/grow.cas"
asm_report "$W/grow.cas" "$TARGET" "$W/grow.rep"
gslots=$(row_field "$W/grow.rep" symbol_slots 2)
[ "$gslots" -gt 2048 ] || gate_fail "assembler did not preserve definitions across growth"
printf 'Assembler capacity: ordinary labels preserved across repeated growth\n'

# Exact explicit symbol-memory budget and refusal cases.
max_symbols=16384
sb_budget=$(((max_symbols + max_symbols * 2) * 32))
case "$TARGET" in
    *aarch64*)
        printf '.text\n.globl _start\n_start:\n    ret\n' > "$W/small.cas"
        missing_head='.text\n_start:\n    b ordinary_missing_name\n'
        ;;
    *)
        printf '_start:\n    mov eax, 60\n    mov edi, 42\n    syscall\n' > "$W/small.cas"
        missing_head='_start:\n    jmp ordinary_missing_name\n'
        ;;
esac
awk -v n="$max_symbols" 'BEGIN { for (i = 0; i < n - 1; i++) printf "boundary_fixture_%d:\n", i }' > "$W/boundary-definitions.s"
cat "$W/small.cas" "$W/boundary-definitions.s" > "$W/full.cas"
asm_report "$W/full.cas" "$TARGET" "$W/fit.rep" "--symbol-memory-budget=$sb_budget"
[ "$(row_field "$W/fit.rep" symbol_slots 2)" = "$max_symbols" ] &&
[ "$(row_field "$W/fit.rep" symbol_peak_bucket_bytes 2)" = "$sb_budget" ] &&
[ "$(row_field "$W/fit.rep" symbol_peak_bucket_bytes 3)" = "$sb_budget" ] ||
    gate_fail "assembler did not accept the exact bucket budget"
assemble_ok "$W/small.cas" "$TARGET" "$W/plain.img" "$TMPG/err"
assemble_ok "$W/full.cas" "$TARGET" "$W/atlimit.img" "$TMPG/err" "--symbol-memory-budget=$sb_budget"
if [ "$TARGET" != windows-x86_64 ]; then
    assemble_ok "$W/small.cas" "$TARGET" "$W/companion.img" "$TMPG/err" "--source=$W/boundary-definitions.s"
    cmp -s "$W/plain.img" "$W/companion.img" ||
        gate_fail "extra definitions via companion source changed program image"
fi
cmp -s "$W/plain.img" "$W/atlimit.img" ||
    gate_fail "extra definitions changed otherwise identical program image"
if [ "$TARGET" = linux-x86_64 ]; then
    cp "$W/atlimit.img" "$W/full-symbols"; chmod 755 "$W/full-symbols"
    if "$W/full-symbols" >/dev/null 2>&1; then fs_rc=0; else fs_rc=$?; fi
    [ "$fs_rc" = 42 ] || gate_fail "program at symbol limit did not execute normally"
fi
{ printf "$missing_head"; cat "$W/boundary-definitions.s"; } > "$W/missing.cas"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$ASSEMBLER" "$W/missing.cas" "$FLAG" "--symbol-memory-budget=$sb_budget"
[ ! -s "$GATE_WORK_UNUSED.out" ] && grep -F "undefined symbol 'ordinary_missing_name" "$GATE_WORK_UNUSED.err" >/dev/null ||
    gate_fail "missing name at full capacity was not diagnosed as undefined"
cp "$W/full.cas" "$W/over.cas"; printf 'boundary_fixture_over:\n' >> "$W/over.cas"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$ASSEMBLER" "$W/over.cas" "$FLAG" "--symbol-memory-budget=$sb_budget"
[ ! -s "$GATE_WORK_UNUSED.out" ] && grep -F 'symbol bucket memory budget exceeded' "$GATE_WORK_UNUSED.err" >/dev/null ||
    gate_fail "assembler did not refuse growth beyond explicit budget"
for b in 0 9223372036854775808 1KiB; do
    gate_expect 2 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$ASSEMBLER" "$W/small.cas" "$FLAG" "--symbol-memory-budget=$b"
    [ ! -s "$GATE_WORK_UNUSED.out" ] && grep -F 'positive decimal symbol memory budget' "$GATE_WORK_UNUSED.err" >/dev/null ||
        gate_fail "invalid symbol budget accepted: $b"
done
cp "$W/full.cas" "$W/larger.cas"
awk 'BEGIN { for (i = 16384; i < 21505; i++) printf "larger_fixture_%d:\n", i }' >> "$W/larger.cas"
asm_report "$W/larger.cas" "$TARGET" "$W/larger.rep"
[ "$(row_field "$W/larger.rep" symbol_slots 2)" = 21505 ] &&
[ "$(row_field "$W/larger.rep" symbol_peak_bucket_bytes 2)" = "$((2 * sb_budget))" ] &&
[ "$(row_field "$W/larger.rep" symbol_peak_bucket_bytes 3)" = "-" ] ||
    gate_fail "default table did not grow past test scale"
printf 'Assembler capacity: default grows, explicit overlap budget fits/rejects\n'
printf '_start:\n  not_an_instruction\n' > "$W/invalid.cas"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$ASSEMBLER" "$W/invalid.cas" "$FLAG" --capacity-report
[ ! -s "$GATE_WORK_UNUSED.out" ] || gate_fail "invalid CAS emitted partial capacity metrics"

# Compiler self C-ASM report.
compile_ok "compiler/main.zcr" "$TARGET" "$W/self.cas" "$TMPG/err" "$@"
asm_report "$W/self.cas" "$TARGET" "$W/self.rep"
awk 'NR > 1 { printf "Assembler capacity (%s): %s %s/%s\n", target, $1, $2, $3 }' target="$TARGET" "$W/self.rep"

# AST boundary.
awk 'BEGIN {
    term = "0"; for (j = 1; j < 128; j++) term = term "+0"; term = term ";\n";
    for (i = 0; i < 98; i++) {
        printf "fn ast_probe%d() i64 {\n", i;
        for (k = 0; k < 4; k++) printf "%s", term;
        print "return 0;\n}";
    }
    print "fn main() i64 { return 42; }";
}' > "$W/ast-capacity-fixture.zcr"
compile_ok "$W/ast-capacity-fixture.zcr" "$TARGET" "$W/ast.out" "$TMPG/err" --capacity-usage
check_usage_file "$W/ast.out"
ast_nodes=$(field "$W/ast.out" 5); ast_lim=$(field "$W/ast.out" 6); ast_tokens=$(field "$W/ast.out" 3); ast_src=$(field "$W/ast.out" 1)
[ "$ast_nodes" -gt 98304 ] && [ "$ast_lim" = "-" ] && [ "$ast_tokens" -gt 0 ] && [ "$ast_tokens" -lt 163840 ] &&
[ "$ast_src" -gt 0 ] && [ "$ast_src" -lt "$SINGLE_MAX" ] || gate_fail "AST fixture did not isolate former boundary"
run_fixture "$W/ast-capacity-fixture.zcr" "$TARGET" ast-run --stack=compiler --opt
printf 'AST growth: %s nodes; current tools built and ran the boundary fixture\n' "$ast_nodes"

# Function and specialization counts.
awk 'BEGIN {
    for (i = 0; i < 1100; i++) printf "fn f%d() i64 {return 1;}\n", i;
    print "fn main() i64 {var n = 0;";
    for (i = 0; i < 1100; i++) printf "n = n + f%d();\n", i;
    print "if (n == 1100) {return 42;} return 1;}\n";
}' > "$W/many-functions.zcr"
run_fixture "$W/many-functions.zcr" "$TARGET" many-fn --stack=32MiB
run_fixture "$W/many-functions.zcr" "$TARGET" many-fn-opt --stack=32MiB --opt --no-inline
printf 'Function metadata: 1101 reachable functions execute in both modes\n'
awk 'BEGIN {
    for (i = 0; i < 80; i++) printf "fn same%d<T>(x:T) T {return x;}\n", i;
    print "fn main() i64 {let s:i16=-12; let u:u16=65535; let w:i64=42;";
    for (i = 0; i < 80; i++) printf "if (same%d(s) != s || same%d(u) != u || same%d(w) != w) {return 2;}\n", i, i, i;
    print "return w;}\n";
}' > "$W/many-specializations.zcr"
run_fixture "$W/many-specializations.zcr" "$TARGET" many-spec --stack=32MiB
run_fixture "$W/many-specializations.zcr" "$TARGET" many-spec-opt --stack=32MiB --opt --no-inline
printf 'Function metadata: 240 concrete generic specializations execute in both modes\n'

# Historical token fixture and +1 growth.
tok_count=$(((TOKEN_CAP - 34) / 20))
tok_rem=$(((TOKEN_CAP - 34) % 20))
tok_depth=$((8 + tok_rem / 2))
awk -v count="$tok_count" -v depth="$tok_depth" 'BEGIN {
    printf "fn keep(x:i64) i64{return x;}\nfn main() i64{var x:i64=42;\n";
    printf "x="; for (i = 0; i < depth; i++) printf "("; printf "42";
    for (i = 0; i < depth; i++) printf ")"; printf ";\n";
    for (i = 1; i < count; i++) printf "x=((((((((42))))))));\n";
    printf "return keep(x);\n}";
}' > "$W/token-limit.zcr"
compile_ok "$W/token-limit.zcr" "$TARGET" "$W/tok.out" "$TMPG/err" --capacity-usage
[ "$(field "$W/tok.out" 3)" = "$TOKEN_CAP" ] && [ "$(field "$W/tok.out" 4)" = "-" ] ||
    gate_fail "token fixture missed exact historical count"
run_fixture "$W/token-limit.zcr" "$TARGET" token-run
sed 's/keep(x);/keep(x,);/' "$W/token-limit.zcr" > "$W/token-grow.zcr"
compile_ok "$W/token-grow.zcr" "$TARGET" "$W/tokgrow.out" "$TMPG/err" --capacity-usage
[ "$(field "$W/tokgrow.out" 3)" = "$((TOKEN_CAP + 1))" ] && [ "$(field "$W/tokgrow.out" 4)" = "-" ] ||
    gate_fail "token growth fixture missed historical cap +1"
run_fixture "$W/token-grow.zcr" "$TARGET" token-grow-run
printf 'Token growth: historical %s and +1 both executed\n' "$TOKEN_CAP"

# Internal arithmetic helpers.
cat > "$W/sym-overlap.zcr" <<'EOF'
use as_symbol_sizes;
fn main() i64 {
  if (as_symbol_sizes::overlap_bytes(256, 512) != 24576) { return 1; }
  if (as_symbol_sizes::overlap_bytes(1 << 56, 1 << 57) != (3 << 61)) { return 2; }
  if (as_symbol_sizes::overlap_bytes(1 << 57, 1 << 58) != 0) { return 3; }
  if (as_symbol_sizes::overlap_bytes(1 << 57, 1 << 57) != 0) { return 4; }
  return 42;
}
EOF
run_fixture "$W/sym-overlap.zcr" "$TARGET" sym-overlap "--module-source=$PWD/compiler/as_symbol_sizes.zcr"
cat > "$W/output-span.zcr" <<'EOF'
use as_span;
const BIG = 9223372036854775807;
fn main() i64 {
  if (!as_span::fits(0, 0, 0) || !as_span::fits(4, 4, 8)) { return 1; }
  if (as_span::fits(4, 5, 8) || as_span::fits(9, 0, 8)) { return 2; }
  if (as_span::fits(-1, 1, 8) || as_span::fits(0, -1, 8)) { return 3; }
  if (!as_span::fits(BIG, 0, BIG) || as_span::fits(BIG, 1, BIG)) { return 4; }
  if (as_span::end(4, 4, 8) != 8 || as_span::end(4, 5, 8) != -1) { return 5; }
  if (as_span::end(BIG, 0, BIG) != BIG || as_span::end(BIG, 1, BIG) != -1) { return 6; }
  return 42;
}
EOF
run_fixture "$W/output-span.zcr" "$TARGET" output-span "--module-source=$PWD/compiler/as_span.zcr"
cat > "$W/arm-branch-width.zcr" <<'EOF'
use as_branch;
fn main() i64 {
  let cond = as_branch::A64_COND_REACH;
  let branch = as_branch::A64_BRANCH_REACH;
  if (!as_branch::fits(-1048576, cond) || !as_branch::fits(1048572, cond)) { return 1; }
  if (as_branch::fits(-1048580, cond) || as_branch::fits(1048576, cond)) { return 2; }
  if (!as_branch::fits(-134217728, branch) || !as_branch::fits(134217724, branch)) { return 3; }
  if (as_branch::fits(-134217732, branch) || as_branch::fits(134217728, branch)) { return 4; }
  if (as_branch::fits(-2, cond) || as_branch::fits(2, branch)) { return 5; }
  return 42;
}
EOF
run_fixture "$W/arm-branch-width.zcr" "$TARGET" arm-branch "--module-source=$PWD/compiler/as_branch.zcr"

# ARM data measurement and branches.
data_bytes=$((2 * 1024 * 1024 - 8))
{
    printf '.text\n_start:\n    ret\n.data\nordinary_data:\n    .ascii "'
    awk -v n="$data_bytes" 'BEGIN { for (i = 0; i < n; i++) printf "a" }'
    printf '"\n'
} > "$W/lawful-arm-data.cas"
asm_report "$W/lawful-arm-data.cas" macos-aarch64 "$W/armdata.rep"
[ "$(row_field "$W/armdata.rep" data_bytes 2)" = "$data_bytes" ] &&
[ "$(row_field "$W/armdata.rep" rodata_bytes 2)" = 0 ] &&
[ "$(row_field "$W/armdata.rep" image_bytes 3)" = "-" ] ||
    gate_fail "ordinary ARM data was not measured without fixed section/image cap"
printf 'Assembler output spans: arithmetic and exact measured ARM data\n'

first='.text\n.globl _start\n_start:\n    cbnz x0, forward\nback:\n    b done\nsubr:\n    ret\n'
last='.text\nforward:\n    cbnz x1, back\n    bl subr\n    b done\ndone:\n    ret\n'
printf "$first$last" > "$W/arm-flat.cas"
printf "$first" > "$W/arm-head.cas"
printf "$last" > "$W/arm-tail.s"
assemble_ok "$W/arm-flat.cas" macos-aarch64 "$W/arm-flat.bin" "$TMPG/err"
assemble_ok "$W/arm-head.cas" macos-aarch64 "$W/arm-split.bin" "$TMPG/err" "--source=$W/arm-tail.s"
cmp -s "$W/arm-flat.bin" "$W/arm-split.bin" || gate_fail "ARM branches changed across companion-source layout"
offset=32
entry=
ncmds=$(le_at "$W/arm-flat.bin" 16 4)
i=0
while [ "$i" -lt "$ncmds" ]; do
    cmd=$(le_at "$W/arm-flat.bin" "$offset" 4)
    size=$(le_at "$W/arm-flat.bin" $((offset + 4)) 4)
    if [ "$cmd" = 2147483688 ]; then entry=$(le_at "$W/arm-flat.bin" $((offset + 8)) 8); break; fi
    offset=$((offset + size))
    i=$((i + 1))
done
[ -n "$entry" ] || gate_fail "ARM flat image lacks LC_MAIN"
words=
idx=0
while [ "$idx" -lt 7 ]; do
    words="$words $(le_at "$W/arm-flat.bin" $((entry + idx * 4)) 4)"
    idx=$((idx + 1))
done
[ "$words" = " 3036676192 335544325 3596551104 3053453249 2550136830 335544321 3596551104" ] ||
    gate_fail "ARM branches emitted unexpected instructions:$words"
printf '.text\n_start:\n    b.ge #2\n' > "$W/invalid-arm.cas"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$ASSEMBLER" "$W/invalid-arm.cas" --target=macos-aarch64
[ ! -s "$GATE_WORK_UNUSED.out" ] &&
grep -F 'conditional branch displacement is unaligned or out of range' "$GATE_WORK_UNUSED.err" >/dev/null ||
    gate_fail "ARM immediate branch accepted noninstruction-aligned displacement"
printf 'Assembler branch checks: signed ARM edges, alignment and diagnostic\n'

# Generated IR labels past the former limit.
branches=$((16384 / 3 + 1))
label_count=$((3 * branches))
awk -v n="$branches" 'BEGIN {
    for (first = 0; first < n; first += 64) {
        name = "toggle" int(first / 64); count = n - first; if (count > 64) count = 64;
        printf "fn %s(seed) { var x = seed;\n", name;
        for (j = 0; j < count; j++) print "if (x) { x = 0; } else { x = 1; }";
        print "return x; }";
    }
    print "fn main() { var x = 0;";
    for (first = 0; first < n; first += 64) {
        printf "x = toggle%d(x);\n", int(first / 64);
    }
    printf "return 42 + x - %d; }\n", n % 2;
}' > "$W/many-labels.zcr"
compile_ok "$W/many-labels.zcr" "$TARGET" "$W/manylabels.out" "$TMPG/err" --capacity-usage
[ "$(field "$W/manylabels.out" 7)" = "$label_count" ] && [ "$(field "$W/manylabels.out" 8)" = "-" ] ||
    gate_fail "expected $label_count generated labels without separate limit"
compile_ok "$W/many-labels.zcr" "$TARGET" "$W/manylabels.ir" "$TMPG/err" --emit=ir --no-opt
ir_labels=$(awk '/^fn [a-z0-9_]+\(/ { fn = $2 } /^L[1-9][0-9]*:$/ { seen[fn SUBSEP $0] = 1; n++ } END { if (n != length(seen)) exit 1; print n }' "$W/manylabels.ir")
[ "$ir_labels" = "$label_count" ] || gate_fail "lowered label definitions lost, duplicated or unscoped: $ir_labels"
run_fixture "$W/many-labels.zcr" "$TARGET" many-labels-run
if [ "$TARGET" = linux-x86_64 ]; then
    gate_run sh tools/check-label-growth.sh "$COMPILER" "$ASSEMBLER"
    cat "$GATE_WORK_UNUSED.out"
fi
printf 'Capacity fixture: %s distinct IR labels crossed the old limit and assembled; native execution returned 42\n' "$label_count"

# Source include growth: historic boundary, one beyond it, and a larger tree
# whose pinned path names cross the former 64 KiB pool.
awk 'BEGIN {
    print "n0.zcr";
    pad = ""; for (j = 0; j < 80; j++) pad = pad "p";
    for (i = 1; i < 1024; i++) printf "n%04d-%s.zcr\n", i, pad;
}' > "$W/include-names"
awk -v dir="$W" 'BEGIN {
    n = 0;
    while ((getline name < (dir "/include-names")) > 0) names[++n] = name;
    for (i = 1; i <= n; i++) {
        file = dir "/" names[i];
        if (i < n) printf "include \"%s\";\n", names[i + 1] > file;
        else printf "fn main() i64 { return 42; }\n" > file;
        close(file);
    }
}'
i=511
while :; do
    leaf=$(sed -n "$((i + 1))p" "$W/include-names")
    printf 'fn main() i64 { return 42; }\n' > "$W/$leaf"
    run_fixture "$W/n0.zcr" "$TARGET" "include-$((i + 1))"
    if [ "$i" = 1023 ]; then break; fi
    next=$(sed -n "$((i + 2))p" "$W/include-names")
    printf 'include "%s";\n' "$next" > "$W/$leaf"
    if [ "$i" = 511 ]; then i=512; else i=1023; fi
done
printf 'include "n0.zcr";\n' > "$W/$leaf"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$COMPILER" "$W/n0.zcr" "$FLAG"
[ ! -s "$GATE_WORK_UNUSED.out" ] && grep -F 'circular include' "$GATE_WORK_UNUSED.err" >/dev/null ||
    gate_fail "deep include cycle failed without normal diagnostic"
printf 'Source growth: 512, 513, and 1024 active files executed; deep cycle rejected\n'

# Former decoded string pool boundary and growth beyond it.
string_budget=$((256 * 1024))
{
    printf 'fn main() i64 { let a: str = "'
    awk -v n="$string_budget" 'BEGIN { for (i = 0; i < n; i++) printf "a" }'
    printf '"; let b: str = "'
    printf '"; return 42; }'
} > "$W/decoded.zcr"
run_fixture "$W/decoded.zcr" "$TARGET" decoded-budget
for extra in b '\x62'; do
    {
        printf 'fn main() i64 { let a: str = "'
        awk -v n="$string_budget" 'BEGIN { for (i = 0; i < n; i++) printf "a" }'
        printf '"; let b: str = "'
        printf '%s' "$extra"
        printf '"; if (len(a) != 262144 || b != "b") { return 1; } return 42; }'
    } > "$W/decoded-grow.zcr"
    run_fixture "$W/decoded-grow.zcr" "$TARGET" "decoded-grow-$extra"
done
{
    printf 'fn main() i64 { let a: str = "'
    awk -v n="$string_budget" 'BEGIN { for (i = 0; i < n; i++) printf "a" }'
    printf '"; let b: str = "'
    printf '\\x0G'
    printf '"; if (len(a) != 262144 || b != "b") { return 1; } return 42; }'
} > "$W/decoded-invalid.zcr"
gate_expect 1 "$GATE_WORK_UNUSED.out" "$GATE_WORK_UNUSED.err" "$COMPILER" "$W/decoded-invalid.zcr" "$FLAG"
[ ! -s "$GATE_WORK_UNUSED.out" ] && grep -F 'hexadecimal digits' "$GATE_WORK_UNUSED.err" >/dev/null ||
    gate_fail "invalid decoded escape did not diagnose"
printf 'Source growth: former decoded string budget and next plain/escaped byte executed\n'

# Source-size boundary and receipt.
make_padded() {
    mp_out=$1 mp_size=$2
    mp_main='fn main() i64 { return 42; }'
    awk -v out="$mp_out" -v size="$mp_size" -v main="$mp_main" 'BEGIN {
        width = 256; main_n = length(main); rows = int((size - main_n) / width);
        extra = size - main_n - rows * width;
        for (i = 0; i < rows; i++) {
            for (j = 0; j < width - 1; j++) printf " ";
            printf "\n";
        }
        for (j = 0; j < extra; j++) printf " ";
        printf "%s", main;
    }'
}
mk_padded() { mk_f=$1 mk_size=$2; mk_m='fn main() i64 { return 42; }'; mk_n=${#mk_m}; mk_rows=$(((mk_size - mk_n) / 256)); mk_extra=$((mk_size - mk_n - mk_rows * 256)); : > "$mk_f"; awk -v rows="$mk_rows" -v extra="$mk_extra" -v main="$mk_m" 'BEGIN { for (i=0;i<rows;i++){ for(j=0;j<255;j++) printf " "; printf "\n" } for(j=0;j<extra;j++) printf " "; printf "%s", main }' >> "$mk_f"; }
mk_padded "$W/at-limit.zcr" "$SINGLE_MAX"
cp "$W/at-limit.zcr" "$W/over-limit.zcr"; printf '\n' >> "$W/over-limit.zcr"
run_fixture "$W/at-limit.zcr" "$TARGET" at-limit-run
run_fixture "$W/over-limit.zcr" "$TARGET" over-limit-run
if ! (cd "$W" && "$COMPILER" over-limit.zcr "--target=$TARGET" "--source-receipt=growth.receipt" >"$TMPG/ignore" 2>"$TMPG/err"); then
    cat "$TMPG/err" >&2
    gate_fail "source receipt compile failed"
fi
rec_size=$(wc -c < "$W/growth.receipt" | tr -d ' ')
[ "$rec_size" = 1096 ] || gate_fail "multi-chunk source receipt has wrong size: $rec_size"
[ "$(le_at "$W/growth.receipt" 0 8)" = 1 ] || gate_fail "source receipt version mismatch"
dd if="$W/growth.receipt" bs=1 skip=40 count=1056 of="$W/receipt-record" 2>/dev/null
rec_path=$(dd if="$W/receipt-record" bs=1 count=1024 2>/dev/null | tr -d '\000')
[ "$rec_path" = over-limit.zcr ] || gate_fail "source receipt path mismatch: $rec_path"
rec_sha=$(dd if="$W/growth.receipt" bs=1 skip=8 count=32 2>/dev/null | od -An -tx1 -v | tr -d ' \n\r')
record_sha=$(shasum -a 256 "$W/receipt-record" 2>/dev/null | cut -d ' ' -f 1 || sha256sum "$W/receipt-record" | cut -d ' ' -f 1)
if [ "$(command -v sha256sum >/dev/null 2>&1 && echo yes)" = yes ]; then
    record_sha=$(sha256sum "$W/receipt-record" | cut -d ' ' -f 1)
fi
[ "$rec_sha" = "$record_sha" ] || gate_fail "source receipt digest mismatch"
file_sha_hex=$(dd if="$W/receipt-record" bs=1 skip=1024 count=32 2>/dev/null | od -An -tx1 -v | tr -d ' \n\r')
actual_file_hex=$({ sha256sum "$W/over-limit.zcr" 2>/dev/null || shasum -a 256 "$W/over-limit.zcr"; } | cut -d ' ' -f 1 | tr -d '\r')
[ "$file_sha_hex" = "$actual_file_hex" ] || gate_fail "source receipt does not cover complete raw file bytes"
printf 'Source growth: historical raw limit +1 executes and preserves its receipt\n'
printf 'Capacity fixture: native execution at %s single-file bytes returned 42\n' "$SINGLE_MAX"

# Multi-file expanded source growth.
expanded_fragments() {
    ef_size=$1
    ef_main='fn main() i64 { return 42; }'
    ef_main_n=${#ef_main}
    : > "$W/expanded.zcr"
    i=0
    while [ "$i" -lt 3 ]; do
        n=$(awk -v size="$ef_size" -v main_n="$ef_main_n" -v idx="$i" 'BEGIN {
            count = 3; sum = size - main_n - count; each = int(sum / count); extra = sum % count;
            print each + (idx < extra ? 1 : 0);
        }')
        awk -v n="$n" -v idx="$i" -v dir="$W" 'BEGIN {
            prefix = "fn pad_" idx "() {\n";
            row = ""; for (j = 0; j < 4088; j++) row = row " "; row = row "0;\n";
            reps = int((n - length(prefix) - 4) / length(row));
            rem = n - length(prefix) - 4 - reps * length(row);
            file = dir "/part" idx ".zcr";
            printf "%s", prefix > file;
            for (j = 0; j < rem; j++) printf " " > file;
            printf "0;\n" > file;
            for (r = 0; r < reps; r++) printf "%s", row > file;
            printf "}" > file;
            close(file);
        }'
        actual_n=$(wc -c < "$W/part$i.zcr" | tr -d ' ')
        [ "$actual_n" = "$n" ] || gate_fail "expanded fragment length mismatch"
        printf 'include "part%s.zcr";\n' "$i" >> "$W/expanded.zcr"
        i=$((i + 1))
    done
    printf '%s' "$ef_main" >> "$W/expanded.zcr"
}
for size in 430080 614400 1048576 1048577; do
    expanded_fragments "$size"
    compile_ok "$W/expanded.zcr" "$TARGET" "$W/expanded.out" "$TMPG/err" --capacity-usage
    expanded_bytes=$(field "$W/expanded.out" 1)
    [ "$expanded_bytes" = "$size" ] || gate_fail "expanded fixture measured $expanded_bytes; expected $size"
    run_fixture "$W/expanded.zcr" "$TARGET" "expanded-$size"
    printf 'Capacity fixture: expanded %s bytes, native execution returned 42\n' "$expanded_bytes"
done

printf 'CAPACITY GATE PASS\n'
