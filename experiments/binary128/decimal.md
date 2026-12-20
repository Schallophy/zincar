# Exact decimal-to-binary128 reference parser

`decimal128::parse(text: scoped []u8)` returns `Parsed { status, hi, lo }`, with
the IEEE high word first. A zero status means the words are valid;
overflow returns signed infinity and underflow may return signed zero.
Malformed input returns `-1`; more than 12,000 input bytes returns
`-2` before parsing. An error always returns zero words.

The accepted decimal grammar is:

```text
[+-]? ( [0-9]+ ("." [0-9]*)? | "." [0-9]+ ) ([eE] [+-]? [0-9]+)?
```

There is no whitespace, hexadecimal, separator, NaN, or infinity token.
Leading zeros are allowed. Explicit exponents are saturated at ±20,000
while validating the complete token; with at most 12,000 input bytes,
larger exponent magnitudes cannot bring a nonzero decimal back into range.
Zero retains its sign regardless of exponent.

The parser forms an exact integer ratio `N / D` and a separate power of
two using `10^k = 5^k × 2^k`. Comparing shifted operands normalizes
the ratio. Long division emits precisely the significant bits on the
binary128 grid, reducing the count for subnormals; comparing twice the
exact remainder to the denominator decides the last unit and ties-to-even
without an intermediate float. At the bottom, half a subnormal ulp is
rounded directly against zero. At the top, the last carry can produce
infinity. No floating arithmetic, host extended precision, locale, or
heap allocation is used.

The two fixed arrays total 24 KiB. A nonzero significand has at most
12,000 decimal digits, so its integer occupies at most 39,864 bits. If
its adjusted decimal order is outside [-4966, 4932], it is already
unambiguously zero or infinity; no power of five need be formed. Otherwise
a negative scale has magnitude at most 16,965, so its denominator uses
fewer than 39,393 bits. For positive scale, both the number of digits and
the scale sum to at most 4,933, so multiplying by five still uses fewer
than 16,389 bits. Normalization, division and remainder comparison need
at most two bits above the larger operand. All fit within 46,080 bits
(1,536 limbs × 30 bits); limb operations fit signed 64-bit arithmetic.
The input bound also bounds work; this is a reference implementation, not
a constant-time or throughput-optimized decimal decoder.

Run the portable assertions:

```sh
./bin/zincar build experiments/binary128/decimal-test.zcr --safe --opt -o ./decimal-test
./decimal-test
```

The fixture covers opposite halfway rounding at 1, a carry into 2, bits
lost by parsing through binary64, both signs at underflow, transitions
around the smallest normal and largest finite numbers, exponent
saturation, malformed tokens, embedded NUL, and the exact input size limit.
It does not register a compiler type, change the language literal grammar,
or modify the separate arithmetic experiment.
