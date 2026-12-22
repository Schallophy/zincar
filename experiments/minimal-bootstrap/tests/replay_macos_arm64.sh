#!/bin/sh
# Native Apple Silicon root replay; codesign is the normal platform trust boundary.
set -eu
export LC_ALL=C
case "$(uname -s):$(uname -m)" in Darwin:arm64) ;; *) echo 'Requires native macOS arm64' >&2; exit 2 ;; esac
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
native() { env -i PATH= "$@"; }
check() {
    test "$(wc -c < "$1" | tr -d ' ')" = 16448
    printf '%s  %s\n' "$2" "$1" | shasum -a 256 -c --status
}
sign() {
    cp "$1" "$2"
    chmod 755 "$2"
    /usr/bin/codesign --force --sign - --timestamp=none "$2"
    /usr/bin/codesign --verify --strict "$2"
}
replay() (
    mkdir "$work/$1"; cd "$work/$1"
    perl -ne 's/#.*//; for (split) { die "invalid hexadecimal byte\n" unless /\A[0-9a-fA-F]{2}\z/; print pack("H2", $_) or die "write: $!\n" } close STDOUT or die "write: $!\n" if eof' "$root/bootstrap/root/macos-aarch64/hex0.hex" > hex0.pre
    check hex0.pre 51a1cc0cbd6a1127ecd57ebabc5689082f0921306878bf7faf2995a28590cc58
    sign hex0.pre hex0
    native ./hex0 "$root/bootstrap/stages/macos-aarch64/hex1/hex1.hex" hex1.pre
    check hex1.pre cff62ffdda4449776c4184c1151ff4786477f974f4e2827e0425cbbb7ab88d45
    sign hex1.pre hex1
    native ./hex1 "$root/bootstrap/stages/macos-aarch64/assembler/as0.hex1" as0.pre
    check as0.pre d843ccc6e1c2658d4d31c74b873d94b30e144bca6a29d9b8ceb20e1f2c2a475e
    sign as0.pre as0
    native ./as0 "$root/bootstrap/stages/macos-aarch64/assembler/example.s" example.pre
    check example.pre b5bdfb1c7565a6a628e17369109cf56585ee70217cc9ade43d2aac92ed860c71
    sign example.pre example
    status=0
    native ./example > result || status=$?
    test "$status" -eq 42
    printf 'hello, arm64\n' | cmp - result
    printf ':start 00 @foo 11 22\n:foo 33 44\n' > labels.hex1
    native ./hex1 labels.hex1 labels
    printf '\000\013\000\000\000\001\000\000\000\021\042\063\104' | cmp - labels
    status=0
    native ./hex0 || status=$?
    test "$status" -eq 2
    printf '00 0\n' > bad.hex
    status=0
    native ./hex0 bad.hex bad.out || status=$?
    test "$status" -eq 1
    native ./hex1 "$root/bootstrap/stages/macos-aarch64/image0/image0.hex1" image0.pre
    check image0.pre b8d57d4d564250cf0d0684591f8e2360f9a43ef2e178fd7ca6183ab873af21e5
    sign image0.pre image0
    cat > instructions.hex1 <<'HEX'
00 00 80 d2
CB4000000:start
40 00 80 d2
B14000000:exit
:start
20 00 80 d2
A10000001:msg
a2 00 80 d2
90 00 80 d2
01 10 00 d4
B94000000:helper
:exit
30 00 80 d2
01 10 00 d4
:helper
40 05 80 d2
c0 03 5f d6
:msg
72 6f 6f 74 0a
HEX
    native ./hex1 instructions.hex1 instructions.bin
    native ./image0 instructions.bin program.pre
    sign program.pre program
    rc=0; native ./program >relocation_output || rc=$?
    test "$rc" -eq 42
    printf 'root\n' | cmp - relocation_output
    # More labels, longer names and a larger input than the predecessor.
    # The host Perl invocation below only creates a test fixture.
    perl -e 'for(1..512){printf ":long_label_name_number_%04d 00\n",$_} print "00 "x262144; print "\n\@long_label_name_number_0512\n"' > large.hex1
    native ./hex1 large.hex1 large.bin
    test "$(wc -c < large.bin|tr -d ' ')" = 262664
    # Exact 16 KiB page fill, one-byte overflow, and a >1 MiB payload.
    printf '\100\005\200\322\060\000\200\322\001\020\000\324' > payload.bin
    for n in 0 15676 15677 65536 1048576; do
        cp payload.bin input.bin
        if [ "$n" -gt 0 ]; then head -c "$n" /dev/zero >> input.bin; fi
        native ./image0 input.bin "image-$n.pre"
        sign "image-$n.pre" page_program
        rc=0; native ./page_program || rc=$?
        test "$rc" -eq 42
        rm page_program
    done
    test "$(wc -c <image-15676.pre|tr -d ' ')" = 16448
    test "$(wc -c <image-15677.pre|tr -d ' ')" = 32832
    for invalid in ':label 00 :label' '@missing' 'B14000000:absent' 'B14000000:x 00 :x' '00 A10000000:x :x' 'B14000001:x :x' 'C54000020:x :x'; do
        printf '%s\n' "$invalid" > bad.hex
        rc=0; native ./hex1 bad.hex rejected || rc=$?
        test "$rc" -eq 1 && test ! -e rejected
    done
    for source in 'mov x0' 'bogus x0, x1' 'mov x0, #70000' 'svc'; do
        printf '.text\n.globl _start\n_start:\n%s\n' "$source" > bad.s
        status=0
        native ./as0 bad.s bad.macho || status=$?
        test "$status" -eq 1
        test ! -s bad.macho
    done
)
replay first
replay second
for f in hex0.pre hex1.pre as0.pre example.pre labels result image0.pre instructions.bin program.pre relocation_output large.bin image-0.pre image-15676.pre image-15677.pre image-65536.pre image-1048576.pre; do
    cmp "$work/first/$f" "$work/second/$f"
done
echo 'PASS: two native macOS arm64 hex0-to-dynamic-image replays; no Python or host assembler'
