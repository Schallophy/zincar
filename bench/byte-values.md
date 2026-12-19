# Local byte-value costs

On an Apple Silicon host, build the same fixture using the native backend:

    bin/zincar build bench/byte_values.zcr --safe --opt -o .build/byte-values-bench
    .build/byte-values-bench

The fixture fills a 128 KiB value, retains a mutable copy and a read-only
snapshot, changes one coordinate in the copy, then performs 1,048,576
exclusive, in-capacity writes. It checks both unchanged owners and the final
mutated contents. Coordinates are expressed in ordinary Zincar source rather
than built into the language. Timing intervals include adjacent reads of the
monotonic clock, so the shortest interval is not the incremental cost of
retaining by itself.

Native timing is a diagnostic, not a gate. The IR regression independently
checks actual backing reuse and allocation/free events: taking the copy and
snapshot and writing exclusively in capacity issue no new mappings, shared
writes detach, and injected allocation failures preserve both bytes and
sharing. It also exercises appending an odd-length payload through a
storage-sharing snapshot and rejects appending from the same owner.
