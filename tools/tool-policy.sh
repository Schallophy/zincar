#!/bin/sh
# Native compiler-tool build policy.
#
# Usage:
#   sh tools/tool-policy.sh                         # print the live stack flag
#   sh tools/tool-policy.sh --live-{main,as,jitc}-module-args
#   sh tools/tool-policy.sh TOOL_TARGET COMPILER MODE  # stack flag probe
#
# MODE is "live" (must accept the live stack flag) or "probe" (an older tool
# may reject the compiler stack flag with exit status 2).
set -eu
export LC_ALL=C
CR=$(printf '\r')
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"

limit_product() {
    awk -v name="$1" '
        $1 == "const" && $2 == name {
            sub(/;.*/, "", $0)
            sub(/^[^=]*=/, "", $0)
            count = split($0, parts, /[* ]+/)
            product = 1
            for (i = 1; i <= count; i++) {
                if (parts[i] ~ /^[0-9]+$/) product *= parts[i]
            }
            print product
            exit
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
[ "$((ast_bytes % ast_record))" -eq 0 ] || {
    printf '%s\n' 'zincar: AST byte budget must encode whole records' >&2
    exit 1
}
stack_bytes=$((ast_bytes / ast_record * stack_frame))
[ "$((stack_bytes % 1048576))" -eq 0 ] || {
    printf '%s\n' 'zincar: live compiler stack policy must be whole MiB' >&2
    exit 1
}
live_mib=$((stack_bytes / 1048576))
[ "$live_mib" -ge 1 ] && [ "$live_mib" -le 1024 ] || {
    printf '%s\n' 'zincar: live compiler stack policy must be 1..1024 MiB' >&2
    exit 1
}
LIVE_STACK="--stack=${live_mib}MiB"
COMPILER_STACK="--stack=compiler"

validate_module_rel() {
    [ -f "$root/$1" ] && [ ! -L "$root/$1" ] || return 1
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

module_args() {
    ma_kind=$1
    ma_file="$root/compiler/$ma_kind.modules"
    [ -f "$ma_file" ] && [ ! -L "$ma_file" ] || {
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    }
    [ "$(tail -c 1 "$ma_file" | wc -l | tr -d ' \r\n')" = 1 ] || {
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    }
    ma_count=0
    ma_seen="
"
    while IFS= read -r ma_name || [ -n "$ma_name" ]; do
        ma_name=${ma_name%"$CR"}
        if [ -z "$ma_name" ] || ! validate_module_rel "$ma_name"; then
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
        printf '%s\n' "--module-source=$ma_name"
    done < "$ma_file"
    [ "$ma_count" -ge 1 ] || {
        printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$ma_kind" >&2
        return 1
    }
}

snapshot_module_args() {
    sma_src=$1
    sma_kind=$2
    case "$sma_kind" in main|as|jitc) ;; *) return 1 ;; esac
    sma_file="$sma_src/compiler/$sma_kind.modules"
    [ -f "$sma_file" ] || return 0
    [ ! -L "$sma_file" ] || return 1
    [ "$(tail -c 1 "$sma_file" | wc -l | tr -d ' \r\n')" = 1 ] || {
        printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
        return 1
    }
    sma_count=0
    sma_seen="
"
    while IFS= read -r sma_name || [ -n "$sma_name" ]; do
        sma_name=${sma_name%"$CR"}
        if [ -z "$sma_name" ]; then
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
        fi
        case "$sma_name" in
            /*|..|../*|*/../*|*/..|*\\*|*:*) 
                printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
                return 1
                ;;
            compiler/*.zcr) ;;
            *)
                printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
                return 1
                ;;
        esac
        sma_tail=${sma_name#compiler/}
        sma_tail=${sma_tail%.zcr}
        case "$sma_tail" in ''|*[!a-z0-9_]*) 
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
            ;;
        esac
        [ -f "$sma_src/$sma_name" ] && [ ! -L "$sma_src/$sma_name" ] || {
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
        }
        case "$sma_seen" in
            *"
$sma_name
"*)
                printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
                return 1
                ;;
        esac
        sma_seen="$sma_seen$sma_name
"
        sma_count=$((sma_count + 1))
        if [ "$sma_count" -gt 512 ]; then
            printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
            return 1
        fi
        printf '%s\n' "--module-source=$sma_name"
    done < "$sma_file"
    [ "$sma_count" -ge 1 ] || {
        printf 'zincar: invalid snapshot compiler module list: compiler/%s.modules\n' "$sma_kind" >&2
        return 1
    }
}

stack_probe() {
    sp_target=$1
    sp_compiler=$2
    sp_mode=$3
    sp_rc=0
    (cd "$root" && "$sp_compiler" examples/hello.zcr "--target=$sp_target" "$COMPILER_STACK" >/dev/null 2>&1) || sp_rc=$?
    if [ "$sp_mode" = probe ] && [ "$sp_rc" = 2 ]; then
        return 0
    fi
    if [ "$sp_rc" != 0 ]; then
        printf 'zincar: compiler rejected the stack option: %s\n' "$sp_compiler" >&2
        return 1
    fi
    if [ "$sp_mode" = live ]; then
        printf '%s\n' "$LIVE_STACK"
    else
        printf '%s\n' "$COMPILER_STACK"
    fi
}

if [ "$#" -eq 3 ]; then
    case "$1" in
        --snapshot-module-args) snapshot_module_args "$2" "$3"; exit $? ;;
        *) stack_probe "${1#--target=}" "$2" "$3"; exit $? ;;
    esac
fi
[ "$#" -le 1 ] || {
    printf '%s\n' 'usage: tools/tool-policy.sh [--live-main-module-args | --live-as-module-args | --live-jitc-module-args | --stack]' >&2
    exit 2
}
case "${1:-}" in
    ''|--stack) printf '%s\n' "$LIVE_STACK" ;;
    --live-main-module-args) module_args main ;;
    --live-as-module-args) module_args as ;;
    --live-jitc-module-args) module_args jitc ;;
    *)
        printf '%s\n' 'usage: tools/tool-policy.sh [--live-main-module-args | --live-as-module-args | --live-jitc-module-args | --stack]' >&2
        exit 2
        ;;
esac
