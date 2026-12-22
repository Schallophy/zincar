# Developing zincar on macOS

This file answers only three questions: **what runs on the mac today, why the rest does not, and what to do next**.
For the overall portability grading see [`ARCHITECTURE.md §7`](ARCHITECTURE.md).

## 0. Prerequisites

```sh
python3 --version        # must be ≥ 3.9
```

`tools/archcheck.zcr` is a Zincar tool; the remaining Python code keeps its `X | None`
annotations behind `from __future__ import annotations`, so the `python3` 3.9 that macOS
ships imports and runs it as-is. A newer interpreter is optional:

```sh
brew install python@3.12      # optional; pyenv / uv work the same way
PY=python3.12 ./bin/zincar examples/hello.zcr --raw --target=macos-x86_64
```

`bin/zincar` and `zincarc` both read `PY`; when unset they pick an interpreter of at
least 3.9 (`python3` first, then the versioned names). A Homebrew `python3.12` does
not replace the system `python3`, so write `PY=python3.12` explicitly when you want
the newer one.

Beyond that only POSIX `sh` is needed (host compatibility already removed every GNU-only command).

## 1. What runs today: four suites

```sh
./bin/zincar run --native tools/archcheck.zcr --raw -- layers.toml $(find cc ir limits asm0 tests -name '*.py') && ./bin/zincar run --native tools/capcheck.zcr --raw -- compiler/*.zcr && sh tests/ir.zcr
# with lief (pip install lief into any venv):
bin/zincar test macho
```

| Suite | What it checks | Why it works on the mac |
|---|---|---|
| `tools/archcheck.zcr` | layering contract (`layers.toml`) | purely static |
| `tools/capcheck.zcr` | capacity constants have one source | purely static |
| `tests/ir.zcr` | IR parsing / printing / interpreter | all through the reference implementation in `ir/*.py` |
| `tests/macho.zcr` | Mach-O packaging: both sides byte-identical + `lief` field-by-field check | the artifact is **not executed**, only parsed |

**Note that these four are not "the complete test net"**; they cover only the reference side and the packaging structure.

`tests/macho.zcr` needs `lief` (`pip install lief`); without it the suite skips and is counted, not red.
It tries `python3` / `/tmp/liefenv/bin/python` / `python3.11` / `python3.12` /
`python3.10` / `python3.9` in order in the script, so installing it in a venv works too — add the venv's python path,
or install into the default interpreter.

## 2. Which suites cannot run on the mac

`bin/zincar` / `zincarc` now **detect the host by default**: Apple Silicon defaults to `macos-aarch64`,
so most suites run natively on the mac. What remains is only the explicit format boundary:

```
asm.zcr / zincaras.zcr need to execute an x86-64 Linux ELF
→ the macOS kernel refuses to execute it → these two print SKIP on the mac and run on Linux CI
```

The other suites in `tests/` have migrated to the host target: lex/parse/loader/codegen/front/
selfhost/backend/rt/semantics/capacity/syscalls/target/driver/build/seed/
bootstrap all run on Apple Silicon. `macho.zcr` still only checks structure (no Mach-O execution),
and `lief` is an optional skip.

This is not the old "skip grading was never done on the mac" state; what test skip grading still lacks is **a uniform skip-count format**.

## 3. The two x86-64 ELF suites still need Linux

`asm.zcr` / `zincaras.zcr` execute the x86-64 **Linux ELF** they produce; the mac cannot do that,
so they SKIP. The rest (including three-generation bootstrap) already run on Apple Silicon.

To run the full `bin/zincar test` on Linux, sync this repository to any Linux
host or virtual machine:

```sh
rsync -a --delete ./ user@linux-host:~/compiler/     # or git clone / scp, either way
ssh user@linux-host 'cd ~/zincar && bin/zincar test'
```

Before the Mach-O target port landed, **the three suites on the mac only meant "the reference side is not broken";**
they did not mean regression passed. Hold that line, or you will grow a "looks green" state on the mac.

## 4. What can and cannot move forward on the mac

| Can do | Cannot do |
|---|---|
| change the Python frontend / IR / assembler, and run `ir.zcr` + the two static checks | any change to `compiler/*.zcr` (no `zincar1` to compare against, i.e. editing blind) |
| write `spec/*.md`, `tools/*.py`, extend the static checks | change backend / assembler artifact behaviour (needs executing artifacts to accept) |
| **accept Mach-O artifacts** (next section) | claim "bootstrap works on the mac" — that is target bootstrap |
| do test skip grading (skip counting): add host capability detection to the test runner | run the full regression on the mac |

In one line: **the mac suits work that does not need to execute its own artifacts** and **acceptance of Mach-O artifacts**;
bootstrap-chain changes should be accepted on the Linux side.

## 4.1 Acceptance to run on the mac (the last mile)

`tests/macho.zcr` can only pin structure on Linux; **whether the kernel accepts the file and whether syscalls work must be checked on the mac**.
This list is the last-mile acceptance procedure for the Mach-O target port (results in §4.1.1):

```sh
# 0. prerequisite: Python ≥ 3.9 (macOS ships 3.9; a newer interpreter works too)
brew install python@3.12

# 1. generate Mach-O (both routes must be checked; the two implementations must agree)
PY=python3.12 ./zincarc examples/hello.zcr --target=macos-x86_64 -o hello.py
python3.12 asm0/zincaras.py \
        <(PY=python3.12 ./zincarc examples/hello.zcr --emit=asm --target=macos-x86_64) \
        -o hello.cas.m --target=macos-x86_64

# 2. does the kernel accept this file
file hello.py                       # expect Mach-O 64-bit executable x86_64
otool -l hello.py | head -40        # expect __PAGEZERO / __TEXT / __LINKEDIT
                                    #      + LC_UNIXTHREAD + LC_CODE_SIGNATURE
codesign -dvvv hello.py             # expect Signature=adhoc, flags=0x20002

# 3. it really runs, and the exit code matches the interpreter
./hello.py; echo "exit=$?"          # expect hello, zincar and exit=0
python3 ir/interp.py examples/hello.ir; echo "interpreter exit=$?"

# 4. syscalls really work (check more than write / exit)
#    compare exit codes for fib.zcr / sum.zcr / bits.zcr / logic.zcr / gcd.zcr one by one
#    note: main(p0) in examples/*.ir receives a heap pointer, not command-line arguments;
#    verify argv with .zcr, do not apply interp.py's argument convention to compiled artifacts.

# 5. error convention: deliberately open a missing file and check sys_open returns a negative value
cat > /tmp/openfail.zcr <<'EOF'
fn main() {
    let fd = sys_open("/no/such/file", 0);
    if (fd < 0) { return 42; }
    return 7;
}
EOF
PY=python3.12 ./zincarc /tmp/openfail.zcr --target=macos-x86_64 -o /tmp/openfail
/tmp/openfail; echo "exit=$?"       # expect 42, not 7
```

**Step 5 matters most**: those six instructions `setb cl / movzx / add / sub / neg / imul` turn
macOS's "CF=1 + positive errno" into "negative errno". It cannot be verified on Linux (Linux syscalls
do not report errors via CF), so this property **only the mac can pin**. If it is wrong, `open`
failing returns +2, which is treated as fd=2 and reading continues — no error, just a silently wrong result.

To run x86-64 artifacts under Rosetta on Apple Silicon: `arch -x86_64 ./hello.py`, or
run it directly (the system translates automatically).

### 4.1.1 Measured results on macOS 27 (2026-12)

macOS 27.2.1 / Apple Silicon / Rosetta, actually run:

| Item | Result |
|---|---|
| hello / fib / sum / bits / logic / gcd | stdout and exit codes all correct (55 / 45 / 42 / 7 / 21) |
| `openfail.zcr` | exit code 42 — normalising CF + positive errno works |
| zincar1 → zincar2 → zincar3 | all three generations have sha256 `97c155045bfb7f74…` |
| assemblers on both sides | `compiler/as.zcr` and `asm0/zincaras.py` byte-identical on 8 IR samples |
| macos-aarch64 | `cc/back/aarch64.py` / `compiler/backend_arm64.zcr` + `asm0/arm64asm.py` / `compiler/as.zcr`: hello/fib/sum/openfail run natively on arm64, no clang |
| macos-aarch64 bootstrap | zincar1 → zincar2 → zincar3 all have sha256 `670eb727910c29ca…`; assembly text byte-identical across three generations; only zincar tools after cold start |

Three hard constraints that only this round exposed, where the old implementation got `Killed: 9`:

1. **`__PAGEZERO` cannot be omitted**. macOS 27's AppleSystemPolicy rejects any x86-64 executable without it,
   and the process never runs a single instruction.
2. **The signature's `codeLimit` must be aligned to 4 KiB pages**. With only 16-byte alignment
   CoreTrust reports `Unrecoverable CT signature issue`; after aligning `__LINKEDIT` and
   `codeLimit` together to pages it passes.
3. **Leave 4 KiB at the top of the stack, not just 16 bytes**. Rosetta uses space above rsp
   on the syscall return path; with only 16 bytes the process SIGSEGVs at `exit`.

The signature itself stays: ad-hoc + `CS_LINKER_SIGNED` (flags `0x20002`), the same set of flags as clang/ld64
artifacts. It is part of the format contract, and it also lets stricter Apple Silicon
systems before macOS 27 load the file.

## 5. Route (order cannot be reversed, see ARCHITECTURE §7)

```
Target abstraction           ✅ done (--target=, eight-dimension platform table)
  → Mach-O x86-64 packaging   ✅ structure + real-machine execution
  → acceptance on the mac     ✅ see §4.1 (macOS 27 / Rosetta)
  → test skip grading (skip counts)  ← now
  → aarch64 (two backends + dynamic Mach-O + zincar-as AArch64 encoder done)
  → target bootstrap          ✅ macos-x86_64 / macos-aarch64 (three-generation hash convergence)
```

Mach-O x86-64 comes before aarch64 because the 456-line emitter can be reused as a whole; only four things change:
the file header + two `LC_SEGMENT_64` / `LC_UNIXTHREAD` / `LC_CODE_SIGNATURE`, syscall
numbers plus `0x2000000`, the entry point given by the thread state's `rip`, and **computing the ad-hoc signature yourself**.

The signature item was hit by real Apple Silicon: the previous version said "macOS forces
ad-hoc signing on arm64 but not on x86-64", so signing was left out — and on Apple Silicon
`./fib.macho` got `Killed: 9` immediately, without running a single instruction. The kernel's test is
`if (!got_code_signatures && cs_process_global_enforcement()) ret = LOAD_FAILURE;`
and it looks at the **machine**, not the **artifact architecture**: an x86-64 artifact translated by Rosetta must be signed too.
And calling `codesign` inside the bootstrap chain would stop it being bootstrap, so SHA-256 lives in `compiler/as.zcr`
(see [`spec/platform.md` §4.3](spec/platform.md)).

Landing it hit two implementations that "happened to work" at the old base address (`imm32` packed directly, `mov reg,imm`
choosing its encoding by value size); fixing them changed the bytes of the default ELF artifact and the three-generation bootstrap hashes were recomputed — details in
[`ARCHITECTURE.md §7`](ARCHITECTURE.md)'s "the two things the Mach-O target port hit on landing".

## 6. What is not in the package

| Missing | Reason |
|---|---|
| `.build/` | `bin/zincar` rebuilds it |
| `wc`, `asm0/hello`, `asm0/sum`, `asm0/semi` | older test artifacts; the Zincar assembler check (`tests/asm0.zcr`) writes to a scratch directory |
| `__pycache__/` | meaningless |
| history in `.git/` | only one initial commit (see below) |

`seed0/hello` is **kept on purpose**: it is the byte-for-byte reference for the assembler check (`tests/asm0.zcr`).

## 7. git baseline

The package carries a repository and a single initial commit so you can `git diff` your changes. Do not want it:

```sh
rm -rf .git && git init
```
