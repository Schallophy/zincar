#!/bin/sh
# Write the installed macOS source-JIT manifest without invoking Python.
# Usage: sh tools/write-macos-jit-manifest.sh ROOT TARGET
set -eu
export LC_ALL=C

[ "$#" -eq 2 ] || exit 2
root=$(CDPATH= cd -- "$1" && pwd -P)
target=$2
cache="$root/.build"

case "$target" in
    macos-aarch64|macos-x86_64) ;;
    *) printf 'zincar: unsupported macOS JIT target: %s\n' "$target" >&2; exit 2 ;;
esac

if command -v sha256sum >/dev/null 2>&1; then
    HASH=sha256sum
else
    HASH=shasum
fi
file_sha() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 "$1" | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum "$1" | cut -d ' ' -f 1 | tr -d '\r'
    fi
}
hash_stdin() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum | cut -d ' ' -f 1 | tr -d '\r'
    fi
}
emit_le64() {
    el_value=$1
    el_index=0
    while [ "$el_index" -lt 8 ]; do
        el_byte=$((el_value % 256))
        el_oct=$(printf '%03o' "$el_byte")
        printf '%b' "\\$el_oct"
        el_value=$((el_value / 256))
        el_index=$((el_index + 1))
    done
}
list_top_zcr() {
    for f in "$root/$1"/*.zcr; do
        [ -f "$f" ] || continue
        printf '%s/%s\n' "$1" "$(basename -- "$f")"
    done | LC_ALL=C sort
}
hash_list_data() {
    {
        while IFS= read -r rel || [ -n "$rel" ]; do
            [ -n "$rel" ] || continue
            [ -f "$root/$rel" ] || exit 1
            printf '%s\000' "$rel"
            size=$(wc -c < "$root/$rel" | tr -d ' \r\n')
            emit_le64 "$size"
            cat "$root/$rel"
        done
    } | hash_stdin
}

version=$(
    {
        printf '%s\n' bin/zincar tools/jit-status.sh tools/write-macos-jit-manifest.sh tools/jit_runner.c lib/source.zcr lib/sha256.zcr
        list_top_zcr compiler
        list_top_zcr rt
        if [ "$target" = macos-x86_64 ]; then
            printf '%s\n' tools/jit_macos_intel.c
        fi
    } | hash_list_data
) || { printf '%s\n' 'zincar: cannot hash macOS JIT source inputs' >&2; exit 1; }

emit_entry() {
    ee_key=$1
    ee_file=$2
    ee_comma=$3
    ee_sha=$(file_sha "$root/.build/$ee_file")
    ee_size=$(wc -c < "$root/.build/$ee_file" | tr -d ' \r\n')
    printf '    "%s": {\n      "file": "%s",\n      "sha256": "%s",\n      "size": %s\n    }%s\n' \
        "$ee_key" "$ee_file" "$ee_sha" "$ee_size" "$ee_comma"
}

if [ "$target" = macos-x86_64 ]; then
    manifest="$cache/jit-tools.macos-x86_64.json"
    tmp="$cache/.jit-tools.macos-x86_64.$$"
else
    manifest="$cache/jit-tools.json"
    tmp="$cache/.jit-tools.$$"
fi
rm -f -- "$tmp"
if [ "$target" = macos-x86_64 ]; then
    {
        printf '{\n  "schema": 1,\n  "target": "%s",\n  "tools": {\n' "$target"
        emit_entry assembler zincar-as.macos ','
        emit_entry jitc zincar1.macos ','
        emit_entry runner jit_runner.macos-x86_64 ''
        printf '  },\n  "version": "%s"\n}\n' "$version"
    } > "$tmp" || { rm -f -- "$tmp"; exit 1; }
else
    {
        printf '{\n  "schema": 1,\n  "target": "%s",\n  "tools": {\n' "$target"
        emit_entry jitc jitc.macos-aarch64 ','
        emit_entry runner jit_runner.macos-aarch64 ''
        printf '  },\n  "version": "%s"\n}\n' "$version"
    } > "$tmp" || { rm -f -- "$tmp"; exit 1; }
fi
chmod 644 "$tmp"
mv -f -- "$tmp" "$manifest"
