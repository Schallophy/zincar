# Hosted C interop: experimental Linux, Windows and macOS

Use `bin/zincar emit-c-abi` to compile a **library translation unit**.
A C program supplies `main`, the C runtime and the stack. The compiler emits
GNU ELF, COFF or Mach-O assembly, or LLVM IR (`--backend=llvm`), not a linked binary.
This is independent of ordinary Zincar `build` and of the bundled assembler:
neither imports C object files. No assembler bridge, alias, symbol rewrite
or prebuilt Zincar object is needed.

## Try it

```zincar
// calc.zcr
extern "C" fn add(a: i64, b: i64) i64;
export "C" fn twice_plus_two(x: i64) i64 {
    unsafe { return add(x * 2, 2); }
}
```

```c
/* host.c */
#include <stdint.h>
extern int64_t twice_plus_two(int64_t);
int64_t add(int64_t a, int64_t b) { return a + b; }
int main(void) { return twice_plus_two(20) == 42 ? 0 : 1; }
```

```sh
bin/zincar emit-c-abi calc.zcr --safe > calc.s
as --64 calc.s -o calc.o
cc -std=c11 -no-pie host.c calc.o -o demo
./demo                              # exit 0

bin/zincar emit-c-abi calc.zcr --backend=llvm --opt --safe > calc.ll
clang -O2 -c calc.ll -o calc-llvm.o
cc -std=c11 -no-pie host.c calc-llvm.o -o demo-llvm
./demo-llvm                         # exit 0
```

The historical standalone C-ABI gates have been retired. Native emit and
hosted-entry coverage lives in `tests/native_driver.zcr`,
`tests/safe.zcr`, `tests/opt.zcr` and the acceptance fixtures. Manual C-ABI gates
still require GNU binutils or Clang plus the platform C host and should verify
global and undefined symbols, failure without the C definitions, argument order
across the register/stack boundary, signed extremes, zero-argument calls,
call-scoped pointer writes and null forwarding, and rejection of invalid
declarations, calls and targets. For a seven-`i64` call, a test-only
prologue-free SysV function verifies that entry `rsp % 16` is 8. Both output
paths should run with and without Zincar optimization, and the scalar matrix
should link with both C compilers while checking signed and unsigned limits,
void calls, and deliberately unspecified high bits on register inputs, stack
inputs, and returns. On macOS, compile and link native Mach-O objects with
Clang and execute the C host on the running macOS architecture; cross-capable
Clang can emit Mach-O objects for arm64 or x86_64 without executing macOS code.

## Windows x86-64

From an installed Windows kit, emit hosted source with the native launcher:
```bat
bin\zincar.cmd emit-c-abi calc.zcr --safe > calc.s
clang --target=x86_64-pc-windows-msvc -c calc.s -o calc.obj
clang host.c calc.obj -o demo.exe
```
Use `--backend llvm` and the `.ll` suffix for the LLVM path. A POSIX
host can cross-emit using `bin/zincar emit-c-abi --target=windows-x86_64`.
Zincar emits COFF-compatible assembly or LLVM IR, not an object, and the
C toolchain owns the executable, CRT, and stack. The bundled standalone PE
assembler is not the object assembler for this mode.

Windows uses four positional register slots: RCX, RDX, R8, R9 for words,
or XMM0 through XMM3 at those same positions for floats. Later arguments
occupy eight-byte stack slots after the 32-byte home area. Native output
emits SEH unwind records and uses page probing for large frames; LLVM
emits COFF unwind support through the Windows target. Explicit standalone
syscalls and runtime-dependent I/O are unsupported in Windows hosted mode.
Compiler-emitted checked failures trap instead of using standalone syscalls.
The Windows installation suite assembles, links, and runs C fixtures
through both backends and optimization modes.

The standalone driver build uses an internal `--c-host-runtime` switch together
with `--c-abi` for `windows-x86_64` native output. In that mode the supported
logical syscalls resolve to `zc_host_*` functions supplied by the host
executable (Win64 C calling convention) instead of Win32 imports; the ordinary
hosted C ABI contract above is unchanged and still rejects freestanding
syscalls unless this explicit driver mode is selected. See
[the native distribution plan](../docs/native-distribution-plan.md).

## Contract

* The default output target is Linux x86-64. Explicit targets are
  `--target=linux-x86_64`, `--target=windows-x86_64`, `--target=macos-aarch64`
  and `--target=macos-x86_64`; the manifest target
  does not override this verb. A supported host can cross-emit assembly
  or LLVM IR without the target linker. The underlying compiler takes
  `--c-abi` plus `--emit=elf-asm` for Linux native, `--emit=asm` for
  macOS arm64 native, `--emit=macho-intel-asm` for Intel macOS native,
  `--emit=coff-asm` for Windows native, or `--emit=llvm` for these host targets. Assemble macOS native
  output with Clang, then link it with the C host normally (no custom
  startup). Ordinary mode and AST/IR text tools do not support these
  declarations. Named module imports resolve before parsing in a C ABI entry
  just as in ordinary builds. Ordinary module symbols keep their module
  namespaces and internal symbols stay private to the object. `extern "C"` and
  `export "C"` function declarations inside a named module use the exact C
  symbol name without any `mod.<module>.` prefix on every target and backend;
  an optional `pub` exposes the same exact symbol for qualified module
  references such as `module::callback` while non-public C declarations remain
  usable inside their module. Matching duplicate `extern "C"` declarations
  across modules (and a matching import of a module's `export "C"` symbol) unify
  to one declaration and one linker symbol; conflicting signatures are
  rejected. `extern "C" opaque` inside a module still declares a nominal
  module type (`self::Name` / `module::Name`) rather than a linker symbol.
  Stack analysis, guards and reservation flags don't apply to a C-owned stack.
* `extern "C" fn name(a: i64, b: i64) i64;` declares a function with no
  Zincar body. `export "C" fn name(a: i64) i64 { ... }` defines one with
  external linkage. A trailing `, ...` in an import, export or function-pointer
  parameter list is a real variadic marker (see Variadic C functions below).
  At least one export is required; no Zincar `main`. Declarations share the
  ordinary function namespace and arity checks (variadic calls use a minimum
  fixed arity).
  Private helpers stay local to the object. Each public or imported name is
  its exact spelling in C source. Mach-O applies the usual single leading
  underscore at the object-symbol level. No aliases, overloads,
  leading `_`, `zcr_` runtime names or builtin names. Use identifiers valid
  on both sides. A C prototype with no parameters must say `(void)`.
* Scalar parameters and scalar results are explicit fixed-width integers:
  `i8/i16/i32/i64` and `u8/u16/u32/u64` match the corresponding
  `intN_t` and `uintN_t` types in `<stdint.h>`. Inputs and results use
  their declared low bits; narrow signed values are sign-extended and
  narrow unsigned values zero-extended inside Zincar. `u64` preserves all
  64 bits at the boundary, without changing Zincar arithmetic semantics.
  `void` is available only as an explicit result: calls are statements,
  and exported bodies permit a bare return or fallthrough, but not a value.
  Non-void exports must return an integer expression; use an explicit final
  return where the compiler cannot prove that every path returns.
* There are no hidden parameters. The declaration limit is `IR_ARGS_MAX`
  (currently 512); local variable, temporary and frame limits still apply.
  A C import always requires an `unsafe` call site, even without `--safe`.
  Scalar arguments and scalar export returns must have a static
  fixed-width integer type even in `unsafe`; integer width conversions
  follow the ordinary language rules, including truncation in unsafe code.
* An object linker checks names, **not C signatures**. Keep the corresponding
  C definitions/prototypes identical; mismatches can cause undefined behavior.
  An unresolved referenced import must fail at link time. This experiment
  does not guarantee that unused private code is eliminated. On Linux, use non-PIE
  external linking; no shared-library, dynamic loading or PIC guarantee.
* No ownership, lifetime, error or exception protocol is inferred. Integers
  are copied, never treated as handles to owned storage. Choose a documented
  scalar error convention on both sides. Do not pass addresses disguised as
  integers, throw/unwind across the boundary or expect a panic/trap to become
  a recoverable C error. The compiler checks declarations and the immediate
  expression type, not provenance through arbitrary arithmetic or C code.
  Zincar traps or explicit exits can terminate the host process.

## Borrowed pointer parameters

Pointers to fixed-width integers (`*iN`/`*uN`), floats (`*f32`/`*f64`) and
explicit `extern "C"` structs/unions, including multiple pointer levels such
as `**i32` and `***u8` (up to the parser depth limit of 15), can cross as
**nullable, synchronous borrows for the duration of the call**. Both
declarations with pointer parameters require `unsafe fn`, and Zincar calls
must be in an unsafe context. For example:

```zincar
extern "C" unsafe fn c_bump(p: *u32) void;
extern "C" unsafe fn c_set_out(out: **i32, v: *i32) i32;

export "C" unsafe fn z_update(p: *u32) u32 {
    if (p == 0) { return 0; }
    c_bump(p);
    return p[0];
}

export "C" fn local_value() u32 {
    var a: [1]u32 = [41];
    unsafe { c_bump(ptr(a)); }
    return a[0];
}
```

Corresponding C prototypes are `void c_bump(uint32_t *p)` and
`uint32_t z_update(uint32_t *p)`. When non-null, the pointer must be naturally
aligned and refer to a live initialized element of the declared type; it must
be writable if the callee writes. The callee must not free the object, retain the
pointer after return or access beyond the supplied region. Neither side gets
ownership, a length, or any non-aliasing guarantee. The compiler cannot verify
the C caller's storage or check that the C callee honors these rules.
Zincar code must check for null before dereferencing a parameter if null is possible.

An original, unchanged C export parameter can be compared with literal zero
or indexed with literal `[0]`. The parameter can also be forwarded unchanged to
a C declaration with the same pointer type. A multi-level pointer follows the
same rule at each level: for `p: **i32`, `p[0]` is an `*i32` value that can be
forwarded to another C call, indexed as `p[0][i]`, or written to the pointer
slot with `p[0] = q` when `q` has type `*i32`.

Other accepted pointer argument forms are:

* `ptr(a)` or `&a` on a `var` binding of an explicitly initialized, nonempty
  fixed array with exactly matching elements (`&a` decays to its first
  element for the C argument).
* `&x` on a writable `var` local scalar, pointer local or float local whose
  type matches the pointer's element type; see below.
* A pointer field read from a C aggregate, an indexed pointer value such as
  `p[0]` for `p: **T`, a local pointer variable, or an explicit `c_ptrcast`
  result whose static type matches the parameter pointer type.

The array owner cannot be rebound; its elements are writable. A read-only
`let` array cannot supply this borrow. Literal zero is not a scalar C pointer
argument; C may pass null into Zincar and Zincar may forward that original
parameter. These forms govern the pointer interface; arbitrary pointer
arithmetic remains explicit unsafe code. Pointer locals and `&` expressions
are rejected in ordinary safe functions when used as raw address operations
without an unsafe context, matching the ordinary `--safe` boundary.

### Address-of and writable local storage

In hosted modules `&` is the general address-of operator for a writable `var`
local scalar, pointer local, float local or `extern "C"` aggregate value, for
a field or element of a memory lvalue (for example `&p.field` through a
`*Name` pointer or `&p[i]`), and for a C function name. Its result has the
corresponding pointer type (`*iN`, `**iN`, `*f64`, `*Name`, ...), so the
address can be bound to a local pointer variable, passed to C, compared with
`0`, indexed, or written through in an unsafe context:

```zincar
extern "C" unsafe fn c_get_size(out: *i32) void;

export "C" fn read_size() i64 {
    var size: i32 = 0;
    unsafe { c_get_size(&size); }
    return size;
}
```

The compiler gives an address-taken local its own naturally aligned frame slot
and keeps subsequent reads and writes in sync with that slot; C receives its
actual address for the synchronous call. The same call cannot pass `&name`
more than once, preventing ambiguous aliasing between two out slots. Address-
of a `let` binding, a parameter, a bitfield, or an unsupported value is
rejected, as is returning the address of a local. Storing a local address into
a C aggregate field is rejected in safe mode. The pointer is only valid for
the lifetime of the local frame; as with every borrowed pointer, C must not
retain or free it after the call. Writable float locals use the same path for
`*f32`/`*f64` parameters (`float *`/`double *`). Calls to `export "C"`
functions accept the same forms, and a C export body can take `&x` of its own
local scalar when calling a C import.

### Borrowed results from C exports

An unsafe C export can return the original pointer parameter (or null):
`export "C" unsafe fn select(p: *u32, use_it: i64) *u32 borrows(p) { ... }`.
The named parameter must have exactly the result pointer type. Return the
original binding directly, or use `return null;` (only when no in-scope
variable or constant shadows `null`). Numeric zero, aliases, other arguments,
address arithmetic and local storage are not accepted as returned pointers. A C caller may only use a non-null
result while its original supplied storage remains valid, and no ownership
is transferred. An unsafe C import may also declare `*T borrows(p)`. A C export may return
that call directly only if the imported origin argument is the export's own
original result parameter of the same type. Zincar calls C once and compares
the returned address to the supplied origin: it returns the original pointer
on equality and null otherwise (including null results and foreign addresses
that violate the contract). It never dereferences the unrecognized address.
This check does not verify C storage lifetime or retention. Borrowed call
results cannot be bound to a new variable, cast, or used as general values.


## Opaque external handles

A hosted module can declare an opaque C object type without a definition:

```zincar
extern "C" opaque Window;
extern "C" opaque Device;

extern "C" fn window_open() Window;
extern "C" fn window_close(w: Window) void;
extern "C" fn device_clear(d: Device, frame: Window) i64;

export "C" fn window_is_open(w: Window) i64 {
    if (w == 0) { return 0; }
    return 1;
}
```

Opaque declarations are allowed only in hosted C ABI mode, use `extern "C"`,
share the nominal type namespace with structs and enums, and cannot use
`export "C"`. A handle is a distinct, nullable, pointer-sized value; C
prototypes spell it `void *` or an incomplete object pointer such as
`struct GLFWwindow *`. Copies, assignments, locals, parameters, return
values, fixed struct/record fields and comparisons with literal `0` or a
handle of the same type are allowed in safe code. C calls still require the
normal `unsafe` context. Zincar never dereferences a handle: indexing,
`*Window`, `get*`/`put*`, arithmetic, unary operators, integer conversions,
non-zero integer initialization and arrays/slices of handles are rejected.
A handle transfers no ownership; `0` is null, and the C library owns the
underlying object and its lifetime.

## External C aggregate types and layout queries

A hosted module can declare named C structs and unions with explicit field
types; their layout is the target C ABI layout, not Zincar's internal record
layout:

```zincar
extern "C" opaque Handle;

extern "C" struct Inner {
    a: u8;
    b: i32;
}

extern "C" union Value {
    i: i64;
    d: f64;
    bytes: [8]u8;
}

extern "C" struct Descriptor {
    inner: Inner;       // nested by-value C aggregate
    values: [2]Inner;   // fixed array with C stride
    ptr: *i32;          // one pointer level
    name: str;          // const char *
    data: cbytes;       // const uint8_t *
    handle: Handle;     // opaque handle (pointer-sized)
    f: f32;
    g: f64;
}

extern "C" unsafe fn fill(p: *Descriptor) void;
```

Field types may be `i8/i16/i32/i64`, `u8/u16/u32/u64`, `bool` (`_Bool`),
`f32`, `f64`, `str`, `cstr`, `cbytes`, `cstrs`, an `extern "C" opaque`
handle, an `extern "C" fn(...) R` function pointer, any pointer depth up to 15
(`*T`, `**T`, ...) to a fixed-width integer, float (`*f32`/`*f64`, including
multiple levels) or an earlier complete C struct/union, an earlier named C
struct/union by value, a fixed `[N]T` array of any accepted field type, a
flexible trailing array `T[]`, or a zero-length `[0]T` array. Nested by-value
types must refer to an earlier complete declaration; pointer fields may refer
to the current type (self-referential links). Field separators are `,` or
`;`; the trailing `;` after `}` is optional. C aggregate declarations use
`extern "C"` only (`export "C" struct` is rejected), share the nominal type
namespace with ordinary records/enums/opaque handles, and work inside named
modules like opaque handles (`self::Name` / `module::Name`).

`extern "C" enum Name { A, B = 5 }` declares a 32-bit C `int` enum type
(`Name` is usable as `i32` in signatures and fields) and integer constants:
each enumerator is available unqualified and qualified as `Name.A`. Explicit
values are compile-time integer expressions and must fit the C `int` range.

C bitfields are written `name: integer-type : width` (for example
`flags: u32 : 5;`). The field type must be `i8`/`u8`/`i16`/`u16`/`i32`/`u32`/
`i64`/`u64`/`bool`; `width` is an integer literal from `0` through the type's
bit width. Reads zero-extend unsigned fields and sign-extend signed fields;
writes truncate to the declared width, and read-modify-write preserves
neighboring bits. A zero-width field is a named padding marker: it cannot be
read, written or passed to `offsetof`, and resets the bit allocation run
according to the target ABI. Bitfields are supported in structs and unions,
including packed and explicitly aligned aggregates.

A flexible array member `data: T[]` is allowed only as the last field of an
`extern "C"` struct with at least one other field, and its element must be a
complete field type. In this aggregate-field context, `T[]` denotes C trailing
storage, not an ordinary Zincar view; `readonly T[]` is not a C field type.
It has zero size in `sizeof` and layout; its field offset
is aligned to the element type and pointer-based indexing `p.data[i]` accesses
the caller-provided trailing storage without a compile-time bound. A flexible
member is not allowed in a union. A zero-length array `[0]T` follows the C
compiler extension: it has zero size, contributes element alignment to
following field offsets, and is usable in structs and unions. Both forms are
layout/field features; a by-value flexible aggregate has no portable C value
representation, so pass flexible aggregates through pointers.

`__declspec(align(N))` has the same alignment effect as
`__attribute__((aligned(N)))`; `__declspec(dllimport)` and
`__declspec(dllexport)` are accepted as linkage markers on C declarations.
Attributes may appear before the aggregate name, after the name, or after the
closing brace; the GCC spelling `__attribute__((packed))` and
`__attribute__((aligned(N)))` is also accepted in those positions. `N` must be
a power of two from 1 through 128. Unknown attributes are rejected.

Unsupported C constructs are rejected with diagnostics: anonymous nested
struct/union/enum fields, pointers to `bool`, pointer depth beyond 15,
ordinary Zincar record fields inside extern aggregates, extern aggregates by
value inside ordinary records, invalid bitfield types/widths, misplaced
flexible arrays, unknown attributes, and layout cycles.

### Layout and compile-time queries

All four supported ABI families use natural alignment for ordinary fields:
`i8/u8/bool` size/align 1, `i16/u16` 2, `i32/u32/f32` 4, `i64/u64/f64` 8,
pointers/`str`/handles/function pointers 8; an array has element stride
`sizeof(T)` and element alignment; a struct places each field at the next
multiple of its alignment, then rounds the total size up to the struct
alignment (tail padding); a union places every field at offset 0 and has the
largest field size rounded up to the largest field alignment.
`__attribute__((packed))` removes inter-field padding and lowers the
alignment to 1 (packed is not accepted in `__declspec`); `aligned(N)` /
`__declspec(align(N))` raises the aggregate alignment to at least `N` (and
rounds the total size to it), with `1 <= N <= 128` a power of two.

Bitfield layout follows the C compiler for each target family:

* **Linux x86-64 and macOS (SysV/Clang rules):** non-packed bitfields are
  packed from low bits upward into allocation units aligned to the declared
  type; a field that would cross its unit boundary advances to the next unit.
  Zero-width fields advance to the next boundary of their declared type.
  `packed` packs bitfields bit-contiguously across field types (zero-width
  fields still advance to their type boundary). Non-packed unions place every
  bitfield at bit 0 and contribute the declared type's size; packed unions use
  `ceil(max_width / 8)` bytes.
* **Windows x86-64 (MSVC/Clang rules):** adjacent bitfields of the same
  declared type share an allocation unit and advance to the next aligned unit
  when full; a field of a different type starts a new aligned unit. Non-packed
  zero-width fields terminate a bitfield run and align the next field to the
  declared type; ordinary fields after a bitfield run begin after the full
  allocation unit. `packed` removes alignment between units while keeping
  per-type allocation units (a unit still occupies its declared type size).
  Union bitfields use the declared type's size but do not contribute struct or
  union alignment beyond ordinary fields; packed union bitfield size still
  uses the declared type size.

Packed ordinary fields keep their declared size and are placed consecutively.
Flexible arrays have zero size; zero-length arrays have zero size but their
element alignment participates in the containing layout. There are no hidden
Rust/Zincar niche optimizations and no trailing header words.

| Target | ABI | Supported layout |
|---|---|---|
| `linux-x86_64` | SysV x86-64 | this experiment, native and LLVM |
| `macos-aarch64` | AAPCS64 Darwin | this experiment, native and LLVM |
| `macos-x86_64` | SysV x86-64 (Mach-O) | native and LLVM hosted source emission |
| `windows-x86_64` | Win64 MSVC | this experiment, native and LLVM |

The following expressions are compile-time `i64` constants and may be used in
`const` initializers, fixed array bounds, `alloc(...)`, and ordinary
expressions:

```zincar
const N = sizeof(Descriptor);
export "C" fn alignment() i64 { return alignof(Descriptor); }
export "C" fn offset() i64 { return offsetof(Descriptor, inner.b); }
```

`sizeof(T)` is the existing query, extended to external C aggregates and
their fields. `alignof(T)` and `_Alignof(T)` are spelling aliases for the
C alignment of a C layout type (external C aggregate/union, fixed array of
such a type, scalar, float or pointer). `offsetof(Type, field)` accepts a
named external C struct or union and a dotted path of fields; union field
offsets are 0. `alignof`/`offsetof` reject ordinary Zincar records and enums
because those do not have a C layout. `sizeof`/`alignof`/`offsetof` are
available only in hosted C ABI compilation (`emit-c-abi`), except existing
`sizeof` behavior for ordinary types.

### Borrowed C aggregate pointers and field access

A pointer `*Name` (or a deeper pointer such as `**Name`) to an external C
struct/union is a **nullable, synchronous borrow** with the same C-call
lifetime rules as `*uN` pointer parameters: declarations of imports and
exports with such pointer parameters require `unsafe fn`, and C calls require
an unsafe context. A C export may return the same pointer type with
`borrows(param)` (the original same-type parameter or `null`), and a C import
may declare it with `borrows(param)` for the same checked tail forwarding rule
as scalar pointer borrows. The C pointer is a single word on all targets and
both backends, regardless of depth.

In an unsafe context (including the body of an `unsafe fn` C export)
`p.field` on a `*Name` lvalue reads a scalar/float/pointer/string/handle or
bitfield field with the correct width and signed/unsigned extension;
assignment to a field stores the declared width (or updates the bit range).
Nested access `p.inner.x` and array fields `p.arr[i]` use the computed offsets
and C strides, with bounds checks against the compile-time array length.
Flexible array fields use the caller-provided trailing storage without a
compile-time bound. An aggregate-valued field expression is an lvalue address
of type `*Inner` (not a by-value value), so it can be used as the base of `.`
or `[i]` or passed directly as a matching `*Name` C argument; assigning an
aggregate field or array as a whole is rejected. Pointer field reads load the
pointer value and pointer field writes store it; pointer fields of any depth
may be read, written, forwarded to matching C parameters, or have their
address taken with `&` for a memory lvalue. A borrowed pointer parameter
cannot escape as a direct local alias or return value; writing a borrowed
pointer into a C aggregate pointer field or pointer slot is an explicit unsafe
store, transfers no ownership and relies on the caller's lifetime contract.
In `--safe` mode, field access and field writes through a raw pointer require
an unsafe context; `--raw` permits them without the extra unsafe mark, while
C import calls still require their existing unsafe call-site rule. Addresses
from the current Zincar function's own `alloc`/local storage or `&` of a local
cannot be stored into C aggregate fields in safe mode.

For C import calls, `*Name` (and deeper `**Name`) parameters accept a
forwarded original same-type parameter, a same-type pointer field/lvalue
expression or local pointer value, `&` of a matching local/memory lvalue, or
literal `0` (null for aggregate pointers; scalar pointers reject literal zero
as described above); a non-null pointer must be naturally aligned and point to
a live initialized C object of that exact type. For C exports, `p: *Name` may
be `0`; the body must check for null before dereferencing. The callee must not
retain or free the pointer after the call; no ownership, length, aliasing or
lifetime guarantee is added, and the compiler cannot verify C's storage or
retention. Function-pointer types `extern "C" fn(T1, ...) R` accept `*T`/`*Name`
parameters and pointer results at any supported depth for callbacks and
indirect calls.

### By-value C aggregate values

An `extern "C"` struct or union may also be used by value as a parameter or
result of a C import, a C export, or an `extern "C" fn(...)` function-pointer
type. Ordinary Zincar records remain rejected in C signatures. A by-value
aggregate is copied, has the C layout already described above, and uses these
value operations:

```zincar
extern "C" struct NSRange { location: u64; length: u64; }
extern "C" struct NSPoint { x: f64; y: f64; }
extern "C" struct NSSize { width: f64; height: f64; }
extern "C" struct NSRect { origin: NSPoint; size: NSSize; }

extern "C" fn c_make_rect(x: f64, y: f64, w: f64, h: f64) NSRect;
extern "C" fn c_range_sum(r: NSRange) u64;

export "C" fn z_make_range(loc: u64, len: u64) NSRange {
    return NSRange { location: loc, length: len };
}

export "C" fn z_rect_x(r: NSRect) f64 { return r.origin.x; }

export "C" fn z_rect_shift(r: NSRect, x: f64) NSRect {
    var out: NSRect = r;
    out.origin.x = x;
    return out;
}

export "C" fn z_call_range(loc: u64, len: u64) u64 {
    unsafe { return c_range_sum(NSRange { location: loc, length: len }); }
}

export "C" fn z_call_rect(x: f64, y: f64, w: f64, h: f64) NSRect {
    unsafe { return c_make_rect(x, y, w, h); }
}
```

* A struct value is constructed with `Name { field: value, ... }` naming every
  field exactly once in declaration order. A union value is constructed with
  exactly one field. Nested aggregate fields take another aggregate value;
  scalar, float, pointer, string and handle fields follow the existing C
  aggregate field rules. Array-valued fields take an array initializer
  (`[a, b, ...]`, or `[]` to zero-fill) in a value constructor or field
  assignment, or another matching C array-field value; nested arrays and
  arrays of aggregate values are accepted. Aggregate values can be bound with
  `let`/`var`, copied, reassigned when mutable, passed by value, and returned
  by value, including when they contain array fields.
* Value parameters are read-only like ordinary parameters; copy one into a
  `var` local before writing fields. Field reads/writes on aggregate values
  (`r.origin.x`, `out.location = ...`) are safe operations because the value is
  copied by the compiler; the existing `unsafe` rule for field access through a
  `*Name` pointer is unchanged. Aggregate-valued fields of a `*Name` pointer
  remain lvalue pointers as before; aggregate-valued fields of a value are
  values that can be copied or read directly.
* Floating fields use the hosted ordinary `f32`/`f64` values described
  below; they can be stored in locals, combined arithmetically, compared,
  converted, and passed between C signatures. `f32` and `f64` do not mix
  implicitly; use `f32_from_f64`/`f64_from_f32` and related conversions.
* C imports still require an `unsafe` call site (and their declarations keep
  the existing `unsafe fn` rules for borrowed pointers); by-value C exports do
  not require `unsafe` merely for using an aggregate value. C function-pointer
  calls still require `unsafe` and check arity/argument types; function pointer
  types may use aggregate values by value for parameters and results.
* `sizeof`/`alignof`/`offsetof` apply as already specified. Arrays of aggregate
  values in ordinary Zincar fixed arrays are still outside the interface; use
  C aggregate array fields through pointers or pass aggregates individually.

### By-value ABI classification

The compiler implements the target C ABI rather than treating aggregates as a
generic word blob:

* **macOS arm64 (AAPCS64/Darwin):** homogeneous aggregates of up to four
  `float` or `double` elements (including nested aggregates and arrays, and
  unions whose fields have one homogeneous shape) use the FP/SIMD banks
  (`v0`–`v7` for arguments, `v0`–`v3` for results); other aggregates of at most
  16 bytes use one or two GP eightbytes (`x0`–`x7`, returning `x0`/`x1`);
  aggregates larger than 16 bytes are passed by reference to a caller copy in
  a GP slot and returned through the `x8` indirect-result pointer. Stack
  overflow follows AAPCS64 natural alignment/size and bank-exhaustion rules.
* **Linux x86-64 (SysV):** aggregates of at most 16 bytes are classified per
  eightbyte as INTEGER or SSE (a mixed eightbyte is INTEGER; union fields
  merge). The whole argument is passed on the stack when its eightbytes do not
  all fit the remaining GP/SSE registers (reverting the partial register
  assignment and leaving the remaining registers for later arguments).
  Aggregates larger than 16 bytes, or packed aggregates containing an
  unaligned field, are MEMORY class: passed on the stack by value and
  returned through the hidden `rdi` sret pointer (result address in `rax`).
  Small aligned results use `rax`/`rdx` and/or `xmm0`/`xmm1` by eightbyte
  class.
* **Windows x86-64 (Win64):** aggregates of size 1, 2, 4 or 8 bytes are passed
  and returned as integer values of that width (low bits of the positional
  slot/`rax`); other sizes are passed by pointer in a positional slot and
  returned through the hidden result pointer in the first positional slot
  (`rcx`, returned in `rax`). Four positional slots, the 32-byte shadow area
  and eight-byte stack slots follow the existing Win64 rules.
* **LLVM backend:** emits typed C wrappers using Clang-style ABI-coerced
  signatures (scalars, literal structs/arrays for register aggregates, and
  `byval`/`sret` with named `%zcr.cagg.N` memory types) around the internal
  word-based functions. The native backends implement the same classifications
  directly in their ABI thunks.
* By-value aggregate support, packed/aligned layouts, bitfields, flexible and
  zero-length arrays, `__declspec` markers, C enum declarations, hosted float
  values (globals, arrays, slices and ordinary record fields),
  multi-level/address-of pointers and variadic exports, function-pointer types
  and aggregate arguments/results are present on the hosted targets and
  both backends. Unsupported constructs are rejected with diagnostics rather
  than approximated.

## C strings and byte buffers

C string and byte-pointer parameters use explicit contextual types:

```zincar
extern "C" fn puts(s: str) i32;                 // const char *
extern "C" fn hash(p: cbytes, n: i64) u64;      // const uint8_t *, length
extern "C" unsafe fn fill(p: mut cbytes, n: i64) void; // uint8_t *, length
extern "C" fn version() cstr;                   // returned const char *
extern "C" fn read_buf() cbytes;                // returned const uint8_t *
extern "C" unsafe fn sources(n: i64, p: cstrs) i64; // const char *const *

export "C" unsafe fn digest(buf: cbytes, n: i64) u64 {
    return hash(buf, n);
}
```

* `str` as a C parameter is a read-only, NUL-terminated `const char *`
  borrowed for the call. String literals, `str` values, `cstr` handles and
  literal `0` (null) are accepted. A C export with a `str` parameter must be
  `unsafe fn`, because the C caller supplies an arbitrary address. A C import
  cannot return `str`; use `cstr` so the borrowed lifetime stays explicit.
  Embedded NUL bytes terminate the C view; use `cbytes` plus an explicit length
  to transport arbitrary bytes.
* `cbytes` as a C parameter is a read-only `const uint8_t *` borrowed only
  for the synchronous call. It accepts `str` values/literals, `cstr`/`cbytes`
  handles, ordinary `readonly u8[]`/`u8[]` views, `[N]u8` fixed arrays, allowed
  `*u8` borrowed pointers or `ptr(...)` forms, and literal `0`. Length is
  never implicit: pass a separate integer argument such as `len(buf)` or
  `len(s)`. Scoped views still cannot escape to C. C must not retain, write
  through or free the pointer. Writing through a `cbytes` export parameter
  (`p[i] = ...`) is rejected; use `mut cbytes` for writable storage.
* `mut cbytes` as a C parameter is a writable `uint8_t *` borrowed only for
  the synchronous call. Both imports and exports must be declared `unsafe fn`.
  A call argument accepts a writable `u8[]` view, a writable `var [N]u8`
  fixed array, an allowed writable `ptr(...)`/`*u8` pointer form, a forwarded
  original `mut cbytes` export parameter, or literal `0`. Read-only `readonly u8[]`
  views, `let` arrays, `str`, `cstr` and `cbytes` are rejected, so a writable
  buffer cannot silently alias read-only storage. Length is never implicit:
  pass a separate integer argument; the C callee must not write beyond the
  supplied region and must not retain, free or alias the pointer after return.
  Inside an `unsafe` C export, `p[i]` may be read or written as `u8`; outside
  its synchronous call/export body the pointer has no storage lifetime.
  `mut cbytes` is parameter-only syntax (it cannot annotate a local, record
  field, array element or return type), and `cbytes` stays read-only.
* `cstrs` as a C parameter is a read-only `const char *const *` borrow for
  the synchronous call. It accepts a `[N]str` fixed array, a `readonly str[]` slice
  view, a forwarded `cstrs` handle, `&name` where `name` is a `str` or `cstr`
  binding (the compiler stages that one pointer slot for the call), or literal `0`.
  Length or count is never implicit; pass a separate integer argument such as
  `glShaderSource(shader, 1, &source, lengths)`. C must not retain or write
  through the pointer array or any string pointer. A C export with a `cstrs`
  parameter must be `unsafe fn`. Inside an `unsafe` C export,
  `p[i]` reads a `cstr` handle and a null comparison is allowed; storing
  through `p` is rejected. Forwarding an original `cstrs` export parameter to
  a `cstrs` import is allowed. The array slots and staged pointer are borrowed
  only for that call; no pointer slot can escape to a local or return value.
  `&local` for `cstrs` is the read-only pointer-array form, not a general
  address-of expression.
* `out T` handles (`NSError **`, `void **` and similar) are described in the
  next section. C exports cannot return `out`, `cstrs` or `mut cbytes`; the
  existing borrowed-pointer result rules apply only to `*T borrows(p)` and
  `str`.
* `cstr` is a returned borrowed C string handle (`const char *`). `cbytes`
  is the corresponding borrowed byte-pointer handle (`const uint8_t *`).
  Both are nullable, copyable, comparable with `0` or the same handle type,
  and can be forwarded to `cstr`/`cbytes` C parameters. They do not convert
  to `str` or `readonly u8[]` in safe code. Byte indexing (`p[i]`), `get8(p)` and
  pointer arithmetic (`p + i`) require an explicit unsafe context. Zincar
  infers no length or storage lifetime: C owns the storage and the caller must
  keep it valid while viewing it. Check a returned handle against `0` before
  indexing. C exports cannot return `cstr` or `cbytes`; use `*T borrows(p)`
  for an original buffer or `str` for a NUL-terminated text result. A C export
  may return `str` from a literal, a `str` parameter or another proven static
  or caller-owned `str`.

## Out handle and pointer slots

`out T` is an explicit contextual C parameter type for a pointer to one
pointer-sized handle slot, where `T` is a C handle value type (`extern "C"
opaque Name`, `cstr`, `cbytes`, `mut cbytes`, `cstrs` or an `extern "C" fn(...)`
function pointer). In C this is one pointer level deeper than the handle's
normal spelling: `out ErrBox` matches `ErrBox *` (`struct ErrBox **`) for an
opaque `ErrBox`, `out cbytes` matches `uint8_t **`/`void **` by representation,
and `out cstr` matches `char **`. Declarations with `out` parameters require
explicit `unsafe fn` on both imports and exports. `out` is not a general type:
it is accepted only in C ABI parameter position and cannot be returned, stored,
or used as a local annotation.

```zincar
extern "C" opaque ErrBox;
extern "C" unsafe fn try_open(out_err: out ErrBox, fail: i32) i32;
extern "C" fn box_value(err: ErrBox) i64;
extern "C" unsafe fn box_free(err: ErrBox) void;

export "C" unsafe fn open_value(fail: i32) i64 {
    var err: ErrBox = 0;
    if (try_open(&err, fail) != 0) { return -1; }
    if (err == 0) { return -2; }
    let value: i64 = box_value(err);
    box_free(err);
    return value;
}
```

* For a C import call, `out T` accepts `&local` where `local` is a writable
  `var` local handle of exactly `T` (for example `var err: ErrBox = 0`),
  literal `0` for a null optional out-pointer slot, or a forwarded original
  `out T` export parameter of the same type. The compiler stages the current
  handle in a call-scoped aligned slot and writes the returned slot value back
  immediately after the call, so the local then holds the C-produced handle.
  The caller may check it against `0`, read through handle APIs, free it, or
  forward it to another C call. A read-only `let`, parameter, wrong handle type
  or mismatched local is rejected, and the same local cannot be passed by
  address twice in one call. The pointer and slot are valid only for that
  synchronous call; C must not retain the slot address or free it.
* For a C export, `p: out T` is a borrowed pointer to the caller's handle slot.
  The body may compare `p == 0`/`p != 0`, read `p[0]` as `T`, write
  `p[0] = value` with the matching handle or `0`, or forward `p` unchanged to
  a C import with the same `out T` parameter. Indexing other than literal
  `[0]`, comparing the pointer to a non-zero value, reading it as a plain
  handle, binding it to a local or returning it is rejected. The C caller owns
  the slot; Zincar must not retain `p` or assume the written handle's ownership.
* `out` slots have the same pointer representation on the hosted targets
  and both backends; no hidden width conversion is performed. General
  `int **`/`T **` scalar and pointer slots use ordinary multi-level pointer
  types and `&local` address-of instead of `out`; `out T` itself remains the
  explicit handle-slot convenience form.

## C function pointers and callbacks

A C function-pointer type is spelled `extern "C" fn(T1, ..., Tn) R` (empty
`()` or `(void)` for no parameters, `void` as the result, and an optional
trailing `, ...` for a variadic function pointer). Parameter and result types
may be fixed-width integers, `f32`/`f64`, `str` parameters, `cstr`, `cbytes`,
opaque handles, pointers to integers/floats/C aggregates at any supported
depth, extern `"C"` struct/union values by value and nested C function
pointers; `mut cbytes`, `cstrs`, `out` slots, ordinary records, arrays and
`str` results are rejected. A function-pointer value is a nullable
pointer-sized handle: it may be copied, stored in locals, parameters, returns
and fixed record fields, compared with literal `0` or the same type, and
passed to or returned from C. Pointer results in a function-pointer type are
raw pointer values with no `borrows` annotation; their lifetime is governed by
the C contract.

`&name` takes the C ABI address of an `extern "C"` or `export "C"` function
whose signature matches the pointer type; it is rejected for ordinary Zincar
functions. A Zincar `export "C"` callback has the platform C ABI even when C
calls it later with an opaque userdata handle:

```zincar
extern "C" opaque Window;
extern "C" fn set_key_callback(cb: extern "C" fn(Window, i32) void, w: Window) void;
extern "C" fn record_key(w: Window, key: i32) void;

export "C" fn on_key(w: Window, key: i32) void {
    if (w == 0) { return; }
    unsafe { record_key(w, key); }
}

export "C" fn install(w: Window) void {
    unsafe { set_key_callback(&on_key, w); }
}
```

### Typed function-pointer casts

`c_fncast(expr, Type)` is a hosted-only expression that reinterprets a C
function-pointer, pointer or handle value as the explicit `extern "C"
fn(...)` result type `Type`. It performs no ABI conversion or null check; the
source value must already have pointer-sized C representation (or literal `0`
for a null function pointer). The expression requires an `unsafe` context in
safe mode, just like taking a C function address or calling an indirect C
function pointer. This lets a caller give an untyped symbol such as a dynamic
loader result or a variadic runtime entry point its exact call signature before
calling it or forwarding it to C. A non-function-pointer target, a non-pointer
source expression (including a plain integer), or a declaration outside
`emit-c-abi` mode is rejected.

`c_ptrcast(expr, Type)` is the corresponding explicit reinterpretation for
pointer, handle and 64-bit integer values (for example storing a C pointer in
an integer cell or recovering a `*Struct`/opaque handle from such a cell). It
is hosted-only, performs no conversion or null check, and requires an `unsafe`
context in safe mode. Plain integer-width changes belong to the ordinary
`.trunc_*`/`.checked_*` conversions; `c_ptrcast` is only for explicit C
pointer/handle reinterpretation.

On macOS, taking `&name` of an imported C function loads its address
through the Mach-O GOT (`@GOTPAGE`/`@GOTPAGEOFF` on arm64 and `@GOTPCREL`
on x86-64), so dylib functions such as
`objc_msgSend` or libc symbols can be invoked through a typed function pointer.

A local variable or parameter of function-pointer type is called directly as
`f(args...)`. The call requires an `unsafe` context even in `--raw` mode,
checks arity and argument types, and supports integer, handle, string/buffer
arguments and C float forwarding rules. Each call lowers to a backend thunk
that converts the internal word convention to the target C ABI, including
`f32`/`f64` registers and stack slots, so the same source works with the
native and LLVM backends on Linux x86-64, both macOS architectures and Windows x64.
Function pointers have no captures/closures, no generic functions, and no
nullable-call check: call only after checking `f != 0`. A `void`
function-pointer call is a statement; float and aggregate results are ordinary
values. Variadic function-pointer types use the same fixed-arity check and
default promotions as variadic imports/exports (see below).

## Hosted floating values and C transport

On the hosted targets, both backends support `f32` / `f64` both in
explicit C signatures and as ordinary hosted values, corresponding to C
`float` / `double`. Decimal literals are accepted in hosted modules:
`1.5` is an `f64`-typed literal in an inferred context, while `f32`/`f64`
suffixes (or `f`) select the type explicitly. A plain literal can initialize
an `f32` destination or be used with an `f32` operand. There are no implicit
conversions between integers, `f32` and `f64`.

Values may be bound with `let`/`var`, passed to and returned from ordinary
and C functions, stored in C aggregate fields, ordinary Zincar record fields
(`f32`/`f64` fields with natural 4/8-byte alignment in that record's hosted
layout), typed globals (`var g: f64 = ...`, including `f32`), fixed arrays
and slices (`[N]f32`, `[N]f64`, `readonly f32[]`, `f64[]`), read/written through
`*f32`/`*f64` and deeper float pointers (including aggregate pointer fields
and `&local` address-of for writable float locals), and used with IEEE
arithmetic (`+ - * /`), comparisons, unary minus, and the existing conversion
builtins (`f32_from_bits`, `f32_to_bits`, `f32_from_i64`, `i64_from_f32`,
`f64_from_bits`, `f64_to_bits`, `f64_from_i64`, `i64_from_f64`,
`f32_from_f64`, `f64_from_f32`). Float global initializers must be constant
float expressions (decimal literals, unary minus, and constant `+ - * /`).
Standalone builds keep their existing restrictions; these hosted-only forms
require `emit-c-abi`.

LLVM public signatures and calls use real `float` and `double`. Only the
private shim bitcasts to/from the internal word convention; it does not
perform numeric conversions. Linux native wrappers move these bits through SysV SSE registers or the
stack and return them in XMM0. GP and SSE arguments consume independent
register banks. Assemble the native translation unit with
GNU as on Linux or Clang on macOS. On Darwin arm64 the eight GP and eight
SIMD register banks are also independent; overflow slots use the declared
width and alignment in source order, instead of word-sized C slots. Darwin
also requires extension of sub-32-bit integer registers at the C boundary.
Results use X0/W0 or S0/D0 as appropriate. These conventions do not change
the ordinary bundled backend. Use separately linked C objects, as for the
integer boundary. The regression covers signed zero, subnormals, infinity,
quiet-NaN payloads and mixed GP/SSE plus stack arguments.


## Variadic C functions

Imports, exports and C function-pointer types may end their fixed parameter
list with `...`, with at least one fixed parameter:

```zincar
extern "C" fn c_sum(count: i32, ...) i64;
extern "C" fn c_text(tag: str, ...) i32;
extern "C" fn c_take_cb(cb: extern "C" fn(i32, ...) i64) i64;

export "C" fn z_log(tag: i32, ...) i32 {
    return tag + 1;
}

export "C" fn total() i64 {
    unsafe { return c_sum(3, 10i32, 20i32, 30i32); }
}
```

A variadic export exposes only its fixed named parameters to the Zincar body;
it uses the target C variadic ABI so C callers may pass additional arguments,
which are ignored by the body (there is no `va_list` reader syntax in this
interface). A variadic function-pointer value can be assigned `&` of a
variadic import/export with the same signature, stored and called directly;
calls require at least the fixed count and check the fixed argument types.

Calls require at least the fixed parameter count; extra arguments follow C
default promotions: `f32` is promoted to `f64`, 8/16-bit integers and `bool`
to `i32`, and `str`/pointers/handles keep pointer representation. Extra
arguments may be scalar, float, string, handle, pointer or by-value
`extern "C"` aggregate values, and fixed parameters or results may also be
by-value C aggregates. Aggregate variadic arguments use the target C ABI
(SysV register/stack classification or by-value memory; AAPCS64 stack slots
with by-value small aggregates and pointers to large copies; Win64 scalar
widths or pointers), and aggregate results return through the target register
or hidden result pointer. The hosted targets and both backends support
this subset, including variadic exports and variadic function-pointer types.

Each variadic call site raises a per-call ABI thunk for its actual promoted
argument types. Native x86-64 sets the SysV `%al` vector-argument count and
duplicates floating-point varargs into GP registers on Win64; native macOS
arm64 places anonymous variadic arguments in 8-byte stack slots after fixed
arguments (copying small aggregate bytes and passing large aggregates by
pointer); LLVM emits real variadic call types with fixed parameter types
followed by `...`.

## Building and linking a pure-Zincar hosted app

The existing `bin/zincar emit-c-abi` workflow remains the link boundary. Add
`--c-entry` to emit a CRT `main` in the Zincar object itself; the source then
exports `export "C" fn hosted_entry() i32` and needs no C host translation
unit. This is supported by the native backend for Linux x86-64 and macOS
arm64. The platform C driver owns linking, system libraries and startup.
Standalone `bin/zincar build`/`run` programs are unchanged and keep their
no-libc startup.

On Linux x86-64 or macOS arm64, with a pure-Zincar `app.zcr` exporting
`hosted_entry() i32`, `--c-entry` removes the need for a C host file:

```sh
# Linux x86-64, native backend, linked against GLFW/OpenGL (or SDL/Vulkan shims)
bin/zincar emit-c-abi --c-entry --safe --opt app.zcr > app.s
cc -no-pie app.s -lglfw -lGL -ldl -lpthread -lm -o app
./app

# Linux x86-64, library translation unit + minimal C host
bin/zincar emit-c-abi --safe --opt app.zcr > app.s
cc -no-pie app.s host.c -lglfw -lGL -ldl -lpthread -lm -o app

# Linux x86-64, LLVM library + minimal C host
bin/zincar emit-c-abi --backend=llvm --safe --opt app.zcr > app.ll
clang -O2 -c app.ll -o app.o
cc -no-pie host.c app.o -lglfw -lGL -ldl -lpthread -lm -o app

# macOS arm64
bin/zincar emit-c-abi --target=macos-aarch64 --c-entry --safe --opt app.zcr > app.s
clang app.s -framework Cocoa -framework OpenGL -framework IOKit -o app
```

For Windows x64, LLVM, or a custom startup, emit a library translation unit
and link it with a minimal C host entry that contains only startup/forwarding
logic (no framework core):

```c
/* host.c: keep this to startup and forwarding only */
#include <stdint.h>
extern int32_t app_step(int64_t arg);
int main(void) { return (int)app_step(0); }
```

```sh
# Windows x64 from a kit/Developer Command Prompt using Clang
bin\zincar.cmd emit-c-abi app.zcr --safe --opt > app.s
clang --target=x86_64-pc-windows-msvc -c app.s -o app.obj
clang --target=x86_64-pc-windows-msvc host.c app.obj -o app.exe ^
  user32.lib gdi32.lib opengl32.lib
```

Cross-emission on another host uses `--target=...` plus the matching Clang
target; the generated object is linked on the target platform. The pure-Zincar
Zinui core declares its C library imports and opaque handles
(`Window`/`Device`/`Context`), passes `str`/`cbytes` buffers and `&callback`
function pointers to the library, and keeps rendering, event dispatch and
state in Zincar modules. C host sources are only for platform startup,
dynamic-loader lookups or thin OS shims that cannot yet be expressed through
the C ABI surface. Linking more libraries is simply adding their C driver
flags (`-l...`/`-framework ...`/`*.lib`); no GUI toolkit package is needed
by the Zincar compiler's own tests.

Dynamic library lookup (`dlopen`/`dlsym`, `LoadLibrary`/`GetProcAddress`) is
not wired into this milestone, but `c_fncast(handle, extern "C" fn(...) R)`
provides the explicit typed function-pointer cast for a pointer/handle lookup
result. Link import libraries directly or expose typed functions from a host
stub when a varargs or OS-specific loader helper is still required.

## Why the scope is this small

Frontend signature collection records imports without synthesizing bodies.
Ordinary CIR `Call` instructions refer to interned names. An arena-owned
side table records linkage, arity and signature for this mode only; text IR has no such
contract and cannot be used as a lossless transport. The native emitter
omits startup, makes only exports global, gives generated labels a private
namespace and emits direct symbol calls even for register-like names. The
LLVM emitter omits its startup and heap and emits typed ABI wrappers around
internal word-based functions. Use separately compiled object files; cross-module
LLVM LTO with external C code is not part of this contract.

Internal data layout is **not** a C ABI. The current frontend rounds field
positions to their storage width (at most eight-byte alignment), rounds a
struct's total size up to eight bytes, passes a slice as two words and uses
a hidden result address for slices and enums. None of those representations
crosses this boundary. Opaque handles, borrowed `str`/`cbytes`/`mut cbytes`/
`cstr`/`cstrs` views, `out` handle slots, C function pointers and pointers
to explicit `extern "C"` structs/unions cross as single pointer-sized words
under the contracts above; by-value `extern "C"` structs/unions cross through
the target classification and typed wrappers described above. Explicit C
aggregates and their `sizeof`/`alignof`/`offsetof` layout queries are
hosted-only and never affect ordinary Zincar records. Hosted modules also
support arbitrary-depth scalar/float/C-struct pointers, general address-of
for writable locals and memory lvalues, bitfields, flexible/zero-length array
fields, `__declspec` alignment/linkage markers, float globals/arrays/slices
and ordinary-record float fields, variadic exports/function-pointer types and
aggregate variadic arguments/results; variadic exports expose only fixed
named parameters and do not provide a `va_list` reader.

Future FFI extensions needed for a full GPU/windowing stack, in suggested
order: owned/allocator and threading contracts, variadic argument consumption
(`va_list`) where a host entry point needs to read extra arguments, and
WebGPU/wasm linear-memory or host-import bindings. A pure-Zincar
GLFW/OpenGL or SDL3/WebGPU prototype can already be built on the current
milestone by linking system libraries and using opaque handles, extern C
struct/union pointers with field access and layout queries, by-value C
aggregate parameters/results and callbacks (including HFA structs and
NSRange/NSRect-style AppKit protocol signatures), string/buffer parameters
(including mutable `cbytes` output buffers and `cstrs` shader-source pointer
arrays), `out` handle slots, exported callbacks and indirect function-pointer
calls; the remaining gap for dynamic loaders is only the explicit typed cast
from a looked-up address (already provided by `c_fncast` for function pointers
and `c_ptrcast` for data pointers).

Current native word-call conventions are implementation facts, not evidence
of C interoperability on untested targets:

| Target | Current word arguments | Hosted C support |
|---|---|---|
| Linux x86-64 | rdi, rsi, rdx, rcx, r8, r9 or xmm0–xmm7; overflow on stack; rax or xmm0 result | This experiment, native and LLVM |
| macOS x86-64 | SysV registers and stack slots, as on Linux x86-64 | This experiment, native and LLVM |
| macOS arm64 | x0–x7 and v0–v7; naturally aligned packed overflow slots | This experiment, native and LLVM |
| Windows x86-64 | rcx/rdx/r8/r9 or xmm0–xmm3 by position; home area then stack; rax or xmm0 result | This experiment, native and LLVM |

Before enabling another target, repeat the bidirectional host/object tests
on that platform with its actual linker and calling convention. Introduce
new C layout constructs only with C `sizeof`, `_Alignof` and `offsetof`
probes that agree on every supported target; by-value aggregate tests
exercise C probes on all supported targets. More general pointer APIs need
separate lifetime and ownership contracts.

References: [System V x86-64 psABI](https://gitlab.com/x86-psABIs/x86-64-ABI),
[LLVM calling conventions](https://llvm.org/docs/LangRef.html#calling-conventions).
