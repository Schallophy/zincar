# Call-site mutable borrow: validation and Writer notes
> Status: the full safe Writer migration is implemented in this branch; see [std-json-writer.md](std-json-writer.md). The isolated experiment below is retained as historical notes.


This change adds only the first conservative call-site mutable borrow for
named local record values. It does not add a general borrow checker, change
ordinary record layout/ABI, raise the 32-byte by-value record limit, or modify
the JSON Writer reference branch.

## Contract and tests

The implemented rules are in [spec/v0.md §3.27](../spec/v0.md#327-call-site-mutable-borrow-of-record-values-first-version)
and [spec/mutable-borrow.md](../spec/mutable-borrow.md). Summary:

- syntax: parameter `name: mut Record`, explicit call `f(mut owner)`;
- owner: named local `var` record, or a borrowed parameter forwarded to a
  direct known same-type helper; whole-owner granularity only;
- left-to-right argument evaluation, exclusive from the borrow position
  through the call; later arguments cannot reach the owner; different owners
  in one call and sequential calls are allowed;
- callee reads/writes normal fields in place; borrowed record cannot be
  copied, stored, returned, rebound or passed to FFI/built-ins/unknown/unsafe/
  generic/indirect calls; forwarding pauses the parent loan and resumes after
  the helper returns;
- callee `defer` cleanup and `?` early-return cleanup run while the callee
  still holds the loan, before the caller resumes;
- IR lowers the borrow to the existing one-slot address convention and ordinary
  field loads/stores; no full-record copy and no hidden heap allocation.

`tests/borrow.py` covers native (default/`--safe`/`--safe --opt`), LLVM
(default/`--opt`), frozen IR interpreter, compile-time rejection cases and IR
shape; `tests/fixtures/borrow-mut.zcr` and `borrow-try.zcr` are also in
core acceptance for Linux/macOS/Windows native runs, and Windows installation
uses the installed compiler for IR and rejection checks. Commands:

```sh
python3 -I -B tests/borrow.py
python3 -I -B tests/core_acceptance.py
./bin/zincar test -j 4 --trust --strict
python3 -I -B tools/bootstrap.py --cold
```

## Isolated #83 JSON Writer experiment

The JSON Writer reference branch was
not modified. An isolated copy was made under the ignored
`.build/validation/writer` directory:

- `orig_json.zcr`: exact Writer portion of #83 `lib/json.zcr` (160-byte
  handle containing buffer pointer/capacity/fd/bitmaps, raw `ptr` inside the
  original module);
- `bjson.zcr`: borrowed variant. State no longer stores the output/scratch
  pointer, capacity or fd. A 32-byte `WState { used, depth, err, flags }` is
  borrowed at the call site; output/scratch `[]mut u8` slices and fd are
  explicit parameters; the three 256-bit maps (`seen`, `kind`, `want`) are
  separate 32-byte caller-owned bitmap slices. All adapted internals are safe
  Zincar and forward `mut st` to direct helpers; no unsafe wrapper is added;
- `vjson.zcr`: by-value safe control with the same 32-byte `WState`,
  output/bitmap slices and algorithm, but each call takes and returns the state
  record by value (ordinary existing value semantics) instead of borrowing it.

The full 104/160-byte state is therefore not needed: splitting the small cursor
record from independent bitmap slices keeps every record at 32 bytes. The
isolated experiment covers the Writer construction interface
(init/begin/end/key/string/null/bool/i64/number_raw/finish) in buffer and
small-buffer streaming modes; the parsed-span `write_value` traversal path
was not ported in this isolated run, so no full `lib/json` migration is
claimed and #83 remains untouched.

### Byte-exact checks

All three implementations produced the same 1,137-byte transcript over:

- normal compact document (142 bytes) and pretty document (213 bytes), with
  escaped quote/backslash, UTF-8 text, negative and i64-min integers,
  booleans/null/nested containers and a raw number;
- 200-level nested arrays (401 bytes);
- error cases: end-object inside array (`-22`), key outside object (`-22`),
  invalid UTF-8 string (`-84`), invalid raw number (`-22`), double root value
  (`-22`), duplicate key before value (`-22`), and 4-byte buffer overflow
  (`-34`), including partial output bytes before failure;
- small-buffer streaming through fd 1 with a 13-byte scratch slice: 213 bytes
  output, byte-identical to each other and to the pretty buffer-mode output.

### Performance

darwin arm64, Python 3.9.6, native `--safe --opt`; same harness, same
213-byte pretty-off document written into a 4 KiB caller buffer, 200,000
iterations per run, median of 7 process runs (includes small process startup):

| implementation | median wall time | us/doc | relative |
|---|---:|---:|---:|
| original #83 Writer (raw handle) | 142.92 ms | 0.715 | 1.00x |
| by-value safe record control | 282.78 ms | 1.414 | 1.98x |
| borrowed record variant | 178.53 ms | 0.893 | 1.25x |

The borrowed variant is about 1.58x faster than the by-value control and
about 1.25x slower than the original raw-pointer handle because it still pays
safe slice indexing, explicit bitmap work and per-byte checks. This Writer
experiment measures its own workload; it does not reuse the `slice_copy`
microbenchmark or claim that microbenchmark as Writer speedup.

## Implemented vs design-only

- **Implemented**: call-site mutable borrow syntax/semantics/checks, forwarding
  suspension, defer/? ordering, IR in-place lowering, tests across native/
  LLVM/IR and platform CI, isolated Writer construction/streaming acceptance
  and performance measurement.
- **Not implemented / design only**: general lifetimes/borrow checker, shared
  read-only loans, field-level splitting, stored/returned borrows, heap/aggregate
  provenance, borrow-only large records, and full #83/DWS migration.
