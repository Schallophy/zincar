#!/bin/sh
# Transitional POSIX checkout-tool proof: no historical seed source or anchors.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
cleanup() {
    rc=$?
    if [ "$rc" != 0 ]; then
        for log in "$work/warm.log" "$work/refreshed.log" "$work/recovered.log"; do
            if [ -f "$log" ]; then cat "$log" >&2; fi
        done
    fi
    rm -rf -- "$work"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) target=linux-x86_64; suffix= ;;
    Darwin:arm64) target=macos-aarch64; suffix=.aarch64 ;;
    Darwin:x86_64) target=macos-x86_64; suffix=.macos ;;
    *) echo 'Requires a native POSIX bootstrap host.' >&2; exit 2 ;;
esac
mkdir "$work/source"
(cd "$root"; git archive HEAD) | tar -x -C "$work/source" \
    --exclude='bootstrap/20*' --exclude=bootstrap.lock \
    --exclude=seed --exclude=cc --exclude=asm0 --exclude=zincarc
cd "$work/source"
test ! -e bootstrap.lock && test ! -e seed && test ! -e cc && test ! -e asm0 && test ! -e zincarc
test -d bootstrap/native
test "$(find bootstrap -maxdepth 1 -type d -name '20*' | wc -l | tr -d ' ')" = 0
# Batch hashing must preserve exact digest order and argument boundaries.
cp examples/fib.zcr 'examples/manifest space.zcr'
sh tools/bootstrap.sh --manifest-only > "$work/batch.manifest"
cut -c 67- "$work/batch.manifest" > "$work/manifest-paths"
while IFS= read -r file; do
    case "$target" in
        linux-*) sha256sum "$file" ;;
        *) shasum -a 256 "$file" ;;
    esac
done < "$work/manifest-paths" > "$work/serial.manifest"
cmp "$work/batch.manifest" "$work/serial.manifest"
sh tools/bootstrap.sh --verify-sources "$work/batch.manifest"
grep -F '  examples/manifest space.zcr' "$work/batch.manifest"
rm 'examples/manifest space.zcr'
if sh tools/bootstrap.sh --verify-sources "$work/batch.manifest"; then
    echo 'Manifest accepted a removed input.' >&2
    exit 1
fi
echo 'PASS: batch source hashes match serial digests and exact inventory'
python_command=${PYTHON:-python3}
# Cold builds initiated from an unrelated project must resolve tool
# sources relative to the checkout, while compiling the caller's file.
mkdir "$work/project"
printf '%s\n' 'fn main() i64 { return 42; }' > "$work/project/main.zcr"
started=$(date +%s)
(cd "$work/project"; "$python_command" -I -B "$work/source/bin/zincar" build main.zcr --raw -o probe)
printf 'Checkout cold build: %ss\n' "$(( $(date +%s) - started ))"
rc=0; "$work/project/probe" || rc=$?
test "$rc" = 42
"$python_command" -I -B bin/zincar test -j 2 math
test ! -e .build/anchor
test -z "$(find .build -name 'seed1*' -o -name 'seed-as*')"
grep -F 'native-source:' ".build/zincar1$suffix.origin"
grep -F 'native-source:' ".build/zincar1.base$suffix.origin"
grep -F 'native-source:' ".build/zincar-as$suffix.origin"
.build/zincar1$suffix examples/fib.zcr --target="$target" > "$work/fib.cas"
.build/zincar-as$suffix "$work/fib.cas" --target="$target" > "$work/fib"
chmod 755 "$work/fib"
rc=0; "$work/fib" || rc=$?
test "$rc" = 55
# Warm ordinary builds use the content-checked current checkout cache.
cp ".build/native-checkout.$target.sha256" "$work/receipt"
"$python_command" -I -B bin/zincar build examples/fib.zcr --raw -o "$work/warm" > "$work/warm.log" 2>&1
cmp "$work/receipt" ".build/native-checkout.$target.sha256"
if grep -F 'Zincar native bootstrap' "$work/warm.log"; then
    echo 'Warm build unexpectedly performed a cold bootstrap.' >&2
    exit 1
fi
rc=0; "$work/warm" || rc=$?
test "$rc" = 55
# A warm checkout build must not discover a shell, interpreter or tool
# through the caller's PATH. Use an absolute interpreter solely for the launcher.
python_absolute=$(command -v "$python_command")
mkdir "$work/no-path"
PATH="$work/no-path" PY= "$python_absolute" -I -B bin/zincar build examples/fib.zcr --raw -o "$work/warm-no-path" > "$work/warm.log" 2>&1
cmp "$work/receipt" ".build/native-checkout.$target.sha256"
cmp "$work/warm" "$work/warm-no-path"
if grep -F 'Zincar native bootstrap' "$work/warm.log"; then
    echo 'Warm build without PATH unexpectedly performed a cold bootstrap.' >&2
    exit 1
fi
# Ordinary compiler edits require new current tools, but the intact
# previous receipt may seed a fully checked development-only fixed point.
printf '\n' >> compiler/lex.zcr
if sh tools/checkout-bootstrap-cache.sh check; then
    echo 'Changed compiler source was accepted by the old receipt.' >&2
    exit 1
fi
mkdir "$work/existing-output"
printf 'preserve\n' > "$work/existing-output/sentinel"
if sh tools/checkout-bootstrap-cache.sh refresh "$work/existing-output"; then
    echo 'Refresh unexpectedly replaced an existing output directory.' >&2
    exit 1
fi
test "$(cat "$work/existing-output/sentinel")" = preserve
test "$(find "$work/existing-output" -type f | wc -l | tr -d ' ')" = 1
started=$(date +%s)
"$python_command" -I -B bin/zincar build examples/fib.zcr --raw -o "$work/refreshed" > "$work/refreshed.log" 2>&1
printf 'Checkout verified refresh: %ss\n' "$(( $(date +%s) - started ))"
grep -F 'Native checkout: verified predecessor rebuilt current three-generation fixed points.' "$work/refreshed.log"
if grep -F 'Zincar native bootstrap' "$work/refreshed.log"; then
    echo 'Ordinary source edit unexpectedly replayed the cold root.' >&2
    exit 1
fi
sh tools/checkout-bootstrap-cache.sh check
cmp "$work/warm" "$work/refreshed"
rc=0; "$work/refreshed" || rc=$?
test "$rc" = 55
grep -F 'native-predecessor:' ".build/zincar1$suffix.origin"
# Changes to the source-root recipe can never use the cached precursor.
cp -p tools/bootstrap.sh "$work/bootstrap-original"
printf '\n' >> tools/bootstrap.sh
if sh tools/checkout-bootstrap-cache.sh refresh "$work/blocked-root"; then
    echo 'Refresh accepted a changed bootstrap root.' >&2
    exit 1
fi
test ! -e "$work/blocked-root"
cp -p "$work/bootstrap-original" tools/bootstrap.sh
sh tools/checkout-bootstrap-cache.sh check
# A stale-source receipt alone cannot authenticate modified previous bytes.
cp -p ".build/test/zincar1" "$work/previous-original"
printf 'invalidated' >> ".build/test/zincar1"
cp -p compiler/lex.zcr "$work/lex-current"
printf '\n' >> compiler/lex.zcr
if sh tools/checkout-bootstrap-cache.sh refresh "$work/blocked-tool"; then
    echo 'Refresh accepted an altered predecessor binary.' >&2
    exit 1
fi
test ! -e "$work/blocked-tool"
cp -p "$work/previous-original" ".build/test/zincar1"
# Restore the exact previous source bytes without an extra cold replay.
cp -p "$work/lex-current" compiler/lex.zcr
sh tools/checkout-bootstrap-cache.sh check
echo 'PASS: ordinary source refresh, exact receipt, and root/tool rejection'
# Source contents and exact membership are both cache inputs.
cp -p examples/fib.zcr "$work/source-copy"
printf '\n' >> examples/fib.zcr
touch -r "$work/source-copy" examples/fib.zcr
if sh tools/checkout-bootstrap-cache.sh check; then
    echo 'Invalidated cache unexpectedly accepted.' >&2
    exit 1
fi
cp -p "$work/source-copy" examples/fib.zcr
cp examples/fib.zcr examples/checkout-cache-probe.zcr
if sh tools/checkout-bootstrap-cache.sh check; then
    echo 'Invalidated cache unexpectedly accepted.' >&2
    exit 1
fi
rm examples/checkout-cache-probe.zcr
sh tools/checkout-bootstrap-cache.sh check
# An altered cached compiler must not be executed; the normal path rebuilds.
printf 'invalidated' >> ".build/zincar1$suffix"
if sh tools/checkout-bootstrap-cache.sh check; then
    echo 'Invalidated cache unexpectedly accepted.' >&2
    exit 1
fi
"$python_command" -I -B bin/zincar build examples/fib.zcr --raw -o "$work/recovered" > "$work/recovered.log" 2>&1
grep -F 'Zincar native bootstrap' "$work/recovered.log"
sh tools/checkout-bootstrap-cache.sh check
cmp "$work/warm" "$work/recovered"
rc=0; "$work/recovered" || rc=$?
test "$rc" = 55
test ! -e .build/anchor
test -z "$(find .build -name 'seed1*' -o -name 'seed-as*')"
echo 'PASS: automatic checkout build, warm reuse and recovery without historical anchors'
