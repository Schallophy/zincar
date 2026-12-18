# Nova alignment: module fingerprint observation

Run the standalone Linux x86-64 or Apple Silicon macOS diagnostic experiment:

```sh
python3 -I -B bench/module_fingerprint.py
```

This is an observation tool, not an incremental compiler, cache key, or
stable external format. It does not change compiler behavior or install a
persistent module cache. It complements the
[edit-to-executable baseline](compile-feedback.md), where caching and
invalidation still apply to the whole executable.

The driver builds a separate Zincar probe. That probe uses the real
loader, lexer, module resolver, and parser. Visibility comes from the
resolver's annotation on declaration-name tokens, not a pattern match on
source text. Resolved names and types come from the declaration's AST;
template bodies are normalized by AST node kind and argument position.
The Python script sorts and hashes only the probe's validated canonical
records. A failed probe publishes no digest.

| Edit to the actual benchmark leaf module | Exported interface | Template bodies |
| --- | --- | --- |
| Change a private function's body | Same | Same |
| Change an ordinary public function's body | Same | Same |
| Change a public return type (`i64` to `i32`) | Different | Same |
| Change a public generic to return the other parameter | Same | Different |

Each variant also passes normal checked compilation of the three-module
fixture; the observation's wrapper imports only the leaf. Comments, a
source mtime change, and relocation to a different directory leave both
fingerprints unchanged. The versioned hash domain includes the target
and checked-build policy. It excludes source paths, line numbers,
runtime addresses, file mtimes, and parameter name spellings.

## Limits and future policy

- The experiment only covers one named leaf module without dependencies.
  Supported exports are ordinary safe functions with explicitly typed
  integer/boolean signatures, and single-type-parameter generic declarations
  whose signatures use those scalars or their type variable and whose
  bodies just return a parameter. Unsupported exports, signature forms,
  dependent modules, and other template AST forms fail explicitly.
- Records, enums, pointers, slices, ownership/borrow modes, globals,
  constants, C ABI, and layout-bearing signatures are not fingerprinted.
  An eventual interface must encode nominal type identity and resolved
  layout, including field/variant order, padding, alignment and relevant
  representation modes. Local AST indices or raw type numbers cannot
  substitute for external type identity across compiler runs.
- A future cache key needs compiler and IR schema versions, target/ABI,
  safety/optimization/codegen options, logical package/module identity,
  and the relevant dependency fingerprints. This probe does not track
  imported type layouts, public constants, textual include expansion
  state, dependency graphs, or names resolved inside arbitrary templates.
- The template digest is **body-only**. Reusing a generic instance would
  at least require its exported signature, body and dependency fingerprints,
  and concrete type arguments. A private helper reachable from a generic
  body must be tracked if its definition can affect an instance; the
  experiment's template subset never calls helpers.
- Private or ordinary public body edits still rebuild that module and
  relink. When downstream code inlines an ordinary body, its implementation
  must invalidate those consumers independently of the interface signal.
  No inline dependency is modeled here, so identical interface digests
  do not imply that previously generated code is reusable.
