#!/bin/sh
# Transitional migration oracle, not part of the new native cold chain.
# It proves the unoptimized current pair matches the independently verified
# historical route. Run only for an intentional migration comparison.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
cd "$root"
suffix=
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Darwin:arm64|Darwin:x86_64)
        sh tools/bootstrap.sh --toolchain "$work/native"
        ;;
    MINGW*:x86_64|MSYS*:x86_64|CYGWIN*:x86_64)
        suffix=.exe
        pwsh -NoProfile -File "$(cygpath -m "$root/tools/bootstrap.ps1")" -Toolchain "$(cygpath -m "$work/native")"
        ;;
    *) echo 'Requires one of the four native bootstrap hosts.' >&2; exit 2 ;;
esac

# The existing anchor verifier's documented missing-artifact route performs
# the complete legacy cold proof (including its independent regression gates)
# and delivers its current pair without publishing a cache. An absent artifact
# cannot be accepted; the all-zero pin is merely the required unused argument.
test ! -e "$work/absent-artifact"
test ! -L "$work/absent-artifact"
python_command=${PYTHON:-python3}
if ! command -v "$python_command" >/dev/null 2>&1; then python_command=python; fi
"$python_command" -I -B tools/anchor_artifact.py verify "$work/absent-artifact" \
    --manifest-sha256 0000000000000000000000000000000000000000000000000000000000000000 \
    --result "$work/legacy"

for pair in "zincar1$suffix:compiler" "zincar-as$suffix:assembler"; do
    native=${pair%:*}
    legacy=${pair#*:}
    test -s "$work/native/$native" && test -s "$work/legacy/$legacy"
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$work/native/$native" "$work/legacy/$legacy"
    else
        shasum -a 256 "$work/native/$native" "$work/legacy/$legacy"
    fi
    cmp "$work/native/$native" "$work/legacy/$legacy"
done
echo 'PASS: new native and legacy source-only current compiler and assembler are byte-identical'
