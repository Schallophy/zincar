# Explicit binary128 literals (private frontend experiment)

`1.0000000000000000000000000000000002f128` lowers directly to the two
IEEE binary128 words. A plain literal or bit inspection needs no standard
module import. Arithmetic still follows the base's module policy. Unary
minus on a literal flips its high-word sign directly during compilation.

The scanner recognizes adjacent lowercase `f128` after decimal digits,
an optional decimal fraction, and an optional signed decimal exponent.
The decimal portion is limited to 12,000 bytes and the suffix to four
literal ASCII characters; a trailing identifier character is rejected.
Ordinary integers fall back to their existing scanner. Range dots are
not consumed as a literal; hexadecimal integers such as `0x1f128`
remain integers. The only unsuffixed form is described below.

The predecessor can compile the expanded driver after replacing opcode and
register-spelling branches with bounded table lookups. Its exact report
for the integrated driver is 16,315 labels out of 16,384. No seed, anchor,
or capacity limit is changed.

## Annotated binding context

A plain decimal can also initialize an explicitly typed local binding:
`let x: f128 = 1.25` or `var x: f128 = -1.25`. The token must have
a fractional digit or an exponent to distinguish it from an ordinary
integer, and the only accepted prefix is one unary minus. The binding
annotation supplies the type. There is no default unsuffixed floating
type; apply the suffix elsewhere, including return expressions, nested
expressions, parentheses, and reassignment. This does not change f64,
integer and hexadecimal spellings, or range dots.

## Ordinary operators need no source import

`let z = x + y` works for `f128` operands without a
`use std.binary128` directive. The same applies to subtraction,
multiplication, division, and comparisons. Transport and unary minus
don't need the software arithmetic kernel at all.

If a real operation needs the kernel, the compiler resolves it only from
the configured standard library. It doesn't grant the source file a
`binary128::` binding. A local module with the same name remains an
ordinary, explicitly imported module; it can't provide the operator
implementations. To use the public qualified methods, import the standard
module explicitly as before. The compiler records any implicit kernel
dependency in the source receipt before publishing the compiled output.

## Independent arithmetic conformance

The optional developer oracle builds exact finite-input rational results with
JavaScript BigInt and rounds them once, directly to IEEE binary128. It does
not invoke Zincar or JavaScript floating-point arithmetic for a result.
Its deterministic 3,600 cases cover all four ordinary operators across signs,
rounding at ties, widely separated exponents, subnormals, gradual underflow,
and overflow. The fixture rejects an empty or truncated vector stream.
Non-finite operands and transport are covered separately by the existing
standalone fixtures. This adds no compiler or installation dependency.

```sh
node experiments/binary128/independent-vectors.cjs /tmp/zincar-f128-vectors.bin
./bin/zincar run --safe --opt experiments/binary128/arithmetic-vectors.zcr < /tmp/zincar-f128-vectors.bin
```
