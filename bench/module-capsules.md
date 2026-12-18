# Local per-module check receipts

`module_capsules.py` is a research harness, not an incremental compiler mode.
It takes a dependency graph of ordinary scalar functions and proves reuse of the
native compiler's semantic-check result for an unchanged downstream module.
It does not cache object code or executables, or replace any build command.

```sh
python3 -I -B bench/module_capsules_test.py
python3 -I -B bench/module_fingerprint.py
python3 -I -B bench/module_capsules.py bench/fixtures/module-capsules top \
  --cache .cache/module-capsules-example
# Repeat exactly the same invocation for three receipt hits.
```

The harness accepts Linux x86-64 and macOS hosts; results here are for native
Linux x86-64 only. Use a trusted, user-owned local cache. Do not share it between
trust domains; hashes detect corruption, not a producer authorized to certify
semantic results.

## What gets reused

The harness snapshots source bytes and walks explicit local imports in
dependency order. To check a module after a miss, it writes a temporary
isolated graph with the target module's **real** body and regenerates each of its
dependencies from validated exported names and types. These check-only stubs
return zero or false and preserve import edges. They never reach a real build.
The installed native compiler runs checked IR emission over that graph; a
native resolver/AST probe then emits the canonical interface of only the target.
Unsupported interfaces fail closed.

A receipt is addressed by a digest of the current source bytes, logical module
name, exact direct imports, **all reachable dependency interfaces**, and the
target/check mode plus compiler, probe, client and schema identities. A hit
validates canonical encoding, key and both digests, and invokes neither check
nor probe for that module. Failures never produce a receipt for the failing
module or for an unchecked dependent; an already successful prerequisite may
have published its own. Cycles, symlinked input files, nonlocal/implicit imports,
nonordinary signatures, generic declarations, and record types are outside this
experiment. Each module must export at least one admitted function. The source
envelope and checked compiler pass both apply; this is not a general parser.

For `top → bridge → leaf`:

| Edit | Native module checks | Receipts reused |
|---|---|---|
| Empty cache | leaf, bridge, top | none |
| Private implementation change in leaf | leaf | bridge, top |
| Unused exported leaf return type changes from `i64` to `i32` | leaf, bridge, top | none |
| Remove an export used by bridge | leaf; bridge rejects unknown module symbol | no new bridge/top receipts |

After the private edit, normal whole-program builds run and return 42 before
the edit and 43 after it. The check receipts do not assert runtime behavior is
unchanged. The public ABI test verifies that top names only bridge as a direct
dependency but still records the leaf hash, even when bridge's own interface
digest is unchanged. This deliberately conservative policy invalidates for an
unused leaf export too. The suite also rejects a corrupted cached digest.

## Scope and timing

Nine paired runs, alternating order, on native Linux x86-64. Both sides checked
the same edited three-module fixture. Median was 4.21 ms (3.54–5.02) with an
empty receipt cache and 1.56 ms (1.31–1.81) for a seeded cache after the private
edit. These figures include snapshot/hash/staging overhead and actual compiler
and probe processes, but exclude tool preparation, prior baseline validation,
assembly and linking. They describe a toy semantic-check experiment, not a
whole-build performance claim.

The checked IR path still flattens imports and reparses their declaration stubs
on misses. A real compiler implementation needs an independent validated
interface importer, stable nominal identities/layouts, visibility and generic
body dependency rules, plus separately keyed implementation outputs and link
inputs. No shortcut here establishes those rules for the full language.
