# Native Linux zscan runtime baseline

```sh
./bin/zincar build experiments/real-project/zscan.zcr -o /tmp/zscan-default
./bin/zincar build experiments/real-project/zscan.zcr -o /tmp/zscan-opt --opt
python3 -I -B bench/zscan_runtime.py /tmp/zscan-default /tmp/zscan-opt
```

Requires Linux and a C compiler for the same minimal `wait4` helper used by
the zjq benchmark. The fixtures are generated before timing: 32 nested
directories with 1,024 text files (32 MiB total) and 32 ignored binary
files. Empty-pattern mode walks and sorts names but does not read their
contents. Content mode uses the same tree, with a match at the end of
128 files, forcing a scan of the contents rather than a first-byte hit.
The two timings include their own startup, walk, sorting, and captured output;
subtracting them would not isolate just the matching loop. The script warms
both modes, balances and randomizes run order, and checks all results against
independently sorted fixture paths, including output and exit status.

On shared Linux x86-64 at `6165c6c`, two independent 40-pair runs
showed 37,416→28,070 executable bytes (−25.0%) and unchanged measured peak RSS
(128 KiB). Empty-pattern paired changes were −1.2% and −1.3%. Content paired
changes were **+4.8% and +4.6%** (slower), with default/optimized medians
209/218 ms and 207/218 ms respectively. This is one warm fixture on one shared
host; it is a useful lead to isolate the optimizer pass, not a CI threshold
or a statement about all searches.
