# Zincar compile-time baseline

From a Git checkout on native Apple Silicon macOS or x86-64 Linux:

```sh
python3 -I -B bench/compile_baseline.py
python3 -I -B bench/compile_baseline.py --opt --cold-runs 0
```

No packages or benchmark binaries are required. For a machine without
`/usr/bin/time`, pass `--no-rss`. Use `--ref <commit>` to select the source
revision, or `--no-phases` when testing a revision whose frontend boundaries
have changed. The script extracts tracked files from that commit to a temporary
directory; it does not build in or modify the user's checkout.

Workloads are `compiler/main.zcr --stack=compiler` (self-hosted compiler) and
`experiments/real-project/zjq.zcr` (a named-module JSON CLI). The default build
mode is measured unless `--opt` is passed. Reported values are elapsed wall
times with median and min/max, not CPU times or performance gates.

- **Source bootstrap** runs `sh tools/bootstrap.sh --cold`. **Cold real CLI** uses
  `zincar build` for zjq from a separate source snapshot with no tool or build
  cache. Copy/checkout time is excluded. Cold does not mean cleared OS disk cache.
- **Warm CLI** includes Python driver overhead and dependency scanning. Forced
  builds use a missing output with warmed compiler tools; the next invocation
  must preserve the executable's inode and mtime to count as a cache hit.
- **Direct compiler / assembler** time the actual stages separately using the
  warmed toolchain and file outputs. Assembly is native for the host
  (`--emit=asm` for Apple Silicon or `--emit=elf-asm` for Linux). The direct
  executable must match the real CLI byte-for-byte and pass a workload smoke
  check. These readings are not estimated by subtracting two CLI timings.
- **Approximate phase intervals** come from markers in a temporary second
  compiler. The workload input, including the self-compiler source, is still
  uninstrumented. Markers distinguish source load/expansion, lexing,
  module resolution plus parsing, AST-to-IR lowering, the IR optimizer
  and native emission (includes assembly-text writes and backend
  preparation/optimizations). The opt interval includes only marker overhead
  in default mode and is not the whole optimizer when backend passes run.
  Timestamps are captured by the parent at pipe reads, so scheduler latency and
  marker writes distort very short intervals. The intervals do not sum to
  the default compiler's whole-process time. Each profiled assembly output
  must match the original byte-for-byte. No probes enter the production compiler.
- **RSS** is one separate run of the uninstrumented command, sampled by the
  platform's `time` (converted to MiB). The direct rows are single processes.
  For the CLI/bootstrap, the reported figure follows platform process accounting;
  it is not a sum of concurrent processes and not the virtual stack reservation.

For clean comparison, use the same machine, mode, sample count and power settings,
and avoid other active builds. Compare cold, cache-hit and forced-build rows
separately.
