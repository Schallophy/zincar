# Nova alignment experiment: Text as a value

This is a design proposal and a single-threaded executable **C model**, not a
Zincar compiler feature or standard-library API. It leaves the existing
[owned Text contract](../../spec/owned-text.md), C-style `str`, and C ABI unchanged.
At the baseline, `let b = a` for a Text owner is rejected ("Text may only be
named directly by text operations"), and an ordinary `value: Text` parameter
is rejected ("Unknown type Text"). Checked append, direct return, checked
propagation and consuming match already work for the existing owner.

## Candidate language contract

- **Ordinary assignment makes an independent value**, not a shared mutable
  object. In the sketch below, both bindings begin with the same valid UTF-8
  bytes. Changing either binding does not change the other. The implementation
  can share the bytes, or transfer an obsolete owner if it can prove the
  transfer unobservable. Do not expose pointer identity as Text equality.
- **An ordinary Text parameter is read-only within the callee**. Calls that
  merely inspect text need neither allocate nor copy its payload. Lowering
  may use a nonescaping read loan when the caller's value stays alive; a
  callee that returns a parameter or creates an independent writable copy
  must ensure the surviving value owns its storage. Function returns and
  assignment have the same semantics with optimization disabled. A loan
  is not a returnable raw view.
- **Changing another binding remains explicit and exclusive.** Working on an
  ordinary local value is not mutation of any prior source binding. A
  future `mut Text` parameter is a call-duration permission, not a shareable
  handle (no storing, returning or capturing it). Do not accept overlapping
  accesses in the initial integration. A call mixing a mutable argument and
  a read of that same owner needs a separately specified pre-mutation
  snapshot rule; do not emulate it by weakening overlap checks.
- **The value always contains valid UTF-8.** Length counts bytes and NUL is
  ordinary data. Validate each new byte segment, including overlong forms,
  surrogates, out-of-range scalars and truncated sequences. Append validates
  before checking the post-append length ceiling, matching the existing
  Text append order. Then check limits and arithmetic before allocation.
  Failure means no observable change to either value, including previously
  captured values. Empty append succeeds without allocation. An explicit
  `text(limit)`-style ceiling cannot be rounded upward for spare capacity.
  Prototype status codes mirror the numeric conventions of current Text;
  client-facing spelling or result-type promotion is deferred.
- **Assignment is not fallible allocation.** The modeled assignment only
  retains a reference; it does not call the allocator. The model uses a
  checked `size_t` reference count; every counted reference must have its
  own live owner or compiler temporary. The overflow assertion is an
  invariant check, not a recoverable append result or wraparound. A real
  implementation must establish the corresponding bound for each target
  before choosing the count width. A **write** that needs a new allocation
  can fail and must leave both payloads unchanged.
- **Automatic release, not user-facing retain/release**: drop storage when
  the final owning handle ends. Compiler insertion must cover assignment
  replacement (retain incoming before release on possible alias), return
  transfer, ordinary exits, and early error/loop exits. Existing scoped
  byte views remain the precise, zero-copy mode; they cannot escape or
  cross mutation of the issuing binding. Longer lived owning snapshots,
  general aggregates/collections, cross-thread access and arbitrary
  user destructors are not part of this experiment.

Illustrative source target, not accepted syntax today:

```text
let a = text_from("\xe7\x8c\xab")?
var b = a
append(mut b, "!")?
# a == "\xe7\x8c\xab"; b == "\xe7\x8c\xab!"
```

## Compare two representations

Both candidates use allocated contiguous byte storage with managed lifetime
and no allocation for empty values.

| Action | Immutable backing | Uniqueness check + copy on write |
|---|---|---|
| Copy a binding | Retain backing; no payload copy | Same |
| Short-lived read | Borrow a view for the call | Same |
| Append, unique with capacity | New buffer, copy old and new bytes | Append in place |
| Append, shared | New buffer, copy old and new bytes | Detach before writing |
| Growth | Allocate exact new length | Geometric slack capped by the owner's limit |

The C prototype models the ownership operations explicitly. It cannot enforce
Zincar's static no-escape rules or prove cleanup lowering. Its deterministic
growth path allocates and copies rather than using realloc; no count is an
estimate of allocator-internal movement. Its policy choice favors COW as a
candidate for append-heavy workloads, **not** as a frozen layout. Immutable
backing plus a separate builder could be a better fit for many workloads;
compare that in compiler-integrated measurements, especially for tiny text.

## Reproduce

Run from this directory with a C11 compiler on a POSIX host:

```sh
cc -std=c11 -O2 -Wall -Wextra -Werror -pedantic model.c -o /tmp/nova-text-model
/tmp/nova-text-model
/tmp/nova-text-model --bench
```

Tests cover empty text, embedded NUL, rejecting malformed UTF-8, exact limit,
no-copy retains and read calls, allocation failure before detach, transfer,
release order, and observable independence after mutation. Live storage
allocation/free counters must balance under both policies. On this sandbox,
ASan and UBSan can run with `ASAN_OPTIONS=detect_leaks=0`; LeakSanitizer cannot
run under the environment's tracing restriction.

Benchmark: one warmup, seven measured rounds, alternating candidate order,
median of each candidate. Each operation constructs one Text with 4 UTF-8
fragments (12 B), or 32 ASCII fragments (32 KiB). The snapshot case also
retains the 32 KiB value, appends one byte and reads from both values.
The measurements include validation, construction and cleanup. Retained
snapshots are checked for size; checksums from both policies must match.
Copied bytes are the previously existing prefix, excluding the appended
segment both candidates copy. These are policy-local metrics on one host.

One Linux x86-64 sample (GCC 14.2, `-O2`):

| Workload | Immutable → COW time/op | Allocations/op | Existing bytes recopied/op |
|---|---:|---:|---:|
| Tiny UTF-8 | 75.5 → 44.2 ns | 4 → 1 | 18 → 0 |
| Medium | 30.0 → 20.4 µs | 32 → 6 | 507,904 → 31,744 |
| Medium + snapshot | 30.2 → 22.3 µs | 33 → 7 | 540,672 → 64,512 |

The retain and borrowed-read tests run independently of append: retain
increments only the retain counter (no allocation or copy); the borrowed
read increments none of these counters. This does not measure native
Zincar or prove that its compiler would elide a retain.

## Next compiler-integration gate

Add an experimental switch or equivalent narrow build so programs can
exercise actual assignment, ordinary read-only parameters and return
transfer without removing today's `Text` restrictions on unimplemented paths.
Use argv join, the streaming UTF-8 filter, and a synthetic JSONL workload to
verify byte-exact behavior with no user-facing lifetime or raw pointer
management. Measure assignment/readonly calls and first shared mutation
separately from construction, count allocations and copied bytes, and pair
compiler and runtime measurements on the same host. Do not claim safety
from this model alone: add native and IR negative tests for escaping
views/borrows, plus cleanup tests for `?`, match and early exits. Widen to
`List<T>` or snapshots only once these semantics hold in the compiler, on
all supported platforms.
