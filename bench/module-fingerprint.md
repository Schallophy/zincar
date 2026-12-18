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

## Dependent record-layout observation

The same command also verifies a separate, deliberately narrow
`root → dependent → leaf` local import chain. In this fixture a dependent
function passes an imported record by value and returns it. The harness
builds and executes every positive variant using ordinary checked native
compilation; the separate probe records the dependent module's public
signatures. In this mode the leaf exposes only records, the dependent
exposes only ordinary safe functions, and the only layout-bearing types
supported in those signatures are public by-value records from the leaf
with explicit integer or bool fields. Other graph shapes and unsupported
exports, fields, signatures, and parameter modes are rejected.

In addition to the same resolved AST used in the first experiment, this
mode runs the real compiler's record layout pass. The observation
includes the fully qualified resolved type name, ordered field names and
types, actual byte offsets, scalar alignment (equal to field width in
this subset), and the record's padded byte size. The probe does not
serialize local declaration IDs. The digest uses its own versioned
domain and includes target and checked-build policy. For example:

```text
dependent mod.bridge.relay mod.leaf.Packet[16,tag:u8@0/1,seq:u32@4/4,end:u16@8/2] -> mod.leaf.Packet[16,tag:u8@0/1,seq:u32@4/4,end:u16@8/2]
```

| Edit | Dependent ABI observation |
| --- | --- |
| Private leaf body, private record layout, or unreferenced public record layout | Same |
| Prepend an unused record, changing local AST IDs | Same |
| Reorder fields or change field width/alignment | Different |
| Change only the leaf's declared module name, with identical record layout | Different |
| Relocate sources, rename the imported file (same module name), change mtime/comments | Same |

This signal covers type layouts mentioned in the dependent's **public
signatures**. It intentionally omits types used exclusively inside the
dependent implementation, body-only dependencies, additional edges,
and generic or nested layout dependencies. It cannot determine whether
an existing dependent object may be reused.

## Limits and future policy

- The interface/template-body mode covers one named leaf module without dependencies.
  Supported exports are ordinary safe functions with explicitly typed
  integer/boolean signatures, and single-type-parameter generic declarations
  whose signatures use those scalars or their type variable and whose
  bodies just return a parameter. Unsupported exports, signature forms,
  dependent modules, and other template AST forms fail explicitly.
- Enums, pointers, slices, ownership/borrow modes, globals, constants,
  and C ABI are not fingerprinted. Layout-bearing signatures outside the
  scalar-field record subset are not fingerprinted.
  An eventual interface must encode nominal type identity and resolved
  layout, including field/variant order, padding, alignment and relevant
  representation modes. Local AST indices or raw type numbers cannot
  substitute for external type identity across compiler runs.
- A future cache key needs compiler and IR schema versions, target/ABI,
  safety/optimization/codegen options, logical package/module identity,
  and the relevant dependency fingerprints. This probe does not track
  public constants, textual include expansion state, general dependency
  graphs, or names resolved inside arbitrary templates.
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
