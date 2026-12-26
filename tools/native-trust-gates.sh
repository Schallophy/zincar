#!/bin/sh
# Independent source-root trust checks for the current checkout test tools.
# The existing native suites are independent test oracles, not stages of the
# source-only compiler build.
set -eu
export LC_ALL=C
[ "$#" -ge 3 ] && [ "$#" -le 4 ] || {
    echo 'Usage: sh tools/native-trust-gates.sh HOST COMPILER ASSEMBLER' >&2
    exit 2
}
target=$1
compiler=$2
assembler=$3
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"
case "$(uname -s):$(uname -m):$target" in
    Linux:x86_64:linux-x86_64|Darwin:x86_64:macos-x86_64|Darwin:arm64:macos-aarch64) ;;
    *) echo 'Native trust checks require the matching host.' >&2; exit 2 ;;
esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
pair="$work/verified"
sh tools/bootstrap.sh --toolchain "$pair"
test -s "$pair/zincar1" && test -s "$pair/zincar-as"
cmp "$compiler" "$pair/zincar1"
cmp "$assembler" "$pair/zincar-as"
echo 'NATIVE TRUST: independent source-root compiler and assembler match prepared current tools'

sh tools/capacity-gate.sh "$target" "$pair/zincar1" "$pair/zincar-as"
sh tools/stack-gate.sh "$target" "$pair/zincar1" "$pair/zincar-as"
sh tools/frame-gate.sh "$target" "$pair/zincar1" "$pair/zincar-as"
sh tools/guard-gate.sh "$target" "$pair/zincar1" "$pair/zincar-as"
echo 'NATIVE TRUST PASS: independent cold proof, exact pair, capacity, stack, frame and guard gates'
