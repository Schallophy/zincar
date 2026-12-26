#!/bin/sh
# Shared POSIX helpers for the native trust gates.
set -eu
export LC_ALL=C

gate_fail() {
    printf 'native gate: %s\n' "$*" >&2
    exit 1
}

gate_work() {
    GATE_WORK=$(mktemp -d "${TMPDIR:-/tmp}/zincar-gate-XXXXXX")
    trap 'rm -rf -- "$GATE_WORK"' EXIT
    trap 'exit 1' HUP INT TERM
}

# Run a command; on nonzero status print its stderr and fail.
gate_run() {
    if "$@" >"$GATE_WORK/.stdout" 2>"$GATE_WORK/.stderr"; then
        return 0
    fi
    rc=$?
    cat "$GATE_WORK/.stderr" >&2
    gate_fail "command failed (exit $rc): $*"
}

# Run a command expecting a particular exit code, saving stdout/stderr.
gate_expect() {
    ge_code=$1
    ge_out=$2
    ge_err=$3
    shift 3
    if "$@" >"$ge_out" 2>"$ge_err"; then
        ge_rc=0
    else
        ge_rc=$?
    fi
    [ "$ge_rc" = "$ge_code" ] || {
        cat "$ge_err" >&2
        gate_fail "expected exit $ge_code, got $ge_rc: $*"
    }
}

le_at() {
    dd if="$1" bs=1 skip="$2" count="$3" 2>/dev/null |
        od -An -tu1 -v |
        awk '{ for (i = 1; i <= NF; i++) { v += $i * 2^(8*k); k++ } } END { printf "%.0f\n", v }'
}

hex_at() {
    dd if="$1" bs=1 skip="$2" count="$3" 2>/dev/null |
        od -An -tx1 -v | tr -d ' \n\r'
}

hex_bytes() {
    # printf-style byte list from decimal values passed as arguments.
    for hb_value do
        printf '\\%03o' "$hb_value"
    done | od -An -tx1 -v | tr -d ' \n'
}

le_hex32() {
    lh_v=$1
    printf '%02x%02x%02x%02x' \
        "$((lh_v & 255))" "$(((lh_v >> 8) & 255))" \
        "$(((lh_v >> 16) & 255))" "$(((lh_v >> 24) & 255))"
}

le_hex64() {
    lh_v=$1
    lh_out=$(le_hex32 "$((lh_v & 4294967295))")
    lh_hi=$(( (lh_v / 4294967296) & 4294967295 ))
    lh_out="$lh_out$(le_hex32 "$lh_hi")"
    printf '%s' "$lh_out"
}

contains_hex() {
    ch_hay=$1
    ch_needle=$2
    case "$ch_hay" in
        *"$ch_needle"*) return 0 ;;
        *) return 1 ;;
    esac
}

# Read a single field from a key/value report.
report_field() {
    rf_file=$1
    rf_key=$2
    awk -v key="$rf_key" '$1 == key { print $2; found = 1; exit } END { if (!found) exit 1 }' "$rf_file"
}

winpath() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -w "$1"
    else
        printf '%s' "$1"
    fi
}
