#!/bin/sh
# Build a self-contained native docs prototype with the current source checkout.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-doc.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p .build
./bin/zincar build compiler/astdump.zcr --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-ast" tools/doc-io-api.zcr --public-api io "$(pwd -P)/lib" > "$work/stdio.md"
./bin/zincar build tools/doc-embed.zcr -o "$work/doc-embed"
"$work/doc-embed" \
    intro docs/quickstart.md \
    reference spec/v0.md \
    stdlib spec/stdlib.md \
    std.io "$work/stdio.md" \
    script docs/jit-run.md \
    platform spec/platform.md > "$work/doc_pages.zcr"
./bin/zincar build tools/doc.zcr --module-source "$work/doc_pages.zcr" -o "$work/zincar-doc"
mv "$work/zincar-doc" .build/zincar-doc
