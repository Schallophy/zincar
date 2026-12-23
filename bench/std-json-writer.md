# `std:json` safe Writer migration

This implementation replaces the reference raw-handle JSON Writer with a
safe, caller-owned Writer while keeping parser and read APIs unchanged.

## Implementation

- `lib/json.zcr` exposes a 32-byte `WriterState { used, depth, err, flags }`.
  It is updated in place through call-site mutable borrows (`mut st`). The
  state stores no caller pointer, capacity, file descriptor or allocation.
- Output/scratch, `fd`, and three independent 32-byte caller-owned bitmaps
  (`seen`, `kind`, `want`) are explicit arguments on every writer call. The
  writer uses only safe Zincar; the new writer section has no `unsafe`.
- Every public entry validates the actual slices passed on that call:
  non-empty `out`, `0 <= used <= len(out)`, `0 <= depth <= MAX_DEPTH`,
  `len(seen|kind|want) >= WRITER_BITMAP_BYTES`, and buffer/stream mode vs `fd`.
  Invalid persisted state, trimmed buffers, short bitmaps and mode/fd mismatch
  set sticky `WRITER_ERROR_INVALID` before any write or bitmap access. Constructors reject
  zero-length buffers/scratch, short bitmaps and negative stream fds without
  modifying state/bitmaps. Swapping to a longer buffer continues at the
  persisted cursor; swapping to a shorter buffer than `used` is rejected.
- Buffer and fd streaming paths preserve #83 behavior, including partial bytes
  before `WRITER_ERROR_RANGE`, short-write retries, `EINTR` retries, sticky negative
  errors (a zero-byte write becomes `-5`) and idempotent `writer_finish`.
- `write_value` was migrated in full (not only the construction API). It
  streams parsed spans without allocation, drops whitespace, canonicalizes
  escaped strings, and enforces the same invalid-`Value` vs malformed-span
  stickiness as #83.
- Shared-buffer aliasing is rejected at runtime before any write. A new safe
  builtin `slice_overlaps(a, b)` reports whether the half-open byte ranges of
  two byte views/arrays intersect without reading memory or exposing pointers.
  `write_value` rejects every source/output overlap (same address, either
  direction, shifted/partial, compact or pretty, buffer or stream scratch) and
  all reader inputs (`key`/`string`/`number_raw`/verbatim/`write_value` `src`)
  are checked against `out`/scratch and all three bitmaps on each call. The
  three bitmaps must also be pairwise disjoint and disjoint from `out`/scratch.
  Disjoint ranges—including disjoint slices from one backing array—are
  supported and byte-identical to separate buffers. Rejections are sticky
  `WRITER_ERROR_INVALID` before any quote/comma/indent/newline output, bitmap mutation or
  stream flush; constructors return `WRITER_ERROR_INVALID` without touching
  state/bitmaps/output. Full details are in `spec/stdlib.md`.
- `writer_string_verbatim` rejects quotes, backslashes, control bytes and
  invalid UTF-8 before writing (including separators), and still emits valid
  preformatted ISO timestamps with literal `+` unchanged.
- For compatibility with System.Text.Json output: `WRITER_FLAG_DOTNET` (upper-case `\uXXXX`,
  HTML-sensitive/non-ASCII escaping) and `writer_string_verbatim` (UTF-8 raw,
  rejecting quotes/backslashes/controls). `flags` bit 0/1 remains
  compact/pretty.

### Public contract change

The old 160-byte `u8[]` handle API is replaced by `WriterState` plus
explicit bitmap/output/`fd` arguments, `writer_init_*` takes `flags`
(`WRITER_FLAG_PRETTY`, `WRITER_FLAG_DOTNET`) instead of `pretty`, and all
intersecting input/output/bitmap slice ranges are rejected at runtime with
sticky `WRITER_ERROR_INVALID`. Empty or disjoint ranges (including disjoint slices from
one backing array) are supported. Parser and read functions are unchanged;
`slice_overlaps` is added as a safe byte-view predicate. `spec/stdlib.md`
documents the API, overlap policy, error code and write boundary;
`tests/fixtures/json.zcr` is the portable contract regression.

## Acceptance and reproducible commands

```sh
# Shared safe fixture (also runs in core_acceptance on Linux/macOS/Windows)
./bin/zincar build tests/fixtures/json.zcr --safe --opt -o /tmp/std-json-fixture
/tmp/std-json-fixture
python3 -I -B tests/core_acceptance.py

# Byte-exact #83 reference comparison + overlap/bitmap-alias/verbatim regression
# + signal-interrupted/short-write stream flush
python3 -I -B tests/json_writer.py

# slice_copy / slice_overlaps native, LLVM and IR checks
python3 -I -B tests/safe_buffer.py

# Full compiler/test suite and frozen-seed cold bootstrap
./bin/zincar test -j 4 --trust --strict
python3 -I -B tools/bootstrap.py --cold

# Paired Writer performance comparison
python3 -I -B bench/std_json_writer_bench.py

```

`tests/json_writer.py` compares against a frozen copy of #83
(`tests/fixtures/json_writer_ref.zcr`) and compiles the same generated
transcript through both writers (`--safe --opt`), including `write_value`.
The overlap-contract test verifies supported disjoint slices against
independent buffers, rejects same-address/shifted/partial/pretty/tiny-scratch/
stream/construct-input overlaps before appending output or mutating bitmaps,
rejects bitmap-bitmap and bitmap-out aliases atomically, and verifies verbatim
invalid inputs do not append while timestamps keep literal `+`. The signal
stream test links an LLVM-backend C ABI wrapper and interrupts pipe writes
with `SIGALRM` while draining, verifying all 108,891 result bytes.

## Performance: #83 raw handle vs safe Writer

Same host/input/optimization (`darwin arm64`, Python 3.9.6, native `--opt`,
paired median of 7 process runs). The small-fixture timings were
collected before its fields and values were anonymized at the same lengths. `pure` for `small-object` is the constructor
document write; other pure columns are `write_value` over a pre-parsed root.
`parse+write` includes parsing the input each iteration. Peak RSS is the
whole measured process from `wait4/getrusage`; allocation is 0 B for both
writers (state, bitmaps and buffers are caller/stack owned). Outputs were
verified byte-identical for every workload (211, 141,059 and 124,891 bytes).

| workload | implementation | mode | us/doc | peak RSS KiB | alloc B |
|---|---|---|---:|---:|---:|
| small-object | #83 original | pure | 0.989 | 2368 | 0 |
| small-object | safe Writer | pure | 1.276 | 2384 | 0 |
| small-object | #83 original | parsewrite | 1.602 | 2352 | 0 |
| small-object | safe Writer | parsewrite | 1.721 | 2400 | 0 |
| zjq-big | #83 original | pure | 1081.938 | 2368 | 0 |
| zjq-big | safe Writer | pure | 1294.378 | 2384 | 0 |
| zjq-big | #83 original | parsewrite | 1729.235 | 2368 | 0 |
| zjq-big | safe Writer | parsewrite | 2006.482 | 2400 | 0 |
| reescape-strings | #83 original | pure | 1061.158 | 2368 | 0 |
| reescape-strings | safe Writer | pure | 1152.360 | 2400 | 0 |
| reescape-strings | #83 original | parsewrite | 1478.400 | 2368 | 0 |
| reescape-strings | safe Writer | parsewrite | 1529.875 | 2400 | 0 |

Ratios (new/old, lower is better): small-object pure **1.29x**, parse+write
**1.07x**; zjq-big pure **1.20x**, parse+write **1.16x**; reescape pure
**1.09x**, parse+write **1.04x**. Peak RSS difference is about 16 KiB
(0.7%); neither path allocates.

### Optimization notes

The first safe implementation (before overlap enforcement) regressed zjq-big
pure by ~30%: profile/IR comparison localized it to per-token overhead rather
than parse or re-escaping (big corpus has 16k unescaped strings and 12k
numbers, no escapes). Changes made without relaxing any safety boundary:

- single-read `w_bit_take`/`w_bit_take_clear` bitmap operations;
- batched `w_quoted_raw` fast path for unescaped parsed strings using one
  checked `slice_copy`, with original fallback for full/tiny buffers/streams;
- bulk `slice_copy` kept for token/run copies;
- runtime overlap validation uses branchless `slice_overlaps` lowering
  (boolean comparisons + bitwise AND, no branch labels) and inlined
  bitmap/out + input checks in `w_check`/`w_check_input`.

Overlap enforcement adds unavoidable per-call checks on construct/read calls
(raising small-object pure from ~1.13x to ~1.29x over #83); no public-entry
validation, overlap check, cursor/depth/bitmap check or safe indexing was
removed, and no hidden allocation was added. Remaining 4-29% (small-object pure
construct 1.29x; all parse+write and other pure rows 1.04-1.20x) is the cost
of safe bounds/explicit state/slice checks and runtime overlap validation.

## Implemented vs not done

- **Implemented**: complete safe Writer migration (construct API, buffer/stream
  with short-write/EINTR, `write_value`, validation, sticky errors, retry,
  runtime overlap/bitmap-alias rejection via safe `slice_overlaps`, verbatim
  invalid atomic rejection), `#83` byte-exact regression, portable fixture,
  overlap regression, signal stream test, and an optimized benchmark harness.
- **Not done / limits**: parser/read APIs untouched, no general borrow or
  lifetime system, no >32-byte records, and no hidden allocations. Overlapping
  source/output is rejected rather than supported (including compact same-buffer
  re-emission); supported shared-array layouts require disjoint byte ranges and
  overlap checks inspect the full passed slice ranges (bitmaps use their first
  32 active bytes after range checks).
