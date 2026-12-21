# Nova alignment: edit-to-executable baseline

Measure the time from invoking the public native `zincar build` to getting a
usable executable, not just the compiler subprocess. The tiny
[fixture](fixtures/compile-feedback) uses three modules:
`main.zcr` → `bridge.zcr` → `kernel.zcr`. The middle module calls ordinary and
generic exports of the leaf. The script uses an isolated copy of the fixture;
it does not edit the repository's source. Tool preparation may write the
ordinary checkout-local `.build/` cache.

Run on native Linux x86-64 or Apple Silicon macOS from the repository root:

```sh
python3 -I -B bench/compile_feedback.py --runs 7
python3 -I -B bench/compile_feedback.py --runs 7 --opt
python3 -I -B bench/compile_feedback.py --runs 7 --cold-runs 1
```

| Row | Input | Expected behavior now | Expected invalidation with future independent module compilation |
| --- | --- | --- | --- |
| Cold tools + clean output (optional) | Committed compiler source snapshot with no local tool cache | Build the tools and executable | No prior build products to reuse |
| Clean output, tools ready | Fresh output path, already prepared tools | Compile the fixture and link the executable | Compile the fixture and link it |
| Warm, no edit | Same sources and output as clean build | Rebuild the executable without a cache record; executable bytes unchanged | Reuse the whole executable |
| Private body edit | Leaf helper changes from 10 to 11, same size and timestamp, public signature unchanged | Rebuild the executable; exit status changes from 42 to 43 | Leaf must rebuild; a dependent may reuse type checking if its imported interface is unchanged. Relink; invalidate dependent code if it inlined the changed body |
| Public signature edit | Leaf export changes result from `i64` to `i32`; existing use is still type-correct | Rebuild the executable even though it still exits 42 | Recheck users of the changed interface; invalidate dependent code where type or ABI assumptions change |
| Public generic body edit | Export still has the same signature, but selects the other argument | Rebuild the executable; exit status changes from 42 to 43 | Invalidate the affected consumer instantiation (and any dependents of its generated code). Signature alone cannot be the cache identity |

All edits preserve source mtime and only one transitive source file changes.
The private edit also preserves file size. The script asserts executable
replacement on each edit, checks exit status and no unexpected output, then
restores the source, rebuilds and compares baseline executable bytes exactly.
Outside timing, it also makes an incompatible public arity change: the
compiler must diagnose the stale call, leave the previously usable executable
intact, and return failure.

**Explicit module sources bypass the whole-executable cache.** The fixture
lists `bridge.zcr` and `kernel.zcr` with `--module-source` so named `use`
directives resolve without filesystem lookup; that route rebuilds on every
invocation and publishes no cache record. These checks therefore measure
explicit-module rebuild behavior: no-change builds reproduce identical bytes,
edited dependencies replace the executable, and failed builds preserve the
previous output. They do not measure or imply reuse of parsed modules, type
checks, generated objects, or whole-executable cache hits. The
future-invalidation column specifies requirements, not results.

Reports show sample count, median and range. Filesystem setup, tool warm-up,
program execution, byte comparison, and restoration are excluded. Cold
samples count tool and executable build from a tracked Git snapshot; they do
not clear the OS page cache. Run defaults and `--opt` separately. This is a
reproducible small edit-loop probe, not a throughput benchmark or a timing
threshold. For broader compiler workloads and phase measurements see
[compile-time baseline](compile-baseline.md).
