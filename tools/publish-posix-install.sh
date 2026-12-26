#!/bin/sh
# Publish an already-built POSIX tool pair with its installed JIT/driver support.
# Usage: sh tools/publish-posix-install.sh ROOT TARGET COMPILER ASSEMBLER
set -eu
export LC_ALL=C
umask 022
CR=$(printf '\r')

[ "$#" -eq 4 ] || exit 2
root=$(CDPATH= cd -- "$1" && pwd -P)
target=$2
compiler=$3
assembler=$4
cache="$root/.build"

case "$target" in
    linux-x86_64) suffix= ;;
    macos-x86_64) suffix=.macos ;;
    macos-aarch64) suffix=.aarch64 ;;
    *) printf 'zincar: unsupported POSIX install target: %s\n' "$target" >&2; exit 2 ;;
esac

mkdir -p "$cache"
c1="$cache/zincar1$suffix"
asm="$cache/zincar-as$suffix"
copy_if_needed() {
    src=$1
    dst=$2
    src_dir=$(CDPATH= cd -- "$(dirname -- "$src")" && pwd -P)
    src_path="$src_dir/$(basename -- "$src")"
    dst_dir=$(CDPATH= cd -- "$(dirname -- "$dst")" && pwd -P)
    dst_path="$dst_dir/$(basename -- "$dst")"
    if [ "$src_path" != "$dst_path" ]; then
        cp "$src" "$dst"
    fi
    chmod 755 "$dst"
}
copy_if_needed "$compiler" "$c1"
copy_if_needed "$assembler" "$asm"
printf 'Installed to %s / %s\n' "$c1" "$asm"

select_clang() {
    clang=${CLANG:-}
    if [ -z "$clang" ]; then
        clang=$(command -v clang 2>/dev/null || command -v cc 2>/dev/null || true)
    fi
    [ -n "$clang" ] || {
        printf '%s\n' 'macOS JIT installation requires clang to build its runner' >&2
        return 1
    }
    printf '%s\n' "$clang"
}

if [ "$target" = linux-x86_64 ]; then
    sh "$root/tools/write-linux-jit-manifest.sh" "$root" "$cache" "$target"
    sh "$root/tools/install-jit-host.sh" "$root" "$cache"
elif [ "$target" = macos-x86_64 ]; then
    clang=$(select_clang)
    work=$(mktemp -d "$cache/.jit-install.XXXXXX") || exit 1
    trap 'rm -rf -- "$work"' EXIT
    trap 'exit 1' HUP INT TERM
    if ! "$clang" -arch x86_64 -O2 -Wall -Wextra -Werror \
        -o "$work/jit_runner.macos-x86_64" "$root/tools/jit_macos_intel.c"; then
        printf '%s\n' 'zincar: failed to compile tools/jit_macos_intel.c' >&2
        exit 1
    fi
    chmod 755 "$work/jit_runner.macos-x86_64"
    mv -f "$work/jit_runner.macos-x86_64" "$cache/jit_runner.macos-x86_64"
    rm -rf -- "$work"
    trap - EXIT HUP INT TERM
    trap - HUP INT TERM
    sh "$root/tools/write-macos-jit-manifest.sh" "$root" "$target"
    printf 'Installed Intel JIT runner: %s\n' "$cache/jit_runner.macos-x86_64"
else
    clang=$(select_clang)
    work=$(mktemp -d "$cache/.jit-install.XXXXXX") || exit 1
    trap 'rm -rf -- "$work"' EXIT
    trap 'exit 1' HUP INT TERM
    set -- "$c1" "compiler/jitc.zcr" "--target=macos-aarch64" "--opt" "--stack=compiler"
    while IFS= read -r module || [ -n "$module" ]; do
        module=${module%"$CR"}
        [ -n "$module" ] || continue
        set -- "$@" "--module-source=$module"
    done < "$root/compiler/jitc.modules"
    if ! (cd "$root" && "$@") > "$work/jitc.cas"; then
        printf '%s\n' 'zincar: failed to compile compiler/jitc.zcr with installed compiler' >&2
        exit 1
    fi
    if ! "$asm" "$work/jitc.cas" "--target=macos-aarch64" > "$work/jitc.macos-aarch64"; then
        printf '%s\n' 'zincar: failed to assemble installed JIT compiler' >&2
        exit 1
    fi
    if ! "$clang" -O2 -Wall -Wextra -Werror \
        -o "$work/jit_runner.macos-aarch64" "$root/tools/jit_runner.c"; then
        printf '%s\n' 'zincar: failed to compile tools/jit_runner.c for installed JIT runner' >&2
        exit 1
    fi
    chmod 755 "$work/jitc.macos-aarch64" "$work/jit_runner.macos-aarch64"
    mv -f "$work/jitc.macos-aarch64" "$cache/jitc.macos-aarch64"
    mv -f "$work/jit_runner.macos-aarch64" "$cache/jit_runner.macos-aarch64"
    rm -rf -- "$work"
    trap - EXIT HUP INT TERM
    trap - HUP INT TERM
    sh "$root/tools/write-macos-jit-manifest.sh" "$root" "$target"
    printf 'Installed JIT tools: %s / %s\n' \
        "$cache/jitc.macos-aarch64" "$cache/jit_runner.macos-aarch64"
fi

sh "$root/tools/install-native-driver.sh" "$root" "$target" "$c1" "$asm"
