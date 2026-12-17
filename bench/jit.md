# macOS arm64 native JIT benchmark

Host: macOS 27.2.1 (Darwin 27.2.0), Apple Silicon arm64, Python 3.9.6, Apple clang 21.0.0.
Same machine, same stdin/input, warm toolchain and warm ordinary native build cache. Each value is
the median of 30 independent process launches (`tests/jit_bench.py`, `JIT_BENCH_REPEATS=30`);
peak RSS is from `/usr/bin/time -l` (the public CLI process tree). For the empty script no stdout
is produced, so first-output latency is not applicable.

| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB) |
| --- | --- | ---: | ---: | ---: |
| native (`zincar run`) | empty script | - | 34.59 | 1.5 |
| native (`zincar run`) | small stdin filter (1024 B) | 34.55 | 34.75 | 1.5 |
| jit (`zincar run --jit`) | empty script | - | 37.07 | 15.5 |
| jit (`zincar run --jit`) | small stdin filter (1024 B) | 34.95 | 37.42 | 15.5 |

Notes: the JIT path pays the Python public-driver footprint and runs the native `jitc` compiler per
invocation (no cached executable/cache file is written). Peak RSS reported for the native row is
the final exec'd standalone image after `bin/zincar run` replaces the Python driver; the JIT row
keeps that Python driver alive while the separate runner process runs. The JIT compiler child and
runner each peak at about 2.4 MiB RSS when measured alone.
