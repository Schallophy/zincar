# Native stack accounting

`./bin/zincar stack-report program.zcr [--target=T] [--no-opt] [--safe] [--stack=NMiB|compiler|auto]`
prints native stack information without creating an executable. The Windows
equivalent is `bin\zincar.cmd stack-report program.zcr --stack 48MiB`. The low-level
compiler accepts `--stack-report`, including with `--no-inline` or
`--no-regalloc` for analysis of the actual alternative layouts. Optimization is
enabled by default; `--no-opt` selects the unoptimized layout (`--opt` remains
accepted).

Ordinary native builds still reserve 32 MiB. The compiler profile is still
320 MiB. Selecting a reserve does not silently change it or implicitly enable runtime checks. The explicit stack option triggers a
static check; the default invocation does not add a layout pass or change the
resulting executable. This feature is not supported for LLVM, IR output, the
historical reference tools, or arbitrary hand-written assembly.

## What the compiler measures

After native optimization and register allocation, the backend makes a
suppressed-output pass through the same machine emitter. It records each
function's final fixed reservation (saves, spills, local buffers, ABI padding),
additional known scratch and each actual direct call's caller depth. The x86-64
cost includes the return word; AArch64 accounts for the link in the prologue
save, not twice. SysV stack arguments, Win64 shadow space plus stack arguments,
AArch64 stack arguments, startup headroom and selected generated syscall
scratch are charged at the point where the emitter lays them out.

For the reachable acyclic part of the direct call graph, the structural upper
bound is the maximum of (a) the local peak and (b) each outgoing caller depth
plus the callee's peak. Two alternatives are not added together. Final machine
calls define the edges; an optimized-out call no longer has an edge. This
maximum can overestimate actual execution because it does not try to prove
that branch predicates are feasible for a particular input.

Reachable cycles are marked unknown, even if a particular execution would
return. Unresolved calls and unmodeled runtime boundaries are also unknown,
not zero. Windows accounts for known startup scratch and the generated
wrapper frames up to the Win32 transfer. The wrappers register these facts
from the same prologue emitters; deeper platform stack use remains opaque. As a result Windows may have a
numeric direct-graph bound and an unknown total bound. Kernel stack, signal
delivery, opaque foreign code and unwinding are outside the managed-frame
model; a numeric bound is not a runtime safety promise.

## Explicit budget check

A hard rejection requires a **proven lower bound**: entry allocation and the
assured straight-line direct-call prefix. The proof stops at branches, jumps,
returns, fault-capable operations or a call that may fail to return. It includes
known reservations before that boundary and does not assume a recursion limit
or a callee's opaque usage. In particular, an unconditional large entry frame
or an assured call to a large frame can be rejected even if the rest of the
graph is unknown. A structural upper bound that exceeds the limit is not, by
itself, proof of overflow.

When the proof exceeds an explicit reserve, the native compiler exits 1 and
writes a diagnostic of the following form to stderr, with **no CAS output**:

```
zincar1: explicit native stack budget 1048576 bytes is too small: the unconditional entry path requires at least N bytes
```

The driver leaves an existing output untouched. A build that is not rejected
may still exhaust its stack at runtime without a runtime guard. Unguarded POSIX overflow is unsupported;
do not treat an adjacent mapping or a lack of a fault as evidence of safety.

## Opt-in automatic reservation on POSIX

`./bin/zincar build program.zcr --stack=auto` (or `run` / `stack-report`)
selects a reserve only when the finalized native layout proves a finite
managed-stack upper bound. The compiler rounds that upper bound **up** to
whole MiB, using the supported 1–1024 MiB range. It charges the same startup
headroom, spills, ABI alignment, outgoing argument/return storage and
generated syscall scratch as the report. A bounded branch uses the maximum
of its possible paths; this is not the unconditional lower bound used to
reject a numeric reserve. No margin is guessed. `--stack-report` with
`--stack=auto` reports the selected size rather than emitting a program.

Recursion, unresolved native calls, unknown runtime boundaries and bounds
larger than the supported reserve are a compile-time refusal with a reason,
not a silent fallback. Win64 cannot currently prove its startup and exit
Win32 stack consumption, so its CLI reports `win32-boundary` for auto.
Ordinary builds still use 32 MiB; numeric and `compiler` reservations retain
their existing semantics on all targets. If a program is recursive, use
a numeric budget and consider `--stack-guard` for deterministic managed
refusal.

`--stack=auto --stack-guard` uses the same proof for eligible POSIX programs.
The already-documented 16 KiB inaccessible backstop is separate from the
selected usable reserve; it does not inflate the application budget. The
guard itself adds no native application frames. As with the static report,
signal delivery, foreign code, unwinding and other unmodeled stack use
are outside the proof.

## Optional runtime guard

Use `./bin/zincar build program.zcr --stack-guard --stack=2MiB` (or `run`).
On Windows use `bin\zincar.cmd build program.zcr --stack-guard --stack 2MiB`.
Without an explicit reserve the same 32 MiB application default applies.
This is opt-in and native-only; it does not change other executables, the
source bootstrap, or the meaning of the separate static report. It is not
a sandbox or general-purpose memory-safety feature.

For generated functions, the guard checks prospective stack addresses
against a per-process entry-thread floor before saving a return address or
register, subtracting a frame, or storing outgoing arguments. Call sites and
prologues use the same layout sizes as static accounting. The POSIX native
syscall helpers also check any generated user-space stack scratch before use.
The guard can deliberately reject recursion and a conditionally deep path
whose exact peak cannot be proven at compile time. It exits with status
**125** and `zincar: native stack limit exceeded` on stderr (when stderr is
available). If the guard cannot establish its bounds, the program instead
exits **126** with `zincar: cannot initialize native stack guard`.

On POSIX, startup creates a private mapping with the chosen stack reserve
and an additional 16 KiB protected lower region. The programmed check is
the enforcement mechanism; the inaccessible region is a secondary backstop.
Startup headroom and all managed frames consume the permitted reserve. There
are no stack writes in its failure code.

On Win64, PE reserve and 64 KiB initial commit are unchanged. Startup checks
the OS thread stack's allocation with [VirtualQuery][virtualquery] and leaves
its lowest 64 KiB to the platform; actual available generated stack is also
reduced by OS entry/startup use. The guard never enlarges the requested limit.
Probing still grows the Win64 stack page by page, but starts only after the
logical check. On failure, execution restores the saved startup stack
pointer before using Win32 I/O and process exit. The OS setup/exit routines
are outside the managed call domain. Win32-backed language primitives inside
generated code are rejected at compile time in guarded mode, including
printing and filesystem I/O. They remain supported in ordinary builds.
Extending guarded Windows to these calls needs a separately audited boundary
(e.g. execution on an isolated supervisor stack with explicit contracts for
callbacks and errors), not an assumed number of bytes inside Win32.

The managed domain is one generated native entry thread with direct,
resolved module calls. Unsupported opaque transfers fail compilation rather
than silently claiming coverage. Foreign-created threads, callbacks, signals,
unwinding, resource exhaustion and arbitrary raw-pointer writes are outside
the contract. Neither the guard pages nor an exit status promise protection
against unrelated memory faults.

[virtualquery]: https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-virtualquery

## Report version 1

The first line is `native-stack-report 1`. Remaining records are
space-separated, with sizes in bytes:

| Record | Meaning |
|---|---|
| `target T`, `optimized 0|1` | Native target and optimization switch |
| `reserve_bytes N`, `explicit_budget 0|1` | Reserve and whether a numeric/compiler budget was explicit |
| `reservation_policy auto` | Present only when a proven automatic reserve was requested and selected |
| `proven_minimum_bytes N` | Assured reservation from normal entry |
| `direct_graph_upper_bytes N|unknown` | Structural bound up to opaque boundaries, or unknown for a reachable cycle |
| `total_upper_bytes N|unknown` | Bound in the managed native model, unknown when a reached boundary or cycle is opaque |
| `unknown_reason REASON` | Repeatable: `recursion`, `unresolved-native-call`, or `win32-boundary` |
| `frame NAME FIXED LOCAL_PEAK` | Bytes relative to a function's machine entry; synthetic `<entry>` is the starting stack top |
| `call FROM TO DEPTH OPTIONAL` | Caller depth at the callee entry, including transfer; any separate upper-only alignment allowance |

Functions and call sites appear in deterministic native traversal order; only
nodes reachable in the structural direct graph are printed. Multiple call sites
to the same callee can have separate records, even when they have equal depth.
