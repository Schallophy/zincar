#!/bin/sh
# Build and fingerprint the native Linux source-JIT execution host.
# Usage: sh tools/install-jit-host.sh [ROOT [CACHE]]
set -eu
export LC_ALL=C

script_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
root=${1:-$script_root}
root=$(CDPATH= cd -- "$root" && pwd -P)
cache=${2:-$root/.build}
mkdir -p "$cache"
cache=$(CDPATH= cd -- "$cache" && pwd -P)

cc=${CLANG:-}
if [ -z "$cc" ]; then
    cc=$(command -v clang 2>/dev/null || command -v cc 2>/dev/null || true)
fi
if [ -z "$cc" ]; then
    printf '%s\n' 'Linux source-JIT host skipped: C compiler not found'
    exit 0
fi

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

tmp="$cache/.jit-linux-host.$$"
rm -f -- "$tmp"
if ! "$cc" -std=c11 -O2 -Wall -Wextra -Werror -o "$tmp" "$root/tools/jit_linux_host.c"; then
    rm -f -- "$tmp"
    printf '%s\n' 'zincar: failed to compile tools/jit_linux_host.c' >&2
    exit 1
fi
chmod 755 "$tmp"
mv -f -- "$tmp" "$cache/jit_linux_host"
tmp_sha="$cache/.jit-linux-host-sha.$$"
file_sha "$cache/jit_linux_host" > "$tmp_sha"
chmod 644 "$tmp_sha"
mv -f -- "$tmp_sha" "$cache/jit_linux_host.sha256"
printf 'Installed Linux source-JIT host: %s\n' "$cache/jit_linux_host"
