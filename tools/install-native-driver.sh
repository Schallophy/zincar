#!/bin/sh
# Build and publish the standalone native driver when Clang is available.
# Usage: sh tools/install-native-driver.sh ROOT TARGET COMPILER ASSEMBLER
set -eu
export LC_ALL=C
umask 022

[ "$#" -eq 4 ] || exit 2
root=$(CDPATH= cd -- "$1" && pwd -P)
target=$2
c1=$3
asm=$4
cache="$root/.build"

case "$target" in
    linux-x86_64) emit_flag=--emit=elf-asm ;;
    macos-x86_64) emit_flag=--emit=macho-intel-asm ;;
    macos-aarch64) emit_flag=--emit=asm ;;
    *) exit 0 ;;
esac

clang=${CLANG:-}
if [ -z "$clang" ]; then
    clang=$(command -v clang 2>/dev/null || true)
fi
if [ -z "$clang" ]; then
    printf '%s\n' 'Standalone native driver skipped: clang not found in PATH'
    exit 0
fi

mkdir -p "$cache"
work=$(mktemp -d "$cache/.native-install.XXXXXX") || exit 1
lock_dir=
cleanup() {
    if [ -n "$lock_dir" ]; then rmdir "$lock_dir" 2>/dev/null || :; lock_dir=; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

asm_file="$work/native-driver.s"
bin_file="$work/zincar-native"
err_file="$work/emit.err"
set -- "$c1" "$root/tools/native_driver_cabi.zcr" "--target=$target" "$emit_flag" --c-abi \
    "--source-cwd=$root" "--stdlib-root=$root/lib" \
    --module-source=tools/native_driver_core.zcr \
    --module-source=tools/native_cli_policy.zcr \
    --module-source=compiler/stack_model.zcr \
    --module-source=compiler/stack.zcr \
    --module-source=compiler/as_arm64.zcr \
    --module-source=compiler/as_span.zcr \
    --module-source=compiler/as_symbol_sizes.zcr \
    --module-source=compiler/as_branch.zcr
if ! "$@" > "$asm_file" 2> "$err_file"; then
    cat "$err_file" >&2
    last=$(tail -n 1 "$err_file" 2>/dev/null || true)
    printf 'zincar: standalone native driver C-ABI emission failed: %s\n' "${last:-unknown error}" >&2
    exit 1
fi
set -- "$clang" -O2
if [ "$target" = linux-x86_64 ]; then
    set -- "$@" -static -Wl,-z,noexecstack
fi
set -- "$@" "$root/tools/native_driver_host.c" "$asm_file" -o "$bin_file"
if ! "$@" > /dev/null 2> "$err_file"; then
    cat "$err_file" >&2
    last=$(tail -n 1 "$err_file" 2>/dev/null || true)
    printf 'zincar: standalone native driver link failed: %s\n' "${last:-unknown error}" >&2
    exit 1
fi
chmod 755 "$bin_file"
lock_dir="$cache/.native-install.lock.d"
attempt=0
while ! mkdir "$lock_dir" 2>/dev/null; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 600 ]; then
        lock_dir=
        printf '%s\n' 'zincar: timed out waiting for native driver publication lock' >&2
        exit 1
    fi
    sleep 0.05 2>/dev/null || sleep 1
done
mv -f -- "$bin_file" "$cache/zincar-native"
sh "$root/tools/write-native-driver-manifest.sh" "$root" "$cache" "$target"
rmdir "$lock_dir" 2>/dev/null || :
lock_dir=
printf 'Installed standalone native driver: %s\n' "$cache/zincar-native"
