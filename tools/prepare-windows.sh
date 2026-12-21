#!/bin/sh
# From the repository root, create a disposable native Windows test kit.
# No checked-in compiler binaries: bin/zincar bootstraps from source on POSIX.
set -eu
if [ "$#" != 1 ] || [ ! -f compiler/main.zcr ]; then
    echo "usage (repository root): sh tools/prepare-windows.sh <new-directory>" >&2
    exit 2
fi
dst=$1
mkdir "$dst"
mkdir "$dst/bin" "$dst/tests"
cp -R compiler rt lib examples "$dst/"
cp README.md "$dst/"
cp tests/windows_probe.zcr tests/windows_dir.zcr "$dst/tests/"
mkdir "$dst/tests/fixtures"
cp tests/fixtures/large-pe.s "$dst/tests/fixtures/"
# Command Prompt expects CRLF. Preserve all compiler and fixture bytes.
for batch in bin/zincar.cmd tests/windows-native.cmd; do
    awk '{ sub(/\r$/, ""); printf "%s\r\n", $0 }' "$batch" >"$dst/$batch"
done
# Keep fresh-checkout packaging independent of the optional host JIT.
# Build the same Zincar checker as a disposable host executable once.
checker_dir=$(mktemp -d "${TMPDIR:-/tmp}/zincar-pecheck.XXXXXX")
checker=$checker_dir/pecheck
trap 'rm -f "$checker"; rmdir "$checker_dir"' 0
bin/zincar build tools/pecheck.zcr --safe -o "$checker"
build() {
    source=$1
    output=$2
    shift 2
    bin/zincar build "$source" --target=windows-x86_64 "$@" -o - >"$dst/$output.exe"
    "$checker" "$dst/$output.exe"
}
tool_stack=$(python3 -I -B tools/tool_policy.py)
main_modules=$(python3 -I -B tools/tool_policy.py --live-main-module-args)
as_modules=$(python3 -I -B tools/tool_policy.py --live-as-module-args)
# The policy emits one validated, whitespace-free option per line.
# shellcheck disable=SC2086
build compiler/main.zcr bin/zincar1 --raw "$tool_stack" $main_modules
# shellcheck disable=SC2086
build compiler/as.zcr bin/zincar-as --raw "$tool_stack" $as_modules
build examples/hello.zcr hello --raw
build examples/fib.zcr fib --opt
build examples/rename.zcr rename --safe
build examples/stat.zcr stat --safe
build tests/windows_probe.zcr probe --raw --stack=48MiB
printf 'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n' >"$dst/tests/hello.out"
printf 'in\nok' >"$dst/tests/input"
printf 'err\n' >"$dst/tests/err.out"
printf 'move me\n' >"$dst/tests/move.out"
echo "Copy the kit to a fresh, writable Windows directory. From its root: tests\\windows-native.cmd"
