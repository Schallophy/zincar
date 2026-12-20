# Software binary128 experiment

This is an arithmetic experiment for a future first-class `f128`; it does
not register a type or change the compiler, standard library, or bootstrap.
The experimental API carries IEEE binary128 interchange bits in two `u64`
words (high word first), and can round arithmetic without a native 128-bit
floating-point ABI or any external runtime dependency.

Addition, subtraction, multiplication, and division round to nearest, ties
to even, with signed zero and gradual underflow. Invalid operations return
a canonical quiet NaN; arithmetic does not preserve NaN payloads or provide
floating-point exception flags. Bit transport preserves all 128 input
bits. Comparison returns -1, 0, or 1 for ordered values, and 2 for NaN.
The shift/add and restoring-division loops are reference algorithms rather
than throughput targets.

Run the small, exact regression from the checkout's root:

```sh
./bin/zincar build experiments/binary128/test.zcr --safe --opt -o ./binary128-test
./binary128-test
```

The assertions distinguish the adjacent binary128 numbers at 1 (which
collapse to the same binary64 value), check both tie-to-even directions,
and cover signed zero, overflow, subnormals, infinities, and NaN.

For first-class support, use a distinct scalar type with explicit 16-byte
layout and a defined internal calling convention. Lower operations to the
integer runtime first so native, LLVM, and interpreter paths can share the
same rounding semantics. Do not infer C ABI compatibility from a word
pair or from the spelling `long double`. Literal parsing must round from
the source text directly to binary128; converting through binary64 loses
precision before the program executes.
