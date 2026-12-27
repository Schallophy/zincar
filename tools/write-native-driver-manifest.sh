#!/bin/sh
# Write the standalone native-driver manifest without invoking Python.
# Usage: sh tools/write-native-driver-manifest.sh ROOT CACHE TARGET
set -eu
export LC_ALL=C

[ "$#" -eq 3 ] || exit 2
root=$(CDPATH= cd -- "$1" && pwd -P)
cache=$2
target=$3
mkdir -p "$cache"
cache=$(CDPATH= cd -- "$cache" && pwd -P)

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

version=$(
    {
        printf '%s\n' \
            bin/zincar \
            tools/tool-policy.sh \
            tools/native_driver_host.c \
            tools/native_driver_cabi.zcr \
            tools/native_driver_core.zcr \
            tools/native_cli_policy.zcr \
            tools/fmt_cli.zcr \
            tools/fmt_cli_core.zcr \
            tools/fmt_io_posix.zcr \
            tools/fmt_io_windows.zcr \
            tools/fmt_core.zcr
        (cd "$root" && find compiler rt lib -type f \( -name '*.zcr' -o -name '*.modules' \) -print)
    } | LC_ALL=C sort -u | {
        while IFS= read -r rel || [ -n "$rel" ]; do
            [ -n "$rel" ] || continue
            [ -f "$root/$rel" ] || exit 1
            printf '%s\000' "$rel"
            size=$(wc -c < "$root/$rel" | tr -d ' \r\n')
            emit_le64 "$size"
            cat "$root/$rel"
        done
    } | hash_stdin
) || { printf '%s\n' 'zincar: cannot hash native driver source inputs' >&2; exit 1; }

driver="$cache/zincar-native"
sha=$(file_sha "$driver")
size=$(wc -c < "$driver" | tr -d ' \r\n')
tmp="$cache/.native-driver.$$"
rm -f -- "$tmp"
{
    printf '{\n'
    printf '  "schema": 1,\n'
    printf '  "target": "%s",\n' "$target"
    printf '  "tool": {\n'
    printf '    "file": "zincar-native",\n'
    printf '    "sha256": "%s",\n' "$sha"
    printf '    "size": %s\n' "$size"
    printf '  },\n'
    printf '  "version": "%s"\n' "$version"
    printf '}\n'
} > "$tmp"
chmod 644 "$tmp"
mv -f -- "$tmp" "$cache/native-driver.json"
