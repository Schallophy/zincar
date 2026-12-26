#!/bin/sh
# Exercise the installed CLI contracts with no historical production
# snapshots, lock, seed executable or legacy source bridge.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/source"
(cd "$root"; git archive HEAD) | tar -x -C "$work/source" \
    --exclude='bootstrap/20*' --exclude=bootstrap.lock \
    --exclude=seed
cd "$work/source"
test ! -e bootstrap.lock && test ! -e seed
test -d bootstrap/native
test "$(find bootstrap -maxdepth 1 -type d -name '20*' | wc -l | tr -d ' ')" = 0
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Darwin:arm64|Darwin:x86_64)
        sh tools/bootstrap.sh --install
        ./bin/zincar build examples/hello-checked.zcr -o "$work/hello"
        "$work/hello"
        ./bin/zincar run examples/hello.zcr > "$work/hello.out"
        grep -F 'hello, zincar' "$work/hello.out" >/dev/null
        ./bin/zincar test -j 2 math
        ;;
    *) echo 'Requires a native source bootstrap host.' >&2; exit 2 ;;
esac
echo 'PASS: installed CLI acceptance without historical production anchors'
