# C to Zincar translation and vendored upstream sources

This page documents the first version of the C → Zincar source translator
(`translate/`, binary `zincartr`) and the vendored-library supply chain used
to exercise it on real code (`vendor/`). Two libraries are vendored: the
scalar `XXH32`/`XXH64` single-shot subset of
[xxHash](https://github.com/Cyan4973/xxHash) and the complete block
compression/decompression API of
[FastLZ](https://github.com/ariya/FastLZ).

The benchmark and differential sections below use `default` and `--opt` labels from
the original rollout. Optimization is now on by default; `--no-opt` selects the
unoptimized baseline, and `--opt` remains accepted.

The goal is not a demo syntax rewrite. Converted source must compile with the
current Zincar mainline compiler alone, match the C semantics under an explicit
target and preprocessor configuration, stay readable and deterministic, and be
maintainable as both the upstream library and the Zincar compiler evolve.

## Dependency boundaries

| Role | Depends on Clang | Depends on Python | Notes |
| --- | --- | --- | --- |
| Translator build and execution (`zincartr`) | Yes, Clang/LLVM 18.1.3 LibTooling | No | Development-host tool only |
| Generated Zincar library (`vendor/*/src/*.zcr`) | **No** | **No** | Compiles with `./bin/zincar` and the Zincar assembler |
| Zincar compiler, self-bootstrap and released artifacts | **No** | Bootstrap only | Clang never enters the compiler or bootstrap chain |
| Differential test harnesses | Yes (`clang-18` builds the C reference) | Some | Test side only, never shipped as the library build |

The translator is a C++17 program that links `clang-cpp` and `LLVM` from a
pinned Clang release (`18.1.3`). Clang only performs C preprocessing, parsing
and semantic analysis; all language mapping and source emission is ours. The
generated `.zcr` source is an ordinary Zincar module and does not embed C,
call libc, or require a C runtime.

The translator itself is not yet self-hosted in Zincar; that is a roadmap item,
not a hidden dependency. The formal Zincar build never runs `zincartr`.

## Build and run

On Ubuntu 24.04 (the CI image), install the pinned frontend and build tools:

```sh
sudo apt-get install -y cmake ninja-build clang-18 \
    libclang-18-dev libclang-cpp18-dev llvm-18-dev
cmake -S translate -B .build/translate -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build .build/translate
```

`translate/CMakeLists.txt` requires exactly Clang `18.1.3`
(`find_package(Clang 18.1.3 EXACT)`), queries `llvm-config-18 --includedir`
for headers and the clang executable for its resource directory, and fails the
configure step if they are missing.

Translate a translation unit:

```sh
.build/translate/zincartr input.c --entry main --module mymod \
    -DNAME=1 -IDIR --target x86_64-unknown-linux-gnu \
    --license-file LICENSE -o mymod.zcr
```

Options:

| Option | Meaning |
| --- | --- |
| `-o FILE` | Output Zincar source (required) |
| `--module NAME` | Zincar module name (default `translated`) |
| `--entry NAME` | C function to translate; repeatable, required |
| `-D NAME[=VALUE]`, `-I DIR` | Preprocessor configuration passed to Clang |
| `--target TRIPLE` | Target ABI/endianness/type widths (default `x86_64-unknown-linux-gnu`) |
| `--license-file FILE` | Copy a license text into the generated header as comments |
| `--list-features` | Print the supported/unsupported C feature summary |
| `--version`, `-h`, `--help` | Tool version and help |

Only definitions reachable from the requested entries are emitted. Macros are
resolved by Clang preprocessing under the given `-D`/`-I`/target options, so
unrelated upstream code is not translated unless the entries reference it.
Every unsupported construct that is reached produces a diagnostic and a
non-zero exit status; no output file is written on failure.

### Experimental neutral-dump translator

An additive rewrite splits the frontend and translation policy:

- `zincar-cdump` (`translate/src/cdump.cpp`) is a small Clang 18 LibTooling
  adapter that only preprocesses/parses/semantically analyzes C and emits a
  deterministic, versioned, neutral AST/type/layout/evaluated-constant/source-
  comment dump (schema 1). It performs no reachability selection, naming,
  diagnostics wording, or source emission and dumps no standard-header ASTs.
- `zincar-ztr` (`translate/zcr/*.zcr`) is written in Zincar, reads that dump,
  and implements reachability, deterministic naming, layout validation, type
  mapping, expression/statement lowering with temporaries, diagnostics,
  helpers, and readable source emission.

Build and invoke it:

```sh
cmake --build .build/translate        # zincartr + zincar-cdump
./bin/zincar build translate/zcr/main.zcr --module-source lib/bytes.zcr -o .build/translate/zincar-ztr
.build/translate/zincar-cdump input.c --target x86_64-unknown-linux-gnu -o input.dump
.build/translate/zincar-ztr input.dump --entry main --module mymod -o mymod.zcr
translate/tests/ztr.sh
```

The legacy `zincartr`, its tests, source handoff and vendor workflows remain
unchanged and authoritative until parity. The neutral-dump rewrite now passes
all 29 positive fixtures, including scalar float/double with bit-exact
differential checks across native/LLVM default/`--opt`, shares the
`--source-handoff` metadata protocol with the renderer, and translates the
pinned xxHash and FastLZ upstreams with matching 768/1298 differential cases on
the same four configurations; all 29 unsupported fixtures stay rejected. The
full invocation, schema 1 format, coverage matrix, side-by-side LOC measurement
and evidence-backed list of missing language/library capabilities (and minimal
API proposals) are in [`translate/zcr/README.md`](../translate/zcr/README.md).
The translator tests are wired into `translate/tests/run.sh` when `zincar-ztr`
is built, and `.github/workflows/translation.yml` builds the binary with the
`lib/bytes.zcr` module source before running the suite.

## Architecture

```
C source + target/config
        │
        ▼
Clang preprocessing + AST + semantic analysis   (pinned Clang 18.1.3 LibTooling)
        │
        ▼
reachability, dependency and layout checks     (Translator)
        │
        ▼
semantic mapping and deterministic emission    (expr/statement/type emitters)
        │
        ▼
Zincar source module                           (unsafe module + helpers)
        │
        ▼
current Zincar compiler                        (no Clang, no C runtime)
```

There is no custom intermediate representation. Clang's typed AST is the
input IR; the translator walks it once to collect reachable functions, globals
and types, validates C layouts against Zincar's layout rules (alignment
`min(width, 8)`, record size rounded to 8, no bitfields/unions/embedded arrays
or unsupported value structs), assigns stable names, then emits statements and
expressions as text.

Key implementation points:

- **Layout validation.** `ASTRecordLayout` field offsets and record size are
  compared with the layout Zincar will produce. A layout mismatch is an error,
  not a silently different ABI.
- **Integer semantics.** Signed/unsigned widths, integer promotion results,
  truncation on assignment/argument/return/field write, wrapping arithmetic,
  and unsigned comparisons emit explicit `.trunc_<type>()` conversions or
  `(expr != 0)` for `_Bool` where C always converts; lossless widening is left
  to Zincar's implicit conversion rules. No conversion helper functions are
  emitted. Conversions that are provably no-ops are omitted: identity
  operations (`x + 0`, `x * 1`, `x | 0`, `x & 0xffffffff` at the matching
  width, shifts by zero, division by one), redundant truncations already
  implied by the expression's exact width/signedness, composed low-bit
  truncation chains (`trunc_u8(trunc_i32(x))` becomes `trunc_u8(x)`), and
  in-range negative/positive literals are folded using the same constant
  evaluation rules. Narrow bit-preserving chains keep one final
  `.trunc_*()`; wrapping, signedness changes, comparisons, division and
  shifts keep the conversions C requires. Unsigned 64-bit logical right shifts
  use `ushr64` for both constant and variable counts, and unsigned 64-bit `/`/`%`
  use the native safe builtins `udiv64` and `urem64` (lowered to
  `u64.ushr`/`u64.udiv`/`u64.urem` IR Binops). High-bit unsigned constants
  emit their explicit `u64` suffix (for example `0xFFFFFFFFFFFFFFFFu64`),
  signed 64-bit minima emit `-9223372036854775808i64`, and enum constants are
  declared with their C enum integer type so matching destinations need no
  implicit conversion, instead of the older `(-K).trunc_u64()` or
  `-9223372036854775807 - 1` spellings.
  Translator-generated helpers
  and temporaries use natural collision-safe names (`tmp0`, `base1`, `idx2`,
  `loadp0`, ...) and never introduce a `ztr_` prefix. C source identifiers are
  preserved as written, including names that begin with `ztr_`, unless a
  collision or a Zincar keyword/builtin requires a deterministic suffix.
- **Evaluation order and side effects.** Clang's sequenced AST is lowered to
  temporaries so side effects stay in C order, including compound assignment,
  `++`/`--` and pointer updates.
- **Parameter names.** C parameter names are preserved unless a collision or
  a Zincar keyword requires a rename. When the body modifies a parameter or
  needs its address, the signature stays readable and the body uses a unique
  local copy.
- **Loop source emission.** The translator decides when the C loop tests,
  body, and update execute (including the behavior of `continue`). A
  target-only writer renders the Zincar loop and test guard. It receives
  the lowered condition and its prerequisite statements separately, so it
  can put a self-contained test in the header without moving side effects.
  Side-effect-free constant conditions are folded: `while (0)` and
  `for (...; 0; ...)` loops are omitted (preserving initializer evaluation),
  always-true `while`/`do`/`for` conditions become the plain Zincar loop form,
  and `do { body } while (0)` emits the body once when no targeting
  `break`/`continue` can escape it (keeping a block when it declares locals).
  A `do` body with a targeting break or continue remains an exact loop
  without the artificial constant condition test.
- **Generated source readability.** Function bodies are emitted directly
  without an extra wrapper block, empty `__builtin_assume`/assertion `if`
  blocks and empty blocks are dropped, and trivial statement-position
  assignments and compound assignments write the target directly instead of
  a temporary copy. Constant `if`/conditional branches are folded to the
  reachable arm (flattening a declaration-free block), and constant logical
  operands short-circuit without evaluating or emitting the unreachable arm.
  Generated expressions are reprinted deterministically with the minimal
  parentheses required by Zincar's precedence table and grouping, preserving
  exact typing and evaluation order; redundant outer parentheses around
  returns, initializers and assignments are trimmed, while portable
  compound-update notation for the source handoff keeps its documented
  grouping. Constant index expressions stay inline (`acc[0]`) while
  side-effecting or complex indexes are evaluated once through a named local.
  Bit-preserving narrow operations share one final `.trunc_*()` instead of
  nesting one per operand, while comparison/division/shift conversions remain
  at their exact C points. A signed decimal literal widened to signed 64 bits
  is emitted directly, and a comparison used as a condition needs no extra
  nonzero check. C `for` stays a Zincar `for` when the initializer is empty, a
  single integer declaration with a literal, or an assignment to an ordinary
  integer local. The condition must need no preparation, and the update must
  be empty, a simple assignment, or a direct increment/decrement of an
  ordinary integer local. More complex headers still lower to `while`, with
  required statements and exactly one update on a targeting `continue`.
  Discarded compound-assignment results need no temporary for an ordinary
  local; value-producing assignments and narrowing keep their explicit
  conversions. The C semantic helpers (`rotl32`, `rotl64`, `bswap32`,
  `bswap64`, `memcpy`, `memset`, `memcmp`) are ordinary functions with
  reserved natural names and are emitted only when used.
- **Memcpy to locals.** Small `memcpy(&scalar, src, N)` copies into a local
  scalar are emitted as explicit byte assembly in target endianness, avoiding
  a stack `alloc` and per-call copy loop; the unused local allocation is then
  removed so `XXH_read32`/`XXH_read64` become register arithmetic.
- **Builtins.** `memcpy`, `memset`, `memcmp`, `bswap32/64`,
  `rotateleft32/64`, `__builtin_expect`, `__builtin_assume`,
  `__builtin_assume_aligned`, `__builtin_constant_p`,
  `__builtin_unreachable` and empty compiler barriers are mapped; other
  external calls, variadics, indirect calls and function pointers are errors.
- **Semantic audit and fixes.** A dedicated semantic review covers integer
  promotions and truncation, signed/unsigned arithmetic and comparisons,
  pointer arithmetic, evaluation order and short-circuit evaluation, local
  memory layout/alignment, little-endian byte order, and C undefined behavior
  (documented as inheriting no new guarantee). Fixes from that audit include:
  `switch` controlling expressions are converted to their own promoted type
  instead of signed `int` (high-bit unsigned cases such as `0xFFFFFFFFu` now
  match); void conditional expressions evaluate the selected arm's side
  effects (both constant-folded and runtime paths); address-of expression
  statements keep operand side effects; small-`memcpy` address elision applies
  only when the call is a standalone statement, preserving the returned
  pointer in value contexts; generated parameter aliases cannot collide with C
  locals; `volatile` is rejected instead of silently ignored.
  - **Floating-point semantics.** Scalar C `float`/`double` map to ordinary
    Zincar `f32`/`f64` only in the supported standalone subset described
    below. Floating literals are emitted from Clang `APFloat` bits through
    `f32_from_bits(...u32)` or `f64_from_bits(...u64)` because Zincar has no
    decimal float literal syntax yet, so decimal rounding, hex floats, signed
    zero, subnormal values, overflow and underflow follow the selected Clang
    target exactly. Clang's usual arithmetic conversions insert explicit
    integer/float and `f32`/`f64` conversions; no implicit mixed-type
    operation reaches generated source. Floating-point operations are not
    reassociated, contracted or folded in the translator. Floating C
    conditions and logical operands lower to explicit nonzero comparisons
    (NaN is true, signed zero is false) because Zincar has no float
    truthiness. Unsigned 64-bit conversions that Zincar's signed `i64`
    builtins cannot express exactly use small natural-named module helpers
    emitted only when needed. Everything outside this scalar model is
    diagnosed and fails conversion.
- **Determinism.** Naming is ordered by source file/line/column with collision
  suffixes; declarations are emitted in a fixed dependency order; formatting
  is a deterministic brace-depth pass; output contains no timestamps, random
  identifiers or absolute source paths.

## Supported C subset

The authoritative list is `zincartr --list-features`. In short:

- Integer family (`_Bool`, signed/unsigned 8/16/32/64-bit), enums, typedefs;
  no 128-bit integers.
- Ordinary scalar floating point in reachable functions: C `float` → Zincar
  `f32` and `double` → `f64` for local bindings, parameters and returns (not
  `main`), with supported arithmetic, comparisons, conditions, conversions,
  assignments and exact bit-pattern literals. See the scalar floating-point
  subset below for the exact model and rejected constructs.
- Pointers, pointer arithmetic and comparisons, null, fixed local arrays of
  scalar elements and array-to-pointer decay. Dense constant initializers
  use native Zincar array literals when all values fit the literal syntax.
  Partial and designated constant arrays of at most 32 elements can use the
  same notation, with omitted elements set to zero or false. Larger sparse
  tables and initializers with runtime expressions retain element writes.
- Structs with scalar/pointer fields whose C layout matches Zincar's layout;
  access through pointers; no bitfields, unions, packed structs, embedded
  arrays, struct-by-value arguments/returns or function pointers.
- Functions, direct calls, recursion, `void`; locals and scalar globals with
  constant initialisers; no global arrays/structs/pointers, VLAs, flexible
  arrays, variadics, `static` locals, `malloc`/`free`.
- `if`/`else`, `while`, `do`/`while`, `for`,
  `switch` with at least one numeric case and no executable fallthrough,
  `break`/`continue`; no `goto`/labels, non-empty inline asm or GNU statement
  expressions.
- String and character literals (NUL-terminated strings, byte escapes), macros and
  conditional compilation through Clang preprocessing.
- `sizeof`/`alignof`, casts between integers, pointers and supported floating
  types, conditional and logical operators, compound assignment, and compound
  literals of integer type when read directly as values (not addressed or
  assigned through).

All unsupported constructs are diagnosed with `error:` and fail conversion;
see `translate/tests/unsupported/` (includes `volatile`, `long double`,
floating-point aggregates/pointers/globals, `_Complex`, math/external calls,
float varargs and FENV/rounding/contraction pragmas; `volatile` and
unsupported floating constructs are rejected rather than silently losing
their semantics).

### Scalar floating-point subset

The translator maps ordinary C scalar `float` to Zincar `f32` and `double`
to `f64` using Zincar's ordinary standalone float slice (the same scalar
value model as [`spec/f32.md`](../spec/f32.md) and
[`spec/f64.md`](../spec/f64.md)). This is a value-level translation, not the
separate hosted C ABI `f32`/`f64` transport: generated modules use ordinary
`f32`/`f64` locals, parameters and returns, and that ABI transport remains
unchanged and distinct. The four-platform standalone target matrix and both
native and LLVM backends match Zincar's ordinary float support; generated
`main` must still return an integer.

Supported operations in reachable functions:

- Local `let`/`var` translations with explicit `f32`/`f64` annotations,
  parameters and returns (including modified parameter copies and direct
  calls through float-typed signatures, but not `main` return/parameters).
- Scalar arithmetic `+ - * /`, unary `-`/`+`, comparisons and equality,
  assignments, compound assignments (`+= -= *= /=`), `++`/`--`, conditional
  expressions and `sizeof(float)`/`sizeof(double)`.
- C `if`/`while`/`do`/`for` conditions and logical `! && ||` operands:
  because Zincar has no float truthiness, the translator emits explicit
  comparisons such as `(x != f32_from_bits(0x00000000u32))`. This preserves C
  semantics: NaN is true, `+0`/`-0` are false, and short-circuit evaluation
  and side effects are retained.
- C usual arithmetic conversions from Clang's typed AST are materialized
  with explicit conversions, so generated Zincar never mixes integers,
  `f32` and `f64` implicitly. Literals use exact IEEE bit patterns emitted as
  `f32_from_bits(0x...u32)` or `f64_from_bits(0x...u64)` from Clang
  `APFloat`, covering decimal rounding/hex floats, negative zero, subnormals,
  infinities/zero from out-of-range decimal constants, and overflow as
  evaluated by the selected Clang target. There is no decimal float literal
  syntax in generated Zincar.
- Integer ↔ floating conversions and `f32` ↔ `f64` conversions use
  `f32_from_i64`, `f64_from_i64`, `i64_from_f32`, `i64_from_f64`,
  `f32_from_f64`, `f64_from_f32`, and `f32_from_bits`/`f64_from_bits`.
  Conversions from unsigned 64-bit integers round to nearest-even through
  emitted exact helpers `u64_to_f32`/`u64_to_f64`; float-to-unsigned-64
  conversions through values at or above 2^63 use `u64_from_f32`/
  `u64_from_f64`. Narrower signed/unsigned integer sources and destinations
  are adjusted with the translator's existing explicit truncation rules.
  `_Bool` conversion compares against zero (NaN is true). Out-of-range or NaN
  floating-to-integer casts are C undefined behavior; the underlying Zincar
  conversion traps on its valid range, and no new guarantee is added for C
  UB.
- Floating literals and arithmetic follow IEEE-754 binary32/binary64
  round-to-nearest, ties-to-even, with gradual underflow and signed zero.
  Each generated `+ - * /` is a separate Zincar operation with no fused
  multiply-add, reassociation, fast-math or algebraic identity folding.

Reference semantics assume the C target's IEEE binary32/binary64 arithmetic
with no fast-math and no contraction. Differential tests compile the C
reference with `clang-18 -std=c99 -O2 -ffp-contract=off -fno-fast-math` (and
the translator invokes Clang with `-ffp-contract=off`), so C contraction/FMA
differences are avoided and bit-exact comparisons of `f32_to_bits`/
`f64_to_bits` results, NaN classes, signed zero, subnormals and
rounding-visible values are deterministic.

Unsupported floating-point constructs are rejected with diagnostics rather
than approximated:

- `long double`, `_Float16`/`_FloatN`, `__float128` and other non-standard
  floating types, and C `_Complex` values.
- Floating-point arrays, slices, struct fields/embedded aggregates, typed
  float globals, pointers to floating types, and address-taken floating
  locals.
- Libm and external function calls (including math builtins such as
  `__builtin_sqrt`), variadic functions and float varargs.
- Floating-point environment, rounding-mode, contraction and fast-math
  pragmas (`#pragma STDC FENV_ACCESS`, `FENV_ROUND`, `FP_CONTRACT ON`,
  `#pragma clang fp ...`), and any expression carrying non-default
  rounding/exception/fast-math options. Operations requiring dynamic
  rounding modes or exception flags are outside the supported scalar model.
- Function pointers, `goto`/labels, non-empty inline asm, switch fallthrough,
  GNU statement expressions, unions/bitfields/128-bit integers and other
  features already listed as unsupported.

## The `unsafe module` language mechanism

Generated modules declare one header line:

```zincar
unsafe module xxhash;
```

This is equivalent to writing `unsafe fn` on each ordinary function in
that physical source file. Existing explicit unsafe escapes apply inside
such functions; parsing, name resolution and other checks still run. This
does not transfer authority across imports or make any export safe to call.
Checked callers must use an unsafe context even for a pure exported
function. The ordinary four-platform core suite checks both quoted and
explicitly listed module sources, cross-module calls, invalid headers and
semantic errors. The translator's own sync test verifies that freshly
generated source accepts explicit unsafe calling and rejects safe calling.

The `--module-source` header check accepts both `module name` and
`unsafe module name`. A header is one header on its own line; `unsafe` must be
on the same line as `module`.

This current rule intentionally couples two separate notions: **body
authorization** inside the module (raw operations allowed without per-function
`unsafe` blocks) and **caller contracts** of exported functions (must the
caller enter `unsafe`?). The long-term design in
[`docs/unsafe-module-contract.md`](unsafe-module-contract.md) separates them:
module authorization stays an implementation grant, while a function's caller
contract is declared at the function boundary. A safe export from a raw module
must still satisfy the real safe contract (safe signature, no local-address
escape, raw operations only in explicit `unsafe { ... }` blocks justified by
its invariants), so `unsafe` on exported functions remains meaningful and
module-internal helpers are not permanently forced to be `unsafe fn`. The
staged migration, syntax proposal and compiler/translator test plan are in that
note; no syntax is changed in the current stage.

## Determinism and provenance

- Running `zincartr` twice with the same input, options and binaries produces
  byte-identical output (tested).
- The converter binary version and Clang version are printed by `--version` and
  pinned at build time (`ZTR_VERSION`, `ZTR_CLANG_VERSION`).
- Generated source starts with the module header, license comments from
  `--license-file`, and source comments preserved from the C declarations.
- `vendor/<name>/vendor.lock` records upstream URL/commit/file hashes, the
  conversion command and flags, translator/Clang versions, baseline/output
  hashes, and the Zincar compiler language/bootstrap contract used for
  validation. `vendor/xxhash/vendor.lock` records one persistent provenance
  patch; `vendor/fastlz/vendor.lock` records an empty patch list because its
  converted source needs no manual edits.

## Vendored upstream layout and update workflow

Each vendored library lives under `vendor/<name>/`:

```
vendor/<name>/
  upstream/            pinned upstream source files (never edited)
  baseline/            deterministic converter output (generated)
  patches/             optional captured unified text patches of manual edits
  src/                 final Zincar source = baseline + patches (generated)
  tests/               conversion, compile, differential, perf, lock checks
  vendor.lock          provenance and hashes
  LICENSE              upstream license
  convert.sh           fixed conversion invocation
```

For xxHash specifically, `convert.sh` pins entries `XXH32`/`XXH64`, module
`xxhash`, target `x86_64-unknown-linux-gnu`, and the upstream configuration
macros `XXH_NO_XXH3`, `XXH_NO_STREAM`, `XXH_FORCE_MEMORY_ACCESS=0`,
`XXH_CPU_LITTLE_ENDIAN=1`, `NO_CLANG_BUILTIN`. That configuration excludes
streaming state, XXH3, SIMD dispatch and the CLI; those exclusions are explicit
in the recorded flags, not silent drops.

For FastLZ, `convert.sh` pins all three public entry points
(`fastlz_compress_level`, `fastlz_decompress`, `fastlz_compress`), module
`fastlz`, target `x86_64-unknown-linux-gnu`, and the upstream configuration
macro `FASTLZ_USE_MEMMOVE=0`. Upstream's default copy helper would either call
external `memmove` or use a fallthrough `switch`; the macro selects upstream's
pure byte-copy fallback with the same overlap semantics and no external call,
fallthrough, `goto`, union, floating point or global table. That one flag makes
the entire compression/decompression implementation translate cleanly with no
semantic patches. `baseline/fastlz.zcr` and `src/fastlz.zcr` are byte-identical;
the lock records an empty patch list. `vendor/fastlz/tests/run.sh` checks
deterministic reconversion, baseline/src identity, compiles the C reference and
four Zincar configurations (native default/`--opt`, LLVM default/`--opt`), and
compares 1298 output lines covering varied lengths (16 to 131072), six data
patterns, levels 1/2 plus the automatic wrapper, guard canaries around input/
compressed/output buffers, too-small `maxout` rejection, invalid levels and
fixed portable checksums.

Update workflow:

1. Replace/update files under `upstream/` to the new pinned commit and update
   the license if needed.
2. Run `vendor/<name>/convert.sh /tmp/new-baseline.zcr` to produce the new
   converter baseline.
3. If manual edits exist, run a three-way merge (FastLZ currently has none, so
   `src/` is simply copied from `baseline/`):
   `vendor/tools/text-patch.sh merge old-baseline old-src new-baseline merged.zcr`.
   Exit 0 means clean merge (manual edits preserved). Exit 1 writes conflict
   markers; resolve them, then re-solidify the patch with
   `vendor/tools/text-patch.sh resolidify new-baseline resolved.zcr patch`.
4. Replace `baseline/` with the new baseline and `src/` with the merged result,
   capture/update patches with `text-patch.sh capture`, and refresh hashes in
   `vendor.lock` and `tests/check-lock.sh`.
5. Run the full vendored tests. A clean text merge is not proof of semantic
   correctness: the generated module is recompiled and differentially tested
   against the C reference with new inputs.

`vendor/tools/text-patch.sh` is intentionally small and uses only the system
`diff`, `patch` and `diff3`; it neither consults Git history nor defines a
custom AST/patch format. Manual edits are ordinary lines in `src/`; patches are
reproducible unified diffs (`capture`, `apply`, `merge`, `resolidify`).

For the current xxHash snapshot the single persistent patch
`patches/0001-upstream-provenance.patch` only adds provenance comments to the
generated header. No semantic patches were needed for the scalar XXH32/XXH64
subset. FastLZ likewise needs no semantic patch and keeps no `patches/`
directory; its pinned commit, source hashes and zero-patch state are recorded
in `vendor/fastlz/vendor.lock` and enforced by `vendor/fastlz/tests/check-lock.sh`.

The whole update workflow is exercised with two real upstream releases by
`vendor/xxhash/tests/update-flow.sh` (also run in CI):

```sh
vendor/xxhash/tests/update-flow.sh   # 22 checks, requires github.com access
```

It fetches xxHash v0.8.4 (`c87183a7…`) and development revision with version fields 0.8.5 (`2ec67cae…`) into a
throwaway Git repository, materializes both upstream trees, converts both with
the current translator, checks that the pinned v0.8.5 baseline matches the
committed baseline and differs from v0.8.4, applies the persistent patch to
v0.8.4 and three-way merges it onto the v0.8.5 baseline (clean merge, manual
lines preserved, result byte-identical to committed `src/xxhash.zcr`), injects a
manual edit on an upstream-changed line to verify diff3 conflict markers and
exit status 1, re-solidifies the patch and replays it, compiles and
differential-tests the merged module against the new C reference (768 cases),
verifies every version/commit/upstream/baseline/src hash in `vendor.lock` and
`check-lock.sh`, and finally rebuilds baseline+src in a directory outside any
Git work tree from only `upstream/`, `convert.sh` and `patches/`, byte for
byte.

## Synchronisation with the Zincar compiler

The compiler mainline is the source of truth for the language. The translator
defaults to emitting source for the current mainline syntax, including
`unsafe module`, and is validated by compiling generated output with the
installed `./bin/zincar` built from the current compiler sources. It also
translates and builds a scalar float/double probe using the ordinary
`f32`/`f64` builtins and checks that generated float source introduces no
`ztr_` names.

`translate/tests/check-compiler-sync.sh` gates this contract: it checks the
pinned Clang version, runs the current compiler's safe suite, verifies it
covers the `unsafe module` feature, converts a probe using the mainline
constructs emitted by the translator (unsafe module header, local arrays,
structs, `switch` with unsigned cases, typed enum constants, explicit
`u64`/`i64` suffixed high-bit constants, native u64 operations, dynamic
`ushr64`/`udiv64`/`urem64` builtins, explicit `.trunc_*()` conversions and the
absence of any `ztr_` artifact names), checks the generated header and the absence of duplicated
`unsafe fn`, builds and runs it under `--safe` with explicit call-site unsafe
blocks, verifies callers without `unsafe` are still rejected, and checks
deterministic emission. A second scalar float/double sample verifies ordinary
`f32`/`f64` literals, conversions and conditions compile and run under
`--safe` with the current compiler. `vendor/xxhash/tests/run.sh` reconverts upstream with
the current translator and requires the committed baseline and patched source
to match byte for byte, then compiles and differentially tests them with the
current compiler; `update-flow.sh` repeats this for two real releases.
`vendor/fastlz/tests/run.sh` likewise reconverts FastLZ and requires baseline
and `src/` to match before compiling and differentially testing all four
Zincar configurations. `translate/tests/ztr.sh` also translates both pinned
upstreams directly through the neutral dump and checks the same 768/1298
differential cases across all four configurations; the committed vendor
baselines and lock remain tied to the legacy `zincartr` conversion path until
cutover. Thus a compiler syntax/semantic change is caught whether
it breaks compiled output or leaves committed vendored source stale relative
to the current translator. When a language change alters generated syntax or
compiler rules, update the translator, its tests, the vendored baseline/src and
affected test expectations in the same change; never pin generated output to an older
compiler.

## Tests and CI

Local checks (Linux x86-64, after `python3 tools/bootstrap.py --install` and
building `zincartr`):

```sh
translate/tests/check-compiler-sync.sh # 16 checks: current compiler feature/contract sync
translate/tests/run.sh                 # feature/determinism/license/unsupported/random cases
vendor/tools/tests/patch_merge.sh      # 12 patch capture/apply/merge/conflict cases
vendor/xxhash/tests/check-lock.sh      # provenance hashes and feature assertions
vendor/xxhash/tests/run.sh             # conversion, patches, build, 768 differential cases
vendor/xxhash/tests/update-flow.sh     # two-revision fetch/merge/conflict/repro flow (22 checks)
vendor/fastlz/tests/check-lock.sh      # FastLZ provenance, zero-patch and feature assertions
vendor/fastlz/tests/run.sh             # conversion, four Zincar builds, 1298 differential/edge lines
BENCH_REPS=3 vendor/fastlz/tests/bench.sh 500 65536 # full benchmark matrix, checksums verified
./bin/zincar test safe                 # checked language tests
./bin/zincar test --trust
```

`translate/tests/run.sh` includes deterministic randomized differential tests
(`translate/tests/random_diff.py`) against the pinned Clang reference, not just
fixed fixtures. It also checks source-shape properties for constant folding and
`do-while(0)`/macro-guard cleanup without `while (1)` residue, preservation of
side-effecting conditions, required C conversions, identity/composed-truncation
simplification, and constant `ushr64` shifts. Each generated C99 program mixes
integer promotions and truncation, signed/unsigned arithmetic and comparisons,
pointer arithmetic,
arrays, structs, small `memcpy`/`memset`/`memcmp` (including value-context
`memcpy` and high-bit switch subjects), loops/`continue`/`do`/`while`,
short-circuit and conditional side effects, and comma/assignment sequencing,
compares the checksum with C, and avoids C undefined behavior by construction
(defined unsigned wraparound, nonzero divisors, masked shift counts). Default
run uses 8 cases at seed `20261219`; `--count N --seed S` supports longer runs
(e.g. 40 cases at seed 424242 passed during review).

Floating-point translation coverage is exercised in the same `run.sh`:
`cases/float_arith.c`, `cases/float_casts.c` and `cases/float_control.c` are
compiled as C references with `clang-18 -std=c99 -O2 -ffp-contract=off
-fno-fast-math` and run through the translated module with native
default/`--opt` and LLVM default/`--opt` when the LLVM host compiler is
available. `tests/float/differential.c` (reference mode `FLOAT_REF_MAIN`) and
`tests/float/root.zcr.in` compare a deterministic FNV checksum over
`f32_to_bits`/`f64_to_bits` results for arithmetic, comparisons/NaN
truthiness, signed zero, subnormals, rounding-visible constants, compound
expressions, conditions/loops/short-circuit side effects, and every supported
int↔float/f32↔f64 conversion across the same four configurations. Unsupported
floating-point fixtures under `translate/tests/unsupported/` require a
diagnostic and no output file for long double/non-standard floats, aggregates,
pointers/address-taken locals, globals, `_Complex`, libm/math builtins,
varargs and FENV/contraction pragmas. The translator build and generated
source checks also verify deterministic output and that no `ztr_` artifact
names are introduced.

The compiler side also has independent tests for each general optimization:
`tests/regalloc.zcr` checks parameterized register pools, `tests/inline.zcr`
covers multi-block/branchy leaf inlining plus bounded-loop and non-leaf helper
inlining with cost/label budgets and fresh labels, `tests/opt.zcr` covers
boolean/mask chain folding and bounded local CSE, `tests/licm.zcr` covers
invariant hoisting, the single-def guard and shared-expression CSE,
`tests/cfg.zcr` covers constant-branch folding, unreachable blocks,
cross-block constant propagation with dominance, identical branch arms,
empty-block/trampoline removal and single-predecessor merging, and the full
strict/trust suite covers copy/bitmask propagation and backend
immediate/zero-extension forms, including the self-bootstrap chain
(the self-bootstrap suite reports three identical generations). The implementation and performance notes below describe the original integration experiments; they are not claims about the current default pipeline nor replace current CI.

CI runs these in `.github/workflows/translation.yml` on `ubuntu-24.04` with the
pinned Clang 18.1.3 packages, bootstrap install, translator build, sync check,
translator tests (including the scalar float cases and bit-exact
differential checksum across native/LLVM default/`--opt`), the neutral-dump
translator suite (same scalar float/double differential coverage, source
handoff renderer integration and direct xxHash/FastLZ differential parity on
all four configurations), patch/merge tests, xxHash lock/build + 768 differential cases
and two-revision update flow, FastLZ lock/build + 1298 differential/edge cases
across native and LLVM default/`--opt` builds, plus small xxHash and FastLZ
benchmark checksum smoke tests. The workflow pins the `clang` command used by
`bin/zincar --backend=llvm` to `clang-18`; `tests/core_acceptance.py` also
compiles and runs the fixed `vendor/xxhash` and `vendor/fastlz` portable
vectors on all core platforms. The main `Zincar CI` workflow remains
responsible for the full strict/trust suite and other platforms.

## Performance analysis and results

The unified harness `vendor/xxhash/tests/bench.sh` (implemented by `bench.py`)
builds the same C reference (`clang-18 -O2 -std=c99`) and converted Zincar
source (`./bin/zincar build --opt`) with identical macros, input buffer, entry
API and iteration count, and reports XXH32 and XXH64 separately. It also records
peak RSS (`/usr/bin/time %M`), binary size, compile time and checksums; a
checksum mismatch fails the run.

```sh
PATH="/tmp/clang18shim:$PATH" BENCH_REPS=3 vendor/xxhash/tests/bench.sh 20000 65536
PATH="/tmp/clang18shim:$PATH" BENCH_REPS=3 ZINCAR_BACKEND=llvm vendor/xxhash/tests/bench.sh 20000 65536
```

`ZINCAR_BACKEND` selects `native` (default) or `llvm` and passes
`--backend=llvm` to `zincar build`; the reference side and the checksum check
are identical. The local `/tmp/clang18shim/clang` symlink pins the external
`clang` used by the LLVM path to `/usr/bin/clang-18` (Ubuntu Clang 18.1.8,
matching the C reference; the host default `/usr/local/bin/clang` is 22.1.2).
Because `vendor/xxhash/tests/bench.py` always adds `--opt` to the Zincar build,
the two default rows used the same harness with a temporary `ZINCAR` wrapper
that removes that single argument before invoking `bin/zincar`.

Measured at commit `25d4fdb` on this shared Linux x86-64 host (Ubuntu 26.04.1
LTS, Linux `7.0.0-48-generic`, Intel Xeon E5-2650L v4 @ 1.70 GHz, 4 vCPUs,
Python 3.14.4; 20000 iterations × 65536 bytes = 1250 MiB hashed per algorithm
per process). Each Zincar row is the median of three rotated harness
invocations, each itself the best of three repetitions (`BENCH_REPS=3`); the C
row pools the 12 matching C runs, and the range of the invocation results is in
parentheses. All checksums matched on every repetition. Compile times are
medians of the matching invocations (three per Zincar row, 12 pooled C runs);
C and LLVM peak RSS varied across runs (C 2028–2092 KiB, LLVM 1644–1708 KiB).

| Algorithm | Build | Runtime median (s) | Throughput (MiB/s) | Peak RSS (KB) | Binary (bytes) | Compile (ms) | Checksum |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| XXH32 | C (`clang-18 -O2`) | 0.3206 (0.3081–0.3362) | 3898.9 | 2028 | 16416 | 254.9 | 261519650 |
| XXH32 | Zincar native default | 21.7863 (21.7596–21.8328) | 57.4 | 392 | 19601 | 171.1 | 261519650 |
| XXH32 | Zincar native `--opt` | 0.3246 (0.3130–0.3319) | 3850.9 | 392 | 5412 | 204.5 | 261519650 |
| XXH32 | Zincar LLVM default | 3.4728 (3.4451–3.4728) | 359.9 | 1644 | 34696 | 269.0 | 261519650 |
| XXH32 | Zincar LLVM (`--opt --backend=llvm`) | 0.3207 (0.3060–0.3242) | 3897.7 | 1644 | 20848 | 454.4 | 261519650 |
| XXH64 | C (`clang-18 -O2`) | 0.1599 (0.1556–0.1646) | 7814.9 | 2028 | 16416 | 254.9 | 1846662818 |
| XXH64 | Zincar native default | 5.4878 (5.4590–5.4895) | 227.8 | 392 | 19601 | 171.1 | 1846662818 |
| XXH64 | Zincar native `--opt` | 0.1582 (0.1556–0.1665) | 7901.4 | 392 | 5412 | 204.5 | 1846662818 |
| XXH64 | Zincar LLVM default | 1.4864 (1.4738–1.4884) | 841.0 | 1644 | 34696 | 269.0 | 1846662818 |
| XXH64 | Zincar LLVM (`--opt --backend=llvm`) | 0.1600 (0.1592–0.1617) | 7812.5 | 1644 | 20848 | 454.4 | 1846662818 |

Both algorithms match the C checksums on every build. With `--opt`, native and
LLVM are at parity with C `-O2` within overlapping host noise: native XXH32 is
1.2% slower than C and LLVM `--opt` (0.3246 vs 0.3206/0.3207 s), and native
XXH64 is 1.1% faster than both (0.1582 vs 0.1599/0.1600 s). The native `--opt`
binary is smallest (5,412 bytes versus 16,416 C and 20,848 LLVM), peak RSS is
lowest (392 KiB versus ~2 MiB for C and ~1.6 MiB for LLVM), and native
compilation is fastest (204.5 ms versus 254.9 ms C and 454.4 ms for LLVM
`--opt`, whose time includes the external `clang -O2` invocation). Without
`--opt`, both backends are much slower: native default is ~68× slower than C
on XXH32 and ~34× slower on XXH64, while LLVM default (Clang `-O0`) is ~11×
slower on XXH32 and ~9× slower on XXH64. The earlier rounds below document how
the native backend reached this point (from the initial 30–40× gap to
multi-second combined-harness runs and then sub-second scalar output); the
table above is the fresh measured state at `25d4fdb`, and the narrative
paragraphs below are historical measurements from earlier rounds.

### FastLZ compression/decompression (second vendor workload)

The second vendored library, FastLZ, exercises a different compute-heavy
integer/pointer/loop shape: LZ77 hash-table probing, match search, literal
runs, overlapping match copies and narrow byte/word loads and stores across
both compression levels and decompression. The unified harness
`vendor/fastlz/tests/bench.sh` uses the same input buffer, iteration count and
checksum verification for C `clang-18 -O2` and every Zincar build, and reports
median/min/variance, throughput, relative throughput, binary size, compile
time and peak RSS. The full 32-row matrix (including LLVM `-O1`/`-O3` and
no-Zincar-`--opt` `-O2`) and the IR/backend analysis are in
[`vendor/fastlz/REPORT.md`](../vendor/fastlz/REPORT.md).

```sh
PATH="/tmp/clang18shim:$PATH" BENCH_REPS=5 BENCH_LLVM_EXTRA=0 vendor/fastlz/tests/bench.sh 500 65536
PATH="/tmp/clang18shim:$PATH" BENCH_REPS=5 vendor/fastlz/tests/bench.sh 500 65536   # adds LLVM -O1/-O3/no-IR-opt rows
```

Measured at commit `f0962f3` on this shared Linux x86-64 host (Ubuntu 26.04.1
LTS, Linux `7.0.0-48-generic`, Intel Xeon E5-2650L v4 @ 1.70 GHz, 4 vCPUs,
Python 3.14.4; C reference and LLVM backend both Clang 18.1.8 via the local
shim; 500 iterations × 65536 bytes = 31.25 MiB per process, median of 5; the
complete 32-row matrix and a second-matrix reproduction range are in
[`vendor/fastlz/REPORT.md`](../vendor/fastlz/REPORT.md)):

| Mode | Build | Median (s) | Min (s) | MiB/s | Rel. C |
| --- | --- | ---: | ---: | ---: | ---: |
| compress-L1 | C (`clang-18 -O2`) | 0.156239 | 0.154289 | 200.01 | 1.000 |
| compress-L1 | Zincar native default | 1.935478 | 1.909736 | 16.15 | 0.081 |
| compress-L1 | Zincar native `--opt` | 0.157642 | 0.155037 | 198.23 | 0.991 |
| compress-L1 | Zincar LLVM default | 0.512629 | 0.507127 | 60.96 | 0.305 |
| compress-L1 | Zincar LLVM `--opt` | 0.144874 | 0.143171 | 215.70 | 1.078 |
| compress-L2 | C (`clang-18 -O2`) | 0.139626 | 0.138225 | 223.81 | 1.000 |
| compress-L2 | Zincar native default | 1.830377 | 1.808475 | 17.07 | 0.076 |
| compress-L2 | Zincar native `--opt` | 0.144097 | 0.143489 | 216.87 | 0.969 |
| compress-L2 | Zincar LLVM default | 0.477602 | 0.475244 | 65.43 | 0.292 |
| compress-L2 | Zincar LLVM `--opt` | 0.126789 | 0.125036 | 246.47 | 1.101 |
| decompress-L1 | C (`clang-18 -O2`) | 0.084413 | 0.083560 | 370.20 | 1.000 |
| decompress-L1 | Zincar native default | 0.844910 | 0.827319 | 36.99 | 0.100 |
| decompress-L1 | Zincar native `--opt` | 0.079676 | 0.077786 | 392.21 | 1.059 |
| decompress-L1 | Zincar LLVM default | 0.288849 | 0.279570 | 108.19 | 0.292 |
| decompress-L1 | Zincar LLVM `--opt` | 0.070367 | 0.068246 | 444.10 | 1.200 |
| decompress-L2 | C (`clang-18 -O2`) | 0.100404 | 0.095455 | 311.24 | 1.000 |
| decompress-L2 | Zincar native default | 0.853548 | 0.850455 | 36.61 | 0.118 |
| decompress-L2 | Zincar native `--opt` | 0.087917 | 0.086787 | 355.45 | 1.142 |
| decompress-L2 | Zincar LLVM default | 0.301398 | 0.296718 | 103.68 | 0.333 |
| decompress-L2 | Zincar LLVM `--opt` | 0.091251 | 0.088548 | 342.46 | 1.100 |

All checksums match exactly on every build and repetition
(`243421649/36679`, `234013665/35336`, `3935129393/36679`, `3935129393/35336`).
LLVM `--opt` reaches or exceeds C `-O2` throughput in every mode (1.078–1.200×
relative in the table; 1.063–1.233× across two fresh matrices), while native
`--opt` reaches 0.969–1.142 of C: it is within ~3% of C on compression
(0.9–3.2% slower) and 6–14% faster on decompression. Against LLVM `--opt` by
median wall time, native `--opt` is 8.8% slower on compress-L1, 13.7% slower on
compress-L2, 13.2% slower on decompress-L1 and 3.7% faster on decompress-L2 in
this table (across two fresh full matrices: 8.3–8.8% slower, 13.6–13.7%
slower, 13.2–15.4% slower and 3.2–3.7% faster, respectively). Native default is
8.5–13.1× slower than C and 9.7–12.7× slower than native `--opt`. The native
binary is 12,013 bytes (native default 33,442; LLVM default 38,424; LLVM
`--opt` 25,296), compilation is 374.1 ms for native `--opt` (C 452.1 ms, LLVM
`--opt` 644.7 ms) and peak RSS is 392 KiB versus about 2 MiB for C and LLVM.
Against the documented pre-follow-up baseline (rel. C 0.249–0.300, 15,862-byte
binary), native `--opt` is 3.87–4.60× faster with a smaller binary. LLVM
default (Clang `-O0`) is 3.3–4.1× slower than LLVM `--opt` and 3.3–3.6× slower
than native `--opt`; keeping Clang `-O2` but skipping Zincar `--opt` is 4%
slower on compress-L1, tied on compress-L2, 12% slower on decompress-L1, and
17% faster on decompress-L2 in this run (13–17% faster across the two fresh
matrices, so that mode remains layout-sensitive). Clang `-O1`/`-O2`/`-O3` land
within ~1–3% of each other on most modes (`-O2` led compress-L1, `-O3` led
decompress-L2 by ~9–12% across the two runs). The backend's direct scalar SSA,
address, narrow-width and 32-bit IR lowering is the key enabler, with Clang's
shared optimizer inlining the hinted helpers (`alwaysinline` for tiny helpers,
`inlinehint` for larger loop-bearing helpers). FastLZ has no dynamic unsigned
64-bit `ushr64`/`udiv64`/`urem64` operations, so that LLVM optimization
contributes little here; narrow-width, address and 32-bit instruction formation
matter most. The native path closes most of the old call-overhead gap by
inlining bounded loop-bearing and non-leaf helpers (`flz_cmp`, `flz_literals`,
`flz1/2_match`, `fastlz_memmove`) under cost and label budgets, then applying
boolean/mask folds and bounded local CSE plus branch fallthrough/flags fusion,
direct memory operands, immediate compares, commutative binops, `lea` immediate
arithmetic, direct byte/word stores, a leaf register pool with a no-division
`rdx` home, and guarded same-endpoint interval reuse. PR #197 additionally
folds block-local affine addresses into load/store offsets, removes dead pure
update chains and pure binops, narrows masked shifts and immediately truncated
32-bit arithmetic, broadens spill candidates to the full register file with
equal-use farthest-end eviction, and places CFG then-arms before their join.

A later source-polish pass (constant `ushr64` shifts, do-while(0) flattening,
dead branch removal, identity/conversion cleanup and precedence-based
parentheses) was measured with the same `bench.sh` harness in this Linux
x86-64 container (20000 iterations × 65536 bytes, best of 3): checksums stayed
`261519650`/`1846662818`, the native perf binary shrank 8088 -> 7834 bytes,
native XXH32 moved 2.4752 -> 2.4597 s and XXH64 0.8162 -> 0.8116 s, and the
LLVM backend stayed within measurement noise (0.3430 -> 0.3397 s XXH32,
0.1744 -> 0.1723 s XXH64). Constant logical shifts now use the single
`ushr64` builtin instead of a shift-plus-mask pair without a native or LLVM
regression.

### Native parity follow-up and optimized-tool PE fix (25d4fdb)

The `25d4fdb` general follow-up added, without any vendored-library name,
constant or special case:

- interprocedural constant-argument specialization for small pure call sites,
  dead pure-definition elimination across branches, sign-extension shift-pair
  folding, 32-bit update-chain coalescing, and bounded counted copy-loop
  unrolling (four-wide bulk plus branch-cascade remainder only when loop
  variables are dead after the loop);
- LICM big-constant hoisting plus a second LICM after CFG/DCE; LICM now treats
  definitions anywhere after the loop header as loop-carried so loop bodies
  extending past a conditional back edge are not mis-hoisted (regression in
  `tests/licm.zcr`);
- backend width/rotate/mask annotations with 32-bit `imul`/shift/`lea`/mask
  lowering, register-allocation dead Copy/Const skipping, direct spilled
  const/copy/byte stores, indexed and scaled memory operands, 32-bit assembler
  opcodes, and REX byte-register encoding;
- the optimized-tool PE-header fix: the old `enc_mem` omitted REX for 8-bit
  register numbers 4..7 and parsed `r8w..r15w`/`r8b..r15b` incorrectly, so the
  optimized assembler encoded `sil`/`dil`/`r8b`/`r9b` byte stores wrongly and
  corrupted Windows PE header writes when the assembler itself was built with
  `--opt`. `compiler/as_core.zcr` now derives REX/SIB for all byte and indexed
  forms, and `compiler/backend.zcr` preserves zero-extension when a masked
  32-bit value reuses its source home or is produced by an overflow-prone
  multiply. `tests/asm.zcr` pins `mov [mem], sil/dil/r8b/r9b` plus indexed
  `lea` encodings, `tests/opt.zcr` covers 32-bit mask zero-extension, REX byte
  stores, IPA constants and copy-loop unrolling, and the optimized host pair
  was verified with `python3 tests/pecheck_reference.py` (`PE-OK`, byte-identical
  PE image).

Budget at `25d4fdb`: **932,045 / 1,048,576 source bytes (88.9% used,
116,531 free, above the 10% headroom gate)**, **444 spills across 1,505
functions** (`4440 <= 4515` for `spills * 10 <= fns * 3`), and 12,796,600 /
67,108,864 bytes of IR lowering arena. `tools/capacity_gate.py`,
`tools/stack_gate.py`, `tools/frame_gate.py` and `tools/guard_gate.py` pass on
the freshly bootstrapped pair. At `25d4fdb` the remaining FastLZ native `--opt`
gap was concentrated in compression-L1/L2 and decompress-L1 (13–26% slower than
LLVM `--opt` by median wall time; decompress-L2 was 5% faster), while xxHash
was within ~1% of C `-O2` and LLVM `--opt` on both algorithms.

### FastLZ parity2 follow-up (PR #197, f0962f3)

PR #197 adds another general optimizer/backend pass, still without any
vendored-library name, constant or special case:

- block-local affine address folding into load/store offsets and dead pure
  update-chain cleanup;
- masked-shift narrowing and dead pure-binop elimination in the optimizer;
- register-allocation spill candidates broadened to the full register file with
  equal-use farthest-end eviction;
- backend narrowing of immediately truncated 32-bit arithmetic annotations,
  and CFG placement of then-arms before their join.

The fresh `f0962f3` FastLZ matrix (with a second full matrix on the same host
within 3.2% on every native `--opt` median) keeps all checksums identical.
Native `--opt` binary size shrank from 12,673 to **12,013 bytes**. The compiler
budget at `f0962f3` is **942,392 / 1,048,576 source bytes (89.9% used, 106,184
free, keeping the 10% headroom gate)**, **442 spills across 1,528 functions**
(`4420 <= 4584` for `spills * 10 <= fns * 3`), and 13,043,856 / 67,108,864
bytes of IR lowering arena. `tools/capacity_gate.py`, `tools/stack_gate.py`,
`tools/frame_gate.py` and `tools/guard_gate.py` pass on the freshly
bootstrapped pair.

| Mode | 25d4fdb native `--opt` (s) | 25d4fdb Rel. C | f0962f3 native `--opt` (s) | f0962f3 Rel. C | Speedup |
| --- | ---: | ---: | ---: | ---: | ---: |
| compress-L1 | 0.173868 | 0.937 | 0.157642 | 0.991 | 1.10× |
| compress-L2 | 0.160272 | 0.915 | 0.144097 | 0.969 | 1.11× |
| decompress-L1 | 0.080004 | 1.031 | 0.079676 | 1.059 | 1.00× |
| decompress-L2 | 0.088199 | 1.091 | 0.087917 | 1.142 | 1.00× |

Compression medians drop ~9–10% versus the `25d4fdb` run (6.5–9.5% in the
second fresh matrix), while decompression is unchanged within host noise. The
residual native `--opt` gap against LLVM `--opt` narrowed on compress-L1/L2 to
8.3–8.8% and 13.6–13.7% slower across the two fresh matrices; decompress-L1 is
13.2–15.4% slower and decompress-L2 is 3.2–3.7% faster. Native `--opt` is now
within ~3% of C `-O2` on compression and 6–14% faster on decompression. The
remaining cost is general backend work (register pressure/spills and loop
layout), not library-specific lowering.

### Layer-by-layer evidence and bottleneck classification

The gap was analysed from all four layers rather than assumed from source
appearance:

1. **C assembly (`clang-18 -O2`)**: all round/load helpers are inlined; each
   loop iteration is four independent load/add/mul/rotate lanes with no calls
   and values kept in registers.
2. **Generated Zincar source**: the first version called `XXH32_round` and
   `XXH_readLE32_align` per lane, wrapped every narrow operation in `ztr_u32`,
   emitted `let ztr_set_N = expr; x = ztr_set_N` copies, kept a first-iteration
   flag in `do`/`while`, and used helper calls for unsigned 64-bit comparisons
   and shifts. Generated source is now ordinary hand-written-shaped Zincar:
   function bodies are flat, statement assignments and compound assignments
   write directly, constant indexes stay inline, side-effecting indexes use
   one natural-named local, and narrow conversions appear once at the C
   conversion points as `.trunc_*()` (for example
   `acc_local = (acc_local + input * 2246822519).trunc_u32();`).
3. **Zincar IR (`--emit=ir --opt`)**: the first hot loop contained eight calls
   per iteration (4 loads + 4 rounds) and helper call chains. After the general
   compiler changes the `XXH32_consumeLong`/`XXH64_consumeLong` IR has no calls
   in the loop: loads and arithmetic are direct, round and read helpers are
   inlined (including multi-block, multi-return leaves), repeated `a*a`-style
   invariant expressions are shared by LICM/CSE, and narrow masks/copies are
   mostly propagated. Residual IR shows branch diamonds left by inlining the
   alignment-check helper (two arms with identical `load4`), repeated
   `& 0xffffffff` masks across blocks (since folded by the whole-function
   known-bits join; see below), and 45 spilled slots in
   `consumeLong` due to register pressure.
4. **x86-64 machine code (`emit-elf-asm --opt` → assembler, `objdump -d`)**:
   the current backend uses the SysV register allocator with parameterized
   leaf/callee/non-leaf pools, emits immediate `shl/sar` and immediate
   add/sub/and/or/xor, and uses 32-bit `mov` zero-extension instead of
   `movabs/and` for `& 0xffffffff` with a home register. Disassembly of the
   hot loops confirms these forms, but also shows stack spills of
   accumulators/pointers around the inlined branch diamonds (12 branches per
   16-byte block versus 1 in C). The internal assembler now relaxes branches
   to 2-byte rel8 encodings when the displacement fits (see the assembler
   section below), matching Clang on short forward/backward edges.

Classification of the performance work:

* **Language capability gaps.** Native `u64` relational comparisons are now
  used directly. Unsigned 64-bit right shifts (constant and dynamic) and
  unsigned 64-bit `/`/`%` now lower to the safe native
  `ushr64`/`udiv64`/`urem64` builtins (IR Binops
  `u64.ushr`/`u64.udiv`/`u64.urem`), so the legacy `ztr_ushr64`/`ztr_udiv64`/
  `ztr_urem64` prelude helpers were removed. The conversion helpers and every
  other `ztr_` artifact name were also removed: current translation uses
  explicit `.trunc_*()`/`(expr != 0)` conversions and natural helper/temporary
  names (`rotl32`, `bswap64`, `memcpy`, `loadp0`, ...).
* **Translator generation quality.** Fixed generically: native u64 comparison
  lowering, constant logical right shifts through `ushr64`, exact `do`/`while`
  lowering (including `do`/`while(0)` macro bodies and constant loop
  conditions), little-endian small-`memcpy` direct loads with precise
  address-use accounting, direct statement/compound assignments,
  single-evaluation side-effecting subscripts with inline constant indexes,
  shared/composed narrow truncations in bit-preserving chains, identity and
  dead-branch folding, precedence-based expression parentheses, and the
  semantic fixes above.
* **Compiler optimization gaps.** Implemented generically: copy propagation,
  bitmask/constant/identity/multiply-by-power-of-two folding, adjacent
  boolean-negation and mask-chain folding with bounded local CSE, larger and
  multi-block leaf inlining plus native-only bounded-loop/multi-return/non-leaf
  inlining under cost/label budgets with fresh labels, LICM with single-def
  safety and shared-expression CSE, parameterized register pools with leaf
  `rdx` homes and guarded same-endpoint reuse, branch fallthrough/flags fusion,
  direct memory forms, immediate compares and ALU forms, direct byte/word
  stores, and cross-block mask propagation (the whole-function known-bits join
  below). Remaining opportunities: register-pressure/spill reduction, loop
  layout and cross-block copy-chain elimination in `consumeLong`. None of these
  changes are xxHash-specific; no algorithm was replaced by hand-written code.

### Native backend CFG simplification

`compiler/cfg.zcr` is a general CFG simplification pass derived from the IR
shape rather than any source pattern. It rebuilds basic blocks on labels with
explicit fallthrough edges, then iterates to a fixed point:

* single-definition constant analysis with block/instruction dominance
  (`cfg_val_usable`) so constants propagate across blocks only through
  dominated uses; constant branches become unconditional jumps, and branches
  whose two arms are the same block collapse;
* unreachable-block removal, and redirection of edges through label-only or
  label-plus-jump trampoline blocks, followed by unused-label removal;
* identical-arm merging for straight-line side-effect-free arms: when both
  arms match instruction-for-instruction (with a consistent temp renaming),
  end at the same join, and no mapped temp is live outside the arms, the true
  arm is hoisted before the branch and the branch becomes a jump to the join;
* single-predecessor merging for blocks entered only by a jump from the
  immediately preceding block.

The pass currently runs after `ind` (`inline -> opt -> licm -> ind -> cfg ->
dce`). Running it before LICM exposed LICM's layout heuristic (which assumes
the instruction immediately before a loop label is a real preheader jump) to
redirected/dead trampoline blocks; the ordering keeps semantics intact until
that heuristic is made CFG-robust. On the scalar xxHash benchmark the pass
reduces `XXH32_consumeLong` from 164 lines / 6 branches / 15 jumps to 103
lines / 1 branch / 1 jump while keeping both checksums unchanged; measured
XXH32 wall time drops from 0.365 s to about 0.31 s. `tests/cfg.zcr` checks
each transformation and its runtime behaviour independently (including cases
that must not be folded, such as loop-carried multi-definition values and
non-identical arms).

### IR integer type design (review)

The IR carries every integer as i64: instruction records have no width or
signedness on values, and the source language's `i8/u8/i16/u16/i32/u32` codes
survive only in the frontend (`sizeof_base`, `narrow_int_bits`) and in
load/store widths. `narrow_int` materialises narrow types at assignments,
returns and globals: unsigned as `v & ((1 << N) - 1)`, signed as a shift pair
`v << (64-N) >> (64-N)`, bool as `v != 0`. Findings from the optimized scalar
xxHash IR (845 lines):

* 76 `& 4294967295` truncation masks survive `--opt`, 32 of them in
  `XXH32_consumeLong`. Only one is a static mask-of-mask: the existing
  known-bits pass (`compiler/opt.zcr`) already folds chains of masks and
  masks of `& | ^ << >>` results. Of the rest, ~15 were masking values whose
  high bits were already known clear (relational results: 0/1, and
  zero-extending narrow loads), and the remaining ones are genuine
  truncations after `+ - * <<` where the operation can set bits above 32.
  No sext shift-pairs survive on this unsigned workload.
* Both backends re-derive the lost semantics independently: the native
  backend pattern-matches `x & 4294967295` into a 32-bit zero-extending
  move, and the LLVM backend walks def chains (`ll_is32`) to narrow rotate
  operands to i32. That is exactly the duplicated recovery the IR design
  should not require.
* The mask noise does obstruct analysis more than instruction selection: a
  range/known-bits pass is the general answer to "is this value already in
  the low 32", and the optimizer's table is the single place that should
  hold it. Extending it to relational results (possible-one bits = 1) and
  narrow zero-extending loads (bits = `(1 << 8*width) - 1`) removes those
  masks for every backend at once; that is the "minimal type information"
  decision, and it costs one pass-local table, not an IR format change.

Conclusion: **no IR rewrite and no native fixed-width opcodes**. The i64
waist stays; narrow-type semantics remain explicit truncations; the shared
opt pass absorbs the redundant ones via known-bits (optimizer tests pin the folds
and the must-keep cases); and the remaining per-backend pattern matching is
kept to instruction formation only (choosing `mov eax`/`rol`/`llvm.fshl.i32`),
not semantic recovery. If the microbenchmarks later show width-related gaps
beyond this, the next step is a shared width-inference helper used by both
backends (one def-chain walk, one place), not per-backend recognisers and
not a typed IR.

### Whole-function known-bits join

The known-bits table from the review above is epoch-stamped per block, which is
precise inside a block but forgets everything at a boundary. That showed up as
repeated `t = t & 4294967295` truncations of loop-carried values in
`XXH32_consumeLong`: every definition already kept the value inside 32 bits,
but the knowledge did not survive the back-edge. Two generic fixes in
`compiler/opt.zcr`:

* **Whole-function join.** Per function, the same transfer function is iterated
  to a fixed point: for every tN, the union of the possible-one bits of all
  values it can hold anywhere in the function, including loop back-edges.
  Reads inside the iteration treat not-yet-written names as bottom (0), which
  keeps the transfer monotone upward and yields the same least fixed point
  whatever the instruction order; after the fixed point a name never defined in
  the function (a parameter) reads as unknown, never as zero. The main walk
  prefers the precise per-block epoch entry and falls back to the join at block
  boundaries, so a mask whose operand is already known to fit folds across the
  boundary and loop-carried values are not re-masked each iteration. The epoch
  table, the join table and the mode travel as one mask-context block instead
  of four hot-walk parameters: the register-allocation self-build spill
  budget on the compiler itself (spills <= 0.3 per function) is sensitive to parameter growth in the walk, and the
  packed form keeps the compiler's own spill count at the pre-change level
  (365 -> 366 while three functions were added).
* **Xor bound fix (correctness).** The possible-one bound of `a ^ b` is
  `a | b` — a bit may appear when either side may have it — while the previous
  `a ^ b` of the two masks under-approximated (both masks 1 give 0) and folded
  live truncations away. `(a ^ b) & 2` on two `& 1` inputs used to drop the
  `& 2` and return 1 instead of 0; the optimizer suite pins the case with an IR-shape and a
  runtime check.

A self-copy rule in DCE (`tN = copy tN`) removes the identity moves the fold
can leave behind. Measured on the scalar xxHash IR (`--emit=ir --opt`):
surviving `& 4294967295` truncations drop from 76 (before known-bits folding) to 61 (with known-bits folding) to
**51** here (`XXH32_consumeLong` 24 -> 16, `XXH32_endian_align` 12 -> 11,
`XXH32_finalize` 12 -> 11), one `& 255` disappears, both runtime checksums
are unchanged, and the perf binary shrinks 7748 -> 7667 bytes. The fixed
point costs nothing measurable: self-compiling the compiler with `--opt` stays
at 0.93-0.95 s wall and 31 MB peak RSS.

### Cross-block copy folding

The register allocator is already a linear scan over per-name intervals: it
sorts `(start, end, slot)`, evicts the least-recently-used weighted interval and
gives each name one home for its whole life. Two consequences follow from the
"one home per name" model and the backend's self-move suppression: (a) a name
that is only a copy of another can be renamed away in the IR at zero cost, and
(b) any copy that survives should have its two ends allocated the same home so
the emitted `mov` disappears. The shareable fix is at the IR layer, so both
backends inherit it instead of each growing its own pattern matcher.

`opt_copy_fold` in `compiler/opt.zcr` applies two semantics-preserving rules,
repeated to a fixed point because one fold can expose another:

* **Dead-copy definition redirect.** `tX = <def>; tY = copy tX` where `tX` has
  one definition and this copy is its only read becomes `tY = <def>`. This
  removes load sinks, loop-cursor self-updates (`t28 = t1 + 4; t1 = t28`) and
  loop-carried accumulator copies. The chain collapses in a single walk.
* **Parameter copy propagation.** `tY = copy pN` where `tY` is defined once:
  since parameters are never redefined, every read of `tY` can read `pN`
  directly and the copy is dead. A multi-definition `tY` (e.g. a cursor
  reassigned in a loop) is deliberately kept — its later definitions can hold
  something other than `pN`.

Both rules require the def and the copy to be adjacent surviving instructions;
an intervening label or any other touch of the copied name keeps the copy, so
no value crosses a block boundary on a renamed definition. The pass runs after
DCE and re-counts uses on every round, keeping the use/def-count tables exact.

Measured on the scalar xxHash IR (`--emit=ir --opt`): pure `tN = tM/pN` copies
drop from 121 to **66** (−45%), the perf binary shrinks 7667 -> **7420** bytes,
and both runtime checksums are unchanged. In the hot `XXH32_consumeLong` loop
the load sinks, cursor self-updates and loop-carried copies all disappear; the
remaining copies are parameter boundaries (`t1 = p1`) that the allocator's home
assignment must handle.

**Register-allocation self-build budget review.** The self-build spill guardrail (`spills * 10 <= fns * 3`)
counts spills over the compiler's own IR, which includes the opt pass itself.
Adding the seven fold helpers raised the count 366 -> 372 while raising `fns`
1226 -> 1233; the ratio is a static proxy, not the actual runtime cost of the
generated code. Rather than loosen the budget, the real register pressure was
reduced: the tables/epochs the fold walk needs are packed into one context
pointer (as the earlier mask-context packing did), and the value/count/def-count
epochs live in that context instead of as live locals in `opt_module`. This
brought the compiler's own spills to **368/1233** (0.299 per function, below the
pre-change 366/1226 = 0.299) with the fold's behaviour and output unchanged —
caught and corrected a wrong-epoch read that had silently weakened the fold
(pure copies 66 -> 110) before committing. The budget stays strict; a future
runtime-weighted spill metric (e.g. weighting a spilled slot by its loop-depth
use count, which `ra_plan` already computes) is noted as a more faithful
supplement, not a reason to relax the current guardrail.

### Three-operand immediate multiply (instruction selection)

The x86-64 emitter used to materialise every multiply immediate into `rcx`
(`mov rcx, imm; imul dst, rcx`) even when the multiplier fits a signed int32,
where `imul dst, src, imm32` encodes the whole operation in one instruction.
`e_inst_rg_binop` now emits that form when the right operand is an int32
immediate: the source operand stays in its home register (or is loaded once
into the destination when it has no home), and no scratch register is touched.
The three-operand form sign-extends `imm32`, so it is exact for multipliers in
`[-2^31, 2^31)`; larger constants keep the safe two-operand path.

The new assembly syntax had to be accepted across the whole tool chain to keep
bootstrapping honest: `compiler/as.zcr`, the byte-identical cold-start
reference `asm0/zincaras.py`, and the frozen `seed/as.zcr` all gained the
`REX.W 69 /r imm32` decoder. The seed assembler only needs to *decode* the new
form — the seed compiler never emits it — so its generated code is unchanged
and the three-generation bootstrap stays consistent. The `mix` assembler test
pins the encoding (positive and negative immediates) and the Python reference
is byte-checked against the Zsh assembler.

Measured on the scalar xxHash IR: three small-constant multiplies take the
three-operand form and the perf binary shrinks 7420 -> 7399 bytes.

A follow-up in the shared opt pass extends this to the hot `XXH32_consumeLong`
multipliers (2246822519, 2654435761), which are wider than int32. The narrow
integer lowering always follows such a product by `& 0xffffffff`. When that
mask is the product's **only** read, `c` and `c - 2^32` give the same low 32
bits, so the constant is normalized to its signed-int32 residue and the emitter
uses the compact form. The check is deliberately conservative: a product read
anywhere else at full width keeps its original u32 constant — normalizing it
would change the 64-bit value. With this, all eight hot-loop multiplies become
`imul r13, r8, imm32` (the source now also comes straight from its home), the
binary shrinks further to **7279** bytes and the `mov rcx, imm` count drops
14 -> 4; both runtime checksums and all 768 xxHash differential cases are
unchanged. The optimizer suite grows to 27 checks (11 test phases), pinning both multiplier signs,
the conservative multi-read case and the normalized single-read case. Compiler
self-build spills move 368 -> 369, still inside the strict 0.3/function budget
(369 <= 369.9).

### Internal assembler short-branch relaxation

`compiler/as.zcr` (and the cold-start reference `asm0/zincaras.py`, kept
byte-identical) relaxes x86-64 jumps to the 2-byte rel8 form when the
displacement fits `[-128, 127]`, otherwise rel32. Each round records the
still-long text jumps during the label pass and tests their targets against
the finished symbol table; accepted jumps shrink the layout, which can bring
further jumps into range, so the rounds iterate to a fixed point (monotone:
shortening only moves targets closer, so an accepted rel8 jump stays valid).
A bounded 32-round fallback to all-long keeps pathological inputs correct and
compile time bounded, and the final emission re-verifies that all segment
lengths match the measured ones.

Forward jumps are judged against the layout after their own shortening (a
forward target moves closer by the 3/4 saved bytes); backward jumps against
the current end-of-instruction offset. PE `.stack` metadata is reset with
every label pass so the relaxation re-scans do not look like duplicate
directives. Machine code for the compiler image shrinks about 4.5% (13930 of
~14k jumps on `compiler/main.zcr` relax, 3 rounds to converge); the assembler
cost is a bounded number of extra label-pass scans (~1.7× on the largest
input). `tests/zincaras.zcr` adds seven fixtures pinning the exact bytes at
both sides of the rel8 boundary for forward jumps and taken conditional jumps
(127/128 bytes), backward `jne` displacements of -128 and -131, and a
multi-round trampoline cascade, and executes each assembled ELF (padding is
0xcc so a mis-relaxed branch crashes instead of reaching the exit-42 stub).
Determinism (two builds byte-identical) is checked on the relaxed output.

### LLVM backend investigation: closing the XXH32 gap

The LLVM backend is an independent code path (`compiler/backend_llvm.zcr`)
that emits textual LLVM IR; comparing it against Clang isolates frontend IR
semantics from native backend code generation. The investigation followed the
same seven steps for both compilers:

1. **Optimization level, target and features.** Both sides use Clang 18.1.3
   `-O2` (`clang -O2 ... -###` shows identical `-target-cpu x86-64`,
   `-tune-cpu generic`, `-mrelocation-model pic`, `-vectorize-loops`,
   `-vectorize-slp`, no extra `-mavx` flags). The Zincar LLVM backend emits
   unoptimized alloca-based IR and lets `clang -O2` run the single shared
   pipeline, so optimization configuration is not the difference.
2. **Pre-optimization IR.** Clang's IR marks `XXH32_round`,
   `XXH32_readLE32_align` and related helpers `alwaysinline` and keeps narrow
   integer types (`i32`). Zincar carries every integer as `i64`, wraps narrow
   values in `and 4294967295`, and expresses rotation as 64-bit
   `shl/lshr/or` plus masks, so no 32-bit rotate idiom is visible to LLVM.
3. **Shared optimization pipeline.** Both modules go through the same
   `clang -O2` pipeline; the generated `XXH32` function is fully inlined on
   both sides, so the comparison is of equivalent scalar loops.
4. **Optimized IR.** Clang produces `fshl i32` for the rotation and keeps
   32-bit arithmetic; Zincar's optimized IR keeps 64-bit shifts, masks and
   `zext/trunc` chains around each lane.
5. **Machine loop.** Clang's loop has four independent 32-bit
   load/add/imul/rotate lanes; Zincar's LLVM-backend loop carried extra
   64-bit mask/shift instructions per lane.
6. **Hardware counters** (`perf_event_open`, exclude-kernel, same 20000 ×
   65536 workload):

   | Build | Cycles | Instructions | Branches | Branch misses | IPC | Runtime (s) |
   | --- | ---: | ---: | ---: | ---: | ---: | ---: |
   | C `-O2` | 471,201,326 | 1,557,911,436 | 82,144,600 | 23,864 | 3.31 | 0.1290 |
   | Zincar LLVM before fix | 636,670,798 | 3,197,173,381 | 82,151,996 | 24,379 | 5.02 | 0.1712 |
   | Zincar LLVM after fix | 468,961,012 | 1,558,373,396 | 82,132,011 | 24,495 | 3.32 | 0.1283 |

   The pre-fix build executed 2.05× the instructions at higher IPC but took
   1.35× the cycles; the extra 64-bit mask/shift uops and dependencies were
   the entire gap.
7. **Generic fix.** `backend_llvm.zcr` now builds a per-function definition
   table, proves a value is in `[0, 2^32)` with a bounded recursive range
   check (`ll_is32`: small loads, in-range constants, copies, masking,
   bitwise ops and arithmetic right shifts), recognises
   `((x << c) & 0xffffffff) | (x >> (32 - c))` with `1 <= c < 32` and emits
   `%l = load i64; %t = trunc i64 %l to i32; %r = call i32 @llvm.fshl.i32(...);
   %z = zext i32 %r to i64`, declaring `@llvm.fshl.i32` on demand. It is
   shape-based and contains no xxHash-specific names or constants; LLVM then
   recovers `rol` in the machine loop and narrows the surrounding arithmetic.
   `tests/backend.zcr` asserts the emitted `llvm.fshl.i32` and executes
   `examples/rot32.ir` with `-O2` (exit 70).

**Porting to the native backend (investigated and deferred).** The same
rotate pattern was implemented in the native backend with a `rol r32, imm`
instruction and assembler encoding. It compiled, matched the checksum and
768 differential cases, and reduced executed instructions from 12.22B to
10.25B (-16%), but measured runtime with the internal assembler regressed
from ~0.365 s to ~0.407 s. Re-assembling the identical emitted `.s` with
Clang gave 0.325 s versus 0.40 s for the internal assembler, and shifting
code placement changed runtime between 0.32 s and 0.45 s. The cause is the
native assembler's fixed rel32 jumps (5/6 bytes) combined with loop layout
sensitivity, not the rotate instruction itself: the hot `consumeLong` loop
still has 12 branches per 16-byte block from the inlined alignment-check
diamonds versus 1 in C. That experiment was reverted so the native benchmark
does not regress. CFG simplification of identical branch arms and assembler
short-branch relaxation have since landed as general compiler changes; loop
layout sensitivity remains, and rotate fusion can be re-measured on top of
those.

## Known limitations and roadmap

- Clang 18.1.3 LibTooling is required to build/run the translator; only Linux
  x86-64 has been exercised end to end here. macOS/Windows translator builds
  and non-x86/aarch64/big-endian targets are untested.
- The C subset intentionally rejects many constructs; `--list-features` and
  diagnostics are the contract. Scalar `float`/`double` are supported only in
  the documented standalone scalar subset; `long double`/non-standard floats,
  float aggregates/pointers/globals/varargs, `_Complex`, math/external calls,
  FENV/rounding/contraction pragmas, unions, bitfields, struct-by-value
  args/returns, function pointers, variadics, indirect calls, `malloc`,
  non-scalar globals, and `volatile` are rejected.
- The xxHash snapshot covers XXH32/XXH64 one-shot scalar paths only; streaming,
  XXH3, SIMD and xxhsum are excluded by explicit macro configuration. The
  FastLZ snapshot covers the complete block compression/decompression API
  (levels 1/2 and the automatic wrapper) with the pure byte-copy configuration
  selected by `FASTLZ_USE_MEMMOVE=0`; FastLZ has no streaming API and its CLI
  examples are intentionally outside the vendored library. Next steps include
  the xxHash streaming interface and LZ4 block compression.
- With `--opt`, the native backend remains at parity with C `-O2` and LLVM
  `--opt` on xxHash within host noise (see the `25d4fdb` table above; the
  `f0962f3` check kept both checksums and parity unchanged) and reaches
  0.969–1.142 of C `-O2` throughput on the FastLZ blocks. Its residual FastLZ
  gap against LLVM `--opt` is 8.3–8.8% slower on compress-L1, 13.6–13.7% slower
  on compress-L2 and 13.2–15.4% slower on decompress-L1 across two fresh
  `f0962f3` matrices, while decompress-L2 is 3.2–3.7% faster; remaining cost is
  register pressure/spills, branch layout and loop code shape rather than
  correctness shortcuts or library-specific lowering. Without `--opt`, the
  native path is still ~34–68× slower than C `-O2` on xxHash and ~8.5–13×
  slower on FastLZ, while LLVM without `--opt` uses Clang `-O0` and is ~9–11×
  slower on xxHash (and 3.3–4.1× slower than LLVM `--opt` on FastLZ). LLVM
  `--opt` matches or exceeds C `-O2` on all xxHash and FastLZ modes (see
  `vendor/fastlz/REPORT.md`).
- The translator is not yet self-hosted; the compiler/assembler self-bootstrap
  chain does not depend on Clang or the translator.

### Zincar-owned source notation (experimental)

The plain converter still emits directly compilable Zincar and does not opt
in to presentation changes. To materialize current presentation syntax,
build the Zincar renderer once and run the composed translation pipeline:

```sh
zincar build tools/render-source.zcr --safe --opt --module-source lib/line_reader.zcr -o .build/translate/render-source
translate/materialize.sh result.zcr input.c --entry main --module translated
```

The pipeline asks the unchanged C converter to emit portable assignments
with opt-in v1 metadata. For example, the markup for a discarded signed
`i64` update accompanies the portable statement `total = (total + delta);`.
The Zincar neutral-dump translator accepts the same `--source-handoff` flag and
emits equivalent v1 metadata for eligible signed 64-bit local updates.
The Zincar renderer alone owns the choice to write `total += delta;`. Its
`--portable` mode strips consumed metadata while preserving the assignment
notation. The renderer can also omit the final semicolon on a validated
standalone update terminated by LF or CRLF: set `ZINC_SOURCE_STYLE=bare`
when materializing, or call the renderer with `--bare`. EOF without a
terminator and all unannotated statements retain their existing syntax.
New presentation rules over the same normalized operation can
ship in the renderer without rebuilding the C converter.

This prototype describes only signed 64-bit named-local updates whose
result is discarded and whose right operand has no side effects. Conversion
semantics, value-producing assignments, promotions, pointer arithmetic,
and evaluation order remain the translator’s responsibility. This is not
a general formatter or a claim that unrepresented semantics adopt new
syntax automatically. Unknown versions pass through; a recognized marker
must agree with its following normalized statement or rendering fails.
Compile the rendered program normally: metadata does not override type
checking or grant permission. The composed command stages its output and
does not replace the destination if translation or rendering fails.
