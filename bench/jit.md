# Installed macOS arm64 single-file JIT benchmark

Host: macOS 27.2.1 (Darwin 27.2.0), Apple Silicon arm64, Python 3.9.6, Apple clang 21.0.0.
Reproduce with:

```sh
python3 -I -B tests/jit_bench.py
# optional: JIT_BENCH_INSTALL_REPEATS=1 JIT_BENCH_REPEATS=5
```

The script stages fresh source checkouts with no `.build`, runs the real source installer
(`python3 tools/bootstrap.py --install`), then executes never-run empty/filter scripts through the
freshly installed launcher. There is no `prepare-jit`, `--jit`, `--no-write`, or warm-cache step.
Every measured execution validates exit code, exact stdout and stderr bytes. Installation and
execution are measured separately and are never added together.

## Installation (fresh staged source checkout)

Three independent fresh installs; reported as median and range. This includes seed/anchor/compiler
toolchain, `jitc`, `jit_runner`, and manifest installation.

| Install runs | Wall time median (ms) | Wall time range (ms) | Peak RSS (MiB, single-process max) |
| ---: | ---: | ---: | ---: |
| 3 | 38286 | 31686-45990 | 51.5 |

## Execution (freshly installed launcher; empty script and small filter)

Installed single-file JIT: `<installed>/bin/zincar run ./script.zcr` from a separate working
directory. The native baseline is the same script built once with the installed `zincar build`
and then executed directly. Values are medians of 15 interleaved launches (mode and case order
alternate); the empty script has no stdout, so first-output latency is not applicable.

| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB, single-process max) |
| --- | --- | ---: | ---: | ---: |
| installed zincar run (single-file JIT) | empty script | - | 52.39 | 18.1 |
| installed zincar run (single-file JIT) | small stdin filter (1024 B) | 50.29 | 53.99 | 18.2 |
| native baseline (built executable) | empty script | - | 2.36 | 1.5 |
| native baseline (built executable) | small stdin filter (1024 B) | 1.83 | 2.06 | 1.5 |

## RSS measurement scope

RSS is the `maximum resident set size` reported by `/usr/bin/time -l` for the wrapped command:
it is a **single-process maximum across the process tree, not the summed RSS of concurrently live
processes**. The installed JIT execution keeps the Python public launcher alive while the separate
runner and `jitc` compiler run, so its reported peak is dominated by the Python process.
Installation peak RSS is the maximum single process during the bootstrap/JIT tool build (mainly
the compiler compiling `jitc`). Native baseline execution is the direct built executable.

The measured execution path writes no toolchain cache, temporary file, or executable; the script
itself may still write user-specified files. Installation writes the paired tools and manifest
under the fresh checkout's `.build/` as part of `tools/bootstrap.py --install`.
