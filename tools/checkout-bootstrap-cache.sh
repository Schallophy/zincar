#!/bin/sh
# Local development cache only: the independent cold audit never consumes this.
set -eu
export LC_ALL=C
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) target=linux-x86_64; suffix=; hash=sha256sum ;;
    Darwin:arm64) target=macos-aarch64; suffix=.aarch64; hash=shasum ;;
    Darwin:x86_64) target=macos-x86_64; suffix=.macos; hash=shasum ;;
    *) exit 2 ;;
esac
mode=${1:-}
receipt=".build/native-checkout.$target.sha256"
manifest=".build/native-checkout.$target.sources"
case "$mode" in
    check) [ "$#" = 1 ] || exit 2; [ -f "$receipt" ] && [ ! -L "$receipt" ] || exit 1 ;;
    record) [ "$#" = 2 ] || exit 2; [ -f "$2" ] && [ ! -L "$2" ] || exit 1 ;;
    refresh)
        [ "$#" = 2 ] || exit 2
        [ -f "$receipt" ] && [ ! -L "$receipt" ] || exit 1
        destination=$2
        [ ! -e "$destination" ] && [ ! -L "$destination" ] || exit 1
        ;;
    *) exit 2 ;;
esac
[ -d .build ] && [ ! -L .build ] && [ -d .build/test ] && [ ! -L .build/test ] || exit 1
work=$(mktemp -d .build/.native-receipt.XXXXXXXX)
work=$(CDPATH= cd -- "$work" && pwd -P)
publish=
trap 'rm -rf -- "$work"; if [ -n "$publish" ]; then rm -rf -- "$publish"; fi' EXIT
trap 'exit 1' HUP INT TERM
if [ "$mode" = record ]; then
    cp "$2" "$work/sources"
    sh tools/bootstrap.sh --verify-sources "$work/sources"
    # Publish the source manifest before the receipt that authenticates it.
    mv -f "$work/sources" "$manifest"
elif [ "$mode" = check ]; then
    sh tools/bootstrap.sh --verify-sources "$manifest"
fi
set -- "$manifest" bin/zincar tools/tool-policy.sh tools/checkout-bootstrap-cache.sh
for tool in ".build/zincar1$suffix" ".build/zincar1.base$suffix" ".build/zincar-as$suffix" \
            .build/test/zincar1 .build/test/zincar-as .build/test/zincar-be; do
    [ -s "$tool" ] && [ -x "$tool" ] && [ ! -L "$tool" ] || exit 1
    set -- "$@" "$tool" "$tool.origin"
done
for path do
    [ -f "$path" ] && [ ! -L "$path" ] || exit 1
done
case "$hash" in
    sha256sum) sha256sum "$@" > "$work/receipt" ;;
    shasum) shasum -a 256 "$@" > "$work/receipt" ;;
esac
if [ "$mode" = record ]; then
    mv -f "$work/receipt" "$receipt"
else
    cmp -s "$work/receipt" "$receipt"
fi

# A stale checkout receipt is not a proof of the NEW sources. Refresh is a
# development-only predecessor route: first authenticate the old tool bytes
# against the existing receipt, then allow only ordinary compiler/library
# text edits with exactly the same source inventory and unchanged trust
# machinery. Explicit source-only bootstrap never calls this mode.
[ "$mode" = refresh ] || exit 0
file_digest() {
    case "$hash" in
        sha256sum) sha256sum "$1" | cut -d ' ' -f 1 ;;
        shasum) shasum -a 256 "$1" | cut -d ' ' -f 1 ;;
    esac
}
cp "$manifest" "$work/previous.sources"
expected=$(awk -v path="$manifest" '$2 == path { print $1 }' "$work/receipt")
[ -n "$expected" ] && [ "$(file_digest "$work/previous.sources")" = "$expected" ] || exit 1
sh tools/bootstrap.sh --manifest-only > "$work/current.sources"
cut -c 67- "$work/previous.sources" > "$work/old.paths"
cut -c 67- "$work/current.sources" > "$work/new.paths"
cmp -s "$work/old.paths" "$work/new.paths" || exit 1
awk '
    NR == FNR { before[FNR] = $0; next }
    before[FNR] != $0 {
        name = substr($0, 67)
        if (name !~ /^(compiler|lib)\/[a-z0-9_]+\.zcr$/ ||
            name == "compiler/limits.zcr" || name == "lib/source.zcr" ||
            name == "lib/sha256.zcr") exit 1
        print name
    }
' "$work/previous.sources" "$work/current.sources" > "$work/changed"
[ -s "$work/changed" ] || exit 1
# Compile only a private snapshot of the exact current text-source manifest,
# never a mutable working directory. This closes a source-change race
# between digest validation and use. The staged verifier also rejects
# missing or extra inventory entries.
staged="$work/source"
mkdir "$staged"
# Stage the authenticated inventory in bounded batches. Each worker checks
# the same regular-file requirement, and the staged manifest is still verified.
while IFS= read -r source; do
    printf '%s\000' "$source"
done < "$work/new.paths" > "$work/copy-inputs"
xargs -0 -P 4 -n 32 sh -eu -c '
    staged=$1
    shift
    for source do
        [ -f "$source" ] && [ ! -L "$source" ] || exit 1
        mkdir -p "$staged/${source%/*}"
        cp "$source" "$staged/$source"
    done
' sh "$staged" < "$work/copy-inputs"
(cd "$staged"; sh tools/bootstrap.sh --verify-sources "$work/current.sources")
while IFS= read -r source; do
    iconv -f UTF-8 -t UTF-8 "$staged/$source" >/dev/null 2>&1 || exit 1
    tr -d '\000' < "$staged/$source" | cmp -s - "$staged/$source" || exit 1
done < "$work/changed"

mkdir "$work/previous"
for name in zincar1 zincar-as; do
    cp -p ".build/test/$name" "$work/previous/$name"
    expected=$(awk -v path=".build/test/$name" '$2 == path { print $1 }' "$work/receipt")
    actual=$(file_digest "$work/previous/$name")
    [ -n "$expected" ] && [ "$actual" = "$expected" ] || exit 1
done

native() { env -i PATH= "$@"; }
compile_unit() (
    compiler=$1; unit=$2
    set -- "compiler/$unit.zcr" "--target=$target" --stack=compiler
    while IFS= read -r source; do
        [ -z "$source" ] || set -- "$@" "--module-source=$source"
    done < "compiler/$unit.modules"
    native "$compiler" "$@"
)
generation() (
    previous=$1; fresh=$2
    cd "$staged"
    mkdir "$fresh"
    # Both translations read the same immutable predecessor and staged source
    # tree. Assemble the compiler only after the new assembler is available.
    compile_unit "$previous/zincar1" main > "$fresh/main.cas" &
    main_pid=$!
    as_status=0
    (set -e; compile_unit "$previous/zincar1" as > "$fresh/as.cas" &&
        native "$previous/zincar-as" "$fresh/as.cas" "--target=$target" > "$fresh/zincar-as" &&
        chmod 755 "$fresh/zincar-as") || as_status=$?
    main_status=0
    wait "$main_pid" || main_status=$?
    [ "$as_status" = 0 ] && [ "$main_status" = 0 ] || exit 1
    native "$fresh/zincar-as" "$fresh/main.cas" "--target=$target" > "$fresh/zincar1"
    chmod 755 "$fresh/zincar1"
)
generation "$work/previous" "$work/first"
generation "$work/first" "$work/second"
generation "$work/second" "$work/third"
for name in zincar1 zincar-as main.cas as.cas; do
    cmp -s "$work/first/$name" "$work/second/$name"
    cmp -s "$work/second/$name" "$work/third/$name"
done
case "$target" in
    macos-*) /usr/bin/codesign --verify --strict "$work/third/zincar1"
             /usr/bin/codesign --verify --strict "$work/third/zincar-as" ;;
esac
for example in fib:55 samples:42 result:42; do
    name=${example%:*}; expected=${example#*:}
    (cd "$staged"; native "$work/third/zincar1" "examples/$name.zcr" "--target=$target") > "$work/probe.cas"
    native "$work/third/zincar-as" "$work/probe.cas" "--target=$target" > "$work/probe"
    chmod 755 "$work/probe"
    rc=0; native "$work/probe" || rc=$?
    [ "$rc" = "$expected" ] || exit 1
done
sh tools/bootstrap.sh --verify-sources "$work/current.sources"
parent=$(CDPATH= cd -- "$(dirname -- "$destination")" && pwd -P)
publish=$(mktemp -d "$parent/.native-refresh.XXXXXXXX")
cp -p "$work/third/zincar1" "$work/third/zincar-as" "$publish/"
cp "$work/current.sources" "$publish/SOURCE_SHA256SUMS"
[ ! -e "$destination" ] && [ ! -L "$destination" ] || exit 1
# Match the source-only export's no-replacement publication rule.
case "$target" in
    linux-*)
        (cd "$publish"; sha256sum zincar1 zincar-as SOURCE_SHA256SUMS > SHA256SUMS)
        mv -T --no-clobber "$publish" "$destination"
        [ ! -e "$publish" ] || exit 1
        publish=
        ;;
    macos-*)
        (cd "$publish"; shasum -a 256 zincar1 zincar-as SOURCE_SHA256SUMS > SHA256SUMS)
        mkdir -m 700 "$destination" || exit 1
        if ! (cp -p "$publish/zincar1" "$publish/zincar-as" "$publish/SOURCE_SHA256SUMS" "$destination/" &&
              cp "$publish/SHA256SUMS" "$destination/" &&
              cd "$destination" && shasum -a 256 -c --status SHA256SUMS); then
            rm -f -- "$destination/zincar1" "$destination/zincar-as" \
                "$destination/SHA256SUMS" "$destination/SOURCE_SHA256SUMS"
            rmdir "$destination" || :
            exit 1
        fi
        ;;
esac
echo 'Native checkout: verified predecessor rebuilt current three-generation fixed points.' >&2
