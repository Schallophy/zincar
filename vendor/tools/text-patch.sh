#!/bin/sh
# Minimal persistent text-patch and three-way merge helper for vendored sources.
#
# Uses the system diff/patch/diff3 tools only; no Git history is consulted and
# no AST or custom patch format is introduced.
#
# Subcommands:
#   capture BASE MODIFIED PATCH
#       Extract a unified diff from BASE to MODIFIED (empty file if identical).
#   apply BASE PATCH OUTPUT
#       Apply a captured patch to BASE, writing OUTPUT. Fails on mismatch.
#   merge BASE MODIFIED NEW_BASE OUTPUT
#       Three-way merge:
#         BASE      old unmodified converted baseline (A)
#         MODIFIED  old final source with manual edits (B)
#         NEW_BASE  new converted baseline (C)
#         OUTPUT    merged result (D)
#       Exit 0 if clean, 1 if conflicts were written to OUTPUT, 2 on error.
#   resolidify NEW_BASE RESOLVED PATCH
#       Re-capture a patch after resolving an update conflict (same as capture).
set -u
usage() {
    sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
}
need() { [ -r "$1" ] || { echo "text-patch: cannot read $1" >&2; exit 2; }; }

cmd=${1:-}
[ -n "$cmd" ] || usage
shift || true

case "$cmd" in
capture|resolidify)
    [ "$#" -eq 3 ] || usage
    base=$1; modified=$2; out=$3
    need "$base"; need "$modified"
    mkdir -p "$(dirname "$out")" || exit 2
    tmp=$(mktemp "$out.tmp.XXXXXX") || exit 2
    trap 'rm -f "$tmp"' EXIT INT TERM
    set +e
    diff -u --label "$(basename "$base")" --label "$(basename "$modified")" "$base" "$modified" >"$tmp"
    rc=$?
    set -e
    if [ "$rc" -eq 0 ]; then
        : > "$tmp"
    elif [ "$rc" -ne 1 ]; then
        rm -f "$tmp"; echo "text-patch: diff failed" >&2; exit 2
    fi
    mv "$tmp" "$out" || exit 2
    exit 0
    ;;
apply)
    [ "$#" -eq 3 ] || usage
    base=$1; patchfile=$2; out=$3
    need "$base"; need "$patchfile"
    mkdir -p "$(dirname "$out")" || exit 2
    if [ ! -s "$patchfile" ]; then
        cp "$base" "$out" || exit 2
        exit 0
    fi
    tmp=$(mktemp "$out.tmp.XXXXXX") || exit 2
    trap 'rm -f "$tmp"' EXIT INT TERM
    if patch --quiet --batch --forward -o "$tmp" "$base" "$patchfile" >/dev/null 2>&1; then
        mv "$tmp" "$out" || exit 2
        exit 0
    fi
    rm -f "$tmp"
    echo "text-patch: patch does not apply cleanly: $patchfile" >&2
    exit 2
    ;;
merge)
    [ "$#" -eq 4 ] || usage
    base=$1; modified=$2; newbase=$3; out=$4
    need "$base"; need "$modified"; need "$newbase"
    mkdir -p "$(dirname "$out")" || exit 2
    tmp=$(mktemp "$out.tmp.XXXXXX") || exit 2
    trap 'rm -f "$tmp"' EXIT INT TERM
    set +e
    diff3 -m -L "manual-modifications" -L "old-baseline" -L "new-baseline" \
        "$modified" "$base" "$newbase" >"$tmp"
    rc=$?
    set -e
    if [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ]; then
        mv "$tmp" "$out" || exit 2
        if [ "$rc" -eq 1 ]; then
            echo "text-patch: merge conflict; resolve markers in $out" >&2
            exit 1
        fi
        exit 0
    fi
    rm -f "$tmp"
    echo "text-patch: diff3 failed" >&2
    exit 2
    ;;
*)
    usage
    ;;
esac
