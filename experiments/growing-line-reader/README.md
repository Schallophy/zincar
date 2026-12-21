# Growing physical-line reader: contract and independent acceptance

The fixed and growable reader APIs use the same physical-line framing,
with distinct resource and recovery contracts. These fixtures use only
safe client code and no compiler test switches.

## API

Keep `line_reader::next(mut reader, scratch, out)` unchanged for callers
that choose a hard destination size, zero allocation and an explicit
`Overlong`-then-recover policy.

Use `next_growing(mut reader, scratch, mut line)` for scripted/ordinary
input processing. It accepts the same already-open blocking descriptor and
the same nonempty, reusable read scratch. Declare the output once using
`let line = owned_bytes()` for automatic growth, or e.g. `owned_bytes(65536)`
to enforce a caller-selected byte ceiling. The default does not silently
impose another line-length cap. A ceiling counts payload bytes, not LF/CRLF
or process RSS. Growth can temporarily retain the old and new allocation.
Explicit reserve before the loop is optional; short repeated lines should
require no per-line allocation after capacity has warmed.

The growing result has only `Line(count, ending)`, `End()`, and
`Failed(code)`. It does not return a view or lengthless byte handle. The
line's bytes are valid after a successful `Line` and until the next call
with that owner or its mutation/release; users can read a few bytes with
`bytes_read` or copy deliberately. Same CRLF normalization and bare-CR rules
as fixed mode, same zero-byte blanks, same sticky EOF, same retry on EINTR.

### Failure and a pipe's position

- Invalid scratch or invalid cursor is `Failed(-22)` before mutation/I/O.
- A validated call clears its previous output before reading. When capacity
  or signed byte-count limits are hit it stops with sticky `Failed(-34)`;
  when growth cannot allocate it returns the allocator's negative status
  (e.g. `-12`). A non-EINTR I/O failure is likewise sticky. A negative
  status is never promoted to successful prefix output. Discard the partial
  payload's logical length; retain any reusable capacity. The last successful
  record is not retained once a new valid read has begun.
- This operation does **not** drain past the failure to look for LF. A pipe
  cannot rewind: it may have consumed part of this line and refilled scratch
  past its boundary. Later calls with this reader must repeat the error without
  reading again or presenting subsequent records as complete. A new reader
  on the same nonseekable descriptor is not a resume operation at the failed
  line. Use the fixed reader's documented recovery path when continuing after
  a rejected record is the desired policy. No guarantee of recovery by
  passing a bigger owner after an error.

### Implementation seam and ordinary use

The growing scanner returns a scalar fragment (stop cursor, payload run
length, LF/CRLF and deferred-CR flags) over the already-read block. The
growing driver appends that payload before advancing to another block.
The fixed reader preserves its original inlined scanner and no-allocation
path: using the same out-of-line fragment helper measured about 2.4% overhead
on short lines. Both paths share the public Reader state and line-ending
constants; shared byte-oracle fixtures check their common framing and
buffer boundaries. The growing reader does not call fixed `next` and retry
after `Overlong`.

The growing reader itself requires only checked temporary `mut OwnedBytes`,
`bytes_clear`, `bytes_append` from existing scratch slices, and `bytes_len`.
A borrowed consumer must never free/reassign/store/return the owner and the
reader returns no slice. A simple, allocation-aware stream filter can inspect
only the bytes it needs. For example, select comment records from standard
input and emit one marker for each match:

```zincar
use std.io
use line_reader

fn main() i64 {
    var reader = line_reader::init(io::STDIN);
    var scratch: [8192]u8 = [];
    let line = owned_bytes(); // or owned_bytes(65536) for untrusted input
    while (1) {
        match (line_reader::next_growing(mut reader, view_mut(scratch), mut line)) {
            case Line(n, _) {
                if (n > 0 && bytes_read(line, 0) == 35) {
                    if (io::write_line(io::STDOUT, "comment") < 0) { return 1; }
                }
            }
            case End() { return 0; }
            case Failed(_) {
                io::write_line(io::STDERR, "input stopped before a complete line");
                return 1;
            }
        }
    }
    return 1;
}
```

A filter that forwards the **whole** line currently needs a full intentional
copy when using `bytes_copy_to`, or per-byte reads when using a fixed smaller
output window. Neither is the target ordinary full-line API. If the benchmark
or a real consumer needs scalable forwarding, prefer a narrow
`bytes_copy_range_to(owner, offset, dst)` (bounds checked, short copy or
explicit status, no escaped view) and a reusable small output window. It
can be added separately after demonstrating the bottleneck. A compiler
checked scoped slice is another possible follow-up, but it is not required
by this reader or assumed available; do not “temporarily” expose a naked view.

## Acceptance matrix

`verify_bench.py` builds the fixed compatibility probe via the public
`zincar build --safe --opt` command. Independent Python framing describes
expected bytes, not the reader's internal buffers. It checks binary/NUL
input, no synthesized EOF record, split CRLF at 8 KiB, exact fixed boundary
with CRLF, bare CR at EOF, a 96 KiB record, failure without a partial record,
and a real asynchronous pipe that must emit before EOF/remaining input.
Digest mode verifies bytes at both ends of each record, count and ending
without performing a write per record.

Pass the growing-reader probe executable via `--candidate`.
It must support `--frames`, `--digest`, plus `--frames-limit` (8192-byte
owner cap) and `--frames-zero` (0 byte). Verify common framing, live pipe
handshake, lines longer than fixed maximum, blank records under cap 0,
exact cap CRLF, zero-cap EOF bare CR, and no partial or subsequent output
on a rejected record. Also add executable internal regressions:

- Read return sequences with EINTR before first successful refill, between a
  CR and LF, and before EOF; both policies retry without miscounting.
  Inject these return values deterministically in IR, and retain actual
  native pipe tests. Add a real POSIX signal-interrupted read only if
  reliable on supported POSIX hosts; do not require POSIX signals on Windows.
- Inject allocator failure during growth of a **later** fragment on a pipe,
  after successful earlier records. Check sticky errno, zero logical
  payload, no subsequent input read, no truncated record, and cleanup.
  Do not induce host OOM. For arbitrary I/O-error and limit tests verify
  sticky state and prior delivered records, not just the process exit code.
- Count allocator calls via IR host interception: one reusable buffer, first
  line grows, equal/smaller following records allocate zero; buffer ceiling
  and invalid-input rejections perform no hidden allocations. Tag peak
  allocation during resize separately from steady state; process RSS does
  not prove the absence of allocations.
- Compare fixed and growing outputs against the same byte oracle (including
  actual short-read split cases) on installed native Windows and POSIX.
  Execute the unmodified fixed-reader tests and cross-target compilation,
  run normal native and `--safe --opt` for new entry points, and run
  original-seed cold self-bootstrap. Report any backend not executed.

## Reproduce the paired benchmark (current repository only)

```sh
build=$(mktemp -d)
git show 10bf0ed182ed1060d3c06dd448980ea7ad0e2807:lib/line_reader.zcr > "$build/line_reader.zcr"
cp experiments/growing-line-reader/fixed-probe.zcr "$build/stock.zcr"
./bin/zincar build "$build/stock.zcr" --safe --opt \
    --module-source "$build/line_reader.zcr" -o "$build/stock"
./bin/zincar build experiments/growing-line-reader/growing-probe.zcr --safe --opt \
    --module-source lib/line_reader.zcr -o "$build/growing"
python3 -I -B experiments/growing-line-reader/verify_bench.py --stock "$build/stock" --candidate "$build/growing" --repeats 13 --mib 48
```

The internal timer starts after initialization and optional pre-reserve and
page touch. Both readers use stdin and the same constant-size digest per
line, not a full copy to another output buffer. The harness checks the
digest on each run and reverses mode order on alternate repetitions. It
reports setup separately and compares first-maximum latency with and
without pre-reserve. These times are not full-output throughput.
`tests/growing_line_reader.py` verifies zero allocations in the measured
pre-reserved loop by observing actual mem_alloc calls in the same emitted IR.

Apple Silicon macOS, native `--safe --opt`, 13 runs per mode and 48 MiB
per workload. Loop medians and observed ranges (same checked digest):

| Input | Stock fixed | Preserved fixed | Growing, pre-reserved | Growing, initially empty |
| --- | ---: | ---: | ---: | ---: |
| 64-byte LF records, ns/line | 132.3 [130.7–138.3] | 131.6 [130.0–135.5] | 133.4 [130.5–135.2] | 132.4 [129.7–135.4] |
| Mixed up to 96 KiB, µs/line | 44.75 [44.39–49.53] | 44.66 [44.06–45.66] | 44.55 [43.81–45.92] | 44.82 [43.74–49.03] |

The paired growing/stock medians are +0.9% and −0.1%, respectively; this
does not demonstrate a meaningful steady-state slowdown. On the mixed
input, first-maximum latency was 178.8 µs with reserve vs 242.3 µs starting
empty; reserve and page-touch setup outside the timer took 54.9 µs. IR
allocation tracing counted one pre-reserve and no loop allocations; from
empty the long first record grew in six steps, with no allocations in
subsequent records. These figures do not measure read/write throughput
with complete output, nor are they cross-platform performance claims.
