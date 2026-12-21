# Developer performance baseline

Run this optional benchmark from a full Git checkout. It supports native
Linux x86-64 and both macOS architectures. It installs a **tracked-only
snapshot of the selected commit** in a temporary directory, separate from
existing installed tools and build caches. The input fixtures come from the
benchmark driver checkout so two compiler revisions use the same workload;
their checksums are recorded separately. The installed Zincar script
`bench/developer_input.zcr` writes exactly the historical
`Random.getrandbits(8)` byte stream and Python checksums it outside timing.
When an older `--ref` lacks this script, setup separately installs the
benchmark driver revision to run the generator. No source-install time is included
and the benchmark is not a CI threshold. Run only trusted source revisions:
setup builds and runs their compiler and launcher.

```sh
rev=$(git rev-parse HEAD)
python3 -I -B bench/developer_baseline.py --ref "$rev" \
  --runs 9 --warmup 2 --bytes 1048576 --seed 42 \
  --backend native --opt > baseline.json
```

Compare two reports on the **same machine**, with the same input, seed,
flags and harness sources. The JSON includes exact compiler commit and
binary hashes, host architecture, output target, fixture and input hashes,
Zincar `--safe`/`--opt` flags, external LLVM version/level when selected,
and raw samples with median/min/max in nanoseconds. Setup removes Python import overrides and Zincar manifest/timing overrides
from child environments. Timed commands must leave the installed tool/cache
inventory unchanged. Warmups are checked but
not included; measured cases rotate order. No claim is made about flushing
OS caches, fixing CPU frequencies, or process-internal CPU time.

| Phase | Timing boundary |
| --- | --- |
| `launcher_help` | Launch the installed public command with `--help`; measure first stdout byte and exit. This measures launcher startup, not compilation. |
| `script_jit` | Installed no-cache `zincar run` on a script that emits one known line; measure first stdout byte and exit. This includes in-memory optimized compile/launch, always using the native JIT; `--opt` is accepted and idempotent. Use `--no-jit` when benchmarking a revision that has no native script runner for this host. |
| `compiler_emit` | Run the installed compiler directly and write native assembly or LLVM IR. The result is hashed after every sample, outside timing. It excludes assembling, linking, launching the program, and artifact cache hits. The default workload is Zincar compiling itself; `--compile-workload zjq` or `kernel` selects a real smaller workload. |
| `native_runtime` | Build the checksum kernel once, then launch the resulting native executable directly on a deterministic binary file. This captures whole process time and first output (after processing the input), including launch and I/O but never compilation. Both an independent Python rolling checksum and exact stdout bytes are checked. |

`--backend llvm` requests LLVM IR for compiler-only timing and Clang for
the ahead-of-time executable. `--llvm-O` applies to that executable only;
the recorded default is 0 without Zincar `--opt`, 2 with it. The JIT phase
stays native and explicitly reported as such. Use `--bytes 0` for an exact
empty-input runtime check. A timeout, changed emitted checksum, nonzero
exit, unexpected stderr, or incorrect output fails the run rather than
publishing a timing for incorrect work.

For compiler stage breakdown, bootstrap timing and cache-hit costs, use
the existing [compiler baseline](compile-baseline.md). For separate
installation cost and JIT peak RSS, see the [JIT benchmark](jit.md).
