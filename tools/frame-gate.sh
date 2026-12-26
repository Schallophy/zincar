#!/bin/sh
# Verify native stack reports, call-graph accounting and public CLI budgets.
# Usage: sh tools/frame-gate.sh HOST COMPILER ASSEMBLER
set -eu
. "$(dirname "$0")/gate-lib.sh"

[ "$#" -eq 3 ] || gate_fail "usage: frame-gate.sh HOST COMPILER ASSEMBLER"
HOST=$1
COMPILER=$2
ASSEMBLER=$3
MIB=1048576
TARGETS="linux-x86_64 macos-x86_64 macos-aarch64 windows-x86_64"
gate_work

compile_ok() {
    co_src=$1 co_target=$2 co_out=$3 co_err=$4
    shift 4
    if "$COMPILER" "$co_src" "--target=$co_target" "$@" >"$co_out" 2>"$co_err"; then
        return 0
    fi
    co_rc=$?
    cat "$co_err" >&2
    gate_fail "frame compile failed ($co_rc): $co_src $co_target $*"
}

assemble_ok() {
    ao_cas=$1 ao_target=$2 ao_out=$3 ao_err=$4
    if "$ASSEMBLER" "$ao_cas" "--target=$ao_target" >"$ao_out" 2>"$ao_err"; then
        return 0
    fi
    ao_rc=$?
    cat "$ao_err" >&2
    gate_fail "frame assemble failed ($ao_rc): $ao_cas"
}

cat > "$GATE_WORK/branch.zcr" <<'EOF'
fn light(v) {
    let b = alloc(2048);
    put64(b, v);
    return get64(b);
}
fn deep(a,b,c,d,e,f,g,h,i,j) {
    let v = alloc(32768);
    put64(v, a + j);
    return get64(v);
}
fn main(h) {
    if (h) { return deep(40,1,2,3,4,5,6,7,8,2); }
    return light(42);
}
EOF
cat > "$GATE_WORK/recursive.zcr" <<'EOF'
fn visit(n) {
    if (n == 0) { return 42; }
    return visit(n - 1);
}
fn main() { return visit(4); }
EOF
printf 'fn main() { return sys_write(1, "x", 1); }\n' > "$GATE_WORK/boundary.zcr"
cat > "$GATE_WORK/mixed.zcr" <<'EOF'
fn large() { let b = alloc(2097152); put64(b, 42); return get64(b); }
fn main(h) { if (h & 1) { return large(); } return 42; }
EOF
cat > "$GATE_WORK/wide.zcr" <<'EOF'
fn wide() { let b = alloc(2097152); put64(b, 42); return get64(b); }
fn main() { return wide(); }
EOF

check_branch_report() {
    cr_file=$1 cr_target=$2
    awk -v want_target="$cr_target" '
        function fail(msg) { print "native gate: " msg > "/dev/stderr"; bad = 1; exit 1 }
        NR == 1 { if ($0 != "native-stack-report 1") fail("unexpected stack report header: " $0); next }
        $1 == "frame" { fn = $2; frame[fn] = $4; frames[fn] = 1; next }
        $1 == "call" { calls[$2 SUBSEP $3] = $4 + $5; next }
        $1 == "unknown_reason" { reasons = reasons " " $2; next }
        { info[$1] = $2 }
        END {
            if (bad) exit 1
            if (info["target"] != want_target) fail(want_target ": report target mismatch")
            if (info["reserve_bytes"] + 0 != 32 * 1048576) fail(want_target ": reserve mismatch")
            if (calls["main" SUBSEP "deep"] <= calls["main" SUBSEP "light"])
                fail(want_target ": main->deep depth is not greater than main->light")
            peak = frame["<entry>"]
            inner = frame["main"]
            d = calls["main" SUBSEP "deep"] + frame["deep"]
            l = calls["main" SUBSEP "light"] + frame["light"]
            if (d > inner) inner = d
            if (l > inner) inner = l
            via_main = calls["<entry>" SUBSEP "main"] + inner
            if (via_main > peak) peak = via_main
            if (info["direct_graph_upper_bytes"] + 0 != peak)
                fail(want_target ": direct_graph_upper_bytes mismatch")
            if (want_target == "windows-x86_64") {
                if (reasons !~ /win32-boundary/) fail(want_target ": missing win32-boundary reason")
                if (info["total_upper_bytes"] != "unknown") fail(want_target ": Windows total should be unknown")
            } else {
                if (reasons != "") fail(want_target ": unexpected unknown reasons:" reasons)
                if (info["total_upper_bytes"] + 0 != peak) fail(want_target ": total_upper_bytes mismatch")
            }
        }
    ' "$cr_file"
}

check_optimized_frame() {
    cof_report=$1 cof_cas=$2 cof_target=$3
    case "$cof_target" in
        macos-aarch64)
            cof_expected=$(awk '
                /^cfn_main:/ { seen = 1; next }
                seen == 1 { if ($0 == "    stp x29, x30, [sp, #-16]!") { seen = 2; next } else exit 1 }
                seen == 2 { if ($0 == "    mov x29, sp") { seen = 3; next } else exit 1 }
                seen == 3 {
                    if ($0 ~ /^    sub sp, sp, #[0-9]+$/) { sub(/^.*#/, ""); print 16 + $0; found = 1 }
                    else { print 16; found = 1 }
                    exit 0
                }
                END { if (!found) exit 1 }
            ' "$cof_cas")
            ;;
        *)
            cof_expected=$(awk '
                /^main:/ { seen = 1; next }
                seen == 1 { if ($0 == "    push rbp") { seen = 2; next } else exit 1 }
                seen == 2 { if ($0 == "    mov rbp, rsp") { seen = 3; next } else exit 1 }
                seen == 3 {
                    if ($0 ~ /^    sub rsp, [0-9]+$/) { sub(/^.*, /, ""); print 8 + $0; found = 1 }
                    else { print 8; found = 1 }
                    exit 0
                }
                END { if (!found) exit 1 }
            ' "$cof_cas")
            ;;
    esac || gate_fail "$cof_target: optimized prologue shape not found"
    [ -n "$cof_expected" ] || gate_fail "$cof_target: optimized prologue shape not found"
    cof_actual=$(awk '$1 == "frame" && $2 == "main" { print $3; exit }' "$cof_report")
    [ "$cof_actual" = "$cof_expected" ] || \
        gate_fail "$cof_target: optimized frame $cof_actual != emitted frame $cof_expected"
}

for target in $TARGETS; do
    compile_ok "$GATE_WORK/branch.zcr" "$target" "$GATE_WORK/br1" "$GATE_WORK/err" --stack-report --no-opt
    compile_ok "$GATE_WORK/branch.zcr" "$target" "$GATE_WORK/br2" "$GATE_WORK/err" --stack-report --no-opt
    cmp -s "$GATE_WORK/br1" "$GATE_WORK/br2" || gate_fail "$target: nondeterministic native report"
    check_branch_report "$GATE_WORK/br1" "$target"

    compile_ok "$GATE_WORK/mixed.zcr" "$target" "$GATE_WORK/mixed.r" "$GATE_WORK/err" --stack=1MiB --stack-report --no-opt
    mixed_upper=$(report_field "$GATE_WORK/mixed.r" direct_graph_upper_bytes) || gate_fail "$target: missing mixed upper"
    mixed_min=$(report_field "$GATE_WORK/mixed.r" proven_minimum_bytes) || gate_fail "$target: missing mixed min"
    [ "$mixed_upper" -gt $((2 * MIB)) ] || gate_fail "$target: conditional large frame not counted in upper"
    [ "$mixed_min" -lt "$MIB" ] || gate_fail "$target: conditional frame wrongly proven minimum"

    compile_ok "$GATE_WORK/boundary.zcr" "$target" "$GATE_WORK/boundary.r" "$GATE_WORK/err" --stack-report --no-opt
    [ "$(sed -n '1p' "$GATE_WORK/boundary.r")" = "native-stack-report 1" ] || gate_fail "$target: bad boundary report"
    b_fixed=$(awk '$1 == "frame" && $2 == "main" { print $3 }' "$GATE_WORK/boundary.r")
    b_local=$(awk '$1 == "frame" && $2 == "main" { print $4 }' "$GATE_WORK/boundary.r")
    [ -n "$b_fixed" ] && [ -n "$b_local" ] || gate_fail "$target: boundary main frame missing"
    if [ "$target" = windows-x86_64 ]; then
        [ "$(report_field "$GATE_WORK/boundary.r" total_upper_bytes)" = unknown ] || gate_fail "$target: boundary total not unknown"
        awk '$1 == "unknown_reason" && $2 == "win32-boundary" { found = 1 } END { exit(found ? 0 : 1) }' "$GATE_WORK/boundary.r" ||
            gate_fail "$target: boundary win32-boundary reason missing"
        [ $((b_local - b_fixed)) = 136 ] || gate_fail "$target: boundary frame delta changed: $((b_local - b_fixed))"
    else
        [ "$(report_field "$GATE_WORK/boundary.r" total_upper_bytes)" != unknown ] || gate_fail "$target: boundary total unknown"
        [ "$b_local" = "$b_fixed" ] || gate_fail "$target: boundary local/fixed differ"
    fi

    compile_ok "$GATE_WORK/recursive.zcr" "$target" "$GATE_WORK/rec.r" "$GATE_WORK/err" --stack-report --no-opt
    awk '$1 == "unknown_reason" && $2 == "recursion" { found = 1 } END { exit(found ? 0 : 1) }' "$GATE_WORK/rec.r" ||
        gate_fail "$target: recursion reason missing"
    [ "$(report_field "$GATE_WORK/rec.r" direct_graph_upper_bytes)" = unknown ] || gate_fail "$target: recursion upper not unknown"
    [ "$(report_field "$GATE_WORK/rec.r" total_upper_bytes)" = unknown ] || gate_fail "$target: recursion total not unknown"
    [ "$(report_field "$GATE_WORK/rec.r" proven_minimum_bytes)" -gt 0 ] || gate_fail "$target: recursion minimum is zero"

    gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" "$COMPILER" "$GATE_WORK/wide.zcr" "--target=$target" --stack=1MiB --no-opt
    [ ! -s "$GATE_WORK/out" ] || gate_fail "$target: refused wide produced stdout"
    grep -F 'unconditional entry path requires at least' "$GATE_WORK/err" >/dev/null ||
        gate_fail "$target: wide refusal diagnostic missing"
    compile_ok "$GATE_WORK/wide.zcr" "$target" "$GATE_WORK/wide.r" "$GATE_WORK/err" --stack=3MiB --stack-report --no-opt
    [ "$(report_field "$GATE_WORK/wide.r" proven_minimum_bytes)" -gt $((2 * MIB)) ] ||
        gate_fail "$target: wide minimum not above 2 MiB"

    for opts in "--opt --no-inline:plain" "--opt --no-inline --no-regalloc:noreg"; do
        flags=${opts%%:*}
        tag=${opts#*:}
        # shellcheck disable=SC2086
        compile_ok "$GATE_WORK/branch.zcr" "$target" "$GATE_WORK/opt-$tag.r" "$GATE_WORK/err" $flags --stack-report
        [ "$(report_field "$GATE_WORK/opt-$tag.r" optimized)" = 1 ] || gate_fail "$target $tag: optimized flag missing"
        # shellcheck disable=SC2086
        compile_ok "$GATE_WORK/branch.zcr" "$target" "$GATE_WORK/opt-$tag.cas" "$GATE_WORK/err" $flags
        check_optimized_frame "$GATE_WORK/opt-$tag.r" "$GATE_WORK/opt-$tag.cas" "$target"
    done
    printf 'Frame model %s: finite branch max, recursive unknown, optimized frame and hard budget verified\n' "$target"
done

run_compiled() {
    rc_src=$1 rc_target=$2 rc_name=$3
    shift 3
    compile_ok "$rc_src" "$rc_target" "$GATE_WORK/$rc_name.cas" "$GATE_WORK/err" "$@"
    assemble_ok "$GATE_WORK/$rc_name.cas" "$rc_target" "$GATE_WORK/$rc_name.img" "$GATE_WORK/err"
    rc_exe="$GATE_WORK/$rc_name"
    [ "$rc_target" = windows-x86_64 ] && rc_exe="$rc_exe.exe"
    cp "$GATE_WORK/$rc_name.img" "$rc_exe"
    chmod 755 "$rc_exe"
    if "$rc_exe" > "$GATE_WORK/out" 2> "$GATE_WORK/err"; then rc_code=0; else rc_code=$?; fi
    [ "$rc_code" = 42 ] || { cat "$GATE_WORK/err" >&2; gate_fail "$rc_name exited $rc_code, expected 42"; }
}

run_compiled "$GATE_WORK/wide.zcr" "$HOST" wide-host --stack=3MiB
run_compiled "$GATE_WORK/recursive.zcr" "$HOST" rec-host

if [ "$HOST" != windows-x86_64 ]; then
    gate_run bin/zincar stack-report "$GATE_WORK/wide.zcr" --raw --stack=3MiB
    cp "$GATE_WORK/.stdout" "$GATE_WORK/pub.r"
    [ "$(report_field "$GATE_WORK/pub.r" explicit_budget)" = 1 ] || gate_fail "public report explicit_budget missing"
    gate_run bin/zincar build "$GATE_WORK/wide.zcr" --raw --stack=3MiB -o "$GATE_WORK/public"
    cp "$GATE_WORK/public" "$GATE_WORK/public-good"
    gate_expect 1 "$GATE_WORK/out" "$GATE_WORK/err" bin/zincar build "$GATE_WORK/wide.zcr" --raw --stack=1MiB -o "$GATE_WORK/public"
    grep -F 'explicit native stack budget' "$GATE_WORK/err" >/dev/null ||
        gate_fail "public refused frame rebuild diagnostic missing"
    cmp -s "$GATE_WORK/public" "$GATE_WORK/public-good" || gate_fail "public refused frame rebuild changed output"
    "$GATE_WORK/public" > /dev/null 2>&1 || [ "$?" = 42 ] || gate_fail "public frame executable failed"
    printf 'Frame model public CLI: report and rejected rebuild preserve prior executable\n'
fi
printf 'FRAME GATE PASS\n'
