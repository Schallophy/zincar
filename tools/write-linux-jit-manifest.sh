#!/bin/sh
# Write the installed Linux source-JIT manifest without invoking Python.
# Usage: sh tools/write-linux-jit-manifest.sh ROOT CACHE TARGET
set -eu
export LC_ALL=C

[ "$#" -eq 3 ] || exit 2
root=$(CDPATH= cd -- "$1" && pwd -P)
cache=$2
target=$3

case "$target" in
    linux-x86_64|linux-aarch64) ;;
    *) printf 'zincar: unsupported Linux JIT target: %s\n' "$target" >&2; exit 2 ;;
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
file_digest_bytes() {
    fd_sha=$(file_sha "$1")
    fd_esc=$(printf '%s' "$fd_sha" | awk '{
        s = tolower($0)
        for (i = 1; i <= length(s); i += 2) {
            hi = index("0123456789abcdef", substr(s, i, 1)) - 1
            lo = index("0123456789abcdef", substr(s, i + 1, 1)) - 1
            printf "\\%03o", hi * 16 + lo
        }
    }')
    printf '%b' "$fd_esc"
}
list_top_zcr() {
    ltz_dir=$1
    for ltz_file in "$root/$ltz_dir"/*.zcr; do
        [ -f "$ltz_file" ] || continue
        printf '%s/%s\n' "$ltz_dir" "$(basename -- "$ltz_file")"
    done | LC_ALL=C sort
}
list_lib_zcr() {
    for llz_file in "$root/lib"/*.zcr; do
        [ -f "$llz_file" ] || continue
        llz_name=$(basename -- "$llz_file")
        case "$llz_name" in source.zcr|sha256.zcr) continue ;; esac
        printf 'lib/%s\n' "$llz_name"
    done | LC_ALL=C sort
}
hash_list_file_digests() {
    {
        while IFS= read -r rel || [ -n "$rel" ]; do
            [ -n "$rel" ] || continue
            [ -f "$root/$rel" ] || exit 1
            printf '%s\000' "$rel"
            file_digest_bytes "$root/$rel"
        done
    } | hash_stdin
}

if [ "$target" = linux-aarch64 ] && [ ! -d "$root/bootstrap/native" ] && [ ! -f "$root/bootstrap.lock" ]; then
    printf '%s\n' 'zincar: missing native source root' >&2
    exit 1
fi
version=$(
    {
        printf '%s\n' bin/zincar tools/jit-status.sh tools/write-linux-jit-manifest.sh tools/jit_linux_host.c lib/source.zcr lib/sha256.zcr
        list_top_zcr compiler
        list_top_zcr rt
        if [ "$target" = linux-aarch64 ]; then
            printf '%s\n' tools/mkexe.zcr
            if [ -f "$root/bootstrap.lock" ]; then
                printf '%s\n' bootstrap.lock
            else
                printf '%s\n' tools/bootstrap.sh tools/bootstrap.ps1
                (cd "$root" && find bootstrap/native -type f \( \
                    -name '*.zcr' -o -name '*.modules' -o -name '*.hex' -o -name '*.hex0' \
                    -o -name '*.hex1' -o -name '*.s' -o -name '*.as1' -o -name '*.sh' \
                    -o -name '*.ps1' -o -name '*.md' \) -print) | LC_ALL=C sort
            fi
            list_lib_zcr
        fi
    } | hash_list_file_digests
) || { printf '%s\n' 'zincar: cannot hash Linux JIT source inputs' >&2; exit 1; }

mkdir -p "$cache"
cache=$(CDPATH= cd -- "$cache" && pwd -P)
c1_sha=$(file_sha "$cache/zincar1")
asm_sha=$(file_sha "$cache/zincar-as")
tmp="$cache/.jit-linux-tools.$$"
rm -f -- "$tmp"
if [ "$target" = linux-aarch64 ]; then
    mkexe_sha=$(file_sha "$cache/mkexe")
    printf '{"schema": 1, "target": "%s", "tools": {"mkexe": "%s", "zincar-as": "%s", "zincar1": "%s"}, "version": "%s"}\n' \
        "$target" "$mkexe_sha" "$asm_sha" "$c1_sha" "$version" > "$tmp" || { rm -f -- "$tmp"; exit 1; }
else
    printf '{"schema": 1, "target": "%s", "tools": {"zincar-as": "%s", "zincar1": "%s"}, "version": "%s"}\n' \
        "$target" "$asm_sha" "$c1_sha" "$version" > "$tmp" || { rm -f -- "$tmp"; exit 1; }
fi
chmod 644 "$tmp"
mv -f -- "$tmp" "$cache/jit-linux-tools.json"
