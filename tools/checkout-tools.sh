#!/bin/sh
# Native checkout-tool operations for CI/tests. No Python launcher required.
# Root defaults to this checkout; ZINCAR_CHECKOUT_ROOT selects another tree.
set -eu
export LC_ALL=C

script_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
root=${ZINCAR_CHECKOUT_ROOT:-$script_root}
root=$(CDPATH= cd -- "$root" && pwd -P)
CR=$(printf '\r')

if command -v sha256sum >/dev/null 2>&1; then
    HASH=sha256sum
else
    HASH=shasum
fi

usage() {
    printf '%s\n' 'Usage: sh tools/checkout-tools.sh SUBCOMMAND ...' >&2
    exit 2
}

hash_stdin() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum | cut -d ' ' -f 1 | tr -d '\r'
    fi
}

file_sha() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 "$1" | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum "$1" | cut -d ' ' -f 1 | tr -d '\r'
    fi
}

host_target() {
    case "$(uname -s):$(uname -m)" in
        Linux:x86_64) printf '%s\n' linux-x86_64 ;;
        Linux:aarch64) printf '%s\n' linux-aarch64 ;;
        Darwin:arm64) printf '%s\n' macos-aarch64 ;;
        Darwin:x86_64) printf '%s\n' macos-x86_64 ;;
        *) return 1 ;;
    esac
}

target_paths() {
    tp_target=$1
    case "$tp_target" in
        linux-x86_64|linux-aarch64)
            tp_suffix=
            tp_c1="$root/.build/zincar1"
            tp_asm="$root/.build/zincar-as"
            tp_base="$root/.build/zincar1.base"
            ;;
        macos-x86_64)
            tp_suffix=.macos
            tp_c1="$root/.build/zincar1.macos"
            tp_asm="$root/.build/zincar-as.macos"
            tp_base="$root/.build/zincar1.base.macos"
            ;;
        macos-aarch64)
            tp_suffix=.aarch64
            tp_c1="$root/.build/zincar1.aarch64"
            tp_asm="$root/.build/zincar-as.aarch64"
            tp_base="$root/.build/zincar1.base.aarch64"
            ;;
        *) return 1 ;;
    esac
    tp_test="$root/.build/test"
}

limit_product() {
    awk -v name="$1" '
        $1 == "const" && $2 == name {
            sub(/;.*/, "", $0)
            sub(/^[^=]*=/, "", $0)
            count = split($0, parts, /[* ]+/)
            product = 1
            found = 0
            for (i = 1; i <= count; i++) {
                if (parts[i] ~ /^[0-9]+$/) {
                    product *= parts[i]
                    found = 1
                }
            }
            if (found) {
                print product
                exit
            }
        }
    ' "$root/compiler/limits.zcr"
}

ast_bytes=$(limit_product AST_BYTES)
ast_record=$(limit_product AST_NODE_BYTES)
stack_frame=$(limit_product STACK_FRAME)
[ -n "$ast_bytes" ] && [ -n "$ast_record" ] && [ -n "$stack_frame" ] || {
    printf '%s\n' 'zincar: missing compiler stack policy in compiler/limits.zcr' >&2
    exit 1
}
[ "$ast_record" -gt 0 ] || exit 1
live_mib=$((ast_bytes / ast_record * stack_frame / 1048576))
LIVE_STACK="--stack=${live_mib}MiB"
COMPILER_STACK="--stack=compiler"

validate_module_rel() {
    [ -f "$root/$1" ] || return 1
    case "$1" in
        compiler/*.zcr) ;;
        *) return 1 ;;
    esac
    vmr_name=${1#compiler/}
    vmr_name=${vmr_name%.zcr}
    [ -n "$vmr_name" ] || return 1
    case "$vmr_name" in
        *[!a-z0-9_]*) return 1 ;;
    esac
    return 0
}

# Read compiler/<kind>.modules in order. With mode "relative" print paths as
# listed; with "absolute" print --module-source=/root/path arguments.
module_args() {
    ma_kind=$1
    ma_mode=$2
    ma_file="$root/compiler/$ma_kind.modules"
    [ -f "$ma_file" ] || {
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    }
    if [ "$(tail -c 1 "$ma_file" | wc -l | tr -d ' \r\n')" != 1 ]; then
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    fi
    ma_count=0
    ma_seen="
"
    while IFS= read -r ma_name || [ -n "$ma_name" ]; do
        ma_name=${ma_name%"$CR"}
        [ -n "$ma_name" ] || {
            printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
            return 1
        }
        if ! validate_module_rel "$ma_name"; then
            printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
            return 1
        fi
        case "$ma_seen" in
            *"
$ma_name
"*)
                printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
                return 1
                ;;
        esac
        ma_seen="$ma_seen$ma_name
"
        ma_count=$((ma_count + 1))
        if [ "$ma_count" -gt 512 ]; then
            printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
            return 1
        fi
        if [ "$ma_mode" = absolute ]; then
            printf '%s\n' "--module-source=$root/$ma_name"
        else
            printf '%s\n' "$ma_name"
        fi
    done < "$ma_file"
    [ "$ma_count" -ge 1 ] || {
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    }
}

snapshot_module_args() {
    sma_src=$1
    sma_kind=$2
    sma_file="$sma_src/compiler/$sma_kind.modules"
    [ -f "$sma_file" ] || return 0
    [ "$(tail -c 1 "$sma_file" | wc -l | tr -d ' \r\n')" = 1 ] || {
        printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
        return 1
    }
    while IFS= read -r sma_name || [ -n "$sma_name" ]; do
        sma_name=${sma_name%"$CR"}
        [ -n "$sma_name" ] || {
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
        }
        case "$sma_name" in
            /*|*..*|*\\*|*:*)
                printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
                return 1
                ;;
            compiler/*.zcr) ;;
            *)
                printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
                return 1
                ;;
        esac
        [ -f "$sma_src/$sma_name" ] || {
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
        }
        printf '%s\n' "--module-source=$sma_name"
    done < "$sma_file"
}

# Print the stack flag accepted by COMPILER for the live compiler interface.
# $3 is either "live" (must accept the live stack option) or "probe" (legacy
# compilers may reject it with status 2 and then receive no stack flag).
tool_stack_arg() {
    tsa_target=$1
    tsa_compiler=$2
    tsa_mode=$3
    tsa_rc=0
    (cd "$root" && "$tsa_compiler" examples/hello.zcr "--target=$tsa_target" "$COMPILER_STACK" >/dev/null 2>&1) || tsa_rc=$?
    if [ "$tsa_mode" = probe ] && [ "$tsa_rc" = 2 ]; then
        return 0
    fi
    if [ "$tsa_rc" != 0 ]; then
        printf 'zincar: compiler rejected the stack option: %s\n' "$tsa_compiler" >&2
        return 1
    fi
    if [ "$tsa_mode" = live ]; then
        printf '%s\n' "$LIVE_STACK"
    else
        printf '%s\n' "$COMPILER_STACK"
    fi
}

module_marker() {
    mm_kind=$1
    module_args "$mm_kind" relative | {
        while IFS= read -r mm_name; do
            [ -n "$mm_name" ] || continue
            printf '%s\000' "$mm_name"
        done
    } | hash_stdin
}

origin_label_first_line() {
    printf '%s\n' "$1" | sed -n '1p'
}

set_origin_plain() {
    printf '%s\n' "$2" > "$1.origin"
}

set_origin_live() {
    sol_product=$1
    sol_label=$2
    sol_kind=$3
    sol_marker=$(module_marker "$sol_kind")
    printf '%s\nmodules:%s\n' "$(origin_label_first_line "$sol_label")" "$sol_marker" > "$sol_product.origin"
}

compile_stage() {
    cs_compiler=$1
    cs_source=$2
    cs_target=$3
    cs_stack=$4
    cs_kind=$5
    cs_output_cas=$6
    set -- "$cs_compiler" "$cs_source"
    if [ -n "$cs_stack" ]; then set -- "$@" "$cs_stack"; fi
    set -- "$@" "--target=$cs_target"
    while IFS= read -r cs_mod || [ -n "$cs_mod" ]; do
        [ -n "$cs_mod" ] || continue
        set -- "$@" "$cs_mod"
    done < "$cs_cas_modules"
    "$@" > "$cs_output_cas"
}

publish_tmp() {
    pt_tmp=$1
    pt_final=$2
    chmod 755 "$pt_tmp"
    mv -f "$pt_tmp" "$pt_final"
}

assemble_file() {
    af_assembler=$1
    af_cas=$2
    af_output=$3
    af_target=$4
    af_tmp="$af_output.new.$$"
    rm -f -- "$af_tmp"
    if ! "$af_assembler" /dev/fd/0 "--target=$af_target" < "$af_cas" > "$af_tmp"; then
        rm -f -- "$af_tmp"
        return 1
    fi
    publish_tmp "$af_tmp" "$af_output"
}

work_dir=
make_work_dir() {
    if [ -n "$work_dir" ]; then return 0; fi
    mkdir -p "$root/.build"
    work_dir=$(mktemp -d "$root/.build/.checkout-tools.XXXXXX")
}
cleanup() {
    if [ -n "$work_dir" ]; then rm -rf -- "$work_dir"; fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

live_origin_current() {
    loc_product=$1
    loc_kind=$2
    [ -f "$loc_product.origin" ] || return 1
    loc_want="modules:$(module_marker "$loc_kind")"
    awk -v want="$loc_want" 'END { exit ($0 == want) ? 0 : 1 }' "$loc_product.origin"
}

do_ensure_native_tools() {
    ent_target=$1
    target_paths "$ent_target"
    if [ "${ZINCAR_FORCE_NATIVE:-0}" != 1 ] &&
        env PATH=/bin:/usr/bin /bin/sh "$root/tools/checkout-bootstrap-cache.sh" check >/dev/null 2>&1 &&
        [ -s "$tp_c1" ] && [ -x "$tp_c1" ] &&
        [ -s "$root/.build/test/zincar1" ] && [ -x "$root/.build/test/zincar1" ] &&
        [ -s "$root/.build/test/zincar-as" ] && [ -x "$root/.build/test/zincar-as" ] &&
        [ -s "$root/.build/test/zincar-be" ] && [ -x "$root/.build/test/zincar-be" ]; then
        return 0
    fi
    mkdir -p "$root/.build/test"
    ent_tmp=$(mktemp -d "${TMPDIR:-/tmp}/zincar-native-dev.XXXXXX")
    ent_pair="$ent_tmp/verified"
    ent_refreshed=0
    if [ "${ZINCAR_FORCE_NATIVE:-0}" != 1 ] &&
        env PATH=/bin:/usr/bin /bin/sh "$root/tools/checkout-bootstrap-cache.sh" refresh "$ent_pair" >&2; then
        ent_refreshed=1
    else
        env PATH=/bin:/usr/bin /bin/sh "$root/tools/bootstrap.sh" --toolchain "$ent_pair" >&2 || {
            rm -rf -- "$ent_tmp"
            return 1
        }
    fi
    ent_c1="$ent_pair/zincar1"
    ent_asm="$ent_pair/zincar-as"
    if [ "$ent_refreshed" = 1 ]; then
        ent_label="native-predecessor:$(file_sha "$ent_pair/SOURCE_SHA256SUMS")"
    else
        ent_label="native-source:$(file_sha "$ent_pair/SOURCE_SHA256SUMS")"
    fi
    do_build_test_tools "$ent_target" "$ent_c1" "$ent_asm" "$ent_label" || { rm -rf -- "$ent_tmp"; return 1; }
    cmp -s "$root/.build/test/zincar1" "$ent_c1" || {
        printf '%s\n' 'zincar: native test tool fixed point differs: zincar1' >&2
        rm -rf -- "$ent_tmp"
        return 1
    }
    cmp -s "$root/.build/test/zincar-as" "$ent_asm" || {
        printf '%s\n' 'zincar: native test tool fixed point differs: zincar-as' >&2
        rm -rf -- "$ent_tmp"
        return 1
    }
    do_build_asm "$ent_target" "$ent_c1" "$ent_asm" "$ent_label" || { rm -rf -- "$ent_tmp"; return 1; }
    do_build_base "$ent_target" "$ent_c1" "$ent_label" || { rm -rf -- "$ent_tmp"; return 1; }
    cmp -s "$tp_base" "$ent_c1" || {
        printf '%s\n' 'zincar: native base compiler fixed point differs' >&2
        rm -rf -- "$ent_tmp"
        return 1
    }
    do_build_release "$ent_target" "$tp_base" "$ent_label" || { rm -rf -- "$ent_tmp"; return 1; }
    env PATH=/bin:/usr/bin /bin/sh "$root/tools/checkout-bootstrap-cache.sh" record \
        "$ent_pair/SOURCE_SHA256SUMS" >&2 || {
        printf '%s\n' 'zincar: could not record native checkout tools' >&2
        rm -rf -- "$ent_tmp"
        return 1
    }
    rm -rf -- "$ent_tmp"
}

do_ensure() {
    do_ensure_native_tools "$1"
}

do_build_test_tools() {
    btt_target=$1
    btt_compiler=$2
    btt_assembler=$3
    btt_label=$4
    target_paths "$btt_target"
    mkdir -p "$tp_test"
    make_work_dir
    btt_stack=$(tool_stack_arg "$btt_target" "$btt_compiler" live)
    btt_as_mods=$(module_args as absolute)
    btt_main_mods=$(module_args main absolute)

    build_one() {
        bo_src=$1
        bo_out=$2
        bo_asm=$3
        bo_kind=$4
        set -- "$btt_compiler" "$root/$bo_src" "--target=$btt_target"
        if [ -n "$btt_stack" ]; then set -- "$@" "$btt_stack"; fi
        if [ "$bo_kind" = as ]; then
            while IFS= read -r bo_mod; do
                [ -n "$bo_mod" ] || continue
                set -- "$@" "$bo_mod"
            done <<EOF
$btt_as_mods
EOF
        else
            while IFS= read -r bo_mod; do
                [ -n "$bo_mod" ] || continue
                set -- "$@" "$bo_mod"
            done <<EOF
$btt_main_mods
EOF
        fi
        "$@" > "$work_dir/unit.cas" || return 1
        bo_tmp="$bo_out.new.$$"
        rm -f -- "$bo_tmp"
        if ! "$bo_asm" /dev/fd/0 "--target=$btt_target" < "$work_dir/unit.cas" > "$bo_tmp"; then
            rm -f -- "$bo_tmp"
            return 1
        fi
        publish_tmp "$bo_tmp" "$bo_out"
        set_origin_live "$bo_out" "$btt_label" "$bo_kind"
    }

    build_one compiler/as.zcr "$tp_test/zincar-as" "$btt_assembler" as || return 1
    build_one compiler/main.zcr "$tp_test/zincar1" "$tp_test/zincar-as" main || return 1
    build_one compiler/asmprint.zcr "$tp_test/zincar-be" "$tp_test/zincar-as" main || return 1
}

do_build_asm() {
    ba_target=$1
    ba_compiler=$2
    ba_assembler=$3
    ba_label=$4
    target_paths "$ba_target"
    mkdir -p "$root/.build"
    make_work_dir
    ba_stack=$(tool_stack_arg "$ba_target" "$ba_compiler" live)
    ba_mods=$(module_args as absolute)
    set -- "$ba_compiler" "$root/compiler/as.zcr" --opt "--target=$ba_target"
    if [ -n "$ba_stack" ]; then set -- "$@" "$ba_stack"; fi
    while IFS= read -r ba_mod; do
        [ -n "$ba_mod" ] || continue
        set -- "$@" "$ba_mod"
    done <<EOF
$ba_mods
EOF
    (cd "$root" && "$@") > "$work_dir/as.cas" || return 1
    ba_tmp="$tp_asm.new.$$"
    rm -f -- "$ba_tmp"
    if ! "$ba_assembler" /dev/fd/0 "--target=$ba_target" < "$work_dir/as.cas" > "$ba_tmp"; then
        rm -f -- "$ba_tmp"
        return 1
    fi
    publish_tmp "$ba_tmp" "$tp_asm"
    set_origin_plain "$tp_asm" "$ba_label"
}

do_build_base() {
    bb_target=$1
    bb_compiler=$2
    bb_label=$3
    target_paths "$bb_target"
    mkdir -p "$root/.build"
    make_work_dir
    bb_stack=$(tool_stack_arg "$bb_target" "$bb_compiler" live)
    bb_mods=$(module_args main absolute)
    set -- "$bb_compiler" "$root/compiler/main.zcr" "--target=$bb_target"
    if [ -n "$bb_stack" ]; then set -- "$@" "$bb_stack"; fi
    while IFS= read -r bb_mod; do
        [ -n "$bb_mod" ] || continue
        set -- "$@" "$bb_mod"
    done <<EOF
$bb_mods
EOF
    (cd "$root" && "$@") > "$work_dir/main.cas" || return 1
    bb_tmp="$tp_base.new.$$"
    rm -f -- "$bb_tmp"
    if ! "$tp_asm" /dev/fd/0 "--target=$bb_target" < "$work_dir/main.cas" > "$bb_tmp"; then
        rm -f -- "$bb_tmp"
        return 1
    fi
    publish_tmp "$bb_tmp" "$tp_base"
    set_origin_live "$tp_base" "$bb_label" main
}

do_build_release() {
    br_target=$1
    br_compiler=$2
    br_label=$3
    target_paths "$br_target"
    make_work_dir
    br_mods=$(module_args main absolute)
    set -- "$br_compiler" "$root/compiler/main.zcr" --opt "--target=$br_target" "$COMPILER_STACK"
    while IFS= read -r br_mod; do
        [ -n "$br_mod" ] || continue
        set -- "$@" "$br_mod"
    done <<EOF
$br_mods
EOF
    (cd "$root" && "$@") > "$work_dir/main.cas" || return 1
    br_tmp="$tp_c1.new.$$"
    rm -f -- "$br_tmp"
    if ! "$tp_asm" /dev/fd/0 "--target=$br_target" < "$work_dir/main.cas" > "$br_tmp"; then
        rm -f -- "$br_tmp"
        return 1
    fi
    publish_tmp "$br_tmp" "$tp_c1"
    set_origin_live "$tp_c1" "opt:$br_label" main
}

do_ensure_release_tools() {
    ert_target=$1
    target_paths "$ert_target"
    if env PATH=/bin:/usr/bin /bin/sh "$root/tools/checkout-bootstrap-cache.sh" check >/dev/null 2>&1; then
        return 0
    fi
    do_ensure_native_tools "$ert_target"
    return $?
}

do_ensure_mkexe() {
    em_target=$1
    do_ensure_release_tools "$em_target" || return 1
    target_paths "$em_target"
    em_product="$root/.build/mkexe.$em_target"
    em_need=0
    if [ ! -x "$em_product" ]; then
        em_need=1
    else
        for em_dep in "$root/tools/mkexe.zcr" "$tp_c1" "$tp_asm"; do
            [ -e "$em_dep" ] || { printf 'zincar: missing checkout tool: %s\n' "$em_dep" >&2; return 1; }
            if [ "$em_dep" -nt "$em_product" ]; then em_need=1; break; fi
        done
        if [ "$em_need" = 0 ] && [ -n "$(find "$root/lib" "$root/rt" -type f -name '*.zcr' -newer "$em_product" -print -quit)" ]; then
            em_need=1
        fi
    fi
    if [ "$em_need" = 1 ]; then
        make_work_dir
        (cd "$root" && "$tp_c1" "$root/tools/mkexe.zcr" "--target=$em_target" --opt) > "$work_dir/mkexe.cas" || return 1
        if ! "$tp_asm" /dev/fd/0 "--target=$em_target" < "$work_dir/mkexe.cas" > "$work_dir/driver"; then
            return 1
        fi
        chmod 755 "$work_dir/driver"
        mv -f "$work_dir/driver" "$em_product"
    fi
    printf '%s\n' "$em_product"
}

[ "$#" -ge 1 ] || usage
command=$1
shift
case "$command" in
    host)
        [ "$#" -eq 0 ] || usage
        host_target
        ;;
    paths)
        [ "$#" -eq 1 ] || usage
        target_paths "$1" || usage
        printf 'c1=%s\n' "$tp_c1"
        printf 'asm=%s\n' "$tp_asm"
        printf 'base=%s\n' "$tp_base"
        printf 'test=%s\n' "$tp_test"
        printf 'suffix=%s\n' "$tp_suffix"
        ;;
    stale)
        [ "$#" -eq 1 ] || usage
        target_paths "$1" || usage
        if env PATH=/bin:/usr/bin /bin/sh "$root/tools/checkout-bootstrap-cache.sh" check >/dev/null 2>&1; then
            exit 1
        fi
        exit 0
        ;;
    ensure|ensure-test-tools)
        [ "$#" -eq 1 ] || usage
        do_ensure "$1"
        ;;
    ensure-tools)
        [ "$#" -eq 1 ] || usage
        do_ensure_release_tools "$1"
        ;;
    ensure-mkexe)
        [ "$#" -eq 1 ] || usage
        do_ensure_mkexe "$1"
        ;;
    live-args)
        [ "$#" -eq 2 ] || usage
        module_args "$2" absolute
        ;;
    module-names)
        [ "$#" -eq 1 ] || usage
        module_args "$1" relative
        ;;
    stack-arg)
        [ "$#" -eq 2 ] || usage
        tool_stack_arg "$1" "$2" live
        ;;
    set-live-origin)
        [ "$#" -eq 4 ] || usage
        set_origin_live "$2" "$3" "$4"
        ;;
    set-origin)
        [ "$#" -eq 2 ] || usage
        set_origin_plain "$1" "$2"
        ;;
    build-test-tools)
        [ "$#" -eq 4 ] || usage
        do_build_test_tools "$1" "$2" "$3" "$4"
        ;;
    build-asm)
        [ "$#" -eq 4 ] || usage
        do_build_asm "$1" "$2" "$3" "$4"
        ;;
    build-base)
        [ "$#" -eq 3 ] || usage
        do_build_base "$1" "$2" "$3"
        ;;
    *)
        usage
        ;;
esac
