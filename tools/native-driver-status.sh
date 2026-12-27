#!/bin/sh
# Validate an installed standalone native-driver generation without Python.
# Usage: sh tools/native-driver-status.sh ROOT CACHE TARGET
# Output (three lines): status, driver path (empty unless ok), detail (empty unless error).
set -eu
export LC_ALL=C

[ "$#" -eq 3 ] || exit 2
root=$(CDPATH= cd -- "$1" 2>/dev/null && pwd -P) || {
    printf 'corrupt\n\ncannot hash the checkout sources (missing root)\n'
    exit 0
}
cache=$2
target=$3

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

native_source_version() {
    (
        cd "$root" || exit 1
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
        find compiler rt lib -type f \( -name '*.zcr' -o -name '*.modules' \) -print
    ) | LC_ALL=C sort -u | {
        while IFS= read -r nsv_rel || [ -n "$nsv_rel" ]; do
            [ -n "$nsv_rel" ] || continue
            [ -f "$root/$nsv_rel" ] || exit 1
            printf '%s\000' "$nsv_rel"
            nsv_size=$(wc -c < "$root/$nsv_rel" | tr -d ' \r\n')
            emit_le64 "$nsv_size"
            cat "$root/$nsv_rel"
        done
    } | hash_stdin
}

manifest="$cache/native-driver.json"
driver="$cache/zincar-native"
if [ ! -f "$manifest" ]; then
    printf 'absent\n\n\n'
    exit 0
fi
schema=$(sed -n 's/^[[:space:]]*"schema":[[:space:]]*\([0-9][0-9]*\),\{0,1\}[[:space:]]*$/\1/p' "$manifest")
if [ -z "$schema" ]; then
    printf 'corrupt\n\nmanifest cannot be read (invalid JSON)\n'
    exit 0
fi
if [ "$schema" != 1 ]; then
    printf 'corrupt\n\nmanifest has an unsupported schema\n'
    exit 0
fi
m_target=$(sed -n 's/^[[:space:]]*"target":[[:space:]]*"\([^"]*\)",\{0,1\}[[:space:]]*$/\1/p' "$manifest")
if [ "$m_target" != "$target" ]; then
    printf "unsupported\n\ntarget '%s' is not %s\n" "$m_target" "$target"
    exit 0
fi
expected=$(native_source_version) || {
    printf 'stale\n\ncannot hash the checkout sources\n'
    exit 0
}
m_version=$(sed -n 's/^[[:space:]]*"version":[[:space:]]*"\([^"]*\)",\{0,1\}[[:space:]]*$/\1/p' "$manifest")
if [ "$m_version" != "$expected" ]; then
    printf 'stale\n\ncheckout sources changed since installation\n'
    exit 0
fi
m_file=$(sed -n 's/^[[:space:]]*"file":[[:space:]]*"\([^"]*\)",\{0,1\}[[:space:]]*$/\1/p' "$manifest")
if [ "$m_file" != zincar-native ]; then
    printf 'corrupt\n\nmanifest does not describe zincar-native\n'
    exit 0
fi
if [ ! -f "$driver" ]; then
    printf 'absent\n\nmissing .build/zincar-native\n'
    exit 0
fi
if [ ! -x "$driver" ]; then
    printf 'corrupt\n\nzincar-native is not executable\n'
    exit 0
fi
m_sha=$(sed -n 's/^[[:space:]]*"sha256":[[:space:]]*"\([^"]*\)",\{0,1\}[[:space:]]*$/\1/p' "$manifest")
m_size=$(sed -n 's/^[[:space:]]*"size":[[:space:]]*\([0-9][0-9]*\),\{0,1\}[[:space:]]*$/\1/p' "$manifest")
actual_size=$(wc -c < "$driver" | tr -d ' \r\n')
actual_sha=$(file_sha "$driver")
if [ "$m_size" != "$actual_size" ] || [ "$m_sha" != "$actual_sha" ]; then
    printf 'corrupt\n\nzincar-native does not match the install manifest\n'
    exit 0
fi
printf 'ok\n%s\n\n' "$driver"
