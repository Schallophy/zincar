# probes

These are not part of the deliverable programs, only the minimal reproductions referenced by FINDINGS.md.

| file | corresponds to |
|---|---|
| `dynalloc.zcr` | §2.2 `alloc` size must be a compile-time constant |
| `inferalloc.zcr` | §2.10 `alloc` does not infer types |
| `globalvar.zcr` | §2.1 no global variables |
| `argvtrap.zcr` | §2.8 `fn main(sp)` receives the heap, not the entry sp |
| `dupfn/` | §2.4 include is textual expansion, with no namespaces |
| `incbug/sub/main.zcr` | §3.1 reproduction A: a bare filename breaks `..` |
| `incbug/sub/over.zcr` | §3.1 reproduction B: a surplus `..` is silently clamped |
| `fuzz_diff.py` | random differential fuzz test (zincar vs C) |
| `oracle_check.py` | independent semantic oracle using Python `json` |
| `probe1.zcr` | the earliest feature probe (struct + slice + switch + argv) |

Reproduction commands are in FINDINGS.md; `incbug` has to be run once from each of the two cwds, `incbug/` and `incbug/sub/`,
before the difference shows.
