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

The Linux gate `python3 -I -B tests/c_abi_linux.py` requires GNU binutils,
a C compiler (`CC`, default `cc`) and opaque-pointer Clang (`CLANG`, default
`clang`). It verifies global and undefined symbols, failure without the C
definitions, argument order across the register/stack boundary, signed
extremes, zero-argument calls, call-scoped pointer writes and null forwarding, and rejection of invalid declarations,
calls and targets. For a seven-`i64` call, a test-only prologue-free SysV
function verifies that entry `rsp % 16` is 8. Both output paths run with
and without Zincar optimization. The scalar matrix links with both C compilers
and checks signed and unsigned limits, void calls, and deliberately unspecified
high bits on register inputs, stack inputs, and returns. On macOS,
`python3 -B tests/c_abi_macos.py` compiles and links native Mach-O objects
with Clang and executes the C host. Its `--emit-only` mode verifies arm64
Mach-O object emission on Linux with a cross-capable Clang; it does not
execute macOS code.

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
  `--target=linux-x86_64`, `--target=windows-x86_64` and `--target=macos-aarch64`; the manifest target
  does not override this verb. A supported host can cross-emit assembly
  or LLVM IR without the target linker. The underlying compiler takes
  `--c-abi` plus `--emit=elf-asm` for Linux native, `--emit=asm` for
  macOS arm64 native, `--emit=coff-asm` for Windows native, or `--emit=llvm` for all three. Assemble macOS native
  output with Clang, then link it with the C host normally (no custom
  startup). Ordinary mode and AST/IR text tools do not support these
  declarations. Named module imports resolve before parsing in a C ABI entry
  just as in ordinary builds; imported module symbols keep their module
  namespaces and internal symbols stay private to the object. Stack analysis,
  guards and reservation flags don't apply to a C-owned stack.
* `extern "C" fn name(arg: i64, ...) i64;` declares a function with no
  Zincar body. `export "C" fn name(...) i64 { ... }` defines one with external
  linkage. The ellipses here denote a fixed list, possibly empty, **not**
  variadic arguments. At least one export is required; no Zincar `main`.
  Declarations share the ordinary function namespace and arity checks.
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

A single pointer to one of the eight fixed-width integers can cross as a
**nullable, synchronous borrow for the duration of the call**. Both declarations
with pointer parameters require `unsafe fn`, and Zincar calls must be in an
unsafe context. For example:

```zincar
extern "C" unsafe fn c_bump(p: *u32) void;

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
a C declaration with the same pointer type. Another accepted argument form is
`ptr(a)` directly on a `var` binding of an explicitly initialized,
nonempty fixed array with exactly matching elements. The array owner cannot be
rebound; its elements are writable. A read-only `let` array cannot supply this borrow. Raw pointers from integer casts, aliases,
pointer arithmetic, strings, slices, and pointers to pointers are outside
this interface. Literal zero is not a C pointer argument; C may
pass null into Zincar and Zincar may forward that original parameter. These
restrictions govern the pointer interface, not arbitrary raw arithmetic in
unrelated `unsafe` code.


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


## Floating values: C transport only

On all three hosted targets, both backends support `f32` / `f64`
in explicit C signatures, corresponding to C `float` / `double`.
They are contextual signature names, not Zincar numeric types. A float
parameter may pass unchanged to an exact-type C argument or be the exact-type
export result. A floating import result may only be used as the direct,
same-type export return from an explicit unsafe context. No float locals,
literals, arithmetic, comparisons, casts, FFI callbacks or float pointers
are added.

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
crosses this boundary. Strings, callbacks, aggregates and variadics
still do not cross it.

Current native word-call conventions are implementation facts, not evidence
of C interoperability on untested targets:

| Target | Current word arguments | Hosted C support |
|---|---|---|
| Linux x86-64 | rdi, rsi, rdx, rcx, r8, r9 or xmm0–xmm7; overflow on stack; rax or xmm0 result | This experiment, native and LLVM |
| macOS x86-64 | Same initial six integer registers | No |
| macOS arm64 | x0–x7 and v0–v7; naturally aligned packed overflow slots | This experiment, native and LLVM |
| Windows x86-64 | rcx/rdx/r8/r9 or xmm0–xmm3 by position; home area then stack; rax or xmm0 result | This experiment, native and LLVM |

Before enabling another target, repeat the bidirectional host/object tests
on that platform with its actual linker and calling convention. Introduce
explicit C-layout aggregates only
after C `sizeof`, `_Alignof` and `offsetof` probes agree on every supported
target; test by-value argument and return classification separately.
More general pointer APIs need separate lifetime and ownership contracts.

References: [System V x86-64 psABI](https://gitlab.com/x86-psABIs/x86-64-ABI),
[LLVM calling conventions](https://llvm.org/docs/LangRef.html#calling-conventions).
