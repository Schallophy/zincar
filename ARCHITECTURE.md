# Architecture contract

> The only purpose of this file: turn "we will deal with it later" into "it cannot happen now".
>
> Documents go stale, so every rule here corresponds to an executable check (see §5).
> If the check fails, it does not merge.

---

## 0. The only goal

Not "good performance", not "pretty code", but:

> **Every layer's replacement cost has a clear upper bound.**

Performance can be optimised and features can be added, but if some layer becomes "too scary to touch" one day, the project is dead.
So the criterion for every design decision is: **does this line make something easier to replace, or harder?**

---

## 1. The dynamics of accumulation

First make clear how "permanent accumulation" happens, or the principles are empty words. There are only three mechanisms:

| Mechanism | How it happens | Symptom | Cure |
|---|---|---|---|
| **implicit coupling** | A uses B's internal data structures instead of B's interface | change B's internals and A stops compiling | boundaries pass data, never structures |
| **interface privatisation** | with a single implementation, the interface slowly grows into that implementation's shape | when you want a second implementation, the interface is all bespoke fields | **the two-implementation law** |
| **tests bound to the implementation** | tests import internal functions and assert internal state | rewriting the implementation means rewriting the tests → nobody dares rewrite | tests only use the CLI |

The point is that these three **compound**. One occurrence at line 100 costs a hundred times more at line 50000.
So they must be structurally blocked **the first time they appear**, not cleaned up during a refactor.

---

## 2. Six mechanisms

### Narrow Waist

> Only very few places in the system are allowed to "have to stay stable"; everything else is replaceable. The narrower the waist, the more can be replaced.

zincar has exactly three waists:

| Waist | Location | Who depends on it | What happens when it changes |
|---|---|---|---|
| **IR** | frontend → backend | frontend, every backend, every optimisation | every backend is rewritten (so only one IR is allowed) |
| **C ABI** | artifact ↔ outside world | all user code in the ecosystem | the ecosystem is void (so it never changes) |
| **syscall wrapper** | runtime ↔ kernel | the whole user space | add one per platform, leave the layers above alone |

**This number must be 3, not 30.**
Every extra waist is one more place that "must not be touched", one less area that can be replaced.

**`limits` is not a fourth waist, it is data.** `layers.toml` has a `limits` layer
and archcheck reviews it; the reasoning is written out here so the next person does not think "the waist got thicker again".

The test is the definition of a waist itself: **changing it forces others to rewrite**. Compare the three waists — change IR and every backend
is rewritten; change the C ABI and the ecosystem is void; change the syscall wrapper and the whole user space follows. All are "N places
must change together".

`limits` is the opposite: change one place and every layer follows automatically. Changing `STACK_BYTES` from 32 MiB to 256 MiB
touches one line of `limits.zcr`, and both backends and five CLI entries take effect at once, **with no second place to change**.
`capcheck.zcr` guards exactly this — it structurally forbids any file from copying a capacity again.

So it does not add "must not be touched" area: it is the tool that **eliminates** "must not be touched". A waist is an interface,
`limits` is a table of constants; a waist needs negotiation on both sides, a table changes in one place.

Conversely: wherever you think "I want this to support X and Y", ask first — is this a waist or a plugin?
If a plugin, make it table-driven / multi-implementation; if a waist, admit it, write it into this file, and never move it lightly.
If data, put it in `limits/` or `spec/` so the dependency direction is checkable, but do not count it as a waist.

**The syscall waist is a closed set, not an open list.** The language only recognises `read / write / open /
close / exit` — five names; `sys_open` takes only two arguments, so there is no `O_CREAT`.
"One more name" is not convenience; it is one more path for a program to change the host directly, bypassing the compiler. The admission rules for
adding names are in `spec/v0.md §3.11`, and `tests/syscalls.zcr` keeps the spec and the five tables from diverging.

### Two-Implementation Law

> **Any boundary with only one implementation is not a boundary.**

The reason is hard: you cannot prove an interface is "enough" until a second implementation tries to use it.
An interface with a single implementation always privatises, because nobody objects.

> **Scope update (2026-12)**: the "daily maintenance" part of the two-implementation law is frozen. The Python side
> (`cc/` + `asm0/`) only builds `seed/` and **no longer syncs with `compiler/`**. The table below is the pre-freeze
> historical comparison table: it proves the interfaces were once enough, but **it is no longer the acceptance criterion for current zincar**.
>
> The second implementation after the freeze is: **the old `zincar1` binary**, **the frozen `ir/interp.py`**,
> **golden expected output**. zincar may diverge from Python; new optimisations change zincar only. See the Trust Anchor's
> update below.

Landing table (pre-freeze):

| Boundary | Implementation A | Implementation B | What it proves |
|---|---|---|---|
| IR semantics | `ir/interp` interpreter | assembly generation in `cc/back/*` | IR semantics are neutral |
| IR text | `ir/model.py` | `compiler/ir.zcr` (written in zincar) | the text format is unambiguous: agree + reject alike |
| diagnostic coordinates | the line mapping in `cc/front/loader.py` | `compiler/diag.zcr` (shared by four layers) | after include expansion, errors must point back to the original file and line |
| diagnostic bytes | `fail()` in `cc/main.py` | each layer's own `*_fail` in `zincar` | position + layer prefix + wording byte-identical (`cmp`, not grep keywords) — see `spec/v0.md §7` |
| lexing | `cc/front/lexer.py` | `compiler/lexer.zcr` (written in zincar) | token dumps byte-identical: agree + reject alike |
| parsing | `cc/front/parser.py` | `compiler/parser.zcr` (written in zincar) | AST dumps byte-identical: agree + reject alike |
| lowering | `cc/front/codegen.py` | `compiler/codegen.zcr` (written in zincar) | IR text byte-identical: agree + reject alike |
| constant evaluation | `ir/interp.apply_binop` (Python) | zincar's own `+ - * / % >>` | compile time and runtime use **the same integer semantics**: `0-7/2` is -3 on both sides |
| backend | `cc/back/x86_64.py` | `compiler/backend.zcr` (written in zincar) | assembly text byte-identical: agree + reject alike |
| loading | `cc/front/loader.py` | `compiler/loader.zcr` (written in zincar) | expanded text byte-identical: agree + reject alike |
| driver | `cc/main.py` | `compiler/main.zcr` (written in zincar) | both the artifact and `--emit=ir` are byte-identical |
| syscall allowlist | `SYS_NAMES` in `ir/model.py` + the implementation table in `ir/interp.py` | `sys_ok` in `compiler/ir.zcr` | closed set: anything outside the five names is rejected alike, with byte-identical diagnostics (`tests/syscalls.zcr`) |
| syscall numbers | `SYS_NUM` in `cc/back/x86_64.py` | `sys_num` in `compiler/backend.zcr` | one table for name→number on both sides; a new platform changes only these two, the layers above stay put |
| assembler | `asm0/zincaras.py` (Python) | `compiler/as.zcr` (written in zincar) | the same `.cas` gives a byte-identical ELF; the bootstrap chain no longer depends on Python |
| output format | ELF | Mach-O / PE via the target port | the output layer is replaceable |

**The IR interpreter is the cheapest second implementation, and it is itself a debugger.**
For the same IR: interpreter right, assembly backend wrong → the bug is in the backend. Without it you can only guess with printf.

It has already caught three real divergences, and none of them was "someone wrote it wrong" — each was **the spec not being clear**:

| Divergence | Backend behaviour | Interpreter behaviour | Conclusion |
|---|---|---|---|
| function falls off the end | append `mov rax,0; ret` | report "reached the end without ret" | spec changed: every function must end with `ret`/`jmp`, checked while parsing |
| `alloca` in a loop | the frame is decremented once, the same address is reused | sp is decremented every time, eating the stack until it crashes | spec changed: the same `alloca` site returns the same address within one call |
| is a function without `ret` legal | legal (with fallback) | illegal | see the first row |

That is the real payoff of the two-implementation law: **it does not stop you making mistakes, it forces you to write the vague parts down.**

### CLI-Only Contract Tests

> No file under `tests/` **may import a project module**; it may only exec binaries or run command lines.

Consequence: when any layer is rewritten, not one line of the test suite changes.
That is the only source of the feeling "rewriting is safe" — feelings need structure, not courage.

### Automated Dependency Direction

`layers.toml` declares the allowed dependencies, and `tools/archcheck.zcr` runs before commit.

Human discipline is not a constraint; CI is. The point of this mechanism is to **abolish dependencies of the form "I remembered this was not allowed"**.

There is a second layer to the same idea: **numbers may only flow one way too**. Every capacity limit lives in
`compiler/limits.zcr`; layers read it and never write a second copy; `tools/capcheck.zcr` checks on every regression
"did anyone copy it again into an `alloc()` or a comparison". The criterion is structural (the N in `alloc(N)`
is > 512, the N of a comparison bound is ≥ 4096); it does not look at semantics and does not trust comments.

The tool self-checks too: ten samples pin both sides of the criterion (what must be reported is reported, what must not be reported is not).
Otherwise a checker that always returns 0 becomes a new trust problem — worse than no check,
because it makes people think someone is watching.

### Deletion Test

At the end of every stage ask:

> **"If I delete this layer now, what is left of the system?"**

- delete `asm0` → IR and the frontend are left → **asm is a real boundary** ✅
- delete IR → frontend and backend connect directly → **IR is only decoration** ❌

Still alive after deletion = a real boundary; dead after deletion = this is the core, move it with extra care.

### Trust Anchor

> The native source bootstrap is now an independent four-host cold
> verification path. Its trusted boundary is the annotated byte root,
> declared host loader and OS execution/signing policy, not a historical
> production compiler. See [bootstrap and source provenance](spec/bootstrap.md).
> The historical trust model below remains relevant to the legacy installer
> and its independent tests during migration.

> **The bootstrap chain does not create trust, it only passes it on.** Every link only guarantees "faithful translation", not "translated correctly". So one link must be off the chain.

The ground is `cc/` + `asm0/` + `seed/`: a reference implementation run directly by host Python,
plus the one **frozen snapshot** it needs to compile. They do not go through bootstrap; they are the only place in the chain that can say
"start here". Delete them and the system still runs, but loses the ability to **reset** — after contamination there is
nowhere to fall back to.

The existence of `seed/` lets this ground **be frozen**. Without it, `cc/` would always have to compile the latest syntax of `compiler/`
— every new language feature would need a second implementation on the Python side, a permanent second
compiler. With it, `cc/` only needs to compile this snapshot, and new syntax is understood by "the compiler built by the previous zincar".
**The Python side retreats from "the other half that must stay in sync" to "the snapshot used for offline reset".**

> **Frozen from 2026-12**: `cc/` + `asm0/` only build `seed/` and are no longer maintained to compile the current
> `compiler/`. This is deliberate: new syntax and new backends go only through zincar's syntax ladder and are never fed back into Python.
>
> The cost must be stated: **"rebuild from the root" can now only reset to `seed/`, not to the current
> zincar.** If the current zincar's codegen/backend has a bug, the bootstrap chain copies it along,
> and three identical hashes will not raise an alarm. After the freeze at least one independent referee must remain:
>
> - **the old `zincar1` binary**: for the same input, stdout/exit codes from old and new compiler artifacts must agree;
> - **the frozen `ir/interp.py`**: for the same IR, interpreter and machine code behave alike;
> - **golden expected output**: `.ir`/`.cas`/artifact hashes for fixed inputs, updated explicitly when behaviour changes;
> - **periodic rebaseline**: copy the stable `compiler/*.zcr` into `seed/` so `cc/` regains
>   a newer reference point.
>
> **Do not** use "the Python and zincar versions are byte-identical" as a current acceptance condition any more. It is a pre-freeze
> historical referee and now holds only for `seed/` and the frozen snapshot.

The cost is two disciplines (details in [`seed/README.md`](seed/README.md) and
[`spec/bootstrap.md`](spec/bootstrap.md)): new syntax goes up the syntax ladder (implement it in old syntax
first, bootstrap one generation, then rewrite with the new syntax); the snapshot is rebaselined regularly. `seed/` must **implement**
the current language but need not **use** the new syntax — the two can diverge incrementally per file and per construct.
`tests/seed.zcr` guards exactly this — it checks "cc/ can still build seed/" and "tools built from seed
can still build compiler/", the latter being non-trivial only when snapshot and current version diverge; plus artifact comparison between seed1 and zincar1,
which catches behaviour drift between the two transcriptions.

Two actions must be kept apart; their cost and credibility differ by an order of magnitude:

| Action | Built with | Time | What it can fix |
|---|---|---|---|
| **recompile from source** | the existing `zincar1` | ~0.03 s | ordinary logic bugs (frontend, backend, libraries) |
| **rebuild from the root** | `cc/` builds `seed/` (after the freeze it can only reset to the snapshot, not build current zincar) | ~0.6 s | all of the above + bugs in the lowering layer itself + binary contamination, but only up to the snapshot state |

(The times are local magnitudes, they change with the implementation; do not treat them as assertions.)

Disposition table:

| Where the problem is | From source | From the root | Why |
|---|---|---|---|
| ordinary logic (lexing, parsing, backend, libraries) | ✅ enough | ✅ | the compiler is only a translator; the bug is not in the translation |
| **bugs in the lowering layer / backend itself** | ⚠️ dangerous | ✅ required | compiling fixed codegen with buggy codegen compiles those expressions wrong anyway, and the artifact is broken without your knowledge |
| binary of unknown origin / contaminated | ❌ useless | ✅ the only answer | see below |
| the spec has a hole, both implementations are wrong together | ❌ | ❌ | recompiling ten thousand times is the same |

**Identical hashes ≠ clean.** This is the most easily forgotten point, so it gets its own paragraph.

`driver.zcr` checks `sha256(zincar1) == sha256(zincar2) == sha256(zincar3)`. It proves **determinism** (same input, same output), not **correctness**, and not that the **origin is clean**.

A minimal form was measured: insert code into `codegen.zcr` that "when the input path is `main.zcr`, put one extra string in the data section". It is not a vulnerability, it is a self-replicating structure:

| Generation | Built by | Contains the injection itself | Next generation |
|---|---|---|---|
| `bd1` | `cc/` | no | injects (the logic is already in the binary) |
| `bd2` | `bd1` | yes | injects |
| `bd3` | `bd2` | yes | same hash as `bd2` |

Then **delete that block completely** from the source (`grep` is 0) and build the same clean source again:

| Built by | Injection in the artifact |
|---|---|
| contaminated `bd2` | **yes** |
| `cc/` | no |

Conclusion: **"the source is clean" does not mean "recompiling gives a clean binary"; a stable hash only means it stops changing from the second generation on.** Only going off-chain clears it. This is the local form of Thompson's "Reflections on Trusting Trust", not a theoretical exercise.

The same boundary limits the Two-Implementation Law as well: two implementations can find **divergence**, not **errors in the consensus**. If the Python and zincar versions give the same wrong answer for the same input, every comparison is green. The injection above was caught by `driver.zcr` only because it activated on the zincar side alone (`bd1 ≠ bd2`); adding it on both sides would be all green.

So trust is layered; the lower you go the cheaper and weaker it gets, and all three layers are needed:

```
hand-calculated expected values / IR interpreter   the only thing that finds "both implementations wrong together"
       ↑
old zincar1 / golden / pre-freeze two implementations   can find divergence
       ↑
three identical hashes (bootstrap chain)   can only find "instability"
```

**Operational discipline (2026-12 freeze version)**: for any change to `compiler/codegen.zcr`,
`compiler/backend.zcr`, or the libraries they include:

1. first keep the previous generation `zincar1` as an A/B reference;
2. stdout/exit codes the new compiler produces for the same input must match the old compiler and `ir/interp.py`;
3. golden/assembly/artifact hash changes must be intentional; read the diff;
4. still run the three-generation hash, but it only proves determinism, **not that this change is right**.

If you suspect a bug in the lowering layer/backend itself, the Python side after the freeze can no longer build current zincar:
you can only reset from `seed/` (or the most recent rebaselined snapshot) and rebuild with the reference implementation.
**You cannot just self-compile with the `zincar1` in hand, and you cannot treat "hashes converged" as clean.**

---

## 3. Anti-pattern list: debt that looks like architecture

| Anti-pattern | Why it is debt |
|---|---|
| one interface, one implementation, and no plan for a second | the interface grows into the implementation's shape: no abstraction, plus an extra call layer |
| a "universal IR" serving every optimisation at once | it becomes a god object nobody dares touch, and eventually people route around it |
| more layers = more "architecture" | every layer is translation loss + debugging pain. **Narrow waist, few layers** is right |
| permanent backward compatibility | compatibility layers pile up. Go 1's compatibility promise is exactly this cost |
| constraining dependencies with documents | documents go stale. Only checkers do not |
| abstraction ahead of the second use case | single-use abstraction is necessarily wrong, because you do not yet know where the axis of change is |

---

## 4. Editions instead of permanent compatibility

The language will change. Two ways to cope:

| Strategy | Consequence |
|---|---|
| stay compatible with old syntax forever | every feature adds baggage, and after 20 years half the compiler is fossils |
| **edition** | guarantee compatibility within an edition, migrate across editions with tooling |

zincar uses editions: `zincar 2027` / `zincar 2030`.
Code within an edition always compiles; to change edition, run `zincar migrate`.
**That way you always have the right to delete old syntax** — the only way to stop "language debt" compounding.

---

## 5. Pre-commit checks

```sh
./bin/zincar run --native tools/archcheck.zcr --raw -- layers.toml $(find cc ir limits asm0 tests -name '*.py')  # Automated Dependency Direction
./bin/zincar test             # contract tests (pre-freeze two-implementation items are handled as history/seed items)
```

No pass, no merge, no exceptions.

The Trust Anchor check comes in two forms:

- **after the freeze (current)**: build the current `compiler/` with the previous generation `zincar1`, then compare behaviour
  against the old compiler/IR interpreter for the same input; finally run the three-generation hash. The hash only verifies determinism and cannot be a merge criterion on its own.
- **reset / suspected contamination**: build `seed/` with `cc/` to get `seed1`/`seed-as`, then rebuild from them;
  this chain can only return to the frozen snapshot and **cannot build current zincar**.

**After manually fixing a bug in the lowering layer or backend you cannot just run the "current zincar1 self-compiles" round** — that copies the bug
onward. You must keep the old compiler or IR interpreter as an independent referee; if you suspect codegen itself,
reset from `seed/` (or the most recent rebaseline).

This discipline cannot be automated into a hook (the tool does not know what you changed), so it rests on the §0 standard: a repository where "after a fix you dare not rebuild" is already dead.

---

## 6. Architecture skeleton (target shape)

```
zincar/            repository root (the compiler sources are in compiler/)
  spec/          language spec — the only source of truth; everything else is its implementation
  ir/            IR definition + printer + interpreter (reference implementation)
  cc/            frozen seed compiler: only builds seed/, no longer follows compiler/
    front/       lex → parse → AST → lower to IR
    back/        IR → .cas (can be several, each backend independent)
  asm0/          frozen Python assembler: only used for seed/
  seed/          frozen bootstrap snapshot: Python only builds here (seed freeze / frozen 2026-12)
  compiler/          the self-hosted implementation (limits.zcr is the only source of all capacity limits)
  bin/           build entry (30 lines of shell: start processes, connect pipes, rename — not part of the compiler)
  tests/        contract tests (CLI only)
  bench/        performance baselines (record numbers, prevent unconscious regression)
  tools/        archcheck etc.
```

`spec/` sits at the top because: **it belongs to no layer, it is the referee for every layer**.
When code and spec conflict, change the code, not the spec — unless an edition change is explicitly recorded.

---

## 7. Portability: four steps

**The order cannot be reversed.** Each step assumes the previous one holds; skipping a step means "on the new platform you cannot tell whether the environment or the code is broken".

| Milestone | Goal | Criterion | Status |
|---|---|---|---|
| **Host compatibility** | the same scripts do not fail on Linux / macOS because of host commands | no GNU-only commands in scripts; hashing and clocks go only through the two wrappers in `tools/` | ✅ |
| **Test skip grading** | cases the platform cannot do are explicitly skipped and counted | print `N pass, M skip`; M has an expected value, and when M changes someone must explain it | ⬜ |
| **Target abstraction** | the target becomes an explicit input, not "whichever machine the compiler happens to run on" | `--target` parsed in two places, rejected alike with the same diagnostics; default artifacts byte-identical; eight-dimension table (`spec/platform.md`) | ✅ |
| **Target port (Mach-O)** | the same source produces an executable for that platform | Mach-O x86-64 first (reusing instruction encoding), then aarch64 | Mach-O x86-64 ✅ (structure + real execution on macOS 27); aarch64 both backends + `compiler/as.zcr` AArch64 encoder ✅ (dynamic Mach-O) |
| **Target bootstrap** | walk the three-generation hash on the target platform | target-local `sha256(zincar1) = sha256(zincar2) = sha256(zincar3)` | macos-x86_64 ✅ (`97c15504…`); macos-aarch64 ✅ (`670eb727…`, all zincar tools after cold start) |

### Why host compatibility comes first

When host commands are not portable, the tests on the mac are not "red", they "never finish": `sha256sum` does not exist,
and `set -e` carries driver.zcr away from the three-generation bootstrap section; `sed -i`'s two syntaxes break case construction;
`date +%s%N` prints `%N` literally on BSD, and arithmetic expansion is a syntax error. All of that looks
like "the code is broken", but the environment is broken — the worst kind of red.

Three categories cleaned up this round:

| Dependency | Problem | Now |
|---|---|---|
| `sha256sum` | macOS only has `shasum` / `openssl` | `tools/sha256.zcr`, the Zincar implementation (formerly three host fallbacks), exit 2 if none exists (never prints an empty string) |
| `date +%s%N` | BSD does not know `%N` | `zincar run tools/now_ms.zcr` (UTC epoch milliseconds) |
| `sed -i` | GNU makes the suffix optional, BSD requires an argument | temp file + `mv` (POSIX) |

From the repository root, using an installed toolchain:

```sh
./bin/zincar run tools/now_ms.zcr
```

No arguments are required. The output is one signed decimal number followed
by LF: wall-clock time in whole milliseconds since 1970-01-01 UTC, rounded
down. Like the old host-clock helper it can move backward; use the monotonic
clock for elapsed time. This is a developer utility, not part of bootstrap.
To verify the script via the installed launcher, run
`python3 -I -B tests/now_ms.py`.

`stat -c %Y || stat -f %m` was already written both ways; no change needed.

### Why test skip grading must "count"

Skipping without counting is a hole in the test net. **A hole is more dangerous than red**: someone fixes red, nobody sees a hole.
So the acceptance criterion for test skip grading is not "the mac is green" but "the mac printed `N pass, M skip`, and M matches
the platform's capabilities". On the day M goes from 37 to 45, someone must be able to say what the extra ones are.

Two kinds of "cannot run" must also be distinguished:

| Reason | Example | Handling |
|---|---|---|
| artifact format mismatch | a Linux ELF cannot execute on macOS | skip, count |
| missing platform capability | certain mmap behaviour, page-size assumptions | skip, count, and state the reason |

### Why Mach-O x86-64 before aarch64

The current x86-64 emitters (`cc/back/x86_64.py` 456 lines, `compiler/backend.zcr` 686 lines)
can be reused as a whole; only three things change:

1. **object file packaging**: ELF header + program headers → Mach-O header + `LC_SEGMENT_64` (`__TEXT`
   and `__LINKEDIT`) + `LC_UNIXTHREAD` + `LC_CODE_SIGNATURE`;
2. **syscall convention**: numbers plus `0x2000000`; `open` is 5, `mmap` is 0xC5, `exit` is 1;
3. **entry**: the kernel no longer jumps to file offset 0x78 but reads `rip` (**absolute** address)
   from the `LC_UNIXTHREAD` thread state. `LC_MAIN` cannot be used: it unconditionally requires dyld,
   and this file has no `LC_LOAD_DYLINKER`, so `LOAD_FAILURE → EBADEXEC → SIGKILL`;
4. **signature**: compute the ad-hoc signature yourself (SuperBlob + SHA-256 CodeDirectory + page hashes),
   all big-endian.

aarch64 would need a whole new instruction encoding table, i.e. rewriting the emitter; doing it first would change
"target format" and "instruction set" at the same time, and when something breaks you cannot tell which. Same for the assembler: in `compiler/as.zcr`
's 1286 lines, Mach-O only needs the file header and section table — a few dozen lines — while aarch64 needs the whole encoding table.

There is one more hard constraint: calling `codesign` inside the bootstrap chain would stop it being bootstrap.

The previous version here said "macOS forces ad-hoc signing on arm64 but not on x86-64", and signing was
left out accordingly. **Real Apple Silicon disproved it**: `./fib.macho` got `Killed: 9` outright,
without running a single instruction. The kernel's test is

```c
if (!got_code_signatures && cs_process_global_enforcement()) {
	ret = LOAD_FAILURE;
}
```

It looks at the **machine**, not the **artifact architecture** — an x86-64 artifact translated by Rosetta must be signed too.
So SHA-256 is hand-written in `compiler/as.zcr` (`sha256` / `sha_block` / `sha_sched`,
about 200 lines), computed on both sides, and the referee compares it against hashlib independently.

The signature item also produced a lesson worth writing down: in the round function `e` should update to `d + T1`
(FIPS 180-4), and I wrote `e + T1`. It does not error and does not crash, it just makes the digest completely wrong — and
**the zincar side and the Python reference implementation I compared against computed the same wrong value**, because both sides copied
the same wrong line. "Byte-identical on both sides" fails completely as a ruler here; only comparing against hashlib's standard
vectors exposes it. What two-sided comparison proves is "the implementations agree", not "the implementation is right".

### The two things the Mach-O target port hit on landing

The packaging itself only touched a few dozen lines as expected, but changing the base address (`0x400000` → `0x100000000`) exposed
two implementations that **happened to work at the old base address**:

| Problem | Why the old base address did not expose it | Fix |
|---|---|---|
| `imm32` packs rel32 directly with `struct.pack('<i')` | the first pass has an empty symbol table, so `call main`'s fake displacement is `0 - (ip+5)` = -4194429, which happens to fit in int32 | truncate to 32 bits by two's complement — rel32 is defined modulo 2³² anyway |
| `mov reg, imm` chooses its encoding by **immediate size** | every label fits in int32, so both passes happen to take the same path | symbol references always use the 64-bit encoding (`movabs`); only literals choose by size |

The second is a real bug: instruction length depends on the label value, which directly violates the premise of two-pass assembly. In the first pass
`mov rax, .msg` has `.msg` undefined and treats it as 0 → 7 bytes; in the second pass the symbol table is complete and
`.msg = 0x100000000+…` exceeds int32 → 10 bytes. Section length is unstable, and the assembler reports its own error.

Fixing it changed the bytes of the default ELF artifact (symbol references go from 7 bytes to 10), so the three-generation bootstrap hashes
were recomputed — both implementations changed together, so the 21 links are still all green. This is "the baseline follows the correct
implementation", not a regression.

### The Mach-O target port's acceptance boundary

What `tests/macho.zcr` pins is the **structure** (lief field by field) and **byte-identical output on both sides**;
it **cannot execute artifacts** — the Linux kernel does not recognise Mach-O. So green at this level only says the packaging is not
written wrongly, not that "it runs on the mac". The last mile has been verified on macOS 27 / Apple Silicon
(Rosetta): hello/fib/sum print correct stdout and exit codes, and zincar1 → zincar2 →
zincar3 hashes converge. The three new hard constraints (`__PAGEZERO`, `codeLimit` page alignment, 4 KiB
left at the top of the stack) are recorded in [`spec/platform.md §4`](spec/platform.md) and
[`MAC.md`](MAC.md).

`lief` is an optional dependency: without it, skip and count, not red — a hole is more dangerous than red.

### Target bootstrap is the finish line

The target port only proves "it can produce programs for that platform". Target bootstrap requires walking `zincar1 → zincar2 →
zincar3` locally on the target platform with identical hashes — only that shows the toolchain is self-consistent there, rather than
"cross-compilation happened to work".
