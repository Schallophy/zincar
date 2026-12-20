#!/bin/sh
# Build a self-contained native docs prototype with the current source checkout.
set -eu
locale=en
catalog=
case "$#" in
    0) ;;
    2)
        locale=$1
        test "$locale" != en || { echo 'English is the source locale.' >&2; exit 2; }
        catalog=$(CDPATH='' cd -- "$(dirname "$2")" && pwd -P)/$(basename "$2")
        ;;
    *) echo 'Usage: tools/build-doc.sh [LOCALE CATALOG]' >&2; exit 2 ;;
esac
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-doc.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p .build
./bin/zincar build compiler/astdump.zcr --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-ast" tools/doc-io-api.zcr --public-api-records io "$(pwd -P)/lib" > "$work/stdio.index"
./bin/zincar build tools/doc-embed.zcr -o "$work/doc-embed"
"$work/doc-embed" "$work/stdio.index" "$locale" "$catalog" \
    intro docs/quickstart.md \
    reference spec/v0.md \
    stdlib spec/stdlib.md \
    script docs/jit-run.md \
    platform spec/platform.md > "$work/doc_pages.zcr"
./bin/zincar build tools/doc.zcr --module-source "$work/doc_pages.zcr" -o "$work/zincar-doc"
mv "$work/zincar-doc" .build/zincar-doc
