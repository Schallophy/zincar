#!/bin/sh
# Zincar-owned source notation, with the exact same C translator input and output.
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
C_TARGET=${C_TARGET:-x86_64-unknown-linux-gnu}
ZINC_TARGET=${ZINC_TARGET:-linux-x86_64}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/ztr-source.XXXXXX")
trap 'rm -rf "$TMP"' EXIT INT TERM
case_src="$ROOT/translate/tests/cases/native_compound.c"

zinc_build() {
    if [ "$ZINC_TARGET" = native ]; then
        "$ZINCAR" build "$@"
    else
        "$ZINCAR" build --target="$ZINC_TARGET" "$@"
    fi
}

zinc_build "$ROOT/tools/render-source.zcr" --safe --opt --module-source "$ROOT/lib/line_reader.zcr" -o "$TMP/render"
if [ "${ZTR_HANDOFF_UBSAN:-0}" -eq 1 ]; then
    set -- -fsanitize=undefined -fno-sanitize-recover=all
else
    set --
fi
"$CLANG" -std=c99 --target="$C_TARGET" -O2 "$@" "$case_src" -o "$TMP/reference"
"$TMP/reference"
"$ZTR" "$case_src" --target "$C_TARGET" --entry main --module updates \
    --source-handoff -o "$TMP/handoff.zcr"
"$ZTR" "$case_src" --target "$C_TARGET" --entry main --module updates \
    --source-handoff -o "$TMP/replay.zcr"
cmp "$TMP/handoff.zcr" "$TMP/replay.zcr"
"$ZTR" "$case_src" --target "$C_TARGET" --entry main --module updates -o "$TMP/raw.zcr"
"$TMP/render" --portable < "$TMP/handoff.zcr" > "$TMP/updates.zcr"
cmp "$TMP/raw.zcr" "$TMP/updates.zcr"
cp "$TMP/updates.zcr" "$TMP/portable.zcr"
"$TMP/render" < "$TMP/handoff.zcr" > "$TMP/modern.zcr"
ZTR="$ZTR" ZINC_SOURCE_RENDERER="$TMP/render" sh "$ROOT/translate/materialize.sh" \
    "$TMP/pipeline.zcr" "$case_src" --target "$C_TARGET" --entry main --module updates
cmp "$TMP/modern.zcr" "$TMP/pipeline.zcr"
"$TMP/render" --bare < "$TMP/handoff.zcr" > "$TMP/bare.zcr"
ZTR="$ZTR" ZINC_SOURCE_RENDERER="$TMP/render" ZINC_SOURCE_STYLE=bare sh "$ROOT/translate/materialize.sh" \
    "$TMP/pipeline-bare.zcr" "$case_src" --target "$C_TARGET" --entry main --module updates
cmp "$TMP/bare.zcr" "$TMP/pipeline-bare.zcr"
sed -E 's/^([[:space:]]*x [+*/-]= [^;]+)$/\1;/' "$TMP/bare.zcr" > "$TMP/reconstituted.zcr"
cmp "$TMP/modern.zcr" "$TMP/reconstituted.zcr"
grep -Eq '^ +x \+= [^;]+$' "$TMP/bare.zcr"
if grep -Eq '^ +x (\+|-|\*|/)= .*;' "$TMP/bare.zcr"; then
    echo 'bare renderer retained a line-final semicolon' >&2
    exit 1
fi
printf '// zincar-source-v1: update-i64\r\nx = (x + 1);\r\n' | "$TMP/render" --bare > "$TMP/crlf"
printf 'x += 1\r\n' > "$TMP/crlf.expected"
cmp "$TMP/crlf.expected" "$TMP/crlf"
printf '// zincar-source-v1: update-i64\nx = (x + 1);' | "$TMP/render" --bare > "$TMP/eof"
printf 'x += 1;' > "$TMP/eof.expected"
cmp "$TMP/eof.expected" "$TMP/eof"
printf 'already here\n' > "$TMP/untouched.zcr"
if ZTR="$ZTR" ZINC_SOURCE_RENDERER="$TMP/render" sh "$ROOT/translate/materialize.sh" \
    "$TMP/untouched.zcr" "$case_src" --target "$C_TARGET" --entry missing; then
    echo 'invalid source entry unexpectedly materialized' >&2
    exit 1
fi
grep -Fxq 'already here' "$TMP/untouched.zcr"
[ "$(grep -Fc '// zincar-source-v1: update-i64' "$TMP/handoff.zcr")" -eq 4 ]
[ "$(grep -Fc 'x += ' "$TMP/modern.zcr")" -eq 1 ]
grep -Fq 'x -= ' "$TMP/modern.zcr"
grep -Fq 'x *= ' "$TMP/modern.zcr"
grep -Fq 'x /= ' "$TMP/modern.zcr"
if grep -Eq '(narrow|wrapping|indexed).* \+=' "$TMP/modern.zcr" ||
   grep -Fq '// zincar-source-v1: update-i64' "$TMP/modern.zcr"; then
    echo 'unsupported syntax or unconsumed metadata in modern source' >&2
    exit 1
fi

cat > "$TMP/root.zcr" <<'Z'
use updates
fn main() i64 { unsafe { return updates::main(); } }
Z
for source in "$TMP/portable.zcr" "$TMP/modern.zcr" "$TMP/bare.zcr"; do
    cp "$source" "$TMP/updates.zcr"
    rm -f "$TMP/result" "$TMP/result-opt"
    zinc_build "$TMP/root.zcr" --safe --module-source "$TMP/updates.zcr" -o "$TMP/result"
    "$TMP/result"
    zinc_build "$TMP/root.zcr" --safe --opt --module-source "$TMP/updates.zcr" -o "$TMP/result-opt"
    "$TMP/result-opt"
done
if printf '    // zincar-source-v1: update-i64\n    x = (y + 1);\n' | "$TMP/render" > "$TMP/stale" 2> "$TMP/error"; then
    echo 'stale metadata accepted' >&2
    exit 1
fi
[ ! -s "$TMP/stale" ]
if printf '    // zincar-source-v1: update-i64\n    x = (x + 1) * (2);\n' | "$TMP/render" > "$TMP/stale-shape" 2> "$TMP/error"; then
    echo 'inconsistent outer statement accepted' >&2
    exit 1
fi
[ ! -s "$TMP/stale-shape" ]
grep -Fq 'inconsistent update body' "$TMP/error"
for stale in 'x = (x - 1 + 2);' 'x = (x * 1 + 2);' 'x = (x +  );'; do
    for mode in --portable --bare; do
        if printf '// zincar-source-v1: update-i64\n%s\n' "$stale" |
             "$TMP/render" "$mode" > "$TMP/stale-binding" 2> "$TMP/error"; then
            echo 'ungrouped or missing operand accepted' >&2
            exit 1
        fi
        [ ! -s "$TMP/stale-binding" ]
        grep -Fq 'inconsistent update body' "$TMP/error"
    done
done
printf '// zincar-source-v1: update-i64\nx = (x - (1 + 2));\n' |
    "$TMP/render" --bare > "$TMP/grouped"
printf 'x -= (1 + 2)\n' > "$TMP/grouped.expected"
cmp "$TMP/grouped.expected" "$TMP/grouped"
if printf '// zincar-source-v1: update-i64' | "$TMP/render" > "$TMP/truncated" 2> "$TMP/error"; then
    echo 'truncated metadata accepted' >&2
    exit 1
fi
[ ! -s "$TMP/truncated" ]
grep -Fq 'missing update body' "$TMP/error"
printf '// zincar-source-v2: update-i64\nunchanged\r\nlast' > "$TMP/unknown"
"$TMP/render" < "$TMP/unknown" > "$TMP/unchanged"
cmp "$TMP/unknown" "$TMP/unchanged"
echo 'source handoff PASS: one translator, all three notations, signed/converted/side-effecting cases'
