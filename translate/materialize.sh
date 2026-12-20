#!/bin/sh
# Couple stable translated source to the Zincar-owned output policy.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINC_SOURCE_RENDERER=${ZINC_SOURCE_RENDERER:-"$ROOT/.build/translate/render-source"}
if [ "$#" -lt 2 ]; then
    echo 'usage: materialize.sh OUTPUT.zcr INPUT.c [translator options]' >&2
    exit 2
fi
output=$1
shift
case "$output" in
    /*) ;;
    *) output=$PWD/$output ;;
esac
for arg; do
    case "$arg" in
        -o|-o*|--source-handoff|--version|--help|-h|--list-features)
            echo "materialize.sh: option not allowed here: $arg" >&2
            exit 2
            ;;
    esac
done
if [ -d "$output" ]; then
    echo 'materialize.sh: output names a directory' >&2
    exit 2
fi
temp=$(mktemp -d "$(dirname "$output")/.ztr-source.XXXXXX")
trap 'rm -rf "$temp"' EXIT INT TERM
"$ZTR" "$@" --source-handoff -o "$temp/input"
case "${ZINC_SOURCE_STYLE:-compound}" in
    compound) "$ZINC_SOURCE_RENDERER" < "$temp/input" > "$temp/output" ;;
    portable) "$ZINC_SOURCE_RENDERER" --portable < "$temp/input" > "$temp/output" ;;
    bare) "$ZINC_SOURCE_RENDERER" --bare < "$temp/input" > "$temp/output" ;;
    *) echo "materialize.sh: unknown ZINC_SOURCE_STYLE: $ZINC_SOURCE_STYLE" >&2; exit 2 ;;
esac
mv -f "$temp/output" "$output"
