# Working outside the Zincar checkout (POSIX)

To keep your app separate, install Zincar using the [quickstart](quickstart.md)
in a checkout pinned to a commit. Run the compiler by absolute path from your
**application's root**, not from the toolchain checkout.

For programs using Zincar's libraries, expose the `lib/` **and** `rt/`
directories from that same toolchain revision. The current compiler resolves
`$RT` to `rt/zcr.zcr` relative to the working directory, not relative to
`bin/zincar`. Linking just `lib/` can therefore leave a standard-library
include unable to find the runtime. On the POSIX public CLI, lexical aliases
(relative, absolute, or spelled with `.` or `..`) of the same path load once.
Symlinks and case differences are not resolved for deduplication, so stick to
one spelling of the toolchain links rather than mixing the links with direct
paths into the checkout.

For example, on Linux/macOS, in a new application directory:

```sh
ZINCAR=/absolute/path/to/pinned/zincar
git -C "$ZINCAR" rev-parse HEAD
ln -s "$ZINCAR/lib" lib
ln -s "$ZINCAR/rt" rt
mkdir -p src
```

These commands assume there are no existing `lib` and `rt` entries; do not
replace your own directories. Name local modules with `use` in source, for
example `use count` from `src/main.zcr` for a `src/count.zcr` that declares
`module count`. Bare `use` does not search the filesystem: list the source
explicitly with `--module-source src/count.zcr`, or declare repeated
`module = src/count.zcr` lines in `zincar.pkg`. Include the Zincar library
from source with a relative directive such as `include "../lib/sliceio.zcr";`.
The [module specification](../spec/v0.md#324-modules) describes visibility,
name resolution and explicit source registration.

For example, with `src/count.zcr` declaring `module count`, `src/main.zcr`
starting with `use count`, and a root `zincar.pkg` containing:

```ini
entry = src/main.zcr
module = src/count.zcr
```

run:

```sh
"$ZINCAR/bin/zincar" check --safe
"$ZINCAR/bin/zincar" build --safe -o myapp
"$ZINCAR/bin/zincar" run --native --safe -- arg1  # legacy project manifest build+run
```

Without a manifest, pass `--module-source src/count.zcr` on each build or
check command. Explicit module-source builds bypass the executable cache
and rebuild each time.

Run the built executable directly in your application's test script and check
its stdout, stderr, and exit status. `zincar test` runs **Zincar's own**
compiler tests; it does not discover or run an application's tests.

To try a different version, install it in a second pinned checkout. Change
the two dependency links and the driver's path together, then rebuild and
run your application tests. Keeping the previous checkout makes rollback
straightforward. This workflow does not require copying source into the
Zincar repo or installing anything globally.

## Reusing native builds

On POSIX the native driver checks the source contents and resolved
dependencies, in addition to the tool configuration. Changing a file in the
include closure still invalidates the executable when its mtime is restored. Old
stamps are rebuilt. A scan that cannot read the entire closure causes a
normal build rather than reusing the previous output.

When the installed standalone native driver is dispatched by `bin/zincar`, a
`build` writes only the requested executable and rebuilds each time (no `.mkexe`
sidecar). Set `ZINCAR_NO_NATIVE_DISPATCH=1` to bypass the installed driver and
force the source launcher and its incremental POSIX build cache described below.

Avoid editing during a build if you need the executable to represent one
consistent source revision. The compiler records the paths and contents of
the buffers it actually read. The driver writes a cache stamp only if that
receipt matches its initial dependency scan, regardless of traversal order.
An absent, incomplete, or mismatched receipt leaves a usable executable
but no reusable cache entry.

The POSIX source fallback (`tools/mkexe.zcr`) captures compiler output,
assembler input/output and the consumed-source receipt in memory through
pipes and stdin. It creates no temporary files beside the output: after
compile and assemble succeed it replaces the requested executable directly
and writes the persistent `.mkexe` stamp only when the receipt matches.
A failed compile or assemble, or a malformed/empty image, leaves the existing
output and stamp untouched. Because there is no temporary-file rename, a
publish-stage write failure can remove the prior output, and concurrent
builds to the same output path are not serialized; build distinct outputs or
stop overlapping writers. The `-o -` form writes the image to stdout without
creating any file. `bin/zincar` also builds its internal cached Zincar tools
through pipes instead of pid-suffixed `.cas` files; the initial Python seed
bootstrap still uses its existing `.build` staging paths. The legacy LLVM
backend still invokes external Clang (which creates its own private temporary
files), and `run --native --backend=llvm` stages a private executable directory
for signal and concurrency isolation; the Windows `bin/zincar.cmd` fallback
keeps its existing cmd-redirection staging paths.

An installed Windows `bin/zincar.cmd` also caches native builds, without
Python or another executable on its warm path. It validates the pinned
generation, tool metadata, build arguments and invocation directory, the
contents of every file the compiler actually read, and the final PE bytes.
The image and its optional `.zincar-cache` sidecar are published separately:
an interrupted build or overlapping writers can leave a cache miss, but
an unrelated image cannot match the receipt. A matching launcher and
standalone toolchain still build without this cache. Reinstall the paired compiler and assembler after upgrading the launcher. Windows uses its existing
path spelling rules; it does not use the POSIX path anchor. Large inputs
can bypass caching. The receipt is not an atomic multi-file snapshot; edit
with the build stopped if you need one coherent source revision.



### Standard-library modules

`use std.option`, `use std.result`, `use std.io`, `use std.args`,
`use std.lock`, `use std.time`, `use std.json`, `use std.process`,
`use std.base64`, `use std.percent`, `use std.net`, `use std.math`,
`use std.transcend`, `use std.f64_parse`, `use std.f32_parse`,
`use std.hashmap` and `use std.regex` select the
toolchain's standard library, not a search in the project or in the environment.
The portable float modules resolve their relative `float_parse.zcr` and
`float_bigint.zcr` include fragments from the same standard root or embedded
table; those fragments are not public `std.*` modules. The formatting kernels
`f64_format.zcr` and `f32_format.zcr` remain internal `std.io` providers
(not `std.f64_format`/`std.f32_format` modules); direct low-level use remains
available through explicit `use f64_format`/`use f32_format` local sources.
The launchers take the root from the checkout or kit;
direct `zincar1` callers must supply an absolute `--stdlib-root`, or
`--embedded-std` to use a toolchain's compiled-in read-only source table. The
Linux, Apple Silicon and Windows x64 single-binary native drivers enable the
embedded table by default and keep `--stdlib-root` as the explicit filesystem
override; its table includes the portable math/parse modules and their include
fragments as well as the existing standard modules and internal providers.
The same embedded table serves `build`, `check` and single-file `run` on all
three hosts. Option and Result
carrier declarations are checked once, including when the standard module is
selected repeatedly. A relative lookalike alone is only an ordinary nominal
enum. A build graph containing a logical standard module selection or explicit
module source bypasses POSIX artifact caching. The installed Windows cache keys
the configured absolute standard root and verifies content for every file in
the framed consumed-source receipt, including resolved standard modules. No
implicit modules are introduced.

Use `std.io` for a small checked, allocation-free stream interface:

```zincar
use std.io;

fn main() i64 {
    if (io::println("hello") < 0) { return 1; }
    return 0;
}
```

`io::read(fd, buffer)` reads into a checked byte slice and returns a byte count,
zero for EOF (also returned for an empty buffer), or a negative platform I/O
error. An interrupted single read can be retried. `io::write_all(fd, bytes)`
returns bytes written or a negative error; compare its return to the requested
length. `io::write_text(fd, text)` and `io::write_line(fd, text)` write a
Zincar `str` without its NUL terminator (the latter appends LF); both return zero
on success or a negative error. `io::print(text)`, `io::eprint(text)`,
`io::println(text)` and `io::eprintln(text)` are the corresponding fallible
stream operations; the line forms always append exactly one LF, even for empty
text or text that already ends in LF. A raw `str` argument is not formatted,
allocated, or flushed, and a failed write may have emitted a prefix. Passing an
f-string such as `f"count = {count}"` to these six sinks formats supported
scalar/string values directly (see the language specification §3.29); `f64`
and `f32` use the canonical bit-pattern decimal kernels where ordinary float
values are available. There are no format specifiers and an f-string is not a
`str` value.
`io::STDIN`, `io::STDOUT`, and `io::STDERR` name the three standard streams.
The interface does not grant access to startup argument pointers.

### Hosted C interop apps

When an application needs system C libraries (GLFW, OpenGL, SDL3, Vulkan,
WebGPU shims, or a small C fixture library), use the hosted C ABI flow in
[the C interop contract](../spec/c-abi.md#building-and-linking-a-pure-zincar-hosted-app).
`bin/zincar emit-c-abi --c-entry --safe --opt src/main.zcr > app.s` emits a
CRT entry point for a pure-Zincar `export "C" fn hosted_entry() i32` on
native Linux x86-64/macOS arm64, and the platform C driver links it with
`-l...`/`-framework` flags. On Windows, LLVM, or custom startup, emit the
library translation unit and link a minimal C host entry that forwards to the
Zincar export. Ordinary `bin/zincar build`/`run` programs stay standalone and
do not gain libc dependencies.

Opaque handles (`extern "C" opaque Window;`), `extern "C" struct`/`union`
descriptors with `sizeof`/`alignof`/`offsetof` and pointer-field access,
`str`/`cbytes`/`cstr` string and byte-pointer parameters, writable
`mut cbytes` buffers, `out` handle slots, `cstrs` string-pointer arrays and
`extern "C" fn(...)` function pointers with `export "C"` callbacks cover the
Zinui/GPU binding surface; named-module `extern "C"`/`export "C"` declarations
keep their exact C symbol names. By-value C aggregates (including array
fields), C enums, packed/aligned layouts, bitfields, flexible/zero-length
arrays, `__declspec` markers, hosted float values/pointers/globals, arrays,
slices and ordinary-record fields, arbitrary-depth scalar/float/struct
pointers, general address-of, variadic exports/function-pointer types and
aggregate variadic arguments/results are supported as documented in the same
specification; Objective-C messaging and `va_list` readers for variadic
exports remain future extensions.

### Experimental standalone startup arguments

Standalone Linux x86-64 and macOS ARM64/Intel executable paths support
`use std.args;` with native or LLVM code emission. Windows x64 supports it
in standalone native builds only, using the existing UTF-16 command-line to
UTF-8 conversion.
`args::count()` includes argument 0, and `args::get(i)` returns an immutable
process-lifetime `str` or null for a negative or out-of-range index. An empty
argument is a non-null empty string. The executable supplies the arguments:
no startup address, heap pointer, cast or unsafe block is necessary, and
ordinary helpers may call this API. Argument bytes are borrowed as supplied
by startup, without copying or assuming UTF-8, and this is not an environment
API. It is not available in hosted C ABI objects. The raw
`main(hp, sp)` ABI is unchanged and confers no safe address-conversion right.

For byte-oriented code, pass `argv_view(i)` directly to an ordinary safe
function parameter declared `scoped readonly u8[]`. For optional arguments, check
the ordinal first:

```zincar
use std.args;
use std.io;

fn echo(input: scoped readonly u8[]) i64 {
    return io::write_all(io::STDOUT, input);
}

fn main() i64 {
    if (args::count() <= 1) { return 0; }
    if (echo(argv_view(1)) < 0) { return 1; }
    return 0;
}
```

The view holds exactly the argument's bytes, not its NUL terminator. UTF-8
text is indexed by byte, not by character; no encoding is validated. A
present empty argument produces a zero-length view, whereas a negative or
missing ordinal traps. The compiler computes length by scanning once, without
allocating a buffer or copying bytes. The view cannot escape, become writable,
or be converted to an address. `args::get()` keeps its existing nullable
string behavior.
