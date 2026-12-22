#!/bin/bash
# Invoked with the freshly self-built native compiler and an explicit source tree.
# No prebuilt tools from that tree, Python, external compiler, assembler or linker.
set -euo pipefail
export LC_ALL=C
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
driver=$(realpath "$1")
m=$(cd -- "$2" && pwd -P)
d=$(realpath "$3")
mkdir -p "$d"
target=--target=linux-x86_64
native() { timeout 120s env -i PATH= "$@"; }
bridge="$root/bootstrap/stages/production_bridge"
    # Source-only conversion into the scalar bootstrap subset, performed
    # by two Zincar programs compiled by the freshly bootstrapped driver.
    # The production checkout contributes source files only.
    native "$driver" "$bridge/source_units.zcr" \
        --module-source "$root/bootstrap/stages/production_bridge/bootstrap_support.zcr" \
        --module-source "$root/bootstrap/stages/compile1/asm_input.zcr" > "$d/source-units"
    native "$driver" "$bridge/normalize_body.zcr" > "$d/normalize-body"
    chmod 755 "$d/source-units" "$d/normalize-body"
    # The manifest resolves an arbitrary declared module name, not its
    # filename. The loop update runs on continue before the next test.
    fixture="$d/adapter-test"
    mkdir -p "$fixture/compiler" "$fixture/lib"
    cat > "$fixture/compiler/main.zcr" <<'ZCR'
use number_tools;
include "../lib/helper.zcr";
fn main() {
    var n = 0;
    for (var i=0; i<5; i=i+1) {
        if (i==1) { continue; }
        n=n+number_tools::increment(i);
    }
    return twice(n)+16;
}
ZCR
    printf '%s\n' 'module number_tools;' 'pub fn increment(n){return n+1;}' > "$fixture/compiler/math_impl.zcr"
    printf '%s\n' 'fn twice(n){return n*2;}' > "$fixture/lib/helper.zcr"
    printf '%s\n' compiler/math_impl.zcr > "$fixture/compiler/main.modules"
    (cd "$fixture"; native "$d/source-units" compiler/main.zcr) |
        native "$d/normalize-body" l |
        native "$d/normalize-body" r > "$fixture/modern.zcr"
    native "$driver" "$fixture/modern.zcr" > "$fixture/result"
    chmod 755 "$fixture/result"
    rc=0
    native "$fixture/result" || rc=$?
    test "$rc" -eq 42
    cp "$fixture/compiler/math_impl.zcr" "$fixture/compiler/duplicate.zcr"
    printf '%s\n' compiler/duplicate.zcr >> "$fixture/compiler/main.modules"
    rc=0
    (cd "$fixture"; native "$d/source-units" compiler/main.zcr > "$fixture/rejected") || rc=$?
    test "$rc" -eq 1 && test ! -s "$fixture/rejected"
    (cd "$m"; native "$d/source-units" compiler/main.zcr) |
        native "$d/normalize-body" l |
        native "$d/normalize-body" r |
        native "$d/normalize-body" t > "$d/main-modern.zcr"
    (cd "$m"; native "$d/source-units" compiler/as.zcr) |
        native "$d/normalize-body" l |
        native "$d/normalize-body" r > "$d/as-modern.zcr"
    native "$driver" "$d/main-modern.zcr" > "$d/compiler"
    native "$driver" "$d/as-modern.zcr" > "$d/assembler"
    chmod 755 "$d/compiler" "$d/assembler"
    cc="$d/compiler"
    as="$d/assembler"
    anchor_ids=""
    ulimit -s unlimited
    printf '%s\n' '  Direct source bridge passed (no historical anchors)'
compile_unit() (
    cd "$src"
    local_unit=$1
    module_flags=()
    if [ -f "compiler/$local_unit.modules" ]; then
        while IFS= read -r path; do
            [ -z "$path" ] || module_flags+=("--module-source=$path")
        done < "compiler/$local_unit.modules"
    fi
    native "$cc" "$tree/$local_unit.zcr" "$target" "${opt[@]}" "${module_flags[@]}"
)
for id in main; do
    out="$d/$id"
    mkdir -p "$out"
    src="$m"
    if [ -f "$src/compiler/as.zcr" ]; then tree=compiler; else tree=zincar; fi
    opt=()
    rc=0
    (cd "$m"; native "$cc" examples/hello.zcr "$target" --stack=compiler >/dev/null 2>"$out/probe.log") || rc=$?
    if [ "$rc" = 0 ]; then opt=(--stack=compiler); elif [ "$rc" != 2 ]; then echo "Stack-policy probe failed: $id ($rc)" >&2; exit 1; fi
    compile_unit as > "$out/as.cas"
    (cd "$src"; native "$as" "$out/as.cas" "$target" > "$out/as")
    chmod 755 "$out/as"
    as="$out/as"
    compile_unit main > "$out/main.cas"
    (cd "$src"; native "$as" "$out/main.cas" "$target" > "$out/main")
    chmod 755 "$out/main"
    cc="$out/main"
    printf '  Source rebuild passed: %s\n' "$id"
done
opt=(--stack=compiler)
for gen in 2 3; do
    compile_unit main > "$out/main$gen.cas"
    native "$as" "$out/main$gen.cas" "$target" > "$out/main$gen"
    chmod 755 "$out/main$gen"
    cc="$out/main$gen"
done
cmp "$out/main" "$out/main2"
cmp "$out/main2" "$out/main3"
cmp "$out/main.cas" "$out/main2.cas"
cmp "$out/main2.cas" "$out/main3.cas"
compile_unit as > "$out/as2.cas"
native "$as" "$out/as2.cas" "$target" > "$out/as2"
cmp "$as" "$out/as2"
for spec in fib:55 samples:42 result:42; do
    name=${spec%:*}
    expected=${spec#*:}
    (cd "$m"; native "$cc" "examples/$name.zcr" "$target" > "$out/$name.cas")
    native "$as" "$out/$name.cas" "$target" > "$out/$name"
    chmod 755 "$out/$name"
    rc=0
    native "$out/$name" || rc=$?
    test "$rc" -eq "$expected"
done
sha256sum "$out/main" "$out/as"
printf '%s\n' 'PRODUCTION SOURCE BRIDGE PASS: compiler three-generation and assembler fixed points'
