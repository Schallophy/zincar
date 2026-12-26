# `unsafe module` authorization versus function caller contracts

Status: design note for the long-term rule. The current compiler implements the
conservative first stage described below; no user-visible syntax is changed by
this note yet.

## Current conservative stage

`unsafe module name;` (spec §3.21 and §3.24) is implemented as a single
module-wide grant: every `fn` declared in the module, including `pub fn`, is
implicitly an `unsafe fn`. This means two independent concepts are currently
coupled:

1. **Inside the module**, function bodies start in an unsafe context, so raw
   operations (`alloc`, `get*/put*`, pointer indexing, raw member access,
   pointer/integer casts, calls to raw helpers) need no per-function
   `unsafe { ... }` block.
2. **Across the module boundary**, every exported function has the caller
   contract of an `unsafe fn`: safe callers must enter `unsafe { ... }` before
   calling it.

This is sound for the generated C-translated modules (they are raw by nature)
and keeps the generated source readable, but it is intentionally conservative:
a module author cannot expose a genuinely safe function without duplicating the
implementation into a non-`unsafe` module, and all module-internal helper
functions are permanently labelled unsafe to callers even when they are pure
scalar helpers. Over time that would make `unsafe` on exports carry no
information about the real caller obligations.

The header does exactly what marking each relevant function unsafe would do.
It does not disable parsing, name resolution, or structural validation. It
does enable the ordinary raw-operation escapes inside the marked functions;
it does not turn those functions into checked implementations. A checked
caller still needs an unsafe calling context. The native compiler suites
(`tests/safe.zcr`, `tests/fstring.zcr`) and the translator compiler-sync probe
verify these boundaries and unrelated-source isolation.

## The two orthogonal notions

A function has two distinct properties that must be declared and checked
separately:

| Notion | Question answered | Where it applies |
| --- | --- | --- |
| **Body authorization** | May this function body perform raw operations without local `unsafe { ... }` blocks? | Implementation of the module's own functions |
| **Caller contract** | Must a caller in safe code enter `unsafe` to call this function, and what may the caller pass? | Exported/imported function boundary |

Module-level `unsafe module` is the natural place for **body authorization**:
the module is a raw module (generated or low-level), and its implementation
functions manipulate addresses. It must not, by itself, determine the **caller
contract** of every function in the file. Conversely, a function that is safe
to call from safe code must still prove the obligations a safe caller relies on;
the module header must not silently switch those checks off for its body.

## Proposed long-term rules

### Module body authorization

* `unsafe module m;` grants the **implementation** of functions in `m` the
  ability to use raw operations. It does not propagate to callers and does not
  make any signature safe.
* For a function whose contract is `unsafe fn`, the module grant supplies the
  unsafe context of the body (as today). No per-function `unsafe { ... }` is
  needed.
* For a function whose contract is a **safe** boundary, the module grant does
  **not** remove the body's safe-mode raw-operation checks. The body is checked
  like an ordinary safe function: raw operations must be confined to explicit
  `unsafe { ... }` blocks (or calls to unsafe helper functions) where the
  author documents the invariant that makes the operation valid. This is the
  key to a real safety contract: a safe function exported from a raw module
  cannot hide an unchecked `get64(p + offset)` outside an explicit unsafe
  block merely because the file header says `unsafe module`.
* Module-private helpers may declare either contract. Internal helpers that
  only exist to implement raw algorithms can be `unsafe fn` (or implicit
  contract once the default below is settled); because their call sites are
  inside a module body with raw authority, calling them does not require local
  `unsafe` blocks. Pure helpers that happen to live in the module can be
  marked safe.

### Function caller contracts

Proposed syntax (staged, see migration below): an explicit `safe fn` /
`pub safe fn` marker identifies a safe caller boundary even inside a raw
module. Plain `fn`/`pub fn` in an ordinary module keeps today's safe contract.
In an `unsafe module`, a function with an explicit `unsafe` marker keeps an
unsafe caller contract; the eventual target is that caller contract is always
determined by the function declaration, never implicitly by the file header:

* `unsafe fn` / `pub unsafe fn`: callers need `unsafe` (or an unsafe context).
  Such functions may take `*T` parameters, return raw addresses, expose
  pointer-carrying signatures, and rely on caller-provided preconditions
  (non-null, valid range, alignment, lifetime, aliasing, initialized memory).
  The preconditions are part of the API documentation; the compiler checks
  syntax/types, not the truth of prose.
* Safe `fn` / `pub fn` / `pub safe fn`: callable from safe code. The compiler
  enforces the safe-boundary obligations already listed in spec §3.21:
  * no raw `*T` / `[N]T` parameters or raw array results;
  * no returning or globally storing addresses derived from the function's
    own `alloc` or local arrays;
  * raw operations only inside explicit `unsafe { ... }` blocks (or calls to
    functions declared unsafe, which are themselves explicit unsafe blocks);
  * normal type, bounds and semantic checks remain active.
  The author must ensure every `unsafe { ... }` block inside the safe function
  is justified by the function's preconditions and invariants; this is the
  usual safe-abstraction obligation.

Callers in safe code therefore get a real guarantee: a safe error boundary
does not exist merely because a function has no pointer arguments; the
compiler checked the boundary and the implementation's unsafe operations are
explicitly audited blocks rather than implicit module-wide authority.

## Migration from the conservative stage

The current rule must remain valid for existing modules and tests. A staged
transition avoids breaking the self-bootstrap/compiler tests:

1. **Stage 0 (current, shipped).** `unsafe module` implies `unsafe fn` for every
   function. The translator emits `unsafe module` and relies on implicit raw
   bodies. The native compiler suites and the translator compiler-sync probe pin
   the behavior, including that callers still need `unsafe`.
2. **Stage 1 (proposed, opt-in).** Add `safe fn` / `pub safe fn` to the grammar
   and checker. Inside `unsafe module`, plain functions keep the implicit
   unsafe contract for compatibility, while `safe fn` bodies are checked under
   the normal safe rules (module grant does not bypass raw-operation checks).
   The safe-boundary obligations above are enforced for `safe fn`. Add positive
   and negative compiler tests: safe export from an unsafe module compiles and
   runs when its body has no unchecked raw ops; a raw `get64` outside an
   `unsafe` block in a `safe fn` is rejected; pointer parameters in `safe fn`
   are rejected; returning a local address is rejected; callers can call the
   safe export without `unsafe`, while the implicit unsafe exports still
   require it.
3. **Stage 2 (long-term, potentially an edition/flag).** Make the caller
   contract explicit for every function: `unsafe module` supplies body
   authorization only; exported raw functions must say `unsafe fn`. This is a
   source-compatible change for code that already calls every export from an
   `unsafe` context, but it intentionally tightens the language and therefore
   needs a compatibility switch/edition and a compiler-test update, not a
   silent change in a patch release.

## Translator policy

The C → Zincar translator currently generates one `unsafe module` and keeps
all converted functions in the implicit unsafe category. That is the honest
minimal contract for arbitrary C: C functions can take raw pointers, return
addresses, and perform unchecked memory access, and the translator must not
claim a safe API it cannot prove.

Once explicit safe contracts exist, the translator can add a conservative
classification:

* A translated entry can be emitted as a safe wrapper only when its C
  signature has no pointers/arrays/records with raw addresses, its body cannot
  leak local addresses (the existing `--safe` escape analysis checks this), and
  the implementation's raw accesses are either absent or isolated in explicit
  `unsafe { ... }` blocks whose invariants are local and provable. In practice
  pointer-taking C APIs such as `XXH32`/`XXH64` remain `unsafe fn`; pure scalar
  helpers such as a version query can become safe exports.
* All internal C helpers that take pointers or are called only by raw
  implementations remain private unsafe functions (callable inside the unsafe
  module without repeated blocks). This avoids permanently forcing *every*
  module function to be an unsafe API while never weakening the contract of
  exported functions.

## Relation to C-translated modules

For the current xxHash conversion the conservative module remains appropriate:
`XXH32`, `XXH64` and their helpers take `*u8` buffers and lengths and therefore
have genuine caller obligations (the pointer must address `len` readable
bytes). Treating them as safe would be unsound. The long-term goal is precision,
not blanket marking: raw helpers stay raw internally, genuinely safe exports
get checked safe boundaries, and the generated module remains compilable under
`--safe` with explicit `unsafe` at the caller.
