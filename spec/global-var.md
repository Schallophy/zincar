# Global variables: route comparison and minimal prototype

> Status: **merged** (2026-12). Top-level `var` landed in `spec/v0.md §3.22`; all three
> targets (macos-aarch64, macos-x86_64, linux-x86_64) have a writable data section.
> The assembler **splits the section only when the input contains a `.gN` global symbol**;
> artifacts without global variables stay byte-for-byte identical to the old layout, so the
> self-hosting chain needs no rebaseline. Evidence: `tests/global.sh`, `experiments/global_var.zcr`,
> section 5 of this document. This document keeps the route comparison and the implementation details; "what had to be solved before merging" is updated to the actual results.

## 0. Conclusion

- **Choose A: give the data its own writable section** (Mach-O `__DATA`, the second ELF `PT_LOAD`).
  The data is still resolved by the assembler at fixed virtual addresses, so **no relocation table is needed**.
- Top-level `var g = 0;` is readable, writable, visible across functions and honors its static
  initializer on all three targets; under `--safe` it needs no `unsafe` at all.
- The compiler-side cost came out lower than expected: **not one line of the IR or of the two backends changed**.
  Reusing the existing `global` / `load` / `store` instructions means the frozen `ir/interp.py` can also run
  the very same IR (section 5.3).
- The object format is the only big change: arm64 Mach-O gains `__DATA`, x86-64 Mach-O gains `__DATA`,
  ELF gains a second `PT_LOAD`; `codeLimit` covers the data and symbol addresses are recomputed with page alignment.
- **No rebaseline**: the assembler scans the input first and only splits the section when it sees a `.gN`
  data label; the compiler sources and every program without global variables still take the old layout,
  byte for byte. The three-generation self-hosting hashes therefore stay equal, and neither
  `seed/as*.zcr` nor `asm0/` has to change.

## 1. Today's constraints

| Fact | Source | Impact on global variables |
|---|---|---|
| The language only has top-level `const`, which disappears at compile time | `spec/v0.md §3.13` | No writable globals; the compiler/`rt/` pass a lot of state by hand |
| The IR already has a `Global` instruction, but only for string addresses | `compiler/ir.zcr` (`k == 12`) | Reusable: `global .sym` yields the address, then `load`/`store` |
| The data section sits after `.text`, inside the same section | `compiler/backend.zcr:e_data`, both assemblers | In Mach-O the data page is `R|X`; writing crashes |
| Mach-O only has `__PAGEZERO`/`__TEXT`/`__LINKEDIT` | `compiler/as.zcr`, `compiler/as_arm64.zcr` | Writable data requires a new section |
| arm64 artifacts are PIE (dyld + `LC_MAIN`), ad-hoc signed | `as_arm64.zcr:ARM_FLAGS`, `arm_sig` | Fixed absolute addresses break under slide; the signature must cover the data |
| The syscalls are a closed set of five | `spec/v0.md §3.11` | No `mmap`/`mprotect` trick to conjure up a writable page |
| The Python side is frozen and only compiles `seed/` | `ARCHITECTURE.md §2 Trust Anchor` | New syntax only travels the syntax ladder; but a change in the assembler's **output format** hits the baselines |

## 2. Three routes

| Axis | A. Writable `__DATA`/`__BSS` section | B. Global base register | C. Fixed address slot/page |
|---|---|---|---|
| Where the data lives | A writable section inside the image | A block in the `main` frame, base in `x28`/`r15` | A fixed virtual address |
| IR | **Zero changes** (reuse Global/load/store) | Needs new instructions, or a slot number encoded in `Global` | Same as B or A |
| Backend | Zero changes | Both backends need `base+offset` addressing; x86 must also reserve a register | Same as B |
| Assembler | Mach-O gains a section/page alignment/signature; ELF gains a `PT_LOAD` | **Zero changes** | Still needs A's writable mapping, i.e. A + a fixed address |
| Self-hosting/hash | Only artifacts that use globals change; the assembler splits sections conditionally on `.gN`, old artifacts keep their bytes | Only artifacts that use globals change; the three-generation hashes stay as they are | Same as A |
| `--safe` | Naturally safe: the accesses are compiler-generated, no raw address is exposed | Naturally safe | Usually has to expose an absolute address, which lands in unsafe |
| Portability | Write the section table once per target (same model) | Best: one convention for every target | Worst: depends on PIE/ASLR behavior |
| ABI impact | None (a section is object format, not a calling convention) | Adds a global "reserved register" convention; C interop and hand-written assembly must respect it | None, but the address space is occupied |
| Multiple instances/ASLR | Fine (the section slides with the image) | Fine (the base is in a register) | **Bad**: under PIE a fixed absolute address breaks |
| Debugging/symbols | Globals get a `.gN` symbol, so the address is visible | The address is only fixed at runtime, the symbol is just an offset | Fixed address, but hard to explain where it came from |

### A. Writable section

**How**: `.data` no longer gets stuffed into `__TEXT`. In Mach-O it goes into a page-aligned
`__DATA` (`maxprot/initprot = rw`), `__TEXT` holds only header + code (`r-x`),
`__LINKEDIT` follows; in ELF the data goes into a second `PT_LOAD` (`R|W`). Data symbol addresses
are still computed by the assembler during the second scan, so **there is no relocation table**: x86-64
artifacts are not PIE, arm64 uses `adrp/add` to get a PC-relative page address and the slide cancels out.

**Cost**: the assembler's section table and file layout change; the signature `codeLimit` has to cover the data;
the bytes of every arm64 artifact change (not because the source changed, but because the packaging changed).

### B. Global base register

**How**: the prologue of `main` reserves a block of stack space for the global area and writes its
address into a reserved callee-saved register (arm64 `x28`; x86-64 optionally `r15`); every global
access compiles to `[base+offset]`. No section change, no file format change, no signature change.

**Costs**:

- The IR has to express "read/write a global slot". The existing `Global` carries only a symbol name, and the
  backend still needs the slot offset; the clean way is to add `gaddr/gload/gstore`, which touches `ir.zcr`,
  both backends, the IR printer and **the frozen `ir/interp.py`** — without updating the interpreter we lose
  "a second implementation of the same IR" as referee.
- The reserved register is a **global ABI convention**: generated code, `rt/` and any hand-written assembly in
  the future must not touch it; the register allocator has to exclude it from its pool (today arm64 happens to
  use only `x19..x27`, so `x28` is free by accident, not by design).
- The global area lives on the stack, so its capacity is bounded by the frame size; initialization has to be emitted as startup code rather than static data.

### C. Fixed address slot

On `macos-aarch64` it is **not a shortcut**: the data still sits in the `R|X` `__TEXT`, so writing
crashes; and turning `__TEXT` into `RWX` is rejected by dyld outright (measured on the prototype:
`dyld: __TEXT segment permissions is not 'r-x'`). So the first step is still A's writable section.
Once that is in place, a fixed address adds exactly two drawbacks:

- arm64 artifacts are PIE, dyld slides the whole image to a random base; a hard-coded absolute address
  points at unmapped memory. Pinning it means turning PIE off, which conflicts with the current
  `LC_MAIN + dyld` route of `as_arm64`.
- Bypassing the image by `mmap/mprotect`-ing a page at startup means adding syscalls, which breaks
  the five-name closed set of `spec/v0.md §3.11`.

Conclusion: C is "A's packaging plus worse address semantics", so it is out.

### Why A

1. **The IR is the waist, the object format is not.** Reusing `Global` + `load/store` leaves the IR
   text, the IR interpreter and both backends untouched. B's new instructions cut straight into the waist.
2. **The assembler is target-specific anyway.** Section tables, page sizes and signatures live only in
   `as*.zcr`; changing them does not pollute the frontend/IR.
3. **C does not save any of A's work.**

## 3. Prototype syntax and semantics (a proposal, not the final spec)

```c
var g = 0;              // top level, i64, static initializer
var total: i64 = 10;    // optional annotation (all scalar types accepted)
var count: u8 = 200;    // 1-byte storage
var step = 3;
```

- `var` is already a keyword (a local writable binding); top-level `var` is a second position for the
  same keyword. No new keyword such as `global` is introduced.
- The namespace is shared with `const` / `fn`: a duplicate name is a semantic error; **a local variable may shadow a global**
  (lookup order: local → global → constant), consistent with the shadowing rules for `const`.
- The initializer must be a **compile-time constant expression**: integer literals, `const`, and operations
  between them. The `const` table is collected before the global variables, so `const` need not be written
  before `var`; referring to another global is not allowed, runtime initialization is left for later.
- Globals support scalars, stored at their natural width: 1 byte (`i8/u8/bool`), 2 bytes
  (`i16/u16`), 4 bytes (`i32/u32`), 8 bytes (`i64/u64`). Writes truncate to the declared
  type, reads sign/zero-extend to the declared type; `bool` normalizes to 0/1. The expression
  type is checked on assignment as well: `g = "x"`, `g = p`, `g = readonly T[]`/`T[]` are all rejected, which avoids
  truncating a 16-byte slice/raw address into a scalar.
- Reading `g` lowers to:

  ```
  t0 = global .g0
  t1 = load[t0 + 0]      ; narrow types are load1/load2/load4
  ```

  Writing `g = e` lowers to:

  ```
  ...           ; the value of e
  t2 = global .g0
  store[t2 + 0], v       ; narrow types are store1/store2/store4
  ```

  No new IR instructions, the `t` numbering still follows order of appearance, determinism unchanged.
- `--safe`: reading and writing globals is allowed. The accesses are compiler-generated `global/load/store`,
  they do not go through `get64/put64` and produce no escapable raw address, so no `unsafe` is needed.
- Limits: no `&g`, no global arrays/structs/slices, no import/export across compilation units.

## 4. What the implementation changed

| File | Change | Notes |
|---|---|---|
| `compiler/parser.zcr` | New AST kind `34 gvar`, `parse_gvar`, a dump branch | Top-level `var IDENT [: type] = expr ;` |
| `compiler/limits.zcr` | `GLOBALS_MAX/GLOBALS_BYTES` | 256 entries, 32 bytes per entry |
| `compiler/codegen.zcr` | Global table, `gv_add`, read/write lowering, `expr_type`, assignment type check | `g` grows 240→272; traversal order constants→globals→functions |
| `compiler/as_arm64.zcr` | With `.gN`: `ARM_HDR 696→768`, `__DATA`, page alignment, signature `codeLimit` | Without globals the old layout is used |
| `compiler/as.zcr` | With `.gN`: x86-64 Mach-O `MACHO_HDR 448→520`, `__DATA`; ELF `ASM_HDR 120→176`, a second `PT_LOAD` (R\|W) | Without globals the old layout is used; the data start `xdata_off` is page-aligned |
| `compiler/ir.zcr` / `backend*.zcr` | **None** | Reuses `Global`/`Load`/`Store` |

Implementation size: 5 files on the frontend side (parser/codegen/limits plus the syntax/semantics in
spec/v0), two assemblers (conditional section tables for arm64 and x86/ELF), zero IR/backend changes;
plus `experiments/global_var.zcr`, `tests/global.sh` and this document.

## 5. Verification

### 5.1 End to end

```sh
PY=python3.12 tools/bootstrap.py
# the three sha256 values are equal (the old layout is byte-for-byte unchanged without globals)
bin/zincar run experiments/global_var.zcr --raw
# counter=5 total=45
./tests/global.sh
# 22 pass, 0 fail (three targets, IR parity, safe, static initializer/type/duplicate-name rejection)
```

`tests/global.sh` assembles with the current `zincar-as` (not `seed-as`), so it really goes through the writable
section; it covers: three targets (x86-64 runs under Rosetta, ELF is structurally checked on macOS),
cross-function read/write, loop accumulation, zero initializers, local shadowing, `--safe`, the IR interpreter,
and rejection of non-constant initializers, non-8-byte widths, non-scalar assignments and duplicate names.

### 5.2 Artifact structure

`otool -l` shows `__TEXT` as `r-x` and `__DATA` as `rw`, both page-aligned:

```
__TEXT   vmaddr 0x100000000  initprot 5
__DATA   vmaddr 0x100004000  initprot 3
__LINKEDIT ...
```

### 5.3 The frozen interpreter runs the very same IR

Because the IR did not change, `ir/interp.py` (not one line modified) produces the same output for the
IR of global variables as the machine code does:

```sh
B=.build/bootstrap/macos-aarch64
$B/zincar1 experiments/global_var.zcr --target=macos-aarch64 --emit=ir > /tmp/g.ir
python3.12 -m ir.interp /tmp/g.ir     # counter=5 total=45
```

This is the strongest piece of evidence for route A: global variables need no second set of IR semantics.

## 6. Blockers

### 6.1 x86-64 Mach-O (resolved)

With global variables a `__DATA` section is added (`ncmds 5→6`, `sizeofcmds 416→488`,
`MACHO_HDR 448→520`), `LC_UNIXTHREAD`/`LC_CODE_SIGNATURE` shift by 72 bytes and
`codeLimit` covers the data page. The data start is `DBASE = BASE + pagealign(hdr + text_len)`.
The basic case of `tests/global.sh` exits 13 under Rosetta; without global variables the old
single-section layout is still used.

### 6.2 ELF (resolved)

With global variables the header grows from 120 to 176 bytes and there are two `PT_LOAD`s: code `R|X`
and data `R|W`, both aligned to 4 KiB pages; `e_entry = BASE + hdr`, the data vaddr/offset follow along.
`tests/global.sh` parses the ELF program headers on macOS for structural checks (macOS cannot execute
a Linux ELF); without global variables it is still a single section, byte for byte unchanged.

### 6.3 Self-hosting/baselines (resolved, no rebaseline)

The first prototype split sections unconditionally, which made the first generation (built by the old `seed-as`) differ from
the second and third generations (built by the new `zincar-as`). The final implementation instead **picks the layout based on the input**:

- The assembler scans the input for `.gN:` labels; without them it takes the old layout entirely;
- The compiler itself and the existing test programs have no global variables, so the three sha256 values stay equal;
- Neither `seed/as*.zcr` nor `asm0/arm64asm.py` nor `asm0/zincaras.py` has to change;
- The "byte-for-byte identical to the Python assembler" check in `tests/arm64.sh` keeps passing; on the ELF side the
  same byte-for-byte comparison was done with `asm0/zincaras.py` for `.cas` files without global variables.

The cost is one extra prescan and two layout branches in the assembler; the benefit is no edition-level
rebaseline and completely untouched old artifacts.

### 6.4 Section permissions and signatures

- `__TEXT` must not be `RWX`: dyld rejects that outright (measured on the prototype). So the shortcut
  of "just change `initprot` to 7" does not work; the section really has to be split.
- The vmaddr/fileoff of `__DATA` must be page-aligned (16 KiB on arm64); the vmaddr/fileoff of
  `__LINKEDIT` follow the same alignment.
- The `codeLimit` of the signature must reach the end of the data section (the prototype uses `link_off`),
  otherwise CoreTrust kills the process; the page hash still covers 16 KiB pages up to `sig_off`.
- This time no relocation was hit: data addresses are computed at assembly time, there is no `LC_DYSYMTAB`/relocation
  entry; a relocation table only becomes necessary for dynamic linking or incremental PIE loading in the future.

### 6.5 Strings and globals share the same section

With global variables the assembler's data layout is:

- **arm64 Mach-O**: `.strN` is classified by symbol name into the read-only rodata at the tail of the text, while
  `.gN` stays in `__DATA`; strings become read-only again.
- **x86-64 Mach-O / ELF**: with global variables `.strN` also goes into the read-only tail of the text; without global
  variables the old layout is kept (all data is in the text, which was read-only anyway).
- **BSS**: when the data of `__DATA` is all zero, Mach-O gets `filesize=0` and keeps only `vmsize`; ELF writes the real
  data bytes into `p_filesz` (0 when all zero) and `p_memsz` covers the whole range.
  The arm64 artifact for `var g = 0` goes 33,012→16,596 B, x86-64 8,372→4,244 B, ELF 8,192→4,096 B.
What has been done is **classification by symbol name, without touching the IR**: the assembler puts `.strN` into
rodata and `.gN` into data/BSS; code generation, the IR text and the frozen interpreter never learn read-only vs.
writable. Scalar globals occupy their natural width (1/2/4/8) bytes and the end of the data section is aligned to an
8-byte maximum; the layout of array/struct types is still open,
and the rest of the data section keeps its old shape.

### 6.6 Types and initialization

- Scalars have been extended to `i8/u8/i16/u16/i32/u32/i64/u64/bool`; the IR load/store
  widths grew to 1/2/4/8 (text `load2/load4/store2/store4`), and the two backends pick
  `ldrh/ldr w/strh/str w` or `movzx word/mov ecx` depending on the width. The indexing of `[N]T` still
  only lowers to 1/8, and 2/4-byte elements are not wired up yet.
- Global arrays/structs need "data records carrying size and alignment" plus the lowering of `g[i]`/`g.f`;
  a global slice needs 16 bytes (ptr+len), and a static initializer needs a static backing store.
- Initializers can currently only be constant expressions; runtime initialization needs a startup function with a
  defined order (something like `g = f()`), and a definition of "who initializes first, and what happens on failure".
- Across `include`: `include` is a textual expansion, so a whole program is still a single module; if
  separate compilation is ever added, `.gN` symbols have to become exportable names/link attributes.

### 6.7 Concurrency and multiple instances

The language has no threads, so the prototype has no atomicity/visibility problems; multiple instances are separate
processes with independent address spaces. If threads are added later, global variables are not atomic by default and
the spec has to pick a model (not shared / locked / atomic) — you cannot silently assume "there are no threads yet".

### 6.8 Golden files: AST line numbers and the hash of the expanded source (handled)

The golden of `tests/parse.sh` is an AST dump of the compiler sources, and **it carries line numbers**;
changing `limits.zcr`/`parser.zcr`/`codegen.zcr` shifts the `limits` section and every line number
after it. The "scale" section of `tests/codegen.sh` stores the sha256 of the **expanded source**.

At merge time the `lex` / `parse` / `codegen` / `loader` golden files were updated following the existing process,
and the diff was reviewed: only a new AST kind, new constants and shifted line numbers, no structural change.

## 7. Merge recommendations (done)

1. **The direction is A**, without introducing a reserved register.
2. **Merge the frontend + arm64 + x86-64 Mach-O + ELF together**; the assembler splits sections
   conditionally on the `.gN` label, old artifacts keep their bytes, and no seed rebaseline is needed.
3. `tests/global.sh` is wired into `test.sh`; the platform guard became "run it where it can run,
   structurally check ELF on macOS".
4. **rodata/`__BSS` are done**: arm64 strings go into the read-only text, zero-valued globals use BSS;
   ELF data writes only the real bytes, all-zero means `p_filesz=0`; on x86-64 Mach-O / ELF the strings
   also go into the read-only text when global variables exist.
5. **Extend the types further** (arrays/structs/slices, runtime initialization),
   comparing against `ir/interp.py` at every step — as long as the existing IR instructions are reused,
   that referee stays free.
6. Top-level `var` has landed in `spec/v0.md §3.22`; the initialization order / concurrency model is still
   "not done", to be decided when it is really needed.

## 8. Reproduction commands

```sh
PY=python3.12 tools/bootstrap.py     # the three sha256 values are equal
B=.build/bootstrap/macos-aarch64
$B/zincar1 experiments/global_var.zcr --target=macos-aarch64 > /tmp/g.s
$B/zincar-as /tmp/g.s --target=macos-aarch64 > /tmp/g && chmod +x /tmp/g
/tmp/g                                  # counter=5 total=45

$B/zincar1 experiments/global_var.zcr --target=macos-aarch64 --emit=ir > /tmp/g.ir
python3.12 -m ir.interp /tmp/g.ir       # the same IR, the same output

./tests/global.sh                       # 22 pass, 0 fail
```

(x86-64 Mach-O runs under Rosetta; linux-x86_64 only parses the ELF header on macOS.)
