# slice_copy validation and runtime notes

This PR adds only the safe byte range-copy builtin `slice_copy`; no record
layout change, pointer handle, heap allocation or general borrow checker is
included.

## Contract

`slice_copy(dst, dst_off, src, src_off, count) i64`:

- destination: `[]mut u8` writable byte view;
- source: `[]u8`/downgraded `[]mut u8` view or fixed `[N]u8` byte array;
- all five operands evaluate once, left to right; offsets/count must be
  fixed-width integer scalars (untyped parameters are `i64`), never `bool`,
  `str`, pointers, arrays or views;
- no narrowing/truncation: signed negatives return `-22`, unsigned `u64`
  values with the sign bit set and any invalid span return `-34`;
- range checks use `off > len` and `count > len - off` after sign checks, so
  subtraction cannot wrap;
- every check precedes the first store: on any negative result `dst` is
  unchanged; `count == 0` returns 0 at valid offsets `[0, len]` without
  touching memory;
- overlap is memmove (backward when destination byte address > source byte
  address, otherwise forward).

## Optional copy microbenchmark

`python3 -I -B tests/safe_buffer.py` runs the correctness matrix. The optional
paired kernel benchmark `bench/safe_buffer_copy.zcr` compares a safe byte loop
with one `slice_copy` call over 25 MiB of copies:

```sh
./bin/zincar build bench/safe_buffer_copy.zcr --safe --opt -o /tmp/slice-copy-bench
/tmp/slice-copy-bench
```

On darwin arm64, Python 3.9.6, native `--opt`, median of 7 runs:

| kernel | time ns (25 MiB) | throughput MB/s | hidden heap allocation |
|---|---:|---:|---:|
| safe per-byte loop | 26,075,709 | 1005.3 | 0 B |
| `slice_copy` | 13,041,208 | 2010.1 | 0 B |

Both kernels use stack arrays and produce the same checksum 92000; neither
contains `alloc`/`sys_mem_alloc`. `slice_copy` is about 2.0x faster because
it performs the range checks once and copies in IR without per-byte indexing
checks.

## Isolated acceptance checks

- **external application copy** (in the ignored `.build/validation/external application` directory, official
  `~/projects/external application` pin untouched): two call sites use `slice_copy` /
  checked slice writes, and `make test` passed all 106 checks (22 adapter,
  49 differential, 5 doctor, 13 process, 12 e2e, 5 contract), with the real
  state guard unchanged.
- **#83 JSON Writer**: the branch is untouched. A separate reference-worktree
  experiment using a 104-byte value state record (which required the discarded
  32-to-128-byte record expansion) produced identical output bytes and zero
  hidden heap allocation, but its per-call state copies made write throughput
  1.86x-3.28x slower on the three #83 workloads. That record expansion is not
  part of this PR; the safe `slice_copy` interface is validated first, and
  eliminating Writer's mutable-state copy cost needs the separate lifetime/loan
  design (not implemented) rather than an unproven borrow assumption.

## Remaining explicit unsafe boundaries

C ABI, syscalls (`sys_read/write/open/...`), `alloc`, `get*`/`put*`,
`ptr`, `*T` and compiler/runtime internals remain inside explicit `unsafe`
blocks/functions. `slice_copy` lowers to ordinary IR and treats existing
`[]T`/`[]mut T` views as the only buffer capability; out-of-range index/range
syntax keeps its defined trap contract.
