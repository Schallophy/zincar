#!/bin/sh
# Install a verified Linux AArch64 cross-built tool package on native AArch64.
# Usage: sh tools/install-linux-aarch64.sh --install-cross PACKAGE
set -eu
export LC_ALL=C
umask 022

[ "$#" -eq 2 ] && [ "$1" = --install-cross ] || {
    printf '%s\n' 'Usage: sh tools/install-linux-aarch64.sh --install-cross PACKAGE' >&2
    exit 2
}
case "$(uname -s):$(uname -m)" in
    Linux:aarch64) ;;
    *)
        printf '%s\n' 'zincar: cross-package installation requires native Linux AArch64' >&2
        exit 1
        ;;
esac

script_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
root=$script_root
package=$(CDPATH= cd -- "$2" 2>/dev/null && pwd -P) || {
    printf 'zincar: missing cross package: %s\n' "$2" >&2
    exit 1
}

cache="$root/.build"
if [ -e "$cache" ] || [ -L "$cache" ]; then
    printf '%s\n' 'zincar: cross-package installation needs a fresh checkout without .build' >&2
    exit 1
fi

work=$(mktemp -d "$root/.arm-cross-install.XXXXXX") || exit 1
trap 'rm -rf -- "$work"' EXIT HUP INT TERM
staged="$work/products"
mkdir "$staged"

for name in zincar1 zincar-as mkexe jit-linux-tools.json; do
    [ -f "$package/$name" ] && [ ! -L "$package/$name" ] || {
        printf 'zincar: cross package is missing regular file: %s\n' "$name" >&2
        exit 1
    }
    cp "$package/$name" "$staged/$name"
done
chmod 755 "$staged/zincar1" "$staged/zincar-as" "$staged/mkexe"
chmod 644 "$staged/jit-linux-tools.json"

sh "$root/tools/install-jit-host.sh" "$root" "$staged" >&2
[ -x "$staged/jit_linux_host" ] && [ -f "$staged/jit_linux_host.sha256" ] || {
    printf '%s\n' 'zincar: failed to build the Linux AArch64 source-JIT host' >&2
    exit 1
}

if ! sh "$root/tools/jit-status.sh" "$root" "$staged" linux-aarch64 >/dev/null; then
    printf '%s\n' 'zincar: cross-package source or tool fingerprint mismatch' >&2
    exit 1
fi
for tool in zincar1 zincar-as mkexe; do
    if ! "$staged/jit_linux_host" --check-elf linux-aarch64 "$staged/$tool"; then
        printf 'zincar: cross package contains an invalid ELF tool: %s\n' "$tool" >&2
        exit 1
    fi
done

if [ -e "$cache" ] || [ -L "$cache" ]; then
    printf '%s\n' 'zincar: cross-package installation destination appeared concurrently' >&2
    exit 1
fi
chmod 755 "$staged"
mv "$staged" "$cache"
trap - EXIT HUP INT TERM
rm -rf -- "$work"
printf 'Installed verified Linux AArch64 cross package: %s\n' "$cache"
