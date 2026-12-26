#!/bin/sh
# Verify deterministic native stack guards, pre-write checks and runtime limits.
# Usage: sh tools/guard-gate.sh HOST COMPILER ASSEMBLER
set -eu
. "$(dirname "$0")/gate-lib.sh"

[ "$#" -eq 3 ] || gate_fail "usage: guard-gate.sh HOST COMPILER ASSEMBLER"
HOST=$1
COMPILER=$2
ASSEMBLER=$3
WIN=windows-x86_64
ARM=macos-aarch64
TARGETS="linux-x86_64 macos-x86_64 macos-aarch64 windows-x86_64"
GUARD=--stack-guard
LIMIT='zincar: native stack limit exceeded'
gate_work

compile_ok() {
    co_src=$1 co_target=$2 co_out=$3 co_err=$4
    shift 4
    if "$COMPILER" "$co_src" "--target=$co_target" "$@" >"$co_out" 2>"$co_err"; then
        return 0
    fi
    co_rc=$?
    cat "$co_err" >&2
    gate_fail "guard compile failed ($co_rc): $co_src $co_target $*"
}

assemble_ok() {
    ao_cas=$1 ao_target=$2 ao_out=$3 ao_err=$4
    if "$ASSEMBLER" "$ao_cas" "--target=$ao_target" >"$ao_out" 2>"$ao_err"; then
        return 0
    fi
    ao_rc=$?
    cat "$ao_err" >&2
    gate_fail "guard assemble failed ($ao_rc): $ao_cas"
}

make_source() {
    ms_path=$1 ms_depth=$2
    cat > "$ms_path" <<EOF
fn visit(n,a,b,c,d,e,f,g,h,i) {
    let data = alloc(16640);
    put64(data, n);
    put64(data + 16632, i);
    if (n == 0) { return a + get64(data + 16632); }
    let v = visit(n - 1,a,b,c,d,e,f,g,h,i);
    if (get64(data) != n) { return 43; }
    return v;
}
fn main() { return visit($ms_depth,40,1,2,3,4,5,6,7,2); }
EOF
}
make_source "$GATE_WORK/shallow.zcr" 8
make_source "$GATE_WORK/deep.zcr" 100
printf 'fn main() { let x = alloc(2097152); put64(x, 42); return get64(x); }\n' > "$GATE_WORK/wide.zcr"
printf 'fn main(a,b,c,d,e,f,g,h,i,j) { return 42 + j + i + h; }\n' > "$GATE_WORK/entry.zcr"
printf 'fn main() { sys_write(1, "ok", 2); return 42; }\n' > "$GATE_WORK/portable-io.zcr"

check_guard_assembly() {
    ga_cas=$1 ga_target=$2
    if [ "$ga_target" = "$ARM" ]; then
        awk '
            /^cfn_visit:$/ { fn = 1; next }
            fn && $0 == "    cmp x16, x28" { s = 1; next }
            s == 1 && $0 == "    b.ge #8" { s = 2; next }
            s == 2 && $0 == "    b __zcr_stack_limit" { s = 3; next }
            s == 3 && $0 == "    stp x29, x30, [sp, #-16]!" { ok = 1 }
            END { exit(ok ? 0 : 1) }
        ' "$ga_cas" || gate_fail "$ga_target: guarded AArch64 prologue checks missing"
        awk '
            /^    b __zcr_stack_limit$/ { getline; if ($0 == "    sub sp, sp, #16") ok = 1 }
            END { exit(ok ? 0 : 1) }
        ' "$ga_cas" || gate_fail "$ga_target: guarded AArch64 fixed-frame check missing"
        grep -F 'mov x16, #74' "$ga_cas" >/dev/null || gate_fail "$ga_target: AArch64 outgoing-argument check missing"
    else
        awk '
            /^visit:$/ { fn = 1; next }
            fn && $0 ~ /^    lea r11, \[rsp-[0-9]+\]$/ { s = 1; next }
            s == 1 && $0 == "    cmp r11, r15" { s = 2; next }
            s == 2 && $0 == "    jl __zcr_stack_limit" { s = 3; next }
            s == 3 && $0 == "    push rbp" { ok = 1 }
            END { exit(ok ? 0 : 1) }
        ' "$ga_cas" || gate_fail "$ga_target: guarded x86 prologue checks missing"
        awk '
            /^    jl __zcr_stack_limit$/ { remain = 3; next }
            remain > 0 {
                if ($0 ~ /^    sub rsp, (32|80)$/) { ok2 = 1 }
                remain--
            }
            END { exit(ok2 ? 0 : 1) }
        ' "$ga_cas" || gate_fail "$ga_target: guarded x86 outgoing area check missing"
    fi
    if [ "$ga_target" = "$WIN" ]; then
        grep -F 'callimp VirtualQuery' "$ga_cas" >/dev/null || gate_fail "$WIN: VirtualQuery check missing"
        awk '
            /^    jl __zcr_stack_limit$/ { s = 1; next }
            s == 1 && $0 == "    push rbp" { s = 2; next }
            s == 2 && $0 == "    mov rbp, rsp" { ok = 1 }
            END { exit(ok ? 0 : 1) }
        ' "$ga_cas" || gate_fail "$WIN: guarded Win64 sequence missing"
        grep -F 'call __zincar_win_probe' "$ga_cas" >/dev/null || gate_fail "$WIN: Win32 probe helper missing"
    else
        if grep -F 'VirtualQuery' "$ga_cas" >/dev/null; then
            gate_fail "$ga_target: unexpected VirtualQuery in non-Windows assembly"
        fi
    fi
}

image_file() {
    # image_file ASSEMBLY TARGET NAME -> path in IMAGE_PATH
    if_asm=$1 if_target=$2 if_name=$3
    if_cas="$GATE_WORK/$if_name.cas"
    cp "$if_asm" "$if_cas"
    if [ "$if_target" = "$WIN" ]; then
        IMAGE_PATH="$GATE_WORK/$if_name.exe"
    else
        IMAGE_PATH="$GATE_WORK/$if_name.bin"
    fi
    assemble_ok "$if_cas" "$if_target" "$IMAGE_PATH" "$GATE_WORK/err"
    chmod 755 "$IMAGE_PATH"
}

run_expect() {
    # run_expect CODE CMD...
    re_code=$1
    shift
    if "$@" >"$GATE_WORK/out" 2>"$GATE_WORK/err"; then re_rc=0; else re_rc=$?; fi
    [ "$re_rc" = "$re_code" ] || {
        cat "$GATE_WORK/err" >&2
        gate_fail "expected exit $re_code, got $re_rc: $*"
    }
}

guarded_failure() {
    gf_exe=$1
    if "$gf_exe" >"$GATE_WORK/out" 2>"$GATE_WORK/err"; then gf_rc=0; else gf_rc=$?; fi
    [ "$gf_rc" = 125 ] || gate_fail "override execution returned $gf_rc, expected 125"
    [ ! -s "$GATE_WORK/out" ] || gate_fail "guarded failure wrote stdout"
    [ "$(cat "$GATE_WORK/err")" = "$LIMIT" ] || \
        gate_fail "wrong stack guard diagnostic: $(cat "$GATE_WORK/err")"
}

for target in $TARGETS; do
    compile_ok "$GATE_WORK/shallow.zcr" "$target" "$GATE_WORK/protected.cas" "$GATE_WORK/err" --no-opt "$GUARD" --stack=1MiB
    compile_ok "$GATE_WORK/shallow.zcr" "$target" "$GATE_WORK/default.cas" "$GATE_WORK/err" --no-opt --stack=1MiB
    if grep -F '__zcr_stack_limit' "$GATE_WORK/default.cas" >/dev/null; then
        gate_fail "$target: default output contains stack limit helper"
    fi
    compile_ok "$GATE_WORK/shallow.zcr" "$target" "$GATE_WORK/protected2.cas" "$GATE_WORK/err" --no-opt "$GUARD" --stack=1MiB
    cmp -s "$GATE_WORK/protected.cas" "$GATE_WORK/protected2.cas" || gate_fail "$target: guarded assembly nondeterministic"
    check_guard_assembly "$GATE_WORK/protected.cas" "$target"
    if [ "$target" = "$WIN" ]; then
        gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$GATE_WORK/portable-io.zcr" "--target=$target" "$GUARD"
        [ ! -s "$GATE_WORK/out" ] || gate_fail "$WIN: denied portable io produced stdout"
        grep -F 'cannot bound Win32 primitives' "$GATE_WORK/err" >/dev/null ||
            gate_fail "$WIN: portable io refusal diagnostic missing"
    fi
    image_file "$GATE_WORK/protected.cas" "$target" "$target-small"
    POSITIVE=$IMAGE_PATH
    compile_ok "$GATE_WORK/deep.zcr" "$target" "$GATE_WORK/limited.cas" "$GATE_WORK/err" "$GUARD" --stack=1MiB --opt
    image_file "$GATE_WORK/limited.cas" "$target" "$target-limited"
    LIMITED=$IMAGE_PATH
    if [ "$target" = "$WIN" ]; then
        pe=$(le_at "$POSITIVE" 60 4)
        [ "$(hex_at "$POSITIVE" "$pe" 4)" = 50450000 ] || gate_fail "$WIN: guarded image is not PE"
        [ "$(le_at "$POSITIVE" $((pe + 96)) 8)" = 1048576 ] || gate_fail "$WIN: guarded reserve changed"
        [ "$(le_at "$POSITIVE" $((pe + 104)) 8)" = 65536 ] || gate_fail "$WIN: guarded commit changed"
    fi
    if [ "$target" = "$HOST" ]; then
        run_expect 42 "$POSITIVE"
        for _ in 1 2 3; do guarded_failure "$LIMITED"; done
        compile_ok "$GATE_WORK/deep.zcr" "$target" "$GATE_WORK/enough.cas" "$GATE_WORK/err" "$GUARD" --stack=4MiB --opt
        image_file "$GATE_WORK/enough.cas" "$target" "$target-enough"
        run_expect 42 "$IMAGE_PATH"
        compile_ok "$GATE_WORK/entry.zcr" "$target" "$GATE_WORK/entry.cas" "$GATE_WORK/err" --no-opt "$GUARD"
        image_file "$GATE_WORK/entry.cas" "$target" "$target-entry"
        run_expect 42 "$IMAGE_PATH"
        if [ "$target" != "$WIN" ]; then
            compile_ok "$GATE_WORK/portable-io.zcr" "$target" "$GATE_WORK/io.cas" "$GATE_WORK/err" --no-opt "$GUARD"
            image_file "$GATE_WORK/io.cas" "$target" "$target-io"
            run_expect 42 "$IMAGE_PATH"
            [ "$(cat "$GATE_WORK/out")" = ok ] || gate_fail "$target: guarded write output mismatch"
            compile_ok "examples/dir.zcr" "$target" "$GATE_WORK/dir.cas" "$GATE_WORK/err" --no-opt "$GUARD" --safe
            image_file "$GATE_WORK/dir.cas" "$target" "$target-dir"
            run_expect 7 "$IMAGE_PATH"
            sample="$GATE_WORK/stat-input"
            printf 'guarded' > "$sample"
            cat > "$GATE_WORK/stat.zcr" <<EOF
fn main() {
    let buf = alloc(32);
    if (sys_stat("$sample", buf) != 0) { return 2; }
    if (get64(buf + 8) != 7) { return 3; }
    return 42;
}
EOF
            compile_ok "$GATE_WORK/stat.zcr" "$target" "$GATE_WORK/stat.cas" "$GATE_WORK/err" --no-opt "$GUARD"
            image_file "$GATE_WORK/stat.cas" "$target" "$target-stat"
            run_expect 42 "$IMAGE_PATH"
            cat > "$GATE_WORK/pipe.zcr" <<'EOF'
fn main() {
    let fds = alloc(8);
    if (sys_pipe(fds) != 0) { return 2; }
    let pair = get64(fds);
    let rd = pair & 4294967295;
    let wr = (pair >> 32) & 4294967295;
    let buf = alloc(8);
    if (sys_write(wr, "G", 1) != 1) { return 3; }
    if (sys_read(rd, buf, 1) != 1) { return 4; }
    sys_close(rd);
    sys_close(wr);
    return get8(buf) - 29;
}
EOF
            compile_ok "$GATE_WORK/pipe.zcr" "$target" "$GATE_WORK/pipe.cas" "$GATE_WORK/err" --no-opt "$GUARD"
            image_file "$GATE_WORK/pipe.cas" "$target" "$target-pipe"
            run_expect 42 "$IMAGE_PATH"
        fi
    fi
    printf 'Stack guard %s: deterministic emission and pre-write checks%s\n' "$target" \
        "$([ "$target" = "$HOST" ] && printf '; native 42 and controlled 125' || true)"
done

gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$GATE_WORK/wide.zcr" "--target=$HOST" --no-opt "$GUARD" --stack=1MiB
[ ! -s "$GATE_WORK/out" ] || gate_fail "guarded wide source produced stdout"
grep -F 'unconditional entry path requires at least' "$GATE_WORK/err" >/dev/null ||
    gate_fail "guarded wide refusal diagnostic missing"
for flag in --backend=llvm --emit=ir --stack-report; do
    gate_expect 2 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$GATE_WORK/shallow.zcr" "--target=$HOST" "$flag" "$GUARD"
    grep -F -- '--stack-guard requires native assembly output' "$GATE_WORK/err" >/dev/null ||
        gate_fail "guard option diagnostic missing for $flag"
done

if [ "$HOST" = "$WIN" ]; then
    out="$GATE_WORK/published.exe"
    run_public_win() {
        rpw_expected=$1
        shift
        rpw_args=
        for rpw_arg do
            case "$rpw_arg" in
                *.zcr|/*) rpw_args="$rpw_args $(winpath "$rpw_arg")" ;;
                *) rpw_args="$rpw_args $rpw_arg" ;;
            esac
        done
        # shellcheck disable=SC2086
        if [ -n "${COMSPEC:-}" ]; then
            if command -v cygpath >/dev/null 2>&1; then
                if MSYS2_ARG_CONV_EXCL='*' "$COMSPEC" /d /c 'bin\zincar.cmd' build $rpw_args > "$GATE_WORK/out" 2> "$GATE_WORK/err"; then rpw_rc=0; else rpw_rc=$?; fi
            else
                if "$COMSPEC" /d /c 'bin\zincar.cmd' build $rpw_args > "$GATE_WORK/out" 2> "$GATE_WORK/err"; then rpw_rc=0; else rpw_rc=$?; fi
            fi
        else
            if cmd.exe /d /c 'bin\zincar.cmd' build $rpw_args > "$GATE_WORK/out" 2> "$GATE_WORK/err"; then rpw_rc=0; else rpw_rc=$?; fi
        fi
        [ "$rpw_rc" = "$rpw_expected" ] || { cat "$GATE_WORK/err" >&2; gate_fail "public Windows guard build exit $rpw_rc"; }
    }
    run_public_win 0 "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack 1MiB
    cp "$out" "$GATE_WORK/ordinary.exe"
    run_public_win 0 "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack 1MiB "$GUARD"
    cp "$out" "$GATE_WORK/guarded.exe"
    cmp -s "$GATE_WORK/ordinary.exe" "$GATE_WORK/guarded.exe" && gate_fail "guarded output equals ordinary"
    run_public_win 1 "$GATE_WORK/wide.zcr" --raw -o "$out" --stack 1MiB "$GUARD"
    grep -F 'unconditional entry path requires at least' "$GATE_WORK/err" >/dev/null ||
        gate_fail "public Windows guard refusal diagnostic missing"
    cmp -s "$out" "$GATE_WORK/guarded.exe" || gate_fail "public Windows refused build changed output"
    run_expect 42 "$out"
    run_public_win 0 "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack 1MiB
    cmp -s "$out" "$GATE_WORK/ordinary.exe" || gate_fail "public Windows rebuild did not restore ordinary output"
else
    out="$GATE_WORK/published"
    gate_run bin/zincar build "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack=1MiB
    cp "$out" "$GATE_WORK/ordinary"
    gate_run bin/zincar build "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack=1MiB "$GUARD"
    cp "$out" "$GATE_WORK/guarded"
    cmp -s "$GATE_WORK/ordinary" "$GATE_WORK/guarded" && gate_fail "guarded output equals ordinary"
    gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar build "$GATE_WORK/wide.zcr" --raw -o "$out" --stack=1MiB "$GUARD"
    grep -F 'unconditional entry path requires at least' "$GATE_WORK/err" >/dev/null ||
        gate_fail "public guard refusal diagnostic missing"
    cmp -s "$out" "$GATE_WORK/guarded" || gate_fail "public refused guard build changed output"
    run_expect 42 "$out"
    gate_run bin/zincar build "$GATE_WORK/shallow.zcr" --raw -o "$out" --stack=1MiB
    cmp -s "$out" "$GATE_WORK/ordinary" || gate_fail "public guard rebuild did not restore ordinary output"
    gate_expect 125 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar run --native "$GATE_WORK/deep.zcr" --raw "$GUARD" --stack=1MiB --opt
    [ ! -s "$GATE_WORK/out" ] || gate_fail "public guarded run produced stdout"
    [ "$(cat "$GATE_WORK/err")" = "$LIMIT" ] || gate_fail "public guarded run diagnostic mismatch"
    printf 'Public stack guard: option-sensitive build, output preserved on refusal\n'
fi
printf 'GUARD GATE PASS\n'
