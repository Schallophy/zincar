# Backend and LLVM integration

> Status: **the multi-backend seam is landed, and the LLVM backend covers all 13 IR instructions** (macos-aarch64 / macos-x86_64, opt-in, native by default).
> Date: 2026-12-14.
> Related: `compiler/emit.zcr`, `compiler/backend_llvm.zcr`, `tests/backend.sh [4/4]`.

---

## 0. Conclusion

The backend is a **converter from the same IR module → text**:

| Backend | Input | Output | Who does optimization / linking |
|---|---|---|---|
| `native` (default) | IR | `.cas` assembly | Zincar's own passes + `zincar-as` |
| `llvm` (experimental) | IR | `.ll` LLVM IR | external `clang -O0/-O2` + the system linker |

`libLLVM` is not linked into the compiler: Zincar has no FFI, the bootstrap chain requires pure source; LLVM's C++
API cannot take part in bootstrapping. Text `.ll` is the only interface that simultaneously satisfies "self-hostable, inspectable, reproducible (IR level)".


The default is still `native`. Without `--backend`, the IR, assembly, hashes and bootstrap chain are unchanged by a single byte.

---

## 1. The dispatch seam

```text
main.zcr / asmprint.zcr
        │  emit_module(h)
        ▼
   compiler/emit.zcr          h+160: 0 native / 1 llvm
        ├── be_emit(h)            → backend.zcr / backend_arm64.zcr
        └── ll_emit_module(h)     → backend_llvm.zcr
```

- The target is still at `h+136` (`TGT_LINUX` / `TGT_MACOS` / `TGT_ARM`), interpreted by each backend itself.
- A backend consumes only the module structure from `ir.zcr`; it does not re-parse the source, and does not share register/instruction selection.
- A failure must happen before the first output byte; in the implementation all output is first written into a 64 KiB buffer, and the error path
  exits directly, leaving stdout empty.

Command line:

```sh
zincar1 app.zcr --backend=llvm > app.ll      # emit LLVM IR only
zincar1 app.zcr --emit=llvm   > app.ll      # same
zincar1 app.zcr --emit=asm                   # back to native (default)
bin/zincar build app.zcr --backend=llvm -o app              # Zincar passes + clang -O2 (default)
bin/zincar build app.zcr --no-opt --backend=llvm -o app     # literal IR + clang -O0
bin/zincar build app.zcr --opt --backend=llvm -o app        # --opt remains accepted
bin/zincar build app.zcr --backend=llvm --llvm-O=s -o app   # specify clang -Os separately
```

The LLVM path of `bin/zincar`: `zincar1 --backend=llvm → .ll → clang`.
By default Zincar's optimization passes run and clang uses `-O2`; `--no-opt`
skips the Zincar passes and selects clang `-O0` (for A/B), while `--opt`
remains accepted. `--llvm-O=0|1|2|3|s|z` overrides clang's level explicitly,
decoupled from Zincar's own optimization switch.

---

## 2. LLVM backend scope

All 13 IR instructions are implemented on macos-aarch64:

| IR | LLVM |
|---|---|
| `Const` / `Copy` | `store` / `load` |
| `Binop` 1–10 | `add/sub/mul/sdiv/srem/and/or/xor/shl/ashr` |
| `Binop` 11–16 | `icmp` + `zext i1 to i64` |
| `Binop` 17–20 | `lshr` / `udiv` / `urem` / `icmp ult` (`u64.ushr` / `u64.udiv` / `u64.urem` / `u64.ult`; shift count masked to 6 bits) |
| `Binop` 58 | `f64.sqrt`: bitcast `i64`→`double`, `call double @llvm.sqrt.f64`, bitcast back to `i64` |
| `Label/Jump/Branch` | LLVM basic block + `br` |
| `Call` / `Ret` | `call i64` / `ret i64` |
| `Load` / `Store` | `load i8/i16/i32/i64` + `zext`; `trunc` + `store` |
| `Alloca` | `alloca i8, i64 N, align 16` in the entry, same address in loops (consistent with native) |
| `Global` | `ptrtoint ptr @".gN"` / `@".strN"` |
| `Syscall` | inline asm (see §3) |
| Data section | `.strN` → `private unnamed_addr constant`; `.gN` → `internal global`, all-zero goes through `zeroinitializer` |

Each temporary `tN` maps to `%tN_s = alloca i64` in the entry, and every instruction load/stores.
Zincar IR is not SSA (branches reassign `t0`, loops read-modify-write); `-O2`'s mem2reg
promotes these slots back to SSA and inserts phi automatically. `-O0` keeps the stack slots, for comparison.

Currently `macos-aarch64` and `macos-x86_64` are supported; other targets are explicitly rejected, with an error carrying
the `LLVM backend` prefix, exit code 1, and empty stdout.

---

## 3. ABI, linking and syscalls

- **arm64 entry**: its own `_start`, `clang -nostartfiles -Wl,-e,_start`.
  dyld puts `argc` in x0 and `argv` in x1; `start` first computes `sp = argv - 8`, consistent with
  native's `zcr_argc/zcr_argv`.
- **x86-64 entry**: x86's function prologue changes rsp, so a reliable entry stack pointer cannot be obtained, so
  it switches to libc's `main(argc, argv)`: lay out a `[argc][argv0]...` block on the stack, rename the user
  `main` to `zcr_main`, and the wrapper layer calls it and uses the return value as the process exit code.
- Heap: a `@__zcr_heap = global [65536 x i8] zeroinitializer` in the module, passed as
  the first argument of `main` (aligned with native's 64 KiB mmap semantics). The stack size uses
  `-Wl,-stack_size,0x1400000` (16 MiB, covering the bootstrap compiler).
- macOS's `ld` requires a dynamic executable to link `libSystem`, so even with `-nostartfiles` a libSystem dependency remains;
  the runtime does not call it, and raw syscalls still go straight through `svc`.
  The Linux side can be fully `-nostdlib`; verify again once that target is completed.
- **arm64 syscall**: move the arguments to x0–x5, put the number in x16, `svc #0x80`; for non-exit use
  `cneg $0, x0, cs` to normalize macOS's carry-flag error convention. `open` has a missing third argument, filled with 0.
- **x86-64 syscall**: move the arguments to rdi/rsi/rdx/r10/r8/r9, put `0x2000000+n` in rax,
  `syscall`; use `sbb/xor/sub` for branchless normalization (negate when CF).
- **The constraint spelling has a trap**: with a fixed output `={x0}`, clang also allocates the input to x0,
  and `mov x1, $0` reads the fd/pointer just written into x0. The usable shape is an `=r` output +
  a clobber register, with the result explicitly moved into the output.
- Division by zero / `INT64_MIN / -1`: LLVM's `sdiv` by zero is UB, native is a hardware trap.
  No explicit check is inserted yet; this is the remaining semantic difference (see §6).
- **Assembler capacity / build order**: the compiler's own `.cas` already has 8258 symbols, exceeding
  seed-as's 8192. At that stage, `compiler/as.zcr` raised `ASM_SYMS` to 16384; the build chain changed to
  `seed-as → zincar-as → zincar1.base → zincar1`, and the seed still only assembles as.zcr (about 2019 symbols).
  See [`spec/bootstrap.md`](bootstrap.md) for live symbol capacity and reporting.

### Determinism

- The `.ll` text is generated by Zincar; the same input gives byte-identical output.
- The final binary depends on the clang/LLVM version and the linker; it **does not take part** in native's three-generation hashes,
  goldens and the bootstrap baseline. The CLANG version should be recorded in the experiment report.
- `--backend=llvm` is never implicitly used by `bin/zincar`'s default path or the test baseline.

---

## 4. Measured (2026-12-14, Apple A18 Pro / macOS 27.2.1 / clang 21)

### macos-aarch64

8 bench cases, 5 runs each, median of the subprocess user+sys time; the four products agree on stdout/exit code:

| case | native | native --opt | LLVM -O2 | Zincar --opt + LLVM -O2 | LLVM/native |
|---|---:|---:|---:|---:|---:|
| arith | 179.7 ms | 121.1 ms | **84.1 ms** | 84.0 ms | 2.14× |
| bits | 54.7 ms | 46.8 ms | **25.8 ms** | 25.2 ms | 2.12× |
| branch | 90.6 ms | 67.7 ms | **41.8 ms** | 41.9 ms | 2.17× |
| calls | 46.0 ms | 22.4 ms | **9.2 ms** | 9.6 ms | 5.00× |
| fib | 54.2 ms | 53.3 ms | **26.9 ms** | 31.0 ms | 2.01× |
| list | 59.8 ms | 26.1 ms | **22.9 ms** | 23.0 ms | 2.61× |
| matrix | 23.8 ms | **15.4 ms** | 16.1 ms | 15.9 ms | 1.48× |
| strscan | 47.3 ms | 28.5 ms | **15.9 ms** | 16.5 ms | 2.97× |

- LLVM -O2 is 1.5–5.0× faster than the default native, with a median of about 2.1×.
- Against native `--opt`, only matrix is slightly slower (16.1 vs 15.4 ms); the rest are 1.1–2.4×.
- Stacking Zincar's passes on top gives no stable gain (fib 26.9→31.0 actually gets slower), so it is suggested that the LLVM
  path leave optimization entirely to clang, keeping at most DCE to shrink the module on the Zincar side.
- Product size: native 16,596 B; LLVM 16,920–16,968 B (+2%).
- Compile time: Zincar produces .ll in 1.7 ms, native assembly 6.7 ms, clang -O2 40.4 ms;
  the LLVM path builds about 5× slower.

### macos-x86_64 (Rosetta)

The same case set, with native and LLVM both producing x86-64 code and both running under Rosetta; the ratio still shows
the gap between the two code generators, but the absolute times do not represent a native Intel machine:

| case | native | LLVM -O2 | LLVM/native |
|---|---:|---:|---:|
| arith | 246.8 ms | **101.8 ms** | 2.43× |
| bits | 90.0 ms | **29.6 ms** | 3.04× |
| branch | 115.8 ms | **52.3 ms** | 2.22× |
| calls | 57.7 ms | **6.0 ms** | 9.60× |
| fib | 90.0 ms | **37.3 ms** | 2.41× |
| list | 88.7 ms | **28.4 ms** | 3.12× |
| matrix | 74.9 ms | **15.6 ms** | 4.81× |
| strscan | 75.8 ms | **16.4 ms** | 4.62× |

Full records: `experiments/bench/RESULTS-llvm-2026-12-14.txt` (pure compute),
`RESULTS-llvm-full-2026-12-14.txt` (arm64 8-case),
`RESULTS-llvm-x86-2026-12-14.txt` (x86 8-case).

---

## 5. Tests

`tests/backend.sh [4/4]` (needs macOS arm64 + clang, otherwise skipped):

- `fib10.ir` / `sum10.ir` / `mem.ir` / `loopalloc.ir`: IR → `.ll` →
  clang -O0/-O2, exit codes agree with the interpreter.
- `hello.ir`: string data + write syscall, stdout checked byte for byte.
- macos-x86_64: the same IR/hello/source (including global variables) path, `clang -arch x86_64`,
  executed only with Rosetta/native x86 present.
- `--backend=native` is byte-identical to the default output.
- Non-macOS targets are explicitly rejected.

---

## 6. Next steps

1. **Support matrix**: `linux-x86_64` (needs a Linux host/SDK; on macOS first only produce `.ll`,
   without linking).
2. **Semantic alignment**: divide-by-zero, `INT64_MIN / -1`, overflow, shifts, syscall error normalization
   item by item against native; currently shift is already explicitly masked to 6 bits, divide-by-zero is still LLVM UB.
3. **Driver switch**: `--llvm-O=0|1|2|3|s|z` has been added; whether the LLVM path defaults to running only DCE
   is still undecided, and currently it stays purely opt-in.
4. **Debug info**: the mapping of `-g` and Zincar line numbers; currently `.ll` carries no `!dbg`.

---

## 7. Reproduction

```sh
export PATH="<python3.12>:$PATH"
bin/zincar build examples/fib.zcr -o /tmp/fib   # refresh the toolchain first

.build/zincar1.aarch64 app.zcr --backend=llvm --target=macos-aarch64 > app.ll
clang -O2 -nostartfiles -Wl,-e,_start -Wl,-stack_size,0x1400000 \
      -Wno-override-module app.ll -o app
./app

# macos-x86_64: libc main entry, ordinary linking
.build/zincar1.aarch64 app.zcr --backend=llvm --target=macos-x86_64 > appx.ll
clang -arch x86_64 -O2 -Wno-override-module appx.ll -o appx
```

`bin/zincar build app.zcr --backend=llvm -o app` wraps the three steps above into one.