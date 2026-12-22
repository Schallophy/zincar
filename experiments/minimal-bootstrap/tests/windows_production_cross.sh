#!/bin/sh
# Independent source-built Linux compiler/assembler cross-target check.
# Its outputs are comparison artifacts only, never input to Windows cold
# replays. They are produced by the live production source, not a host tool.
set -eu
cc=$1
as=$2
src=$3
out=$4
mkdir -p "$out"
target=--target=windows-x86_64
compile_unit() (
    cd "$src"
    name=$1
    set -- "compiler/$name.zcr" "$target" --stack=compiler
    if [ -f "compiler/$name.modules" ]; then
        while IFS= read -r module; do [ -z "$module" ] || set -- "$@" "--module-source=$module"; done <"compiler/$name.modules"
    fi
    env -i PATH= "$cc" "$@"
)
for unit in main as; do
    compile_unit "$unit" > "$out/$unit.cas"
    env -i PATH= "$as" "$out/$unit.cas" "$target" > "$out/$unit.exe"
    test -s "$out/$unit.exe"
done
echo 'PASS: source-only independent Windows production cross images'
