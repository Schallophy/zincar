# Native Linux zjq runtime baseline

This measures an already-built program, not the compiler or its cache.

```sh
./bin/zincar build experiments/real-project/zjq.zcr --raw \
    --module-source experiments/real-project/jsonparse.zcr \
    --module-source experiments/real-project/jsonchars.zcr -o /tmp/zjq-default
./bin/zincar build experiments/real-project/zjq.zcr --raw --opt \
    --module-source experiments/real-project/jsonparse.zcr \
    --module-source experiments/real-project/jsonchars.zcr -o /tmp/zjq-opt
python3 -I -B bench/zjq_runtime.py /tmp/zjq-default /tmp/zjq-opt --pairs 60
```

The script builds a minimal Linux child-RSS probe with `cc`; it does not time
the probe. Separate `wait4` samples report each native child's resident peak,
not Python's cumulative child high-water or the virtual memory reservation.
Times include process startup, input file access and captured compact output.
A tiny JSON case is startup-heavy; the 238 KB case adds substantial parsing
and rendering. Neither is a pure per-call parsing benchmark. Inputs are warmed
before sampling, outputs must match the expected bytes on all timed runs, and
pair order is balanced and seeded. No CI threshold is derived.

On shared Linux x86-64 at `89a3907`, the executable shrank from 55,862 to
46,760 bytes with `--opt` (16.3%). Large-case median peak RSS remained 2,688 KiB.
Across separate 40- and 60-pair trials the large case improved about 2–3% by
paired median, with large scheduler outliers. Startup changes swung from
about 1% to 7%; do not claim a stable startup improvement from this host.
