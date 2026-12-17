# Caller-buffered line reader

Import `lib/line_reader.zcr` by its path. A reader borrows an already open, blocking descriptor. Keep the same nonempty scratch storage and reserve it for that reader, since a refill can fetch bytes from later lines. Use a disjoint caller-owned destination slice, which may vary from one call to the next. The caller closes the descriptor and decides what to emit on each result.

```zincar
import "../../lib/line_reader.zcr";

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
- `Failed(code)` reports negative errno. Interrupted reads (`EINTR`) retry. Any other read failure is sticky and takes precedence over `Overlong`, including while draining. An empty scratch slice or inconsistent cursor bounds returns `-22` before reading. After a failed or overlong result the destination may contain an incomplete prefix, and callers must use it only after `Line`.

The library adds a 32-byte scalar record and uses the existing checked read and slice-copy primitives. It allocates no heap storage and returns no view into scratch. Each accepted payload byte goes once from scratch to the destination, in contiguous spans when possible. The implementation defers at most one CR across a refill. It skips copies after detecting overflow and scans for the next LF. The examples choose an 8 KiB scratch buffer and a 256 KiB destination. The library derives its limit from the supplied slice.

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
    ./bin/zincar build "experiments/line-reader-baseline/$tool.zcr" --safe --opt -o "$b/before/$tool"
    ./bin/zincar build "experiments/line-reader/$tool.zcr" --safe --opt -o "$b/after/$tool"
done
python3 -I -B experiments/line-reader/bench.py "$b/before" "$b/after"
```

The native regression runs in default and optimized checked modes on all three supported CI hosts. It checks a pipe that must emit its first line before receiving more data, split CRLF, empty lines, exact fit, a 96 KiB payload, both kinds of final record, overflow recovery and read failure during overflow drain. It also checks the real filter and frame-mode outputs.

## Throughput

Apple A18 Pro, macOS ARM64, native `--safe --opt`. Median of five runs per binary after warm-up, alternating baseline and migrated runs, with input from a temporary file through stdin and output to `/dev/null`. Records all match the filter. These are end-to-end rates, including matching, output calls and process launch.

| Tool | Input | Before | After |
|---|---:|---:|---:|
| Line filter | 64-byte LF records, 64 MiB | 36.7 MiB/s | 36.5 MiB/s |
| JSONL frames | 64-byte LF records, 64 MiB | 35.0 MiB/s | 35.1 MiB/s |
| Line filter | 96 KiB LF records, 72 MiB | 487.9 MiB/s | 474.9 MiB/s |
| JSONL frames | 96 KiB LF records, 72 MiB | 492.0 MiB/s | 535.5 MiB/s |
