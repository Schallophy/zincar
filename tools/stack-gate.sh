#!/bin/sh
# Verify native image stack reserves, automatic sizing and public CLI behavior.
# Usage: sh tools/stack-gate.sh HOST COMPILER ASSEMBLER
set -eu
. "$(dirname "$0")/gate-lib.sh"

[ "$#" -eq 3 ] || gate_fail "usage: stack-gate.sh HOST COMPILER ASSEMBLER"
HOST=$1
COMPILER=$2
ASSEMBLER=$3
MIB=1048576
TARGETS="linux-x86_64 macos-x86_64 macos-aarch64 windows-x86_64"
gate_work

compile_file() {
    # compile_file SRC TARGET OUTFILE ERR [FLAGS...]
    cf_src=$1 cf_target=$2 cf_out=$3 cf_err=$4
    shift 4
    if "$COMPILER" "$cf_src" "--target=$cf_target" "$@" >"$cf_out" 2>"$cf_err"; then
        return 0
    fi
    cf_rc=$?
    cat "$cf_err" >&2
    gate_fail "compile failed ($cf_rc): $cf_src --target=$cf_target $*"
}

assemble_file() {
    aa_cas=$1 aa_target=$2 aa_out=$3 aa_err=$4
    if "$ASSEMBLER" "$aa_cas" "--target=$aa_target" >"$aa_out" 2>"$aa_err"; then
        return 0
    fi
    aa_rc=$?
    cat "$aa_err" >&2
    gate_fail "assemble failed ($aa_rc): $aa_cas --target=$aa_target"
}

startup_hex() {
    sh_img=$1 sh_target=$2 sh_span=$3
    if [ "$sh_target" = linux-x86_64 ]; then
        sh_magic=$(hex_at "$sh_img" 0 7)
        [ "$sh_magic" = 7f454c46020101 ] || gate_fail "expected a little-endian ELF64 image"
        sh_entry=$(le_at "$sh_img" 24 8)
        sh_phoff=$(le_at "$sh_img" 32 8)
        sh_entsize=$(le_at "$sh_img" 54 2)
        sh_count=$(le_at "$sh_img" 56 2)
        sh_i=0
        while [ "$sh_i" -lt "$sh_count" ]; do
            sh_off=$((sh_phoff + sh_i * sh_entsize))
            sh_kind=$(le_at "$sh_img" "$sh_off" 4)
            if [ "$sh_kind" = 1 ]; then
                sh_poff=$(le_at "$sh_img" $((sh_off + 8)) 8)
                sh_va=$(le_at "$sh_img" $((sh_off + 16)) 8)
                sh_filesz=$(le_at "$sh_img" $((sh_off + 32)) 8)
                if [ "$sh_entry" -ge "$sh_va" ] && [ "$sh_entry" -lt $((sh_va + sh_filesz)) ]; then
                    hex_at "$sh_img" $((sh_poff + sh_entry - sh_va)) "$sh_span"
                    return 0
                fi
            fi
            sh_i=$((sh_i + 1))
        done
    else
        [ "$(hex_at "$sh_img" 0 4)" = cffaedfe ] || gate_fail "expected a little-endian Mach-O 64 image"
        sh_ncmds=$(le_at "$sh_img" 16 4)
        sh_off=32
        sh_text_va=
        sh_text_off=
        sh_start=
        sh_entry=
        sh_i=0
        while [ "$sh_i" -lt "$sh_ncmds" ]; do
            sh_cmd=$(le_at "$sh_img" "$sh_off" 4)
            sh_size=$(le_at "$sh_img" $((sh_off + 4)) 4)
            if [ "$sh_cmd" = 25 ]; then
                sh_name=$(dd if="$sh_img" bs=1 skip=$((sh_off + 8)) count=16 2>/dev/null | tr -d '\000')
                if [ "$sh_name" = __TEXT ]; then
                    sh_text_va=$(le_at "$sh_img" $((sh_off + 24)) 8)
                    sh_text_off=$(le_at "$sh_img" $((sh_off + 40)) 8)
                fi
            elif [ "$sh_cmd" = 2147483688 ]; then
                sh_start=$(le_at "$sh_img" $((sh_off + 8)) 8)
            elif [ "$sh_cmd" = 5 ]; then
                sh_entry=$(le_at "$sh_img" $((sh_off + 144)) 8)
            fi
            sh_off=$((sh_off + sh_size))
            sh_i=$((sh_i + 1))
        done
        if [ -z "$sh_start" ] && [ -n "$sh_entry" ] && [ -n "$sh_text_va" ]; then
            sh_start=$((sh_entry - sh_text_va + sh_text_off))
        fi
        [ -n "$sh_start" ] || gate_fail "cannot locate startup in Mach-O image"
        hex_at "$sh_img" "$sh_start" "$sh_span"
        return 0
    fi
    gate_fail "cannot locate startup in $sh_target image"
}

macho_pair_hex() {
    mp_reg=$1
    mp_value=$2
    mp_w1=$((0xD2800000 | ((mp_value & 65535) << 5) | mp_reg))
    mp_w2=$((0xF2A00000 | (((mp_value >> 16) & 65535) << 5) | mp_reg))
    printf '%s%s' "$(le_hex32 "$mp_w1")" "$(le_hex32 "$mp_w2")"
}

expect_reserve() {
    er_img=$1 er_target=$2 er_mib=$3
    er_size=$((er_mib * MIB))
    if [ "$er_target" = windows-x86_64 ]; then
        er_pe=$(le_at "$er_img" 60 4)
        [ "$(hex_at "$er_img" "$er_pe" 4)" = 50450000 ] || gate_fail "expected PE signature"
        [ "$(le_at "$er_img" $((er_pe + 24)) 2)" = 523 ] || gate_fail "expected PE32+ image"
        er_actual=$(le_at "$er_img" $((er_pe + 96)) 8)
        er_commit=$(le_at "$er_img" $((er_pe + 104)) 8)
        [ "$er_actual" = "$er_size" ] && [ "$er_commit" = 65536 ] || \
            gate_fail "$er_target: expected $er_mib MiB startup reserve (got $er_actual/$er_commit)"
        return 0
    fi
    if [ "$er_target" = macos-aarch64 ]; then
        er_code=$(startup_hex "$er_img" "$er_target" 192)
        for er_reg in 1 9; do
            er_pair=$(macho_pair_hex "$er_reg" "$er_size")
            contains_hex "$er_code" "$er_pair" || \
                gate_fail "$er_target: no $er_mib MiB reserve in startup register x$er_reg"
        done
        return 0
    fi
    er_code=$(startup_hex "$er_img" "$er_target" 80)
    er_hex=$(le_hex32 "$er_size")
    contains_hex "$er_code" "be$er_hex" || gate_fail "$er_target: missing x86 mmap size for $er_mib MiB"
    contains_hex "$er_code" "4881c0$er_hex" || gate_fail "$er_target: missing x86 stack top for $er_mib MiB"
}

expect_guard_reserve() {
    egr_img=$1 egr_target=$2 egr_mib=$3
    egr_size=$((egr_mib * MIB))
    egr_protected=16384
    if [ "$egr_target" = macos-aarch64 ]; then
        egr_code=$(startup_hex "$egr_img" "$egr_target" 256)
        contains_hex "$egr_code" "$(macho_pair_hex 1 $((egr_size + egr_protected)))" || \
            gate_fail "$egr_target: guard mapping changed protected startup size"
        contains_hex "$egr_code" "$(macho_pair_hex 9 "$egr_size")" || \
            gate_fail "$egr_target: guard mapping changed selected logical reserve"
        return 0
    fi
    egr_code=$(startup_hex "$egr_img" "$egr_target" 256)
    contains_hex "$egr_code" "be$(le_hex32 $((egr_size + egr_protected)))" || \
        gate_fail "$egr_target: guard mapping changed protected startup size"
    contains_hex "$egr_code" "4881c0$(le_hex32 "$egr_size")" || \
        gate_fail "$egr_target: guard mapping changed logical reserve"
}

SRC="$GATE_WORK/main.zcr"
printf 'fn main() { return 42; }\n' > "$SRC"
CAS="$GATE_WORK/main.cas"
for target in $TARGETS; do
    for spec in "32:" "48:--stack=48MiB" "384:--stack=compiler" "1:--stack=1MiB" "1024:--stack=1024MiB"; do
        mib=${spec%%:*}
        flag=${spec#*:}
        [ -n "$flag" ] || flag=""
        if [ -n "$flag" ]; then
            compile_file "$SRC" "$target" "$CAS" "$GATE_WORK/err" "$flag"
        else
            compile_file "$SRC" "$target" "$CAS" "$GATE_WORK/err"
        fi
        assemble_file "$CAS" "$target" "$GATE_WORK/img" "$GATE_WORK/err"
        expect_reserve "$GATE_WORK/img" "$target" "$mib"
    done
    printf 'Stack %s: 32 MiB default, 48 MiB override, 384 MiB compiler, 1/1024 MiB bounds\n' "$target"
done

WIN=windows-x86_64
compile_file "$SRC" "$WIN" "$CAS" "$GATE_WORK/err"
first=$(sed -n '1p' "$CAS")
[ "$first" = ".stack 32" ] || gate_fail "Win64 compiler did not declare its default .stack 32"
tail -n +2 "$CAS" > "$GATE_WORK/legacy.cas"
assemble_file "$GATE_WORK/legacy.cas" "$WIN" "$GATE_WORK/legacy.exe" "$GATE_WORK/err"
expect_reserve "$GATE_WORK/legacy.exe" "$WIN" 320
for directive in '.stack 0' '.stack 1025' '.stack abc' '.stack 32
.stack 48'; do
    {
        printf '%s\n' "$directive"
        cat "$GATE_WORK/legacy.cas"
    } > "$GATE_WORK/bad.cas"
    if "$ASSEMBLER" "$GATE_WORK/bad.cas" "--target=$WIN" >"$GATE_WORK/out" 2>"$GATE_WORK/err"; then
        gate_fail "invalid .stack directive was accepted: $directive"
    fi
    [ ! -s "$GATE_WORK/out" ] || gate_fail "invalid .stack directive emitted output"
    grep -F '.stack' "$GATE_WORK/err" >/dev/null || gate_fail "invalid .stack diagnostic missing"
done

run_image() {
    ri_img=$1 ri_name=$2
    ri_path="$GATE_WORK/$ri_name"
    [ "$HOST" = windows-x86_64 ] && ri_path="$ri_path.exe"
    cp "$ri_img" "$ri_path"
    chmod 755 "$ri_path"
    if "$ri_path" >"$GATE_WORK/out" 2>"$GATE_WORK/err"; then
        ri_rc=0
    else
        ri_rc=$?
    fi
    [ "$ri_rc" = 42 ] || {
        cat "$GATE_WORK/err" >&2
        gate_fail "$ri_name returned $ri_rc instead of 42"
    }
}

image_from_file() {
    # image_from_file SRC TARGET NAME FLAGS...
    iff_src=$1 iff_target=$2 iff_name=$3
    shift 3
    compile_file "$iff_src" "$iff_target" "$GATE_WORK/$iff_name.cas" "$GATE_WORK/err" "$@"
    assemble_file "$GATE_WORK/$iff_name.cas" "$iff_target" "$GATE_WORK/$iff_name" "$GATE_WORK/err"
}

image_from_file "$SRC" "$HOST" tiny
run_image "$GATE_WORK/tiny" tiny-run
cat > "$GATE_WORK/frame.zcr" <<'EOF'
fn main() { let p = alloc(41943040); put64(p, 19); put64(p + 41943032, 23); return get64(p) + get64(p + 41943032); }
EOF
image_from_file "$GATE_WORK/frame.zcr" "$HOST" large --stack=48MiB
run_image "$GATE_WORK/large" large-run
printf 'Stack execution: tiny/default and 40 MiB frame/override returned 42\n'

# ---- Automatic stack sizing ----
AUTO=--stack=auto
printf 'fn main() { return 42; }\n' > "$GATE_WORK/auto-tiny.zcr"
cat > "$GATE_WORK/auto-branch.zcr" <<'EOF'
fn wide(v) { let b = alloc(2097152); put64(b, v); return get64(b); }
fn light(v) { let b = alloc(1572864); put64(b, v); return get64(b); }
fn main(h, args) {
    if (get64(args) == 1) { return wide(42); }
    return light(42);
}
EOF
cat > "$GATE_WORK/auto-recursive.zcr" <<'EOF'
fn visit(n) { if (n == 0) { return 42; } return visit(n - 1); }
fn main() { return visit(4); }
EOF
cat > "$GATE_WORK/auto-maximum.zcr" <<'EOF'
fn main() { let b = alloc(1073676288); put64(b, 42); return get64(b); }
EOF
cat > "$GATE_WORK/auto-oversized.zcr" <<'EOF'
fn main() { let b = alloc(1073741824); put64(b, 42); return get64(b); }
EOF

auto_refused() {
    ar_code=$1 ar_why=$2
    shift 2
    gate_expect "$ar_code" "$GATE_WORK/out" "$GATE_WORK/err" "$@"
    [ ! -s "$GATE_WORK/out" ] || gate_fail "refused auto-stack command produced stdout"
    grep -F -- '--stack=auto' "$GATE_WORK/err" >/dev/null || gate_fail "auto-stack refusal lacks --stack=auto"
    grep -F -- "$ar_why" "$GATE_WORK/err" >/dev/null || gate_fail "auto-stack refusal lacks $ar_why"
}

auto_proposed() {
    # auto_proposed REPORT_FILE -> sets AP_RESERVE / AP_HIGH
    ap_file=$1
    [ "$(sed -n '1p' "$ap_file")" = "native-stack-report 1" ] || gate_fail "bad stack report header"
    ap_policy=$(report_field "$ap_file" reservation_policy) || gate_fail "missing reservation_policy"
    ap_explicit=$(report_field "$ap_file" explicit_budget) || gate_fail "missing explicit_budget"
    [ "$ap_policy" = auto ] && [ "$ap_explicit" = 0 ] || gate_fail "unexpected auto report policy"
    AP_RESERVE=$(report_field "$ap_file" reserve_bytes) || gate_fail "missing reserve_bytes"
    AP_HIGH=$(report_field "$ap_file" total_upper_bytes) || gate_fail "missing total_upper_bytes"
    [ "$AP_RESERVE" -gt 0 ] && [ "$AP_HIGH" -gt 0 ] && [ "$AP_HIGH" -le "$AP_RESERVE" ] ||
        gate_fail "invalid auto reserve/high: $AP_RESERVE/$AP_HIGH"
    [ $((AP_RESERVE % MIB)) = 0 ] || gate_fail "reserve is not whole MiB"
    [ $((AP_RESERVE - AP_HIGH)) -lt "$MIB" ] || gate_fail "auto reserve has too much slack"
}

for target in $TARGETS; do
    if [ "$target" = "$WIN" ]; then
        for opts in "" "--stack-report" "--stack-guard"; do
            if [ -n "$opts" ]; then
                auto_refused 1 win32-boundary "$COMPILER" "$GATE_WORK/auto-tiny.zcr" "--target=$target" "$AUTO" "$opts"
            else
                auto_refused 1 win32-boundary "$COMPILER" "$GATE_WORK/auto-tiny.zcr" "--target=$target" "$AUTO"
            fi
        done
        compile_file "$GATE_WORK/auto-tiny.zcr" "$target" "$CAS" "$GATE_WORK/err" --stack=2MiB
        assemble_file "$CAS" "$target" "$GATE_WORK/win-explicit.exe" "$GATE_WORK/err"
        expect_reserve "$GATE_WORK/win-explicit.exe" "$target" 2
        printf 'Auto stack %s: no false proof at the Win32 boundary\n' "$target"
        continue
    fi
    compile_file "$GATE_WORK/auto-tiny.zcr" "$target" "$GATE_WORK/r1" "$GATE_WORK/err" "$AUTO" --stack-report
    compile_file "$GATE_WORK/auto-tiny.zcr" "$target" "$GATE_WORK/r2" "$GATE_WORK/err" "$AUTO" --stack-report
    cmp -s "$GATE_WORK/r1" "$GATE_WORK/r2" || gate_fail "$target: nondeterministic auto report"
    auto_proposed "$GATE_WORK/r1"
    [ "$AP_RESERVE" = "$MIB" ] || gate_fail "$target: tiny auto reserve is not 1 MiB"
    for opts in "--no-opt:noopt" "--opt --no-inline:opt"; do
        flags=${opts%%:*}
        tag=${opts#*:}
        # shellcheck disable=SC2086
        compile_file "$GATE_WORK/auto-branch.zcr" "$target" "$GATE_WORK/br-$tag.r" "$GATE_WORK/err" "$AUTO" --stack-report $flags
        auto_proposed "$GATE_WORK/br-$tag.r"
        [ "$AP_HIGH" -gt $((2 * MIB)) ] && [ "$AP_HIGH" -lt $((3 * MIB)) ] && [ "$AP_RESERVE" = $((3 * MIB)) ] ||
            gate_fail "$target: branch auto reserve wrong: $AP_RESERVE/$AP_HIGH"
        # shellcheck disable=SC2086
        compile_file "$GATE_WORK/auto-branch.zcr" "$target" "$GATE_WORK/br-$tag.cas" "$GATE_WORK/err" "$AUTO" $flags
        assemble_file "$GATE_WORK/br-$tag.cas" "$target" "$GATE_WORK/br-$tag" "$GATE_WORK/err"
        expect_reserve "$GATE_WORK/br-$tag" "$target" 3
    done
    compile_file "$GATE_WORK/auto-tiny.zcr" "$target" "$GATE_WORK/tiny-auto.cas" "$GATE_WORK/err" "$AUTO" --opt
    assemble_file "$GATE_WORK/tiny-auto.cas" "$target" "$GATE_WORK/tiny-auto" "$GATE_WORK/err"
    expect_reserve "$GATE_WORK/tiny-auto" "$target" 1
    compile_file "$GATE_WORK/auto-tiny.zcr" "$target" "$GATE_WORK/tiny-guard.cas" "$GATE_WORK/err" "$AUTO" --stack-guard
    assemble_file "$GATE_WORK/tiny-guard.cas" "$target" "$GATE_WORK/tiny-guard" "$GATE_WORK/err"
    expect_guard_reserve "$GATE_WORK/tiny-guard" "$target" 1
    compile_file "$GATE_WORK/auto-maximum.zcr" "$target" "$GATE_WORK/max.r" "$GATE_WORK/err" "$AUTO" --stack-report
    auto_proposed "$GATE_WORK/max.r"
    [ "$AP_RESERVE" = $((1024 * MIB)) ] || gate_fail "$target: maximum auto reserve is wrong"
    compile_file "$GATE_WORK/auto-maximum.zcr" "$target" "$GATE_WORK/max.cas" "$GATE_WORK/err" "$AUTO"
    assemble_file "$GATE_WORK/max.cas" "$target" "$GATE_WORK/max" "$GATE_WORK/err"
    expect_reserve "$GATE_WORK/max" "$target" 1024
    for opts in "" "--stack-guard" "--stack-report"; do
        if [ -n "$opts" ]; then
            auto_refused 1 recursion "$COMPILER" "$GATE_WORK/auto-recursive.zcr" "--target=$target" "$AUTO" "$opts"
        else
            auto_refused 1 recursion "$COMPILER" "$GATE_WORK/auto-recursive.zcr" "--target=$target" "$AUTO"
        fi
    done
    auto_refused 1 "exceeds the supported native reserve" "$COMPILER" "$GATE_WORK/auto-oversized.zcr" "--target=$target" "$AUTO"
    if [ "$target" = "$HOST" ]; then
        cp "$GATE_WORK/tiny-auto" "$GATE_WORK/native-auto-tiny"
        chmod 755 "$GATE_WORK/native-auto-tiny"
        "$GATE_WORK/native-auto-tiny" || [ "$?" = 42 ] || gate_fail "auto tiny execution failed"
        for flags in "" "--stack-guard --opt"; do
            tag=plain
            [ -z "$flags" ] || tag=guarded
            # shellcheck disable=SC2086
            compile_file "$GATE_WORK/auto-branch.zcr" "$target" "$GATE_WORK/native-$tag.cas" "$GATE_WORK/err" "$AUTO" $flags
            assemble_file "$GATE_WORK/native-$tag.cas" "$target" "$GATE_WORK/native-$tag" "$GATE_WORK/err"
            chmod 755 "$GATE_WORK/native-$tag"
            "$GATE_WORK/native-$tag" > /dev/null 2>&1 || [ "$?" = 42 ] || gate_fail "auto branch execution failed"
            "$GATE_WORK/native-$tag" alternate > /dev/null 2>&1 || [ "$?" = 42 ] || gate_fail "auto branch alternate failed"
        done
    fi
    printf 'Auto stack %s: 1 MiB tiny, 3 MiB branch max, unknown/out-of-range refusal\n' "$target"
done

if [ "$HOST" = "$WIN" ]; then
    public_build() {
        pb_src=$1 pb_out=$2
        shift 2
        pb_src_w=$(winpath "$pb_src")
        pb_out_w=$(winpath "$pb_out")
        if [ -n "${COMSPEC:-}" ]; then
            if command -v cygpath >/dev/null 2>&1; then
                MSYS2_ARG_CONV_EXCL='*' "$COMSPEC" /d /c 'bin\zincar.cmd' build "$pb_src_w" -o "$pb_out_w" "$@" > "$GATE_WORK/out" 2> "$GATE_WORK/err"
            else
                "$COMSPEC" /d /c 'bin\zincar.cmd' build "$pb_src_w" -o "$pb_out_w" "$@" > "$GATE_WORK/out" 2> "$GATE_WORK/err"
            fi
        else
            cmd.exe /d /c 'bin\zincar.cmd' build "$pb_src_w" -o "$pb_out_w" "$@" > "$GATE_WORK/out" 2> "$GATE_WORK/err"
        fi
    }
    if ! public_build "$GATE_WORK/auto-tiny.zcr" "$GATE_WORK/auto-cli.exe" --stack 2MiB; then
        cat "$GATE_WORK/err" >&2; gate_fail "Windows public stack build failed"
    fi
    cp "$GATE_WORK/auto-cli.exe" "$GATE_WORK/auto-good.exe"
    expect_reserve "$GATE_WORK/auto-good.exe" "$WIN" 2
    if public_build "$GATE_WORK/auto-tiny.zcr" "$GATE_WORK/auto-cli.exe" --stack auto; then
        gate_fail "Windows public --stack auto was accepted"
    fi
    grep -F win32-boundary "$GATE_WORK/err" >/dev/null || gate_fail "Windows public auto refusal diagnostic missing"
    cmp -s "$GATE_WORK/auto-cli.exe" "$GATE_WORK/auto-good.exe" || gate_fail "Windows refused build changed output"
    printf 'Public Windows auto stack: refusal propagated and prior output preserved\n'
else
    public_build() {
        pb_src=$1 pb_out=$2
        shift 2
        gate_run bin/zincar build "$pb_src" -o "$pb_out" "$@"
    }
    public_build_fail() {
        pb_src=$1 pb_out=$2
        shift 2
        gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar build "$pb_src" -o "$pb_out" "$@"
    }
    for spec in "32:" "1:$AUTO" "2:--stack=2MiB" "32:"; do
        mib=${spec%%:*}
        flag=${spec#*:}
        if [ -n "$flag" ]; then public_build "$GATE_WORK/auto-tiny.zcr" "$GATE_WORK/auto-cli" "$flag"
        else public_build "$GATE_WORK/auto-tiny.zcr" "$GATE_WORK/auto-cli"; fi
        expect_reserve "$GATE_WORK/auto-cli" "$HOST" "$mib"
        "$GATE_WORK/auto-cli" > /dev/null || [ "$?" = 42 ] || gate_fail "public auto CLI execution failed"
    done
    cp "$GATE_WORK/auto-cli" "$GATE_WORK/auto-good"
    public_build_fail "$GATE_WORK/auto-recursive.zcr" "$GATE_WORK/auto-cli" "$AUTO"
    grep -F recursion "$GATE_WORK/err" >/dev/null || gate_fail "public auto recursion refusal diagnostic missing"
    cmp -s "$GATE_WORK/auto-cli" "$GATE_WORK/auto-good" || gate_fail "public refused auto build changed output"
    if ! bin/zincar stack-report "$GATE_WORK/auto-tiny.zcr" "$AUTO" > "$GATE_WORK/pub.r" 2> "$GATE_WORK/err"; then
        cat "$GATE_WORK/err" >&2; gate_fail "public stack-report auto failed"
    fi
    auto_proposed "$GATE_WORK/pub.r"
    [ "$AP_RESERVE" = "$MIB" ] || gate_fail "public auto stack-report reserve wrong"
    gate_expect 42 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar run --native "$GATE_WORK/auto-branch.zcr" --raw "$AUTO" --stack-guard -- alternate
    gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar check "$GATE_WORK/auto-tiny.zcr" "$AUTO"
    for flag in --emit=ir --backend=llvm; do
        gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$GATE_WORK/auto-tiny.zcr" "--target=$HOST" "$AUTO" "$flag"
        [ ! -s "$GATE_WORK/out" ] || gate_fail "auto $flag produced stdout"
        grep -F 'native assembly output' "$GATE_WORK/err" >/dev/null || gate_fail "auto $flag diagnostic missing"
    done
    printf 'Public POSIX auto stack: report/run, option-sensitive build and failure preservation\n'
fi

for invalid in 0MiB 1025MiB 12MB 1.5MiB 999999999999MiB 01MiB; do
    gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$SRC" "--stack=$invalid"
    [ ! -s "$GATE_WORK/out" ] || gate_fail "invalid stack flag produced stdout"
    grep -F -- '--stack' "$GATE_WORK/err" >/dev/null || gate_fail "invalid stack diagnostic missing"
done
gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$SRC" --backend=llvm --stack=48MiB
gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$SRC" --emit=ir --stack=48MiB

if [ "$HOST" != "$WIN" ]; then
    printf 'fn main() { return 42; }\n' > "$SRC"
    for spec in "32:" "48:--stack=48MiB" "32:"; do
        mib=${spec%%:*}
        flag=${spec#*:}
        if [ -n "$flag" ]; then gate_run bin/zincar build "$SRC" -o "$GATE_WORK/public" "$flag"
        else gate_run bin/zincar build "$SRC" -o "$GATE_WORK/public"; fi
        expect_reserve "$GATE_WORK/public" "$HOST" "$mib"
        "$GATE_WORK/public" > /dev/null || [ "$?" = 42 ] || gate_fail "public build execution failed"
    done
    cp "$GATE_WORK/public" "$GATE_WORK/public-good"
    for invalid in 0MiB 1025MiB nope; do
        gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar build "$SRC" -o "$GATE_WORK/public" "--stack=$invalid"
    done
    gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar build "$SRC" -o "$GATE_WORK/public" --backend=llvm --stack=48MiB
    cmp -s "$GATE_WORK/public" "$GATE_WORK/public-good" || gate_fail "refused stack option altered previous output"
    gate_expect 42 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar run --native "$SRC" --stack=48MiB
    printf 'Public POSIX build/run: validated reserve, option-sensitive cache and rejection\n'
fi
printf 'STACK GATE PASS\n'
