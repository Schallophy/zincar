#!/bin/sh
# Build and optionally install the standalone native offline documentation tool.
set -eu
usage() {
    echo 'Usage: tools/build-doc.sh [--install-dir DIR] [LOCALE CATALOG]'
}
if test "${1-}" = --help; then usage; exit 0; fi
install_dir=
if test "${1-}" = --install-dir; then
    if test "$#" -lt 2 || test -z "$2"; then usage >&2; exit 2; fi
    if ! test -d "$2"; then
        echo "Install directory does not exist: $2" >&2
        exit 2
    fi
    install_dir=$(CDPATH= cd -- "$2" && pwd -P)
    shift 2
fi
locale=en
catalog=
case "$#" in
    0) ;;
    2)
        locale=$1
        test "$locale" != en || { echo 'English is the source locale.' >&2; exit 2; }
        catalog=$(CDPATH='' cd -- "$(dirname "$2")" && pwd -P)/$(basename "$2")
        ;;
    *) usage >&2; exit 2 ;;
esac
cd "$(dirname "$0")/.."
mkdir -p .build
if test -z "$install_dir"; then install_dir=$(pwd -P)/.build; fi
if test -d "$install_dir/zincar-doc"; then
    echo "Cannot replace a directory with zincar-doc: $install_dir/zincar-doc" >&2
    exit 2
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-doc.XXXXXX")
staged=
cleanup() {
    rm -rf "$work"
    if test -n "$staged"; then rm -f "$staged"; fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
./bin/zincar build compiler/astdump.zcr --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-ast" tools/doc-io-api.zcr --public-api-records io "$(pwd -P)/lib" > "$work/stdio.index"
./bin/zincar build tools/doc-embed.zcr -o "$work/doc-embed"
"$work/doc-embed" "$work/stdio.index" "$locale" "$catalog" \
    intro docs/quickstart.md \
    reference spec/v0.md \
    stdlib spec/stdlib.md \
    script docs/jit-run.md \
    platform spec/platform.md > "$work/doc_pages.zcr"
./bin/zincar build tools/doc.zcr --module-source tools/doc_cli.zcr --module-source "$work/doc_pages.zcr" -o "$work/zincar-doc"
./bin/zincar build tools/doc-publish.zcr -o "$work/doc-publish"
# Publish by rename on the destination filesystem. A failed build or copy
# does not replace the previous executable.
staged=$(mktemp "$install_dir/.zincar-doc.XXXXXX")
cp "$work/zincar-doc" "$staged"
chmod 755 "$staged"
"$work/doc-publish" "$staged" "$install_dir/zincar-doc"
staged=
