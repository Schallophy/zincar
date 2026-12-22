#!/bin/sh
# Build actual current production sources with a freshly native-built
# minimal compiler. No host assembler, compiler, Python or old anchor.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in
    Darwin:arm64) target=--target=macos-aarch64; transport=A ;;
    Darwin:x86_64) target=--target=macos-x86_64; transport=T ;;
    *) echo 'Requires native macOS hardware' >&2; exit 2 ;;
esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
minimal=$1
image=$2
src=$(CDPATH= cd -- "$3" && pwd -P)
d=$4
mkdir -p "$d"
c1="$root/bootstrap/stages/compile1"
bridge="$root/bootstrap/stages/production_bridge"
support="$root/bootstrap/stages/compile0/fixtures/bootstrap_support.zcr"
native() { /usr/bin/env -i PATH= "$@"; }
frame() {
    printf 'ZCR%s\n' "$transport"
    for s in "$@"; do
        wc -c < "$s" | tr -d ' '
        cat "$s"
    done
}
run_image() {
    cp "$1" "$2"
    chmod 755 "$2"
    # Source-built production Mach-O already has a native ad-hoc signature.
    # Raw minimal bodies lack it; image0 output is signed by the normal tool.
    if ! /usr/bin/codesign --verify --strict "$2" 2>/dev/null; then
        /usr/bin/codesign --force --sign - --timestamp=none "$2"
        /usr/bin/codesign --verify --strict "$2"
    fi
}
build_raw() {
    if [ "$transport" = A ]; then
        native "$image" "$1.raw" "$1.pre"
    else
        native "$image" < "$1.raw" > "$1.pre"
    fi
    run_image "$1.pre" "$1"
}
frame "$support" "$c1/asm_input.zcr" "$bridge/source_units.zcr" > "$d/source-units.frame"
native "$minimal" < "$d/source-units.frame" > "$d/source-units.raw"
build_raw "$d/source-units"
frame "$bridge/normalize_body.zcr" > "$d/normalize.frame"
native "$minimal" < "$d/normalize.frame" > "$d/normalize.raw"
build_raw "$d/normalize"

for f in darwin_raw a64_large_frame; do
    frame "$c1/${f}_fixture.zcr" > "$d/$f.frame"
    native "$minimal" < "$d/$f.frame" > "$d/$f.raw"
    build_raw "$d/$f"
    rc=0
    if [ "$f" = darwin_raw ]; then
        native "$d/$f" "$d/file with spaces.bin" || rc=$?
        if [ "$rc" -ne 42 ]; then printf "Raw Darwin fixture exited %s\n" "$rc" >&2; exit 1; fi
        test ! -e "$d/file with spaces.bin"
    else
        native "$d/$f" || rc=$?
    fi
    if [ "$rc" -ne 42 ]; then printf "Darwin fixture %s exited %s\n" "$f" "$rc" >&2; exit 1; fi
done

# Exercise the native source adapters before feeding the production source.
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
(cd "$fixture"; native "$d/source-units" compiler/main.zcr > "$fixture/units.zcr")
native "$d/normalize" l < "$fixture/units.zcr" > "$fixture/loops.zcr"
native "$d/normalize" r < "$fixture/loops.zcr" > "$fixture/modern.zcr"
frame "$fixture/modern.zcr" > "$fixture/result.frame"
native "$minimal" < "$fixture/result.frame" > "$fixture/result.raw"
build_raw "$fixture/result"
rc=0; native "$fixture/result" || rc=$?
test "$rc" -eq 42
cp "$fixture/compiler/math_impl.zcr" "$fixture/compiler/duplicate.zcr"
printf '%s\n' compiler/duplicate.zcr >> "$fixture/compiler/main.modules"
rc=0; (cd "$fixture"; native "$d/source-units" compiler/main.zcr > "$fixture/rejected") || rc=$?
test "$rc" -eq 1 && test ! -s "$fixture/rejected"

for unit in main as; do
    (cd "$src"; native "$d/source-units" "compiler/$unit.zcr" > "$d/$unit-units.zcr")
    native "$d/normalize" l < "$d/$unit-units.zcr" > "$d/$unit-loops.zcr"
    native "$d/normalize" r < "$d/$unit-loops.zcr" > "$d/$unit-returns.zcr"
    if [ "$unit" = main ]; then
        native "$d/normalize" t < "$d/$unit-returns.zcr" > "$d/$unit-modern.zcr"
    else
        cp "$d/$unit-returns.zcr" "$d/$unit-modern.zcr"
    fi
    frame "$d/$unit-modern.zcr" > "$d/$unit.frame"
    native "$minimal" < "$d/$unit.frame" > "$d/$unit.raw"
    build_raw "$d/$unit"
done
echo 'PASS: native Darwin direct production source bridge'

cc="$d/main"
as="$d/as"
mkdir -p "$d/fixed"
compile_unit() (
    cd "$src"
    unit=$1
    set -- "compiler/$unit.zcr" "$target" --stack=compiler
    if [ -f "compiler/$unit.modules" ]; then
        while IFS= read -r module_path; do
            [ -z "$module_path" ] || set -- "$@" "--module-source=$module_path"
        done < "compiler/$unit.modules"
    fi
    native "$cc" "$@"
)
compile_unit as > "$d/fixed/as1.cas"
native "$as" "$d/fixed/as1.cas" "$target" > "$d/fixed/as1.pre"
run_image "$d/fixed/as1.pre" "$d/fixed/as1"
as="$d/fixed/as1"
for gen in 1 2 3; do
    compile_unit main > "$d/fixed/main$gen.cas"
    native "$as" "$d/fixed/main$gen.cas" "$target" > "$d/fixed/main$gen.pre"
    run_image "$d/fixed/main$gen.pre" "$d/fixed/main$gen"
    cc="$d/fixed/main$gen"
done
cmp "$d/fixed/main1.cas" "$d/fixed/main2.cas"
cmp "$d/fixed/main2.cas" "$d/fixed/main3.cas"
cmp "$d/fixed/main1.pre" "$d/fixed/main2.pre"
cmp "$d/fixed/main2.pre" "$d/fixed/main3.pre"
compile_unit as > "$d/fixed/as2.cas"
native "$as" "$d/fixed/as2.cas" "$target" > "$d/fixed/as2.pre"
cmp "$d/fixed/as1.pre" "$d/fixed/as2.pre"
for spec in fib:55 samples:42 result:42; do
    name=${spec%:*}
    expected=${spec#*:}
    (cd "$src"; native "$cc" "examples/$name.zcr" "$target" > "$d/fixed/$name.cas")
    native "$as" "$d/fixed/$name.cas" "$target" > "$d/fixed/$name.pre"
    run_image "$d/fixed/$name.pre" "$d/fixed/$name"
    rc=0; native "$d/fixed/$name" > "$d/fixed/$name.out" || rc=$?
    test "$rc" -eq "$expected"
done
shasum -a 256 "$d/fixed/main1.pre" "$d/fixed/as1.pre"
echo 'PASS: live production native compiler three-generation and assembler fixed points'
