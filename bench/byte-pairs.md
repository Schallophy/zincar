# Byte-pair value costs

Run a checked, optimized native executable, without timing installation or
script compilation:

```sh
dir=$(mktemp -d)
./bin/zincar build bench/byte_pairs.zcr --safe --opt -o "$dir/byte-pairs"
for i in 1 2 3 4 5; do "$dir/byte-pairs" >/dev/null; done
for i in 1 2 3 4 5 6 7 8 9 10 11; do "$dir/byte-pairs"; done
```

The fixture fills 65,536 pairs (131,072 payload bytes), retains a mutable
copy and a read-only snapshot, first edits the shared copy, then performs
1,048,576 exclusive edits at the original capacity. Its checks confirm the
original and snapshot did not change. Each time is a monotonic-clock
difference taken inside the same process, after input construction.

Example Apple Silicon development run, 11 processes after five warm-up
executions (not a performance guarantee or a CI threshold):

| operation | median | range |
| --- | ---: | ---: |
| retain copy + snapshot | 208 ns | 167–291 ns |
| first shared edit, detaching 131,072 bytes | 76.3 µs | 45.9–99.6 µs |
| 1,048,576 exclusive edits | 2.60 ms | 2.14–3.25 ms |

The retain time includes timer overhead and is too small to use as a
standalone throughput comparison. The IR-side ownership test separately
checks backing addresses and allocator events: retain/read and exclusive
edits in capacity introduce **zero mappings**; detaching a shared buffer
introduces one mapping and copies its initialized prefix. The fixture does
not imply a generic container layout or a bound on allocation latency.
