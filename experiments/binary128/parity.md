# Binary128 parity checklist

## Explicit integer conversions

Use an explicit `as f128` before mixing an integer into a floating operation:

```zincar
fn add_items(total: f128, items: i64) f128 {
    return total + items as f128;
}
```

- `x as f128` is exact for each signed or unsigned scalar integer width,
  using sign or zero extension. The named `from_i64` and `from_u64` helpers
  are exact for their respective input words. Integer zero becomes positive
  floating-point zero. Booleans, addresses, aggregates and owners are not
  eligible operands.
- `to_i64(value)` and `to_u64(value)` check the mathematical input
  in [-2^63, 2^63) and [0, 2^64), respectively, before truncating
  toward zero. They return a `Value` carrying the integer, or
  `OutOfRange()`. NaN and infinities fail both checks. Both signs of
  zero convert to integer zero. A negative nonzero input, even one
  that would truncate to zero, fails the unsigned check.
  `to_i8`, `to_i16`, `to_i32`, `to_u8`, `to_u16`, and `to_u32` use the
  same source-interval rule and return typed `Option<T>` values. A fractional input
  less than the exclusive upper bound can truncate to the largest integer;
  an input below the lower bound fails before truncating. The signed
  interval is not symmetric about the two integer endpoint values:
  for i8, 127.75 is in [-128, 128) while -128.25 is not. Unlike a
  check of the already-truncated integer, the original negative fractional input is
  not rescued by discarding its fractional part. This covers all
  ordinary integer destination widths without adding a fallible `as` form.
- Operators and comparisons stay homogeneous. An `i64`, `u64` or
  `f64` value does not implicitly convert when mixed with `f128`.
  Casts to integers remain named checked operations. No implicit numeric
  promotions are added and other `as` targets are not yet supported.

The optional independent conformance run uses exact integer ratios rather
than host floating point:

```sh
node experiments/binary128/independent-conversions.cjs /tmp/zincar-f128-conversions.bin
./bin/zincar run experiments/binary128/integer-conversions.zcr --safe --opt < /tmp/zincar-f128-conversions.bin
# Compiler-only negative tests (pass a native zincar1 path and its target):
sh experiments/binary128/narrow-cast-rejections.sh /path/to/zincar1 linux-x86_64
node experiments/binary128/independent-checked-destinations.cjs /tmp/zincar-f128-checked.bin
./bin/zincar run experiments/binary128/checked-narrow-vectors.zcr --safe --opt < /tmp/zincar-f128-checked.bin
```

## Explicit floating interchange conversions

`from_f32_bits(u32)` and `from_f64_bits(u64)` take IEEE binary32 and
binary64 encodings, respectively. Widening preserves every finite value,
signed zero, infinity and NaN encoding (including sign and payload).
`to_f32_bits(f128)` and `to_f64_bits(f128)` round directly to
the destination format, nearest with ties to even. Underflow is gradual
and preserves sign, overflow rounds to signed infinity, and NaNs narrow
to the positive canonical quiet encoding. These functions do not pass a
value through an intermediate binary64. On builds with ordinary typed
`f64`, compose with `f64_to_bits` or `f64_from_bits`; the
byte-level API also works without ordinary typed `f64` support. If the
target supports ordinary `f64`, `double as f128` and `quad as f64`
provide the same rules directly. `as f128` also takes any scalar
signed or unsigned integer, or `f128` (identity). No explicit binary128 import is needed, but the
compiler must have access to the standard library for non-identity casts.
The operand is evaluated once. Casts bind after unary operators, before
arithmetic and comparisons, and consecutive casts associate left-to-right.

```sh
node experiments/binary128/independent-formats.cjs /tmp/zincar-f128-formats.bin
./bin/zincar run experiments/binary128/float-conversions.zcr --safe --opt < /tmp/zincar-f128-formats.bin
# On an ordinary f64 target:
./bin/zincar run experiments/binary128/language-casts.zcr --safe --opt < /tmp/zincar-f128-formats.bin
```

## First binary128 math operations

The software kernel offers bit-preserving absolute value and sign copy,
sign query, classification, next representable stepping and square root.
Adjacent stepping traverses gradual underflow, signed zeros, and the
largest finite values at the infinity boundaries. The zero cases step
toward the signed least subnormal in the requested direction.

Square root is correctly rounded directly in binary128: a restoring
integer root algorithm operates on pairs of bits in an implicit 226-bit
radicand. It preserves signed zero and positive infinity. Negative
nonzero inputs and NaNs return the positive canonical quiet NaN.
Adjacent stepping also canonicalizes NaN. Absolute value and sign copy
change only the sign bit, including for NaNs.

```sh
node experiments/binary128/independent-math.cjs /tmp/zincar-f128-math.bin
./bin/zincar run experiments/binary128/math.zcr --safe --opt < /tmp/zincar-f128-math.bin
```

### Fused multiply-add and integral rounding

binary128::fma(a, b, c) computes a×b+c with one nearest-even rounding.
It does not round the intermediate product and can return a finite result
after an intermediate product outside the representable range. The four
limbs preserve the complete 226-bit product at cancellation distances.
Exact nonzero cancellation produces +0; addition of two negative zeros
produces -0. NaNs, infinity times zero, and opposite-signed infinite
product/addend produce a positive canonical quiet NaN.

trunc, floor, ceil, and round_even return f128 values, without any
conversion through integer widths or binary64. They preserve signed zero
when the rounded result is zero, pass infinities through, and canonicalize
NaN. round_even rounds halfway cases toward the even integer.

Run the independent BigInt conformance generators independent-fma.cjs and
independent-rounding.cjs, then feed their binary outputs to fma-vectors.zcr
and rounding-vectors.zcr, respectively, on standard input.

### Exponent scaling and decomposition

`scalbn(value, n)` returns value×2ⁿ with a single nearest-even rounding.
The exponent can be any `i64`; scaling checks the result range before
adding exponents, preserving signed zero and crossing subnormal and
infinity boundaries without signed overflow.

`frexp(value)` returns an exact fraction and power of two. Use
`frexp_fraction(split)` and `frexp_exponent(split)` to access them.
For finite nonzero input the magnitude of the fraction belongs to
[½,1). Zeros and infinities retain their sign and have exponent zero;
NaNs return canonical positive quiet NaN and exponent zero. The exported
record carries the fraction as two words until f128 is supported as an
ordinary struct field.

```sh
node experiments/binary128/independent-exponents.cjs /tmp/zincar-f128-exponents.bin
./bin/zincar run experiments/binary128/exponent-vectors.zcr --safe --opt < /tmp/zincar-f128-exponents.bin
```

## Remaining boundaries

| Area | Baseline | Binary128 status |
|---|---|---|
| Value operations | Ordinary `f64` has scalar transport, four operators, unary sign and comparison; `f32` is a contextual C signature type | Scalar operations implemented; parity for aggregates, pointers and generics is a separate language change |
| Numeric conversions | Named explicit `i64`/bit helpers for `f64`; no implicit integer/float mixing | Exact checked `i64`/`u64` and direct IEEE binary32/binary64 interchange conversion, including explicit typed casts; no implicit mixing |
| C signatures | `f32` and `f64` transport in supported hosted signatures | True by-value C f128 on hosted Linux x86-64 LLVM; otherwise explicit word adapters. |
| Math | There is no corresponding ordinary floating math standard-library module in this baseline | Classification, sign operations, stepping, square root, fused multiply-add, integral rounding, and exponent scaling/decomposition are available; elementary transcendental functions are still needed. |

A 16-byte C `long double` is not necessarily IEEE binary128. For example,
Apple Clang's target definitions report 53 significand bits on Darwin arm64
and x64 MSVC, 64 on Darwin/Linux x64 and MinGW x64, and 113 on Linux arm64.
An actual ABI must distinguish true IEEE binary128 types from x87 extended
precision and from binary64. A portable two-word representation is not a claim
that the platform passes or returns a native C binary128 scalar that way.

## Portable C word adapter

The experimental adapter exports ordinary C integer and borrowed-pointer
parameters, not a native floating ABI. Its input order is operation,
first high/low words, second high/low words, and pointers for the result's
high/low words. Operation codes 0 through 4 select add, subtract, multiply,
divide and square root (the latter ignores the second operand).

Pass two distinct, initialized, writable, naturally aligned `uint64_t`
slots as output. The function returns 0 after writing the result, or 1 for
an unknown operation or null pointer (neither output is written on failure).
It does not retain either pointer. This representation works without a
compiler-specific native `_Float128` type and is unrelated to `long double`
byte order or representation.

On macOS arm64, exercise the stand-alone C fixture through either output
path. Other hosted targets use their normal C assembly/linker commands;
see [hosted C ABI](../../spec/c-abi.md).

```sh
./bin/zincar emit-c-abi experiments/binary128/abi-words.zcr --target=macos-aarch64 --safe > /tmp/zincar-f128-abi.s
clang -c /tmp/zincar-f128-abi.s -o /tmp/zincar-f128-abi.o
clang experiments/binary128/abi-words.c /tmp/zincar-f128-abi.o -o /tmp/zincar-f128-abi
/tmp/zincar-f128-abi
```

### Linux x86-64 native C scalar callers

A separate GCC C shim exposes `zincar_c_float128` with true `_Float128`
by-value arguments and return. It transfers representations with
`memcpy` and delegates calculation to the Zincar word bridge. Only a
little-endian toolchain with a verified 113-bit `_Float128` type qualifies;
this is not a Zincar hosted declaration of `f128` and never substitutes
C `long double`. Unknown operation codes produce the canonical quiet NaN.

```sh
./bin/zincar emit-c-abi experiments/binary128/abi-words.zcr --target=linux-x86_64 --safe > /tmp/zincar-f128-abi.s
as --64 /tmp/zincar-f128-abi.s -o /tmp/zincar-f128-abi.o
gcc -std=gnu11 -O2 -c experiments/binary128/abi-float128-shim.c -o /tmp/zincar-f128-shim.o
gcc -std=gnu11 -O2 -c experiments/binary128/abi-float128-host.c -o /tmp/zincar-f128-host.o
gcc -no-pie /tmp/zincar-f128-host.o /tmp/zincar-f128-shim.o /tmp/zincar-f128-abi.o -o /tmp/zincar-f128-c-host
/tmp/zincar-f128-c-host
```

## Direct hosted binary128 on Linux x86-64

The staged Linux x86-64 LLVM backend emits true SysV `fp128` for
explicit `f128` C parameters and results. A compatible C toolchain
such as GCC uses IEEE binary128 `_Float128` (113 significand bits).
Use `extern "C"` and `export "C"` in Zincar, and an unsafe context
for calls to the external function. Import and export results carry
the exact bit pattern. The ordinary Zincar body still uses the
private two-word value layout. There is no substitution of `long double`.

The native assembly backend and other hosted targets explicitly reject
these by-value signatures. Neither a 16-byte representation nor a
compiler's use of `long double` establishes IEEE binary128. Use the
word bridge where true C binary128 is unavailable.

```sh
./bin/zincar emit-c-abi experiments/binary128/abi-direct.zcr --target=linux-x86_64 --backend=llvm --safe > /tmp/zincar-f128-direct.ll
clang -Wno-override-module -c /tmp/zincar-f128-direct.ll -o /tmp/zincar-f128-direct.o
gcc -std=gnu11 -O2 -no-pie experiments/binary128/abi-direct.c /tmp/zincar-f128-direct.o -o /tmp/zincar-f128-direct
/tmp/zincar-f128-direct
```

## Installed CI acceptance

The Linux x86-64 and Intel macOS jobs reuse their existing persistent
installed-source tree. The Apple Silicon and Windows acceptance suites
clean up their own relocated/scratch installations, so the numeric gate
gets a separate exact-revision checkout and one explicit source installation
on those two jobs. This preserves the original relocation and recovery
checks and prevents the numeric gate accidentally falling back to native
execution when JIT tools are unavailable. Both drivers read the same case
inventory and require each selected native or JIT command to succeed.

The tradeoff is the checkout and one additional source install for each
selected Apple Silicon and Windows job. The step logs the added install
wall time separately. This does not increase the number of installations on
Linux or Intel macOS. This layout is a candidate until verified on the real
platform CI jobs; running the shells against simulated launchers is not a
substitute for that acceptance.

The installed manifest includes a separate narrow-cast matrix. It checks all
six narrow types at runtime, including sign extension at signed minima,
zero extension at unsigned maxima, and evaluation of a typed call operand
once. The compiler-only rejection fixture separately checks that pointers,
arrays, views, booleans, owned resources, and implicit integer mixing are
not accepted as scalar casts.

The installed matrix is not a claim of complete elementary math or
universal C interoperability. A full ordinary `f32` scalar model, shared
or aggregate binary128 storage, and hosted direct binary128 ABI outside
the explicitly checked Linux x86-64 LLVM route are separate work.
`exp2` and other transcendental functions are not exported by
`std.binary128`; bounded experimental evaluators are not part of this
candidate's standard-library surface.
