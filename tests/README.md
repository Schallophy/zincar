# tests/ — contract tests

**No Python file in this directory may import a project module.**

The reason is in `ARCHITECTURE.md` §2 CLI-Only Contract Tests: if tests depend on internal functions, every layer rewrite means rewriting the tests. The result is that nobody dares rewrite.

## Running the tests

```sh
./bin/zincar test              # full strict run (parallel by default, 2x cores, at most 12 lanes)
./bin/zincar test --fast       # quick mode: front / backend / selfhost
./bin/zincar test --cached     # inputs unchanged and the last full run passed: return at once
./bin/zincar test -j 1         # serial
./bin/zincar test ir           # run a single suite
./bin/zincar test --list       # names the runner knows
./bin/zincar test --trust      # also run the bootstrap seed (seed -> anchors -> three generations); CI does
./bin/zincar test --fast --strict  # smoke suite plus the static legacy-shell gate
./bin/zincar test --keep-scratch  # retain and print the /tmp/zcr-run-<pid> scratch directory
```

`fast` does not verify the Python->seed trust chain, three-generation hashes, cold build, arm64 or
regalloc/capacity; it is only for day-to-day work. The `cached` pass stamp is accounted by the content hashes of source + tests +
fixtures + tool scripts, and any change falls back to the full run; to force a rerun,
drop `--cached`.

Test and tool scratch directories use fixed `/tmp` prefixes with a PID suffix (`zcr-run-`, `zincar-bootstrap-`,
`zcr-baseline-`). Every normal and error exit removes the caller's directory through the shared validated
`/bin/rm -rf` helper after child processes have been reaped. `--keep-scratch` (or `ZINCAR_KEEP_SCRATCH=1`)
retains the runner directory and prints its path for debugging. Before starting the runner, `zincar test` also
sweeps stale `/tmp` directories owned by the current user whose owner PID is no longer alive; active PIDs,
symlinks, non-directories and other users' entries are untouched. Set `ZINCAR_NO_SCRATCH_SWEEP=1` to skip
the sweep.

The runner (`tests/runner.zcr`) owns the suite table and a task pool. Each completed suite frees a slot.
`python3 -I -B tests/anchor_audit.py` and `tests/anchor_artifact.py` check frozen anchor inventory,
snapshot-local `compiler/*.modules` manifests, pins, and artifact recipes without running builds.
The build suite runs from a temporary source copy so its cold build and source timestamp changes stay isolated.
The `fmt` suite checks `tools/fmt.zcr` (formatting fixtures, CLI modes, idempotence,
token preservation, parser-AST differential cases and frozen-path guards);
see the [formatting guide](../docs/formatting.md).
The static checks and the Python->seed trust chain run serially first.
`front.zcr` runs as four shards (an optional suite argument; without it every shard runs), because macOS does a ~0.3s scan on the first
**exec of an executable with a new inode**; splitting into four processes lets those waits overlap. Each section's slice cases
are also merged into one argv dispatch program (`tests/lib/merge_cases.zcr`), so all cases share one executable and pay the
scan once; each case is still a separate process, so trap / stderr stay isolated. If merging fails it falls back to running case by case.

The f-string fixtures use named case modules and batch entry points. Each batch
compiles once per compatible mode and backend, then checks all case return
values and byte-exact stdout and stderr regions. Native, IR, and LLVM batches
remain separate scheduler jobs; the standalone fixture entry points remain
available for installed-driver and targeted tests. The unsupported-target
diagnostics, compile-time rejections, and no-import builder checks stay separate.

Each script's `seed1`/`seed-as`/shell build has a **content-addressed cache** in
`.cache/zincar-tests/`: unchanged sources are reused, and any change in `seed/`, `compiler/`, `cc/`, `asm0/`
invalidates it. Force a full rebuild with `rm -rf .cache`.

Note: in tests **do not** overwrite the same executable path and then execute it. macOS may `SIGKILL` it
because of an old signature/cache on the inode (`Killed: 9`, and intermittently). Use a new path for each case.

On macOS/arm64 there is also an optional loader (`tests/lib/runmacho.c`): with `ZINCAR_LOADER=1`
`zrun` uses mmap + fork to jump into the artifact, bypassing the first-exec scan. Suites where the scan dominates when run alone
(`front`, `rt`, `safe`) are noticeably faster; the full parallel run connects directly by default, because then it is CPU-bound
and the loader is one more process.

## What is allowed

```sh
# invoke artifacts only through the command line
../../asm0/zincaras foo.cas -o foo
./foo; test $? -eq 0

# or invoke the driver
../../bin/zincar examples/hello.zcr --raw
```

## What is forbidden

```python
import asm0.zincaras          # forbidden
from ir import IRBinop      # forbidden
```

`tools/archcheck.zcr` stops it, exit code 1.

## Why be this strict

This already happened once when the self-host assembler replaced the Python assembler (`compiler/as.zcr`). Because all tests use only the
CLI, `tests/asm0.zcr` went green unchanged on the transplant day; `zincaras.zcr` is a new second
comparison rather than a rewrite of the old tests. If tests had imported `asm0.zincaras.Assembler`,
rewriting would mean rewriting the tests too; and once the tests change, you lose the criterion for "the rewrite is correct".

Using only the CLI keeps the tests byte-identical before and after a rewrite — **the test itself becomes proof that "the two versions behave alike".**

That is the only source of the feeling "rewriting is safe".

## Referees after the freeze (2026-12)

The Python side (`cc/` + `asm0/`) only builds `seed/` and no longer syncs with `compiler/`. So:

- the "Python vs zincar byte-identical" tests in the table are **pre-freeze historical referees**, no longer
  the acceptance criterion for current zincar; zincar may diverge from Python.
- optimisations/changes in current zincar use four kinds of referee:
  1. **structural, behavioral and inline assertions**: properties, execution results, round-trips and normalized diagnostics for fixed inputs (golden snapshot files are not maintained);
  2. **`ir/interp.py` behaviour comparison**: for the same IR, interpreter vs machine code stdout/exit code;
  3. **old `zincar1` A/B**: previous-generation compiler vs new compiler, results must agree;
  4. **three-generation hashes**: only prove determinism, not correctness.
- when you suspect a bug in codegen/backend itself, go back to `seed/` (or the most recent rebaseline)
  and reset; do not just self-compile with the suspected `zincar1`.
- each script's referee type and migration action is in [`MIGRATION.md`](MIGRATION.md).
- any "Python vs zincar byte-identical" assertion in the table below will go red the first time zincar
  behaviour changes after the freeze; the fix is structural/inline expectations or old-compiler A/B, not feeding back into Python.

## Currently included

> The table below is the pre-freeze test list; the "byte-identical to Python" items are kept as historical/seed
> regressions, no longer as acceptance conditions for current zincar.

| Script | What it proves |
|---|---|
| `tests/asm0.zcr` | assembler output **byte-identical** to the hand-written seed |
| `ir.zcr` | IR text round-trips losslessly + interpreter semantics correct (including 4 errors that must be rejected) |
| `backend.zcr` | the same IR, interpreter and zincar machine code agree, 10 items |
| `front.zcr` | hand-written reference IR + interpreter vs machine code + inline diagnostic assertions |
| `rt.zcr` | data sections / stack allocation / syscalls: interpreter and bare-metal program output agree, 11 items |
| `selfhost.zcr` | IR text layer: structural and inline IR checks / normalisation / zincar-ir round trip + capacity bounds |
| `lex.zcr` | lexing layer: structural token validation / inline diagnostics + determinism |
| `parse.zcr` | parsing layer: structural AST checks / inline diagnostics + zincar-flat expansion |
| `semantics.zcr` | semantic contract: expected values hand-written; zincar machine code and the interpreter must both equal them, 6 items |
| `codegen.zcr` | lowering layer: structural IR and inline diagnostics; live compiler IR structure, determinism and round-trip |
| `asm.zcr` | backend layer: structural/behavioral assembly checks + interpreter/machine code + 10 kinds of out-of-range rejected alike + backend compiling itself + end to end + shell capacity |
| `loader.zcr` | loading layer: structural expansion and inline diagnostics + 7 kinds of shape + cycle/missing |
| `driver.zcr` | driver layer: behavioral/structural asm/IR checks and inline diagnostics + line number restoration + **three-generation sha256 identical** |
| `stdlib.zcr` | standard library layering: rt has no orphan functions + the compiler does not depend on lib in reverse + 256 KiB short write |
| `syscalls.zcr` | allowlist closed set: structural five-name/sixth-name checks and inline diagnostics; spec/zincar tables agree; three-argument `sys_open` rejection check |
| `zincaras.zcr` | structural ELF and inline diagnostic checks; complete live ELF, native smoke and exact self-assembly |
| `native_driver.zcr` | Linux x86-64 and Apple Silicon: single native binary built from the shared C-ABI driver core plus the platform host; clean-dir/PATH proof for AOT `build`/`check` with embedded `std.io`/`std.time`/portable float modules and single-file `run` with exact argv/stdin/stdout/stderr/exit/signal, option diagnostics, no runtime files, opt-in `--cache` hit/miss/source/flags/corruption/concurrency/no-write behavior and Linux W^X memfd checks; versioned package layout, manifest/checksum verification and reproducible rebuild |
| `build.zcr` | build entry: host default target / equivalent to the two-stage build / cache does not lie / error codes / intermediate file cleanup |
| `target.zcr` | target abstraction: user entry detects the host / low-level zincar1 stays linux / inline diagnostics / arm64 behaviour |
| `capacity.zcr` | capacity guardrails: zincar1/zincar-ast diagnostics do not crash / stack derived from `AST_MAX` / Python reference accounting |
| `arm64.zcr` | native macOS arm64: dynamic Mach-O / execution and `open` normalisation / Python only builds seed / zincar-as compared with `asm0/arm64asm.py` / zincar1->zincar2->zincar3 |
| `regalloc.zcr` | leaf-function register allocation: `ra_eligible` / `ra_plan` run over 8 bench cases and the compiler's own IR; `--opt` wired into the emitter, leaf behaviour matches default/`--no-regalloc` |
| `fmt.zcr` | source formatter: inline formatting fixtures, idempotence, whitespace-insensitive token/comment preservation on a corpus including compressed compiler sources, stdin/stdout/check/write modes, permissions/CRLF, malformed input without rewrites, directory recursion and frozen-path refusal/skip |

All suites use only the CLI, and all can be rerun unchanged after rewriting any layer.

In addition the runner runs two static checks directly; they are not suite tests but **hygiene checks**:
`tools/archcheck.zcr` (dependency direction) and `tools/capcheck.zcr` (capacity numbers exist once).

**Three kinds of referee, different jobs:**

| Referee | Compared against | Finds | Blind spot |
|---|---|---|---|
| inline/structural assertion | hand-written expectations and properties | regressions, wrong wording/position | unasserted behavior |
| comparison | another implementation | divergence, ambiguity | **both wrong together** |
| hand calculation | arithmetic/the spec itself | being wrong together | places it does not cover (so it only picks boundaries) |

`selfhost` / `lex` / `parse` / `codegen` / `asm` / `loader` / `driver` / `zincaras` / `build` / `syscalls` / `target` are the second kind:
for the same input, either both accept and agree byte-for-byte, or both reject with exactly the same position and wording.
A single implementation cannot detect ambiguity; only two can.

`codegen.zcr` / `asm.zcr` / `driver.zcr` / `zincaras.zcr` have a check no other script has: **compiling itself**.
The codegen scale check uses the expanded live `compiler/astdump.zcr` and
`compiler/gen.zcr` sources. For each it checks key function definitions and
the entry's role-specific call, compares full IR from two separate
`zincar-gen` processes, and requires a byte-identical `zincar-ir` round-trip.
No expected bytes from an earlier revision are stored for these two inputs.
Small fixed instruction/diagnostic fixtures use deliberate inline assertions and structural properties; no generated golden snapshot files are maintained.
The Linux backend scale check repeats the actual backend on each complete
live-tool IR input, compares the full assembly in memory, and assembles it
to an x86-64 ELF with a file-backed executable entry. A separate direct
build with the compiler stack must match the standalone backend output
except for the two startup reserve operands. Only that sufficiently
provisioned ELF is then run against fixed frontend/backend fixtures.
The Linux assembler scale check assembles each live compiler/assembler
input twice in separate processes, verifies the full ELF bytes and a
file-backed executable entry, and runs the generated tools. The compiler
must compile a program that exits 55; the assembler must reproduce its own
ELF byte-for-byte and emit the fixed sum fixture, which prints `even sum`
and exits 86. No historical digest is stored for these two live ELFs.
`driver.zcr` goes further: zincar1 builds zincar2, zincar2 builds zincar3,
and the three binaries must share one sha256. The frozen bootstrap and
anchor comparisons are independent of the codegen scale check.

Compiling itself is the cheapest stress test in the comparison set — the input size grows with the implementation automatically.

`semantics.zcr` is the third kind, and the only one that can find "the spec itself has a hole". Its direct reason for existing:
when `zcr_putn` prints the i64 minimum, machine code and interpreter both output only a `-` — two paths
executing the same zincar source, comparison all green.

Each of them depends on a "referee" tool, also under `tools/`:

| Tool | Format it defines |
|---|---|
| `tools/dumplex.zcr` | token dump: `<line>:<column> <kind> <value>` |
| `tools/dumpast.zcr` | AST dump: `(...)` shows structure, one node per line, argument lists in `[...]`, no indentation and no positions (size must be proportional to node count, see `capacity.zcr [4/7]`); line mapping is covered by diagnostics |
| `tools/lexdiff.py` | lexical random differential (fixed seed) |
| `tools/parsediff.py` | parsing mutation differential (truncate / delete a section / duplicate a section, fixed seed) |

## Native core acceptance

`core_acceptance.py` is the common inventory for Linux x86-64, macOS arm64
and Windows x64. Every positive case builds a native executable with the public
launcher and **runs it on that host**. Cases check exit status and, where
applicable, the exact stdout and stderr bytes. Python 3.9 remains the floor.

| Test layer | Linux x86-64 | macOS arm64 | Windows x64 |
| --- | --- | --- | --- |
| Native core | Public POSIX driver, Python 3.9 | Public POSIX driver, Python 3.12 | Public CMD driver, Python 3.12, source-installed pair |
| Core checks on all three | Generic functions and enums, local/function/nested records, value semantics, Option/Result, `?` and defer with normal/error file cleanup, `std:io` pipes, native JSONL oracle (plain and optimized), zscan, zcat, CLI usage | Same | Same |
| Strict/extended | Existing strict/trust suite, negative and IR/LLVM feature tests, named zjq from root and subdirectory, ELF assembly/linker and native C ABI, Intel Mach-O cross-assembly | Existing strict/trust suite, external-project cache/driver, named zjq from root and subdirectory, Mach-O assembly, native Darwin C ABI and Linux C ABI cross-emission | Existing source installation/recovery and cache tests, installed zjq and zjsonlint, COFF and native C ABI; native legacy/cold checks run independently |
| Independent cold | Python 3.9 plus frozen-input audits; Python 3.12 with isolated interpretation and first-use zscan after cold output disposal | Source-only cold, independent checkout | Source-only cold, independent checkout plus native second/third generation and Windows syscall/stack/directory probes |

On Windows, `tests/jit_windows.py` (called by `tests/windows_install.py`)
also builds, checksum-verifies and runs the packaged standalone Windows x64
driver in a clean bin directory with only that directory on PATH, covering AOT
`build`/`check`, embedded stdlib, in-memory PE `run`, argv/binary stdio,
trap/exit mapping, option diagnostics and no runtime files.

The core uses checked optimized language fixtures on POSIX (as in the prior
macOS probes) and checked unoptimized language fixtures on Windows (as in the
prior Windows install probes). Linux's richer checks still run their original
combinations. Linux also runs the JSONL oracle through LLVM as a separate leg.
The native Intel opt-in gate and conditional Rosetta smoke are not part of the
three-platform matrix, and their existing conditions are unchanged.

Run `python3 -I -B tests/core_acceptance.py` on POSIX. On Windows run
`python -I -B tests/windows_install.py` to reuse the freshly source-installed
tool pair, not a stale global installation or a second bootstrap.

Windows source installation runs the installed CLI/core and JIT/C ABI/f64
groups concurrently in separate disposable roots after one original clean
source install. Both roots use the same source-built tools; there is no
prebuilt tool dependency or cross-run reuse. The original root is kept for
serial seed-tamper and failed-compiler recovery tests, after the two groups
leave it idle. Logs report initial installation, both lanes and recovery
separately. Set `ZINCAR_WINDOWS_INSTALL_SERIAL=1` to run the same groups
and recovery in order for comparison; ordinary CI runs only the parallel
version.

### Windows cold and installed CI phases

The Windows x64 cold layer runs two independent source phases concurrently.
Cold bootstrap starts from the frozen seed and discards its outputs. Installed
validation builds separately, runs native/CLI/JIT/ABI tests, and exercises
installation recovery. Each checkout is clean at its own exact Actions SHA;
neither uses products from the other. The same native Windows Job Object
bounds both workers and their descendants; timeout or failure fails the check
and stops remaining workers. The workflow verifies process cleanup separately.

On the normal PR fast path, Windows instead verifies the exact-base trusted
predecessor metadata and manifest recipe on the trusted base worktree, rebuilds
and natively verifies the exact-HEAD Win64 pair with `verify-current`, then
runs `tests/windows_install.py --prepared-pair`. That entrypoint stages two
disposable source roots, builds only the fresh JIT runner, publishes the
verified generation atomically, runs the same installed CLI/cache/JIT/COFF/C
ABI/core lanes concurrently with the Job Object, and keeps non-rebuild
publication/recovery checks plus portable publication unit contracts. The
from-source `bootstrap --install` and full failed-compiler rebuild recovery
remain in the cold layer (`main`, nightly, manual dispatch and
bootstrap-critical PRs).

To measure serial behavior locally on native Windows, create two separate
clean checkouts at the same revision. From either checkout, use
`python -I -B tests/ci_windows_phases.py serial <cold-root> <installed-root>`
or `parallel` with fresh checkouts. The phase timings exclude runner queueing
and checkout, so use the full job timing for end-to-end comparisons. The
required Windows cold check, platform routing, and optional frozen-anchor
proof remain the same. No cache or artifact is saved or restored by the phase
driver.

### Same-job Intel strict preparation

The Intel cold/layered check still runs source-only cold bootstrap and its
independent native proof, the real from-empty source installation, native
acceptance, full `test -j 4 --trust --strict` in a clean third checkout, and
Intel parity. Normal PR fast-path checks instead rebuild exact-HEAD tools from
the verified trusted predecessor as described in
[CI phases](../docs/ci-phases.md). After the cold proof passes, the reference
CPython 3.12 Intel job can hand strict only an explicit inventory of current
native compiler/assembler preparation. The receipt lives in the runner's
private temp directory, is removed after use, and is never uploaded or read
from a cross-run cache. The cold checkout itself never gains a `.build`. The
receipt contains neither the test runner, cached test conclusions, nor trust
results.

The receiving checkout verifies the exact revision/tree, immutable input
pins, temporary job identity, CPython executable identity and every file's
digest and native format. The completed cold step separately pins the receipt
manifest digest in its Actions output, rather than accepting a self-asserted
manifest after the intervening installed tests. It rejects links, unexpected entries, stale and
modified bytes, and warm checkouts. If no receipt is available, it prints
the fallback reason and uses normal from-source preparation; an existing
bad receipt fails the check instead of silently rebuilding. Other hosts use
their original preparation.

The native Intel installed core uses two independent Python processes for
the existing growing-reader IR warm/empty workloads. Both process the same
emitted IR and both sizes, including the full 96 KiB record. The deterministic
allocation transcript and separate allocation/I/O fault checks are unchanged.
Direct tests and other host checks retain the serial mode.

### Intel installation: verified current-source rebuild

The trusted-base Git classifier separates platform scheduling from Intel
installer admission. A verified PR merge tree against `main` can select
live rebuild for regular staged compiler, library, runtime and example
`.zcr` edits/additions, and narrowly categorized downstream docs, fixtures,
fixtures and named acceptance drivers. This does not skip any platform.
Installer, launcher, Python seed/support, CI, provenance, boot chain, loader
authority and capacity-gate changes, unknown paths, deleted/renamed/linked
inputs and uncertain comparisons use real from-empty source install. Main,
pushes, manual dispatch and older trusted classifiers without a decision
also use from-empty. The route never treats an incoming script as a trust
authority or uses a cross-run cache.

Admission is not proof of executable equality. Cold hashes the paths and
contents from the same inventory enumerator used to stage the source-only
bootstrap, comparing the verified staged copy to the exact original checkout.
The receipt pins revision, merge tree, staged inputs, frozen chain, same
job/attempt/repository and reference Python, plus the cold step's independent
manifest digest. In the real fresh install checkout the native job hashes the
current input inventory again. It then uses the verified cold predecessor to
**recompile** the current compiler, assembler and assembly reference in that
real checkout, verifies new executable instances and byte identity with the
independently converged cold outputs, and invokes the same real publisher
that the from-empty installer uses. Native JIT runner and manifest are built
there. Native installed JIT, assembler and core tests run, then the publisher
fingerprint is checked again. Separate strict/trust and Intel seed parity
remain unchanged, along with the other hosts and Windows recovery.
Missing receipts fall back to a visible from-empty install; corruption,
wrong input identity or altered live output fails the check.

Representative replay of 15 actual historical main merge pairs through the
candidate classifier admitted two feature changes: checked local File
ownership and scoped argv bytes. Dynamic function capacity stayed from-empty
because it touched a capacity gate; the subsequent anchor freeze, Python
seed/backend, launcher/JIT and workflow changes likewise stayed from-empty.
This is classification only, not a claim that historical runs used the fast
path or all current PRs qualify. Main and the introducing PR should log
`INTEL CI install route=from-empty`; a PR against the updated main wholly
within the allowed source/tests classes should log `route=verified-live-rebuild`
and the live current-tool equality timings. The independent matched native
pilot should validate timing and byte equality for both routes separately.
