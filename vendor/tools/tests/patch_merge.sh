#!/bin/sh
# Tests for vendor/tools/text-patch.sh. Runs outside any Git repository.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TP="$ROOT/tools/text-patch.sh"
TMP=$(mktemp -d "${TMPDIR:-/tmp}/ztr-patch-tests.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT INT TERM
pass=0; fail=0
check() { if [ "$1" -eq 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }

printf 'alpha\none\ntwo\nkeep\nomega\nend\n' > "$TMP/A"
printf 'alpha\none\nTWO_manual\nkeep\nomega\nend\n' > "$TMP/B"
# capture A -> B
"$TP" capture "$TMP/A" "$TMP/B" "$TMP/p1.patch"; check $? "capture patch"
[ -s "$TMP/p1.patch" ]; check $? "captured patch is non-empty"
# replay patch onto A
"$TP" apply "$TMP/A" "$TMP/p1.patch" "$TMP/replay"; rc=$?
cmp -s "$TMP/replay" "$TMP/B"; c=$?
[ "$rc" -eq 0 ] && [ "$c" -eq 0 ]; check $? "replay captured patch"

# upstream update with disjoint change C1: changes omega line
printf 'alpha\none\ntwo\nkeep\nOMEGA_upstream\nend\n' > "$TMP/C1"
"$TP" merge "$TMP/A" "$TMP/B" "$TMP/C1" "$TMP/D1"; rc=$?
grep -q 'TWO_manual' "$TMP/D1" && grep -q 'OMEGA_upstream' "$TMP/D1" && [ "$rc" -eq 0 ]; check $? "clean upstream update preserves manual edit"

# upstream update touching same line: conflict
printf 'alpha\none\nTWO_upstream\nkeep\nomega\nend\n' > "$TMP/C2"
"$TP" merge "$TMP/A" "$TMP/B" "$TMP/C2" "$TMP/D2"; rc=$?
grep -q '<<<<<<<' "$TMP/D2" && [ "$rc" -eq 1 ]; check $? "conflicting upstream update reports conflict markers"

# resolve conflict manually, then re-solidify patch against new baseline C2
printf 'alpha\none\nTWO_resolved\nkeep\nomega\nend\n' > "$TMP/D2_resolved"
"$TP" resolidify "$TMP/C2" "$TMP/D2_resolved" "$TMP/p2.patch"; check $? "resolidify patch after resolution"
"$TP" apply "$TMP/C2" "$TMP/p2.patch" "$TMP/replay2"; rc=$?
cmp -s "$TMP/replay2" "$TMP/D2_resolved"; c=$?
[ "$rc" -eq 0 ] && [ "$c" -eq 0 ]; check $? "apply resolidified patch to new baseline"

# identical baseline/modified yields empty patch and copy
"$TP" capture "$TMP/A" "$TMP/A" "$TMP/empty.patch"; check $? "capture identical files"
[ ! -s "$TMP/empty.patch" ]; check $? "identical capture is empty"
"$TP" apply "$TMP/A" "$TMP/empty.patch" "$TMP/same"; rc=$?
cmp -s "$TMP/same" "$TMP/A" && [ "$rc" -eq 0 ]; check $? "apply empty patch"

# patch mismatch must fail loudly
"$TP" apply "$TMP/C2" "$TMP/p1.patch" "$TMP/nope" >/dev/null 2>&1
[ "$?" -eq 2 ] && [ ! -e "$TMP/nope" ]; check $? "patch mismatch fails without output"

# Missing patch is an error, not an empty patch; do not overwrite a result.
printf 'preserve\n' > "$TMP/prior"
"$TP" apply "$TMP/A" "$TMP/absent.patch" "$TMP/prior" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && [ "$(cat "$TMP/prior")" = preserve ]; check $? "missing patch preserves existing output"

echo "patch/merge tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
