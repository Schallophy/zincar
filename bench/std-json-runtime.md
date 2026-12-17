# `std:json` runtime benchmark
> Note: these numbers measure the original #83 raw-handle writer. The migrated safe writer comparison (pure write, parse+write, RSS, bytes) is in [std-json-writer.md](std-json-writer.md).


Run `python3 -B bench/std_json_bench.py` from the repository root. It builds
`bench/std_json_bench.zcr` (`std:json`) and `bench/jsonparse_bench.zcr`
(`experiments/real-project/jsonparse.zcr` tree parser plus a compact tree
writer) with native `--opt`, and runs them alternately with Python 3 stdlib
`json` in a worker subprocess. Each cell is the median of 7 paired runs.

Three workloads:

- **small-object**: a synthetic object (211 bytes, Unicode text,
  timestamps), 50,000 iterations per sample. This is the latency case.
- **zjq-big**: `experiments/real-project/corpus/valid/big.json` (141,059 bytes,
  many small objects/arrays/strings/numbers), 30 iterations per sample.
- **reescape-strings**: an array of 1,800 strings (134,791 bytes) mixing quotes,
  backslashes, control escapes, `\uXXXX`, surrogate pairs and raw UTF-8, 30
  iterations per sample. Write timing includes decoding/re-encoding the string.

The mature comparison is Python's stdlib `json`, implemented by the C
accelerator `_json` (parser/scanner plus `dumps` encoder), chosen because it is
widely deployed, available on every CI host without adding a dependency, and
covers the complete JSON grammar/UTF-8 behavior. Python write timing includes
`json.dumps(..., ensure_ascii=False, separators=(",", ":")).encode("utf-8")`, matching the
native byte output.

Columns: parse and write are wall-clock microseconds per document. Peak RSS is
the whole measured process from `wait4`/`getrusage` (`ru_maxrss`, normalized to
KiB); Python includes its interpreter (the delta above a bare interpreter is
shown below). Allocation is the storage requested by the operation: `std:json`
does no allocation; the tree parser uses the smallest caller-owned arena slice
that accepts the document (found by binary search, counted on parse; its writer
reuses that tree); Python is the `tracemalloc` peak during one parse / one
write. The documented output length matched across all three implementations
for every workload.

## Results

The small-fixture timings were collected before its fields and values were
anonymized at the same lengths.

Host: darwin arm64, Python 3.9.6, native `--opt`, paired median of 7 runs.

| workload | implementation | parse us/doc | write us/doc | peak RSS KiB | parse alloc B | write alloc B |
|---|---|---:|---:|---:|---:|---:|
| small-object | std:json | 0.715 | 1.166 | 2320 | 0 | 0 |
| small-object | jsonparse.zcr tree | 1.031 | 0.942 | 2352 | 960 | 0 |
| small-object | Python json | 2.247 | 2.887 | 18736 | 3370 | 2883 |
| zjq-big | std:json | 826.251 | 1452.776 | 2320 | 0 | 0 |
| zjq-big | jsonparse.zcr tree | 1108.331 | 746.903 | 3888 | 1576296 | 0 |
| zjq-big | Python json | 1465.099 | 1912.779 | 20544 | 1018022 | 1669524 |
| reescape-strings | std:json | 436.228 | 1206.442 | 2320 | 0 | 0 |
| reescape-strings | jsonparse.zcr tree | 695.747 | 566.110 | 2544 | 208800 | 0 |
| reescape-strings | Python json | 617.785 | 362.171 | 20112 | 1038454 | 1087288 |

Python RSS delta above a bare interpreter (with `json` imported): small-object
4864 KiB, zjq-big 6672 KiB, reescape-strings 6240 KiB.

## Reading the numbers

- `std:json` parse is net faster than the tree parser on all three workloads
  while allocating nothing: about 0.63x-0.75x the tree parser's time. It is
  also faster than Python's C-backed `json` scanner on all three.
- `std:json` peak RSS is flat (~2.3 MiB including the benchmark's 256 KiB input
  and 512 KiB output buffers); the tree parser grows with arena bytes (up to
  ~1.58 MiB arena on zjq-big), and Python pays ~19-21 MiB resident including
  the interpreter.
- The tree parser writes about 1.3x-2.2x faster than `std:json`. Write-only
  timing is not a fair whole-pipeline comparison: the tree parser already
  decoded strings into its arena during parse, while `std:json` write must
  decode escaped strings and revalidate/copy raw spans on demand. Counting
  parse+write, `std:json` is within roughly 0.95x-1.3x of the tree parser and
  well ahead on memory.
- In `std:json` the measured hotspot is the writer's per-byte state/escape path
  and string re-encoding, not JSON structural scanning. Small-object at 0.7 us is
  dominated by call/setup costs; there is no evidence that SIMD would pay for
  itself there. On large documents, a SIMD scanner for long ASCII/fast-path
  runs could reduce parse time, but the scalar scanner is already ~170 MB/s and
  faster than the tree baseline and Python; SIMD was therefore intentionally
  not added in this round. The first optimization already supported by the
  measurements was the one-pass `write_value` scanner and batched writer runs
  in `lib/json.zcr`, not vectorization.