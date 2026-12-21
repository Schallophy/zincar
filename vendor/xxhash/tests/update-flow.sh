#!/bin/sh
# End-to-end upstream update flow check using two pinned xxHash revisions:
#   fetch (v0.8.4, v0.8.5) -> convert -> merge old baseline/patched src/new baseline
#   -> verify clean patch preservation and conflict reporting -> resolidify patch
#   -> compile/run differential check -> lock hashes -> reproduce without Git history.
# Requires network access to github.com to fetch the exact commits.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
VENDOR=$(cd "$HERE/.." && pwd)
ROOT=$(cd "$VENDOR/../.." && pwd)
ZTR=${ZTR:-"$ROOT/.build/translate/zincartr"}
ZINCAR=${ZINCAR:-"$ROOT/bin/zincar"}
CLANG=${CLANG:-/usr/bin/clang-18}
TP="$VENDOR/../tools/text-patch.sh"
URL=${XXHASH_GIT_URL:-https://github.com/Cyan4973/xxHash.git}
OLD_COMMIT=c87183a77d67f7d37e3d2d1b7eaac5e7c695e4f0   # v0.8.4
NEW_COMMIT=2ec67caeb18ec15ae60c0853174331089acddfc0   # 0.8.5 development revision (pinned)
OLD_VERSION=0.8.4
NEW_VERSION=0.8.5
TMP=$(mktemp -d "${TMPDIR:-/tmp}/xxhash-update-flow.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
fail=0
pass=0
check() { if [ "$1" -eq 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }

# 1. fetch two real upstream commits into a throwaway repository
mkdir -p "$TMP/git"
( cd "$TMP/git" && git init -q && git remote add origin "$URL" &&
  git fetch -q --depth=1 origin "$OLD_COMMIT" &&
  git fetch -q --depth=1 origin "$NEW_COMMIT" )
check $? "fetch two real xxHash commits ($OLD_VERSION, $NEW_VERSION)"
if [ "$fail" -ne 0 ]; then
    echo "update flow: fetch failed, cannot continue"
    exit 1
fi

materialize() {
    commit=$1; dir=$2
    mkdir -p "$dir/upstream"
    git -C "$TMP/git" archive "$commit" xxhash.c xxhash.h LICENSE | tar -x -C "$dir/upstream"
    cp "$VENDOR/convert.sh" "$dir/convert.sh"
    cp "$dir/upstream/LICENSE" "$dir/LICENSE"
}

materialize "$OLD_COMMIT" "$TMP/old"
materialize "$NEW_COMMIT" "$TMP/new"
check $? "materialize both upstream versions"

# 2. convert both versions with the current translator
sh "$TMP/old/convert.sh" "$TMP/base_old.zcr" "$ZTR" >"$TMP/old.log" 2>&1
check $? "convert $OLD_VERSION baseline"
sh "$TMP/new/convert.sh" "$TMP/base_new.zcr" "$ZTR" >"$TMP/new.log" 2>&1
check $? "convert $NEW_VERSION baseline"
cmp -s "$TMP/base_new.zcr" "$VENDOR/baseline/xxhash.zcr"
check $? "pinned baseline matches freshly converted $NEW_VERSION"
if cmp -s "$TMP/base_old.zcr" "$TMP/base_new.zcr"; then
    check 1 "expected the two upstream versions to differ"
else
    check 0 "the two upstream versions produce different sources"
fi

# 3. apply persistent patch to old baseline, three-way merge into new baseline
"$TP" apply "$TMP/base_old.zcr" "$VENDOR/patches/0001-upstream-provenance.patch" "$TMP/src_old.zcr"
check $? "apply persistent patch to $OLD_VERSION baseline"
"$TP" merge "$TMP/base_old.zcr" "$TMP/src_old.zcr" "$TMP/base_new.zcr" "$TMP/merged.zcr"; rc=$?
[ "$rc" -eq 0 ]; check $? "clean three-way merge preserves manual patch across versions"
grep -q '^// Upstream source: https://github.com/Cyan4973/xxHash' "$TMP/merged.zcr"
check $? "merged result keeps manual provenance lines"
cmp -s "$TMP/merged.zcr" "$VENDOR/src/xxhash.zcr"
check $? "merged result equals committed patched source"

# 4. a manual edit on a line changed by upstream must report a conflict
python3 - "$TMP/src_old.zcr" "$TMP/base_new.zcr" "$TMP/src_conflict.zcr" <<'PY'
import difflib
import re
import sys
old = open(sys.argv[1]).read().splitlines(keepends=True)
new = open(sys.argv[2]).read().splitlines(keepends=True)
# Pick a generated code line from an old-only/changed hunk so the edit is
# guaranteed to touch text changed by upstream, independent of temporary
# naming conventions in the translator.
sm = difflib.SequenceMatcher(None, old, new)
chosen = None
for tag, i1, i2, j1, j2 in sm.get_opcodes():
    if tag not in ("replace", "delete"):
        continue
    for idx in range(i1, i2):
        line = old[idx]
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        if re.match(r"^(let|var|fn|pub fn|return|if|while|for|switch|case|default|else|break|continue)\b", stripped) or "=" in stripped:
            chosen = idx
            break
    if chosen is not None:
        break
assert chosen is not None
if not old[chosen].endswith("\n"):
    old[chosen] += "\n"
old[chosen] = old[chosen].rstrip("\n") + " // manual conflict\n"
open(sys.argv[3], "w").write("".join(old))
PY
"$TP" merge "$TMP/base_old.zcr" "$TMP/src_conflict.zcr" "$TMP/base_new.zcr" "$TMP/conflict.zcr" >/dev/null 2>&1; rc=$?
grep -q '^<<<<<<<' "$TMP/conflict.zcr" && [ "$rc" -eq 1 ]
check $? "conflicting upstream change reports diff3 markers (exit 1)"

# resolve with the new source and re-solidify the persistent patch
"$TP" resolidify "$TMP/base_new.zcr" "$VENDOR/src/xxhash.zcr" "$TMP/new.patch"
check $? "resolidify patch after resolution"
"$TP" apply "$TMP/base_new.zcr" "$TMP/new.patch" "$TMP/reapplied.zcr"
cmp -s "$TMP/reapplied.zcr" "$VENDOR/src/xxhash.zcr"
check $? "resolidified patch reproduces new source"

# 5. verify merged module by compiling and differential-testing it
"$CLANG" -O2 -std=c99 -DXXH_NO_XXH3 -DXXH_NO_STREAM \
    -DXXH_FORCE_MEMORY_ACCESS=0 -DXXH_CPU_LITTLE_ENDIAN=1 -DNO_CLANG_BUILTIN \
    -I"$TMP/new/upstream" "$HERE/diff_ref.c" "$TMP/new/upstream/xxhash.c" \
    -o "$TMP/diff_ref" >"$TMP/cc.log" 2>&1
check $? "build C reference from $NEW_VERSION"
mkdir -p "$TMP/diff"
cp "$TMP/merged.zcr" "$TMP/diff/xxhash.zcr"
sed "s#@ROOT@#$ROOT#g" "$HERE/diff_zincar.zcr.in" > "$TMP/diff/diff_zincar.zcr"
"$ZINCAR" build "$TMP/diff/diff_zincar.zcr" --target=linux-x86_64 --opt --module-source "$TMP/diff/xxhash.zcr" -o "$TMP/diff/diff_zincar" >"$TMP/zc.log" 2>&1
check $? "compile merged module with current Zincar"
"$TMP/diff_ref" > "$TMP/ref.txt"; "$TMP/diff/diff_zincar" > "$TMP/zin.txt"; rc=$?
cmp -s "$TMP/ref.txt" "$TMP/zin.txt" && [ "$rc" -eq 0 ]
check $? "merged module matches C reference on 768 differential cases"

# 6. lock hashes match the new version and are reproducible outside Git history
sha_new_c=$(sha256sum "$TMP/new/upstream/xxhash.c" | cut -d' ' -f1)
sha_new_h=$(sha256sum "$TMP/new/upstream/xxhash.h" | cut -d' ' -f1)
sha_new_l=$(sha256sum "$TMP/new/upstream/LICENSE" | cut -d' ' -f1)
sha_base=$(sha256sum "$TMP/base_new.zcr" | cut -d' ' -f1)
sha_src=$(sha256sum "$VENDOR/src/xxhash.zcr" | cut -d' ' -f1)
lock="$VENDOR/vendor.lock"
grep -q "version = \"$NEW_VERSION\"" "$lock" && grep -q "commit = \"$NEW_COMMIT\"" "$lock" &&
  grep -q "xxhash.c sha256=$sha_new_c" "$lock" &&
  grep -q "xxhash.h sha256=$sha_new_h" "$lock" &&
  grep -q "LICENSE sha256=$sha_new_l" "$lock" &&
  grep -q "sha256 = \"$sha_base\"" "$lock" &&
  grep -q "sha256 = \"$sha_src\"" "$lock"
check $? "lock records new version/commit/upstream/baseline/src hashes"
sh "$HERE/check-lock.sh" > "$TMP/lock.log" 2>&1
check $? "check-lock passes for refreshed lock"

mkdir -p "$TMP/repro/upstream" "$TMP/repro/patches"
cp "$TMP/new/upstream/xxhash.c" "$TMP/new/upstream/xxhash.h" "$TMP/new/upstream/LICENSE" "$TMP/repro/upstream/"
cp "$TMP/repro/upstream/LICENSE" "$TMP/repro/LICENSE"
cp "$VENDOR/convert.sh" "$TMP/repro/convert.sh"
cp "$VENDOR/patches/0001-upstream-provenance.patch" "$TMP/repro/patches/"
if git -C "$TMP/repro" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    check 1 "repro directory unexpectedly inside Git"
else
    check 0 "repro directory is outside Git history"
fi
( cd "$TMP/repro" && sh convert.sh "$TMP/repro/base.zcr" "$ZTR" >/dev/null 2>&1 )
check $? "reproduce converted baseline without Git history"
( cd "$TMP/repro" && "$TP" apply "$TMP/repro/base.zcr" "$TMP/repro/patches/0001-upstream-provenance.patch" "$TMP/repro/src.zcr" )
check $? "reproduce patched source without Git history"
cmp -s "$TMP/repro/base.zcr" "$VENDOR/baseline/xxhash.zcr" &&
  cmp -s "$TMP/repro/src.zcr" "$VENDOR/src/xxhash.zcr"
check $? "offline reproduction is byte-identical to committed baseline/src"

echo "update flow check: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
