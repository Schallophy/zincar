# Experimental binary128 values

The standalone Zincar front end recognizes the IEEE binary128 `f128`
type in locals, ordinary nongeneric parameters, and returns. The internal
layout is two words, high then low, totaling 16 bytes. Ordinary calls
copy the value instead of borrowing it. This is not a C ABI spelling.

```zincar
use std.binary128

fn step(x: f128, delta: f128) f128 {
    return x + delta
}

fn main() i64 {
    let hi: u64 = 4611404543450677248
    let lo: u64 = 0
    let one: f128 = f128_from_bits(hi, lo)
    let two = step(one, one)
    if two > one { return 0; }
    return 1
}
```

The opt-in import links the Zincar arithmetic runtime. Its four binary
operations round to nearest, ties to even, with signed zero and gradual
underflow. Ordered comparisons, including equality, are false for NaN;
inequality is true. Arithmetic uses a canonical quiet NaN and does not
expose exception flags. Bit transport preserves all bits: construct from
two `u64` words with `f128_from_bits`, or read them with `f128_high_bits`
and `f128_low_bits`. There is no implicit conversion from integers or
other floats. This prototype does not add new textual IR operations.

Decimal source literals, C ABI use, pointers, record fields, arrays,
generics, and globals with `f128` are not supported. Do not construct
decimal literals by widening from binary64.

Compile and run the standalone tests from the checkout's root:

```sh
for case in scalar operators test; do
    ./bin/zincar build "experiments/binary128/$case.zcr" --safe --opt -o "./binary128-$case"
    "./binary128-$case"
done
```

These tests distinguish adjacent binary128 numbers at 1 that collapse
to the same binary64 number. They exercise copy and call semantics,
comparison against NaN, both directions of ties-to-even, signed zero,
overflow, and subnormals.
