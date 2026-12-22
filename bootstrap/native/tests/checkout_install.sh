#!/bin/sh
# Exercise the existing installed CLI/JIT/core contracts with no historical
# production snapshots, lock, seed executable or legacy source bridge.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/source"
(cd "$root"; git archive HEAD) | tar -x -C "$work/source" \
    --exclude='bootstrap/20*' --exclude=bootstrap.lock \
    --exclude=seed --exclude=zincarc
cd "$work/source"
test ! -e bootstrap.lock && test ! -e seed && test ! -e zincarc
# Independent test oracles still read this frozen capacity table; do not
# restore any executable seed sources or historical production snapshots.
mkdir seed
git -C "$root" show HEAD:seed/limits.zcr > seed/limits.zcr
test "$(find seed -type f | wc -l | tr -d ' ')" = 1
test -d bootstrap/native
test "$(find bootstrap -maxdepth 1 -type d -name '20*' | wc -l | tr -d ' ')" = 0
python_command=${PYTHON:-python3}
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) "$python_command" -I -B tests/jit_linux.py ;;
    Darwin:arm64) "$python_command" -I -B tests/jit.py --with-core ;;
    Darwin:x86_64) "$python_command" -I -B tests/jit_macos_intel.py ;;
    MINGW*:x86_64|MSYS*:x86_64|CYGWIN*:x86_64)
        ZINCAR_TEST_COFF=1 "$python_command" -I -B tests/windows_install.py ;;
    *) echo 'Requires a native source bootstrap host.' >&2; exit 2 ;;
esac
echo 'PASS: installed CLI/JIT acceptance without historical production anchors'
