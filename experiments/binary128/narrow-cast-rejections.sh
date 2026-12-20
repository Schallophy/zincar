#!/bin/sh
# Run from checkout root with a compiled compiler and explicit target.
set -eu
test "$#" -eq 2
compiler=$1
target=$2
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/zincar-f128-cast-reject.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
reject() {
    name=$1
    diagnostic=$2
    body=$3
    printf '%s\n' "$body" >"$work/$name.zcr"
    if "$compiler" "$work/$name.zcr" "--target=$target" "--stdlib-root=$PWD/lib" --emit=ir --safe \
          >"$work/$name.out" 2>"$work/$name.err"; then
        echo "unexpectedly accepted: $name" >&2
        exit 1
    fi
    test ! -s "$work/$name.out"
    grep -F "$diagnostic" "$work/$name.err"
}
shape='f128 conversion requires a scalar integer, f64 or f128'
reject pointer "$shape" 'unsafe fn bad(input: *u32) f128 { return input as f128; } fn main() i64 { return 0; }'
reject fixed-array "$shape" 'fn main() i64 { var a: [2]i16 = [-1, 2]; let q = a as f128; return 0; }'
reject view "$shape" 'fn main() i64 { var a: [2]u8 = [1, 2]; let v = view_mut(a); let q = v as f128; return 0; }'
reject boolean "$shape" 'fn main() i64 { let a: bool = true; let q = a as f128; return 0; }'
reject boolean-literal "$shape" 'fn main() i64 { let q = true as f128; return 0; }'
reject file 'file owner cannot be copied' 'fn main() i64 { let a = file_open_read("missing-file"); let q = a as f128; return 0; }'
reject bare-file 'declare a file owner using let and a file_open initializer' 'fn main() i64 { let q = file_open_read("missing-file") as f128; return 0; }'
reject owned-bytes 'may only be named directly by owned-byte operations' 'fn main() i64 { let a = owned_bytes(); let q = a as f128; return 0; }'
reject record "$shape" 'struct Handle { id: u32 } fn main() i64 { let a = Handle { id: 1 }; let q = a as f128; return 0; }'
reject implicit 'expected f128' 'fn main() i64 { let a: i16 = -100; let value: f128 = a; return 0; }'
reject mixed 'expected f128' 'fn main() i64 { let a: u32 = 10; let q = 1.0f128 + a; return 0; }'
reject cast-to-i8 'explicit as conversion supports f128 or f64' 'fn main() i64 { let q = 1.0f128 as i8; return 0; }'
