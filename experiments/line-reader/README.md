# Caller-buffered line reader

Use `use line_reader` with `--module-source lib/line_reader.zcr`. With `init(fd)` and `next`, the caller
manages an already open, blocking descriptor (such as stdin). To read a path
without a numeric descriptor, open it with `file_open_read(path)`, use
`init_file()`, and pass `mut file` as the second argument to `next_file`.
Keep the same File and scratch storage for successive lines. The reader does
not close the loan; its caller owns deterministic cleanup. The real filter
uses a growing variant of this File path for named inputs and retains its
raw stdin path.

- **Per-call check.** `next` rejects overlapping scratch and destination byte ranges with `Failed(-22)` before I/O or mutation. Same-start, partial overlaps, and containment are rejected. Adjacent ranges and empty destination slices are accepted. Retry with a disjoint destination, whose capacity can vary by call.
- **Across calls.** Keep using the same nonempty scratch storage, preserve its prefetched bytes, and leave the descriptor position alone while using the reader. A refill can fetch bytes from later lines.

```zincar
use std.io
use line_reader

fn consume(fd: i64) i64 {
    var reader = line_reader::init(fd);
    var scratch: [8192]u8 = [];
    var payload: [16384]u8 = [];
    while (1) {
        match (line_reader::next(mut reader, view_mut(scratch), view_mut(payload))) {
            case Line(n, ending) { /* consume payload[0..n] using ending */ }
            case End() { return 0; }
            case Overlong() { continue; }
            case Failed(code) { return code; }
        }
    }
    return 0;
}
```

- `Line(n, ending)` gives the payload byte count. `LF`, `CRLF`, and `UNTERMINATED` identify the ending. Only the CR immediately before LF is removed. A CR immediately before EOF stays in the payload. A blank physical line yields `Line(0, ending)`.
- `End()` means EOF with no remaining record. It is sticky. No empty record is synthesized after a final LF.
- `Overlong()` means the payload exceeded `len(out)`. The reader consumes through LF or EOF before returning, so another call begins with the next physical line, or EOF. A record of exactly `len(out)` bytes fits with any ending. A zero-length output slice accepts blank physical lines.
- `Failed(code)` reports negative errno. Interrupted reads (`EINTR`) retry. Any other read failure is sticky and takes precedence over `Overlong`, including while draining. Invalid buffers or cursor bounds return `-22` before reading and leave the reader unchanged. After a failed or overlong result the destination may contain an incomplete prefix, and callers must use it only after `Line`.

The library adds a 32-byte scalar record and uses the existing checked read and slice-copy primitives. It allocates no heap storage and returns no view into scratch. Each accepted payload byte goes once from scratch to the destination, in contiguous spans when possible. The implementation defers at most one CR across a refill. It skips copies after detecting overflow and scans for the next LF. The library derives its fixed limit from the supplied slice. The JSONL
frame-only example uses an 8 KiB scratch buffer and a 256 KiB destination.

## Line filter

```sh
./bin/zincar build experiments/line-reader/line-filter.zcr --safe --opt \
    --module-source lib/decimal.zcr --module-source lib/line_reader.zcr -o line-filter
./line-filter 'needle' file.txt
./line-filter --max-line-bytes 1048576 'needle' -
./line-filter -- --max-line-bytes file.txt  # search for the literal option spelling
```

The filter matches raw byte substrings, not Unicode characters, and accepts
stdin when the path is omitted or `-`. The needle is borrowed from the
process arguments without a scratch copy or a filter-specific size cap.
An empty needle matches every line. The line buffer grows as needed and
reuses capacity across records; allocation and platform limits still apply.

`--max-line-bytes N` is an optional leading nonnegative decimal payload
limit (up to 9223372036854775807). LF and CRLF endings do not count; a
bare CR before EOF does. The filter stops on the first over-limit line
or input error and reports the one-based physical line number. It does
not emit any bytes for that failing input line; earlier output stays.
Matches are written with LF, including a final unterminated match.

## Compare the same tools

The original audit sources are available in commit `a05e25bd0dc2d258d0ca1aa1b856ca424a561b71`. Both examples now initialize a reader instead of clearing a two-word cursor themselves. The filter consumes the normalized payload directly and writes LF. The JSONL `--frame-only` path uses the reported ending to preserve LF/CRLF and adds LF to a final unterminated record. A bare CR at EOF is now preserved by the filter. Both examples count the capacity in payload bytes, which lets an exact-fit CRLF line through. The existing `lib/lines.zcr` helper retains its original byte and capacity behavior for its other callers.

From the repository root on POSIX, use the baseline commit to regenerate the original CLI pair, then compare with the migrated pair.

```sh
python3 -I -B tests/core_acceptance.py

b=$(mktemp -d)
mkdir -p "$b/before" "$b/after" experiments/line-reader-baseline
for tool in line-filter jsonl-transform; do
    git show "a05e25bd0dc2d258d0ca1aa1b856ca424a561b71:experiments/line-reader/$tool.zcr" \
        > "experiments/line-reader-baseline/$tool.zcr"
    ./bin/zincar build "experiments/line-reader-baseline/$tool.zcr" --safe --opt \
        --module-source lib/decimal.zcr --module-source lib/line_reader.zcr -o "$b/before/$tool"
    ./bin/zincar build "experiments/line-reader/$tool.zcr" --safe --opt \
        --module-source lib/decimal.zcr --module-source lib/line_reader.zcr -o "$b/after/$tool"
done
python3 -I -B experiments/line-reader/bench.py "$b/before" "$b/after"
```

The native regression runs in default and optimized checked modes on all supported native CI jobs. It checks a pipe that must emit its first line before receiving more data, split CRLF, empty lines, exact fit, a 96 KiB payload, both kinds of final record, overflow recovery, read failure during overflow drain, and retry after rejected aliases with both prefetched lines intact. It also checks the real filter and frame-mode outputs.

## Throughput

Apple A18 Pro, macOS ARM64, native `--safe --opt`. Median of five runs per binary after warm-up, alternating baseline and migrated runs, with input from a temporary file through stdin and output to `/dev/null`. Records all match the filter. These are end-to-end rates, including matching, output calls and process launch.

| Tool | Input | Before | After |
|---|---:|---:|---:|
| Line filter | 64-byte LF records, 64 MiB | 36.7 MiB/s | 36.5 MiB/s |
| JSONL frames | 64-byte LF records, 64 MiB | 35.0 MiB/s | 35.1 MiB/s |
| Line filter | 96 KiB LF records, 72 MiB | 487.9 MiB/s | 474.9 MiB/s |
| JSONL frames | 96 KiB LF records, 72 MiB | 492.0 MiB/s | 535.5 MiB/s |

### Short-record rerun with overlap validation

The original migration measurements above are historical. To isolate the new
overlap check, build both tools with native `--safe --opt` at
`327f80f9b64f5b9d3b20f86c6a804a638bd68698` and at the current revision, then run
`python3 -I -B experiments/line-reader/bench.py PREVIOUS_BIN_DIR CURRENT_BIN_DIR --short-only`.
On the same host and 64 MiB workload, the line filter measured
33.0 → 32.0 MiB/s (−2.9%) and frame mode measured 24.6 → 26.9 MiB/s (+9.4%).
These are end-to-end measurements for this run.
