# Bounded stream I/O

Use `use stream` with `--module-source lib/stream.zcr`. `stream::copy(src, dest, scratch)` copies
until EOF using a caller-owned, nonempty `readonly u8[]` scratch buffer. Both descriptors
are borrowed. `stream::copy_file(path, dest, scratch)` opens and closes its own
read descriptor, and borrows the output. Neither API requires loading the whole
file or finding a file size in advance.

Both return 0 on success or a negative normalized error. Empty scratch is invalid
for `copy`; a read that is interrupted is retried. A short output write continues
from the next byte; no forward progress is reported as an I/O error. On failure,
a prefix may already have been emitted. These helpers use blocking I/O and do
not retry a would-block result, make atomically visible changes, or flush to disk.

`examples/zcat.zcr` demonstrates a reusable 16 KiB scratch buffer, binary
concatenation, and a nonzero exit for missing/unreadable inputs. On POSIX:

```sh
./bin/zincar build examples/zcat.zcr -o /tmp/zcat --safe --module-source lib/stream.zcr
/tmp/zcat file1 file2
./bin/zincar test acceptance
```

On Windows the same acceptance suite uses the installed source-build tools
through `bin\zincar.cmd`.
