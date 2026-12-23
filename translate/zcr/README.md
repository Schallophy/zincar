# Neutral-dump C → Zincar translator

This directory contains the experimental, additive rewrite of the C → Zincar
translator in Zincar itself. The legacy C++ translator (`zincartr`) and all of
its workflows are unchanged; until the new path reaches parity it is exercised
by its own subset suite and never replaces legacy output.

## Architecture

```
C source + target / -D / -I
        │
        ▼
zincar-cdump                     thin Clang 18 LibTooling adapter
  (translate/src/cdump.cpp)      preprocessing, parsing, semantic analysis only
        │
        ▼
versioned neutral dump (schema 1)
  types, layouts, project decls, AST nodes, evaluated constants, comments
        │
        ▼
zincar-ztr                       translator policy in Zincar
  (translate/zcr/*.zcr)          reachability, naming, layout validation, diagnostics,
                                 type mapping, expression/statement lowering, source emission
        │
        ▼
Zincar source module             `unsafe module NAME;` + helpers + readable code
        │
        ▼
./bin/zincar build               current compiler (no Clang, no Python)
```

The adapter contains no translation policy: it selects no entries, does no
reachability or naming, emits no diagnostics wording and no Zincar source.
It dumps only project-located declarations and AST nodes (never standard-header
ASTs); references to external/system functions or globals are represented by
`FUNC_REF`/`VAR_REF` entries with id `-1` and their source name so the Zincar
translator can diagnose them. Output is deterministic and contains no
timestamps, random identifiers, or absolute pointers.

## Build and run

Build the legacy translator and the new adapter (requires the pinned Clang
18.1.3 packages described in `docs/translation.md`):

```sh
cmake -S translate -B .build/translate -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build .build/translate                  # builds zincartr and zincar-cdump
python3 tools/bootstrap.py --install            # builds ./bin/zincar
./bin/zincar build translate/zcr/main.zcr --module-source lib/bytes.zcr -o .build/translate/zincar-ztr
```

Translate a C file through the two-stage pipeline:

```sh
.build/translate/zincar-cdump input.c --target x86_64-unknown-linux-gnu \
    -DNAME=1 -Iinclude -o input.dump
.build/translate/zincar-ztr input.dump --entry main --module mymod \
    --license-file LICENSE -o mymod.zcr
```

Adapter options: `-o FILE` (required), `--target TRIPLE`, `-D NAME[=VALUE]`,
`-I DIR`, `--version`, `-h`/`--help`.

Translator options: `-o FILE` (required), `--module NAME` (default
`translated`), `--entry NAME` (repeatable, required), `--license-file FILE`,
`--source-handoff`, `--list-features`, `--version`, `-h`/`--help`. The
translator does not invoke
Clang and does not accept preprocessor/target options; those belong to the
adapter. Exit codes match `zincartr`: `0` success, `1` translation failure
(including malformed/unsupported dumps), `2` command-line usage error. No
output file is written on failure.

Tests (also invoked by `translate/tests/run.sh` when `zincar-ztr` exists and
run as a dedicated step in `.github/workflows/translation.yml`):

```sh
translate/tests/ztr.sh
```

## Neutral dump schema 1

The dump is a deterministic ASCII token stream. Tokens are separated by
spaces/tabs/newlines. Strings are double-quoted; escapes are `\\`, `\"`,
`\n`, `\r`, `\t`, and `\xHH` for any other byte. Numbers are decimal or
`0x`-prefixed hexadecimal (`0x%016llx` is used for 64-bit bit patterns).
Ids are zero-based table indices; `-1` means absent/invalid. Strings are
byte strings, not NUL-terminated C strings: a string literal may contain
`\x00`.

### Header

In order:

```
ztrdump 1
producer "zincar-cdump 0.1.0"
clang "18.1.3"
target "x86_64-unknown-linux-gnu"
endian 1                 # 1 = little-endian
pointer_bytes 8
char_signed 1
counts <files> <types> <records> <fields> <enums> <enumconsts>
       <typedefs> <funcs> <params> <globals> <nodes> <comments>
```

`counts` is followed by exactly that many records of each tagged section in
the same order: `file`, `type`, `record`, `field`, `enum`, `enumconst`,
`typedef`, `func`, `param`, `global`, `node`, `comment`. Every record starts
with a tag and its sequential id (also in the fields below).

### Source information and comments

- `file <id> <name>` — project source file name (presumed expansion path).
- `comment <id> <file> <start-line> <end-line> <raw-text>` — line-leading,
  line-ending raw C comment text from a project file (`//...` or `/*...*/`).
  The adapter scans project files directly; comments attached inside code
  lines are omitted.

Locations on declarations/nodes are `(file, line, col)` using Clang
`PresumedLoc` of the expansion location; `file = -1` means no source location.

### Types

`type <id> <kind> <flags> <bits> <size> <align> <elem> <ref> <n> <spell>`

| kind | meaning | fields used |
| --- | --- | --- |
| 1 | void | |
| 2 | integer | `bits` (8/16/32/64); flags `TF_UNSIGNED` (2), `TF_BOOL` (4) |
| 3 | floating | `bits` = 32 for `float`, 64 for `double`, 0 for unsupported floats (`long double`, `_FloatN`, etc.) |
| 4 | pointer | `elem` = pointee type id |
| 5 | array | `elem` = element type id, `n` = constant length; flags `TF_ARRAY_INCOMPLETE` (8) for VLA/incomplete |
| 6 | record | `ref` = emitted record id, or -1 for a non-project record |
| 7 | function | `elem` = return type id |
| 8 | complex | flags/spelling describe C `_Complex` |
| 9 | enum | `bits`, `TF_UNSIGNED`, `ref` = emitted enum id (or -1) |
| 10 | other | unsupported/atomic/builtin-function/vector/etc.; `spell` has the C spelling |

Common flags: `TF_VOLATILE` (1) is a top-level qualifier; pointee/element
volatile qualifiers are represented on their own type record. `size` and
`align` are in bytes (0 when not applicable/incomplete). The adapter
pre-registers `void`, `_Bool`, and `long long` as the first types so the
translator always has canonical bool/i64 types available; all other type ids
follow deterministic encounter order during declaration/body emission.

### Records, fields, enums, typedefs, globals

- `record <id> <name> <file> <line> <col> <field-start> <field-count> <size-bytes> <flags>`
  — `flags` bit 0 union, bit 1 complete definition. Anonymous records have
  empty `name`; the translator resolves a typedef alias when present.
- `field <id> <record> <name> <type> <offset-bytes> <flags> <file> <line> <col>`
  — `flags` bit 0 bitfield. Fields are contiguous per record in declaration
  order (`field-start`/`field-count`).
- `enum <id> <name> <file> <line> <col> <type> <const-start> <const-count> <flags>`
  — `type` is the enum type id (kind 9); `flags` bit 0 complete.
- `enumconst <id> <enum> <name> <type> <value-hex> <file> <line> <col>`
  — `value-hex` is the 64-bit mathematical value after `extOrTrunc` to the
  enum integer width, zero-extended for unsigned or sign-extended for signed.
- `typedef <id> <name> <type> <file> <line> <col>`
- `global <id> <name> <type> <file> <line> <col> <flags> <init-kind> <init-bits>`
  — `flags` bit 0 static, bit 1 extern; `init-kind`: 0 none, 1 evaluated
  integer constant, 2 non-constant initializer (diagnosed by the translator).
  `init-bits` is a 64-bit bit pattern in hex.

### Functions and parameters

- `func <id> <name> <ret-type> <file> <line> <col> <flags> <param-start> <param-count> <body-node>`
  — `flags`: bit 0 has body, bit 1 variadic, bit 2 `static`, bit 3
  `StrictFPAttr` (FENV/rounding/contraction/fast-math pragma).
  `body-node` is the root AST node id or -1. One record exists per canonical
  project function declaration/definition (definition preferred); declaration
  only entries have no body flag.
- `param <id> <func> <var-id> <name> <type> <file> <line> <col> <flags>`
  — `flags` bit 0 volatile type. `var-id` is the local variable id used by
  `VAR_REF` within that function definition (-1 for declaration-only records).

### AST nodes

`node <id> <kind> <type> <file> <line> <col> <flags> <eval-hex> <a> <b> <c> <d> <e> <list> <next> <s1> <s2>`

Node flags: bit 0 expression has side effects; bit 1 `eval-hex` holds a
Clang-evaluated `EvaluateAsInt` value (signed/unsigned-extended to 64 bits);
bit 2 (`CONST_INIT`) marks the first argument of `__builtin_constant_p` when
Clang says it is a constant initializer; bit 3 on `CAST` nodes means an
explicit C cast (implicit casts have it clear); on `VAR` nodes bit 3 means
`static` storage and bit 4 means `extern` storage. `s1`/`s2` are strings from
the tokenizer (empty string if unused). `list` is the head of a sibling chain
whose nodes link through `next`.

Node kinds and fields:

| kind | node | fields / children |
| --- | --- | --- |
| 1 | CompoundStmt | `list` = statements |
| 2 | DeclStmt | `list` = VarDecl nodes (other local tag/typedef decls ignored) |
| 3 | VarDecl | `a` = initializer node or -1, `b` = local var id, `s1` = name, `s1`/type = C type |
| 4 | ReturnStmt | `a` = value or -1 |
| 5 | IfStmt | `a` = cond, `b` = then stmt, `c` = else stmt or -1 |
| 6 | WhileStmt | `a` = cond, `b` = body |
| 7 | DoStmt | `a` = body, `b` = cond |
| 8 | ForStmt | `a` = init stmt/expr or -1, `b` = cond or -1, `c` = inc expr or -1, `d` = body |
| 9 | SwitchStmt | `a` = cond, `b` = body stmt (compound with case/default nodes) |
| 10 | CaseStmt | `a` = lhs value expr, `b` = rhs range expr or -1, `c` = substmt or -1 |
| 11 | DefaultStmt | `c` = substmt or -1 |
| 12–14 | BreakStmt / ContinueStmt / NullStmt | none |
| 15 | LabelStmt | `s1` = label, `a` = substmt |
| 16 | GotoStmt | `s1` = label |
| 17 | AttributedStmt | `a` = substmt |
| 18 | GCCAsmStmt | `s1` = asm string, `list` = output expressions |
| 19 | StmtExpr | `a` = body stmt (diagnosed unsupported) |
| 20 | other statement | `s1` = Clang statement class name |
| 30 | ParenExpr | `a` = subexpression |
| 31 | ConstantExpr | `a` = subexpression |
| 32 | ExprWithCleanups | `a` = subexpression |
| 33 | FullExpr | `a` = subexpression |
| 34 | IntegerLiteral | `a` = raw APInt bits, `s1` = source token spelling (including suffix); type is literal's C type |
| 35 | CharacterLiteral | `a` = value bits |
| 36 | FloatingLiteral | `a` = IEEE-754 bit pattern (low 32 bits for float, 64 for double; 0 for unsupported semantics) |
| 37 | StringLiteral | `s1` = `StringLiteral::getBytes()` bytes (ordinary C string bytes include a trailing NUL) |
| 38 | VarRef | `b` = 0 local/param, 1 global; `a` = local var id or global id (or -1 unknown); `s1` = name; type = variable type |
| 39 | FuncRef | `a` = project function id or -1 for system/builtin/external; `s1` = name |
| 40 | EnumRef | `a` = enum id, `b` = enumconst id, `s1` = name; type = enum type |
| 41 | other decl ref | `s1` = name |
| 42 | UnaryOperator | `e` = unary op code, `a` = subexpression, `s1` = Clang opcode name for `UO_OTHER` |
| 43 | BinaryOperator / CompoundAssignOperator | `e` = binary op code, `a` = lhs, `b` = rhs; for compound assignments `c` = computation LHS type, `d` = computation result type (else -1); `s1` = opcode name for `BO_OTHER` |
| 44 | CallExpr | `a` = callee expression, `list` = argument expressions; flags bit 2 on first arg for `__builtin_constant_p` constant check |
| 45 | ConditionalOperator | `a` = cond, `b` = true, `c` = false |
| 46 | MemberExpr | `a` = base, `b` = field id or -1, `e` = 1 arrow / 0 dot, `s1` = field name |
| 47 | ArraySubscriptExpr | `a` = base, `b` = index |
| 48 | UnaryExprOrTypeTraitExpr | `e` = trait code, `a` = argument type id, `s1` = trait name for `TR_OTHER`; `flags`/`eval-hex` carry evaluated size/alignment |
| 49 | InitListExpr | `list` = semantic initializer elements in order, `e` = `getNumInits()`; omitted slots are `IMPLICIT_VALUE_INIT` or `NONE` |
| 50 | ImplicitValueInitExpr | type only |
| 51 | CompoundLiteralExpr | `a` = initializer expression |
| 52 | CastExpr (implicit or explicit) | `e` = cast kind, `a` = subexpression, `s1` = cast kind name for `CK_OTHER`; flag bit 3 = explicit |
| 53 | None placeholder | no type/children (missing/null initializer slot) |
| 54 | other expression | `s1` = Clang expression class name |

Unary codes: `1 -`, `2 +`, `3 ~`, `4 !`, `5 &`, `6 *`, `7 pre++`, `8 pre--`,
`9 post++`, `10 post--`, `99 other`.

Binary codes: `1 +`, `2 -`, `3 *`, `4 /`, `5 %`, `6 &`, `7 |`, `8 ^`,
`9 <<`, `10 >>`, `11 ==`, `12 !=`, `13 <`, `14 <=`, `15 >`, `16 >=`,
`17 &&`, `18 ||`, `19 ,`, `20 =`, `21 +=`, `22 -=`, `23 *=`, `24 /=`,
`25 %=`, `26 &=`, `27 |=`, `28 ^=`, `29 <<=`, `30 >>=`, `99 other`.

Cast codes: `1 lvalue-to-rvalue`, `2 to void`, `3 array-to-pointer decay`,
`4 function-to-pointer decay`, `5 builtin-fn-to-fn-ptr`, `6 null-to-pointer`,
`7 bitcast`, `8 address-space conversion`, `9 integral cast`,
`10 integral-to-pointer`, `11 pointer-to-integral`, `12 integral-to-boolean`,
`13 floating-to-boolean`, `14 integral-to-floating`, `15 floating-to-integral`,
`16 floating cast`, `17 boolean-to-signed-integral`, `18 pointer-to-boolean`,
`19 no-op`, `20 lvalue bitcast`, `99 other`.

Trait codes: `1 sizeof`, `2 alignof`, `3 preferred alignof`, `99 other`.

### Deterministic ordering and bounds

Files/types are assigned ids on first use in deterministic traversal order.
Declaration tables are sorted by `(presumed filename, line, column, name,
translation-unit order)`. Function bodies are emitted after all declaration
tables so cross-references are ids; nodes are emitted in deterministic
post-order per function (children before parent, lists in source order).
Comments are sorted by `(file, start line, end line, text)`. The adapter
walks only project declarations and their bodies; type records are interned
by canonical `Type*` plus top-level volatile and emitted in id order.
The Zincar translator sizes its arena from the dump length (16× plus 16 MiB)
and reports failure rather than truncating when exhausted.

## Coverage matrix

`translate/tests/ztr.sh` verifies semantic equivalence against the C reference
(compile with `clang-18 -std=c99 --target=x86_64-unknown-linux-gnu -O0`, run
both programs, compare exit status), deterministic output, no translator-
invented `ztr_` identifiers, readable source shape for representative cases,
license/comment preservation, optimized/LLVM representative builds, scalar
float/double reference runs on native and LLVM default/`--opt`, the bit-exact
`f32_to_bits`/`f64_to_bits` differential checksum, `--source-handoff`
metadata and renderer integration, direct neutral-dump translation of the
pinned xxHash and FastLZ upstreams against their 768/1298 differential cases on
all four configurations, and fail-loud behavior for all unsupported fixtures.

| Area | Cases | Status |
| --- | --- | --- |
| Integer/bool arithmetic and conversions | `int_arith`, `conversion_polish`, `promotion_boundaries`, `uint64_ops` | PASS |
| Functions, calls, recursion, globals | `functions_globals`, `parameter_names`, `source_names`, `multifile` | PASS |
| Control flow and loops | `control_flow`, `for_preserve`, `for_moving_bound`, `loops_do`, `loop_sequencing`, `loop_writer`, `switch_labels`, `source_polish`, `semantics_edges`, `sequenced_assignments`, `native_compound`, `scalar_compound_values` | PASS |
| Arrays, pointers, strings, memops | `pointers_arrays`, `array_initializers`, `strings_misc`, `memops` | PASS |
| Structs and enums | `structs_enums` | PASS |
| Readability fixture | `readable` | PASS |
| Scalar floating point | `float_arith`, `float_casts`, `float_control`; differential checksum over literals, arithmetic, casts, NaN flavor, signed zero, subnormals and control flow | PASS (native/LLVM default and `--opt`) |
| Source handoff | `native_compound` metadata plus renderer portable/modern modes | PASS |
| Vendored libraries | pinned upstream xxHash 768 cases and FastLZ 1298 cases via neutral dump | PASS (all four configurations) |
| Unsupported C fixtures | all 29 under `translate/tests/unsupported/` | PASS (rejected with `error:`, no output) |

The legacy C++ translator still owns all existing workflows and committed
vendor baselines/locks; the new translator is additive until cutover. The
neutral-dump pipeline now covers all 29 positive fixtures, shares the
`--source-handoff` v1 metadata protocol with the renderer, and reaches
differential parity on both vendored libraries. Remaining gaps are the wider C
subset and the language/library ergonomics below; the implementation has
already shrunk by using the general capabilities landed in PR #206.

## Missing language/library capabilities encountered

Each item lists the concrete translator code it worked around and a minimal
general API proposal. Items resolved by PR #206 are marked with the replacement
used; the remaining proposals are candidates for follow-up changes, and no
compiler code was modified in this PR.

1. **Mutable formatted builder into bytes/Text, usable across helpers —
   RESOLVED (PR #206).**
   - `bytes_append(owner, f"...")` now formats `str`, integers, `u64`, and
     handles directly into a borrowed `owned_bytes` builder. All translator
     output, expression formatting and diagnostics use it; `buf.zcr` only
     holds small arena-handle formatting helpers over `owned_bytes`.
   - Removed workarounds: `out_add`, `out_i64`, `out_nl`, `out_add_view`, the
     custom `Buf` struct/growth (`buf_new`, `buf_need`, `buf_putc`, `buf_add`,
     `buf_add_handle`, `buf_finish`), `buf_add_i64`, `buf_add_hex64`,
     `buf_add_u64_bits` and `buf_lit`. `nm_sanitize`, dump string decoding, the
     license line buffer and all expression/statement builders now use
     `owned_bytes` directly.
   - Remaining small helpers: `out_handle` copies an arena handle in chunks
     because a handle cannot yet be passed as a scoped byte view (item 2), and
     fixed-width hex literals use a 3-line `hex_digit` helper because f-strings
     have no width/hex format specifier.

2. **Safe length-carrying text/byte scanning, indexing, slicing, ordering —
   PARTIALLY RESOLVED (PR #206).**
   - `lib/bytes.zcr` is linked as a module source and used for dump token
     scanning (`starts_with`, `find_byte_from`); the manual escape fast-path
     copy now uses `ar_from_view`, and comment trimming uses `ar_slice_h`.
     Dead `ar_cmp_lit`/`ar_from_str`/`ar_eq_str` helpers were removed and
     `ar_eq_lit` compares lengths before bytes.
   - Remaining gap: arena string handles and `str` values still cannot be
     passed as `scoped readonly u8[]` views, so `mstr_byte` remains for literal/arena
     strings (`main.zcr`, `mem.zcr`, `comment_find`), `main.zcr` still rejects
     `-oFILE`, and `out_handle`/`escape_c_string` cannot use the slice-based
     quote helpers directly.
   - Proposal: expose a safe `Bytes`/`Text` view over arena/owned handles with
     `len`, `get(i)`, `slice(lo, hi)`, `starts_with`, `find`, content
     equality/ordering, and `str_bytes(s)` for process/owned strings. This
     would remove `mstr_byte`, `ar_eq_lit`, `out_handle`'s chunk loop and the
     remaining literal scans.

3. **Typed growable collections and arena ergonomics — PARTIALLY RESOLVED.**
   - `owned_bytes` now handles all translator growth, and `region_alloc_zero`
     plus `strbuf_append_bytes` are available; the translator's old
     `buf.zcr` chunk-growth code is gone.
   - Remaining gap: `lib/region.zcr` still needs a caller-owned fixed `[N]u8`
     block, `lib/vec.zcr` is a fixed `i64` vector, `lib/map.zcr` is a fixed
     `str -> i64` map, and `lib/strbuf.zcr` needs caller storage. There is no
     safe `Arena` that owns/grows memory and returns slices, nor typed `Vec<T>`
     for records/strings.
   - Workarounds: `translate/zcr/mem.zcr` isolates `sys_mem_alloc` and raw
     `get64/put64/get8/put8` in a hand-written bump arena; `dump.zcr` stores
     every table as parallel `i64` word records (`tw`/`tws`, `ND_W=16`, etc.);
     `names.zcr` encodes candidates in `CAND_W=7` word records and manual
     index chains; `emit_stmt.zcr` encodes switch groups as manually indexed
     words.
   - Proposal: `Arena` handle owning OS allocation with `alloc<T>(n)`/reset,
     and `Vec<T>` (generic over scalar and eligible value record/enum types)
     with `push/get/set/len/clear`; typed slices over arena memory. This would
     replace most of `mem.zcr` and the manual table/group encodings in
     `dump.zcr`, `names.zcr`, and `emit_stmt.zcr`.

4. **Reusable sum types storable in locals/fields/collections.**
   - Payload enums exist but cannot be `var`, struct fields, array/slice
     elements, pointer targets, or nested payloads (`spec/v0.md` §3.25).
   - Workarounds: node/type kinds are `i64` codes with separate accessor
     functions in `dump.zcr`; tokenizer/parser and emitter branch on integer
     tags; `emit_core.zcr:Val/Lit` use bit fields/sentinels (`Lit.kind`,
     `Val.meta` precedence/unary flags); prelude/switch lists use manual
     linked nodes.
   - Proposal: allow payload enums in `var`, fields, arrays, generic vectors
     and nested payloads (or add a general tagged-union value type), with
     layout/match rules. Then `Kind`, `Val`, token/statement/result types and
     diagnostics can be ordinary matched values instead of tagged integers.

5. **Records and generic element types in arrays/slices.**
   - `[N]T` / `readonly T[]` currently exclude struct/value-record elements, and
     `lib/vec` is `i64`-only; the translator stores record tables as word
     arrays and cannot write `[N]TypeRec` or return slices of records.
   - Proposal: permit eligible value records (and generic type parameters) as
     fixed-array/slice elements with documented stride/layout, and typed
     slice iteration/indexing. This would directly express the schema tables
     in `dump.zcr` and line/lexer tables.

6. **Immutable text constants at top level.**
   - `const ZTR_TOOL_VERSION = "0.1.0";` fails with `constant
     ZTR_TOOL_VERSION value must be a constant expression: an integer
     literal, a defined constant, or an operation between them`; version/help
     strings are repeated inline in `main.zcr` (`print_version`,
     `print_help`, `print_features`).
   - Proposal: allow `const NAME = "text"` (or an immutable text constant
     declaration) alongside integer constants, deduplicated in the data
     segment like string literals. Useful for version strings and keyword
     tables (`names.zcr:nm_reserved` currently tests ~70 string literals).

7. **Owned File/bytes ergonomics in helper scopes and checked close —
   PARTIALLY RESOLVED.**
   - File owners must be declared as direct statements of an ordinary safe
     function body and `file_close`/`file_close_checked` must be direct
     statements; conditional owners are rejected (`owned resource
     initialization and release require a direct safe function body
     statement`), and explicit close inside error branches is rejected.
     `bytes_view(owner)` is accepted only as an immediate argument to a
     `scoped readonly u8[]` helper parameter, not stored or returned.
   - Workarounds: `emit_stmt.zcr:emit_header`, `read_file_into`, and
     `write_output_file` rely on automatic cleanup (no explicit close on error
     paths), stream license bytes through an `owned_bytes` line buffer (the
     old manual `Buf` was removed), and pass `bytes_view(out)` immediately to
     `append_view`/`write_output_file`.
   - Proposal: allow owned files/byte buffers in helper/conditional scopes with
     deterministic cleanup, a moveable `File`/`Bytes` value, safe checked
     close returning `Result`/status, and a named read-only view over an
     owner that can be passed to multiple helpers while the owner is borrowed.
     Combine with item 1 so `Text`/bytes builders can be used for CLI/file I/O.

8. **Formatted diagnostics / error-carrying flow — PARTIALLY RESOLVED.**
   - Diagnostics and layout messages now use `fmt1_h`/`fmt2_h` and
     `bytes_append` directly instead of building every message with manual
     `buf_new`/`buf_add_handle` calls.
   - Remaining gap: failure still propagates through a mutable header slot
     (`H_ERR`, `tr_failed(ctx)` checks after each phase in `main.zcr`,
     `names.zcr`, `emit_stmt.zcr`); format strings cannot capture dynamic byte
     handles/formatted numbers into one value.
   - Proposal: a formatted diagnostic writer built on item 1 (e.g.
     `diag::error(ctx, loc, "message {}", value)` or a small `Writer` borrowed
     by `mut` parameter) and standard `Result<T, E>`/`?` for translator phases
     where the error payload is just a status/diagnostic count. This would
     shorten `diag.zcr` and remove repeated `if (tr_failed(ctx) != 0)` guards.

## LOC comparison

Measured with `wc -l` after Phase 1 and after Phase 2 (PR #206 capability
adoption plus scalar float/double, source handoff and vendor differential
coverage):

| Component | Files | Phase 1 | Phase 2 |
| --- | --- | ---: | ---: |
| Legacy C++ translator sources | `translate/src/{main,options,translator,expr,prelude}.cpp` | 5,138 | 5,138 |
| Legacy headers + CMake | `translate/include/ztr/*.h`, `translate/CMakeLists.txt` | 480 | 480 |
| New thin Clang adapter | `translate/src/cdump.cpp` | 1,629 | 1,651 |
| New Zincar translator | `translate/zcr/*.zcr` | 6,728 | 6,390 |
| New policy-bearing total | adapter + Zincar translator | 8,357 | 8,041 |

The Zincar translator is 338 lines smaller (-5.0%) than Phase 1 while adding
scalar float/double lowering, `--source-handoff` metadata, exact float
helpers and direct vendor differential coverage: the PR #206 formatted owners
and `lib/bytes.zcr` helpers removed the custom `Buf` implementation, digit/hex
formatters and token byte loops. The new total remains larger than the legacy
translator because it carries its own versioned dump parser, arena/tables and
explicit target-source normalization (items 2–7 above); the policy-bearing
C++ code is still replaced by a policy-free adapter plus the readable Zincar
translator.
