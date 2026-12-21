#!/bin/sh
# Select the canonical topic inputs for either native packaging path.
set -eu
if test "$#" -ne 5; then
    echo 'Usage: tools/doc-catalog.sh AST EMBED LOCALE CATALOG STAGING_DIR' >&2
    exit 2
fi
ast=$1
embed=$2
locale=$3
catalog=$4
stage=$5
lib=$(pwd -P)/lib

# The compiler registry owns identity, ordering and paths. Use the real
# standard module selection form, then resolve the actual path in the AST tool.
"$ast" --std-registry > "$stage/stdlib.tsv"
test -s "$stage/stdlib.tsv"
set --
while IFS="$(printf '\t')" read -r id atom source; do
    case "$id" in ''|*[!0-9]*) exit 2 ;; esac
    case "$atom" in ''|*[!a-z0-9_]*) exit 2 ;; esac
    test -n "$source"
    printf 'use std.%s\n\nfn main() i64 { return 0; }\n' "$atom" > "$stage/api-probe.zcr"
    "$ast" "$stage/api-probe.zcr" --public-api-records "$atom" "$lib" > "$stage/std-$atom.index"
    set -- "$@" --api "std.$atom" "$stage/std-$atom.index"
done < "$stage/stdlib.tsv"

# Guides are authored separately and don't participate in API enumeration.
"$embed" "$locale" "$catalog" "$@" \
    --page intro docs/quickstart.md --page reference spec/v0.md --page stdlib spec/stdlib.md \
    --page script docs/jit-run.md --page platform spec/platform.md --page time-guide spec/time.md
