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
remain integers. Unsuffixed fractional literals are out of scope.

The predecessor can compile the expanded driver after replacing opcode and
register-spelling branches with bounded table lookups. Its exact report
for the integrated driver is 16,315 labels out of 16,384. No seed, anchor,
or capacity limit is changed.
