#!/bin/sh
# Run existing full strict/trust suites with the current native source root.
# Independent reference oracles remain, but no historical production snapshots
# or lock are part of this private checkout.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/source"
(cd "$root"; git archive HEAD) | tar -x -C "$work/source" \
    --exclude='bootstrap/20*' --exclude=bootstrap.lock
cd "$work/source"
test ! -e bootstrap.lock
test "$(find bootstrap -maxdepth 1 -type d -name '20*' | wc -l | tr -d ' ')" = 0
test -d bootstrap/native
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Darwin:x86_64|Darwin:arm64) ;;
    *) echo 'Requires a supported native POSIX host.' >&2; exit 2 ;;
esac
python_command=${PYTHON:-python3}
if ! "$python_command" -I -B bin/zincar test -j 2 --trust --strict > "$work/trust.log" 2>&1; then
    cat "$work/trust.log"
    exit 1
fi
cat "$work/trust.log"
grep -E '^build PASS \([0-9]+ items\)$' "$work/trust.log"
grep -Fx 'NATIVE TRUST PASS: independent cold proof, exact pair, capacity, stack, frame and guard gates' "$work/trust.log"
test ! -e .build/anchor
echo 'PASS: native checkout build suite and independent live trust gates without historical production anchors'
