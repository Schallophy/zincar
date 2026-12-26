"""Exercise and report live capacity with the freshly bootstrapped native pair."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import re
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

EXPANDED_SOURCE_SCALE = 1_048_576  # multi-file expansion fixture scale, not a gate
HISTORICAL_LABEL_MAX = 16_384
FORMER_LIVE_LABEL_MAX = 20_480
TOKEN_FIXTURE_SIZE = 167936  # historical reference used as an ordinary stress size
SINGLE_SOURCE_MAX = 512 * 1024


def invoke(argv, cwd=None, check=True):
    result = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=45)
    if check and result.returncode:
        raise ValueError(f"{argv}: exit {result.returncode}, stderr: {result.stderr[:512]!r}")
    return result


def padded(main, size):
    width = 256
    rows, extra = divmod(size - len(main), width)
    return (b" " * (width - 1) + b"\n") * rows + b" " * extra + main


def parse_usage(stdout):
    if not re.fullmatch(rb"[0-9]+ - [0-9]+ - [0-9]+ (?:[0-9]+|-) [0-9]+ (?:[0-9]+|-)\r?\n", stdout):
        raise ValueError(f"invalid live capacity report: {stdout!r}")
    return [None if word == b"-" else int(word) for word in stdout.split()]


def label_program(branches):
    # The unoptimized generator assigns three labels to each if/else.
    # Keep functions small; the only budget this fixture is meant to hit
    # is module-wide generated labels, not per-function temporaries.
    head = []
    body = ["fn main() { var x = 0;"]
    for first in range(0, branches, 64):
        name = f"toggle{first // 64}"
        count = min(branches - first, 64)
        head.extend([f"fn {name}(seed) {{ var x = seed;",
                     "if (x) { x = 0; } else { x = 1; }\n" * count,
                     "return x; }"])
        body.append(f"x = {name}(x);")
    body.append(f"return 42 + x - {branches % 2}; }}")
    return "\n".join(head + body).encode("ascii")


def parse_report(output, kind):
    lines = output.decode("ascii").splitlines()
    if not lines or lines.pop(0) != f"zincar-{kind}-capacity-v1":
        raise ValueError(f"invalid {kind} capacity report header")
    result = {}
    for line in lines:
        row = re.fullmatch(r"([a-z_]+) ([0-9]+) ([0-9]+|-)", line)
        if not row or row[1] in result:
            raise ValueError(f"invalid {kind} capacity row: {line!r}")
        used, cap = int(row[2]), None if row[3] == "-" else int(row[3])
        if cap is not None and used > cap:
            raise ValueError(f"{kind} exceeded {row[1]}: {used}/{cap}")
        result[row[1]] = (used, cap)
    return result


def assembler_usage(assembler, cas, flag, cwd, *options, parallel=False):
    argv = [assembler, cas.name, flag, *options]
    if parallel:
        # Both commands read the same immutable CAS and write only stdout.
        with ThreadPoolExecutor(max_workers=2) as pool:
            report_job = pool.submit(invoke, [*argv, "--capacity-report"], cwd=cwd)
            image_job = pool.submit(invoke, argv, cwd=cwd)
            report = report_job.result().stdout
            image = image_job.result().stdout
    else:
        report = invoke([*argv, "--capacity-report"], cwd=cwd).stdout
    info = parse_report(report, "assembler")
    if info["input_bytes"][0] != cas.stat().st_size:
        raise ValueError("assembler report did not count all raw input bytes")
    # Independent fixture check: every distinct definition is stored in one
    # symbol slot. The compiler-generated CAS has no aliases/redefinitions.
    labels = {m[1] for line in cas.read_bytes().splitlines()
              if (m := re.fullmatch(rb"([A-Za-z_.][A-Za-z0-9_.]*):", line.strip()))}
    if not labels or info["symbol_slots"] != (len(labels), None):
        raise ValueError(f"assembler symbol occupancy does not match definitions: {flag}")
    if not parallel:
        image = invoke(argv, cwd=cwd).stdout
    if info["image_bytes"][0] != len(image):
        raise ValueError("assembler reports an image size different from the emitted binary")
    if ("import_slots" in info) != (flag == "--target=windows-x86_64"):
        raise ValueError("expected PE-only import metrics only for Windows")
    return info


def verify(target, compiler, assembler):
    flag = f"--target={target}"
    modules = invoke([sys.executable, "-I", "-B", "tools/tool_policy.py",
                      "--live-main-module-args"]).stdout.decode("ascii").splitlines()
    capacity_argv = [compiler, "compiler/main.zcr", flag, "--capacity-usage", *modules]
    ir_argv = [compiler, "compiler/main.zcr", flag, "--ir-arena-usage", *modules]
    self_argv = [compiler, "compiler/main.zcr", flag, *modules]
    parallel = target == "linux-x86_64"
    if parallel:
        # Keep three independent compiler invocations and their exact
        # reports; only overlap the read-only translations.
        with ThreadPoolExecutor(max_workers=3) as pool:
            capacity_job = pool.submit(invoke, capacity_argv)
            ir_job = pool.submit(invoke, ir_argv)
            self_job = pool.submit(invoke, self_argv)
            result = capacity_job.result()
            ir_result = ir_job.result()
            self_cas = self_job.result().stdout
    else:
        result = invoke(capacity_argv)
    stats = parse_usage(result.stdout)

    if stats[7] is not None or stats[6] <= 0:
        raise ValueError(f"unexpected standalone generated label limit: {stats[6:8]}")
    print(f"Compiler capacity: {stats[6]} generated IR labels (shared arena)", flush=True)
    print(f"Compiler capacity: live lexer tokens {stats[2]} (dynamic)", flush=True)
    if stats[5] is not None or stats[4] <= 0:
        raise ValueError(f"invalid live dynamic AST report: {stats[4:6]}")
    print(f"Compiler capacity: live AST nodes {stats[4]} (dynamic)", flush=True)
    # The live stress fixtures below retain the former token, AST and
    # function boundaries independently of historical compiler snapshots.
    if not parallel:
        ir_result = invoke(ir_argv)
    ir = parse_report(ir_result.stdout, "ir")
    used, budget = ir["lowering_arena_bytes"]
    if not 0 < used < budget or used % 8:
        raise ValueError(f"invalid aligned compiler IR watermark: {used}/{budget}")
    print(f"Compiler capacity: IR lowering arena {used}/{budget} bytes", flush=True)

    with tempfile.TemporaryDirectory(prefix="zincar-capacity-", dir=".") as tmp:
        work = Path(tmp)
        main = b"fn main() i64 { return 42; }"
        (work / "report.zcr").write_bytes(main)
        tiny = parse_report(invoke([compiler, "report.zcr", flag, "--ir-arena-usage"],
                                   cwd=work).stdout, "ir")
        if not 0 < tiny["lowering_arena_bytes"][0] < used:
            raise ValueError("IR report did not distinguish a tiny module from the compiler")
        for name in ("linux-x86_64", "macos-x86_64", "macos-aarch64", "windows-x86_64"):
            tflag = f"--target={name}"
            cas = work / "report.cas"
            cas.write_bytes(invoke([compiler, "report.zcr", tflag], cwd=work).stdout)
            assembler_usage(assembler, cas, tflag, work)
        # Additional ordinary definitions force repeated growth while
        # preserving the original entry point and all instruction offsets.
        grow_flag = "--target=linux-x86_64"
        seed = invoke([compiler, "report.zcr", grow_flag], cwd=work).stdout
        grow = work / "grow-symbols.cas"
        labels = b"".join(f"growth_fixture_{i}:\n".encode("ascii") for i in range(2048))
        grow.write_bytes(seed + b"\n" + labels)
        growth = assembler_usage(assembler, grow, grow_flag, work)
        if growth["symbol_slots"][0] <= 2048:
            raise ValueError("assembler did not preserve definitions across table growth")
        print("Assembler capacity: ordinary labels preserved across repeated growth", flush=True)
        # Numeric literals still resolve with every logical symbol in use.
        # Test-only budget: 16K old + 32K new buckets, 32 bytes each.
        max_symbols = 16384
        budget = (max_symbols + max_symbols * 2) * 32
        budget_flag = f"--symbol-memory-budget={budget}"
        code = b"_start:\n    mov eax, 60\n    mov edi, 42\n    syscall\n"
        definitions = b"".join(
            f"boundary_fixture_{i}:\n".encode("ascii") for i in range(max_symbols - 1)
        )
        small = work / "boundary-start.cas"
        small.write_bytes(code)
        full = code + definitions
        grow.write_bytes(full)
        fit = assembler_usage(assembler, grow, grow_flag, work, budget_flag)
        if (fit["symbol_slots"] != (max_symbols, None)
                or fit["symbol_peak_bucket_bytes"] != (budget, budget)):
            raise ValueError("assembler did not accept the exact bucket budget")
        plain = invoke([assembler, small.name, grow_flag], cwd=work).stdout
        at_limit = invoke([assembler, grow.name, grow_flag, budget_flag], cwd=work).stdout
        labels_file = work / "boundary-definitions.s"
        labels_file.write_bytes(definitions)
        companion = invoke([assembler, small.name, "--source=" + labels_file.name,
                            grow_flag], cwd=work).stdout
        if plain != at_limit or plain != companion:
            raise ValueError("extra definitions changed an otherwise identical program image")
        if target == "linux-x86_64":
            exe = work / "full-symbols"
            exe.write_bytes(at_limit)
            exe.chmod(0o755)
            if invoke([exe.resolve()], cwd=work, check=False).returncode != 42:
                raise ValueError("program at the symbol limit did not execute normally")
        grow.write_bytes(b"_start:\n    jmp ordinary_missing_name\n" + definitions)
        missing = invoke([assembler, grow.name, grow_flag, budget_flag], cwd=work, check=False)
        if (missing.returncode != 1 or missing.stdout or
                b"undefined symbol 'ordinary_missing_name" not in missing.stderr):
            raise ValueError("missing name at full capacity was not diagnosed as undefined")
        grow.write_bytes(full + b"boundary_fixture_over:\n")
        rejected = invoke([assembler, grow.name, grow_flag, budget_flag], cwd=work, check=False)
        if (rejected.returncode != 1 or rejected.stdout or
                b"symbol bucket memory budget exceeded" not in rejected.stderr):
            raise ValueError("assembler did not refuse growth beyond the explicit budget")
        if target == "linux-x86_64" and (exe.read_bytes() != plain or
                invoke([exe.resolve()], cwd=work, check=False).returncode != 42):
            raise ValueError("budget refusal did not preserve the caller's prior executable")
        for invalid_budget in ("0", "9223372036854775808", "1KiB"):
            bad_arg = invoke([assembler, small.name, grow_flag,
                              f"--symbol-memory-budget={invalid_budget}"], cwd=work, check=False)
            if (bad_arg.returncode != 2 or bad_arg.stdout or
                    b"positive decimal symbol memory budget" not in bad_arg.stderr):
                raise ValueError(f"invalid symbol budget accepted: {invalid_budget}")
        # The old proposed cap is now just a test scale, not a default.
        extra = b"".join(f"larger_fixture_{i}:\n".encode("ascii")
                         for i in range(21505 - max_symbols))
        grow.write_bytes(full + extra)
        larger = assembler_usage(assembler, grow, grow_flag, work)
        if (larger["symbol_slots"] != (21505, None) or
                larger["symbol_peak_bucket_bytes"] != (2 * budget, None)):
            raise ValueError("default table did not grow past the test scale")
        print("Assembler capacity: default grows, explicit overlap budget fits/rejects", flush=True)
        bad = work / "invalid.cas"
        bad.write_text("_start:\n  not_an_instruction\n", encoding="ascii")
        failure = invoke([assembler, bad.name, flag, "--capacity-report"], cwd=work, check=False)
        if not failure.returncode or failure.stdout:
            raise ValueError("invalid CAS did not fail without reporting partial metrics")

        cas = work / "self.cas"
        # Keep the source root relative to the repository cwd, as for ir_argv.
        # Native Windows include resolution expects the same relative form.
        if not parallel:
            self_cas = invoke(self_argv).stdout
        cas.write_bytes(self_cas)
        info = assembler_usage(assembler, cas, flag, work, parallel=parallel)
        for key, (count, limit) in info.items():
            print(f"Assembler capacity ({target}): {key} {count}/{limit if limit is not None else '-'}",
                  flush=True)

        exact = padded(main, SINGLE_SOURCE_MAX)
        (work / "at-limit.zcr").write_bytes(exact)
        (work / "over-limit.zcr").write_bytes(exact + b"\n")

        def fragments(size):
            # These are ordinary low-token functions with significant leading
            # whitespace, not trailing padding removed by the loader.
            prefix = b"fn pad_0() {\n"
            row = b" " * 4088 + b"0;\n"
            count = 3
            sum_len = size - len(main) - count
            each, extra = divmod(sum_len, count)
            source = []
            for i in range(count):
                n = each + (i < extra)
                reps, remainder = divmod(n - len(prefix) - 4, len(row))
                body = b" " * remainder + b"0;\n" + row * reps
                fragment = f"fn pad_{i}() {{\n".encode("ascii") + body + b"}"
                if len(fragment) != n or n > SINGLE_SOURCE_MAX:
                    raise ValueError("fixture fragment failed its own source budget")
                name = f"part{i}.zcr"
                (work / name).write_bytes(fragment)
                source.append(f'include "{name}";\n'.encode("ascii"))
            (work / "expanded.zcr").write_bytes(b"".join(source) + main)

        fixture_id = 0

        def run_fixture(source, *flags):
            nonlocal fixture_id
            fixture_id += 1
            if "--opt" not in flags and "--no-opt" not in flags:
                flags = (*flags, "--no-opt")
            # Absolute tool paths; fixture sources remain relative to their cwd.
            cas = work / "program.cas"
            cas.write_bytes(invoke([compiler, source, flag, *flags], cwd=work).stdout)
            # Darwin may bind an ad-hoc signature to the executed inode.
            # Keep each image distinct even when a source path repeats.
            suffix = ".exe" if target == "windows-x86_64" else ""
            exe = work / f"program-{fixture_id}{suffix}"
            exe.write_bytes(invoke([assembler, cas.name, flag], cwd=work).stdout)
            exe.chmod(0o755)
            run = invoke([exe.resolve()], cwd=work, check=False)
            if (run.returncode, run.stdout, run.stderr) != (42, b"", b""):
                raise ValueError(f"{source}: capacity executable did not return 42: {run!r}")

        # Preserve the isolated former AST ceiling witness from the historical
        # transition: ordinary short expressions/functions, below old token and
        # source limits, but more than 98,304 AST nodes. Optimization occurs
        # after lowering and discards the unused functions.
        term = b"+".join([b"0"] * 128) + b";\n"
        ast_functions = b"".join(f"fn ast_probe{i}() i64 {{\n".encode("ascii")
                                 + term * 4 + b"return 0;\n}\n" for i in range(98))
        ast_source = work / "ast-capacity-fixture.zcr"
        ast_source.write_bytes(ast_functions + b"fn main() i64 { return 42; }\n")
        ast_stats = parse_usage(invoke([compiler, ast_source.name, flag, "--capacity-usage"],
                                       cwd=work).stdout)
        if not (ast_stats[4] > 98_304 and ast_stats[5] is None
                and 0 < ast_stats[2] < 163_840 and 0 < ast_stats[0] < SINGLE_SOURCE_MAX):
            raise ValueError(f"fixture did not isolate the former AST boundary: {ast_stats}")
        run_fixture(ast_source.name, "--stack=compiler", "--opt")
        print(f"AST growth: {ast_stats[4]} nodes; current tools built and ran the boundary fixture", flush=True)

        # Over 1024 declared and reachable functions, retained under DCE with
        # inlining disabled. Explicit stack sizing runs native stack analysis.
        count = 1100
        functions = "".join(f"fn f{i}() i64 {{return 1;}}\n" for i in range(count))
        calls = "".join(f"n = n + f{i}();\n" for i in range(count))
        (work / "many-functions.zcr").write_text(
            functions + "fn main() i64 {var n = 0;\n" + calls
            + f"if (n == {count}) {{return 42;}} return 1;}}\n", encoding="ascii")
        run_fixture("many-functions.zcr", "--stack=32MiB")
        run_fixture("many-functions.zcr", "--stack=32MiB", "--opt", "--no-inline")
        print("Function metadata: 1101 reachable functions execute in both modes", flush=True)

        # Retain more concrete signatures than there are source declarations.
        # Include multiple generic specializations per template and require
        # the normal and optimized native entry points to agree.
        templates = "".join(f"fn same{i}<T>(x:T) T {{return x;}}\n" for i in range(80))
        uses = "".join(
            f"if (same{i}(s) != s || same{i}(u) != u || same{i}(w) != w) {{return 2;}}\n"
            for i in range(80)
        )
        (work / "many-specializations.zcr").write_text(
            templates + "fn main() i64 {let s:i16=-12; let u:u16=65535; let w:i64=42;\n"
            + uses + "return w;}\n", encoding="ascii"
        )
        run_fixture("many-specializations.zcr", "--stack=32MiB")
        run_fixture("many-specializations.zcr", "--stack=32MiB", "--opt", "--no-inline")
        print("Function metadata: 240 concrete generic specializations execute in both modes", flush=True)

        # Cross the former lexical cap (including EOF) without stressing AST/lowering
        # quotas: each regular assignment uses 20 tokens and two AST nodes.
        token_cap = TOKEN_FIXTURE_SIZE
        count, remainder = divmod(token_cap - 34, 20)
        if count < 1 or remainder % 2:
            raise ValueError("token fixture requires a sufficiently large even cap")
        depth = 8 + remainder // 2
        token_source = ("fn keep(x:i64) i64{return x;}\nfn main() i64{var x:i64=42;\n"
                        + "x=" + "(" * depth + "42" + ")" * depth + ";\n"
                        + "x=((((((((42))))))));\n" * (count - 1)
                        + "return keep(x);\n}")
        token_file = work / "token-limit.zcr"
        token_file.write_bytes(token_source.encode("ascii"))
        measured = parse_usage(invoke([compiler, token_file.name, flag, "--capacity-usage"],
                                      cwd=work).stdout)
        if list(measured[2:4]) != [token_cap, None]:
            raise ValueError(f"token fixture missed exact historical count: {measured}")
        run_fixture(token_file.name)
        sym_sizes = work / "sym-overlap.zcr"
        sym_sizes.write_bytes((
            'use as_symbol_sizes;\n'
            'fn main() i64 {\n'
            '  if (as_symbol_sizes::overlap_bytes(256, 512) != 24576) { return 1; }\n'
            '  if (as_symbol_sizes::overlap_bytes(1 << 56, 1 << 57) != (3 << 61)) { return 2; }\n'
            '  if (as_symbol_sizes::overlap_bytes(1 << 57, 1 << 58) != 0) { return 3; }\n'
            '  if (as_symbol_sizes::overlap_bytes(1 << 57, 1 << 57) != 0) { return 4; }\n'
            '  return 42;\n}\n').encode("ascii"))
        run_fixture(sym_sizes.name, "--module-source=../compiler/as_symbol_sizes.zcr")

        span = work / "output-span.zcr"
        span.write_bytes((
            'use as_span;\n'
            'const BIG = 9223372036854775807;\n'
            'fn main() i64 {\n'
            '  if (!as_span::fits(0, 0, 0) || !as_span::fits(4, 4, 8)) { return 1; }\n'
            '  if (as_span::fits(4, 5, 8) || as_span::fits(9, 0, 8)) { return 2; }\n'
            '  if (as_span::fits(-1, 1, 8) || as_span::fits(0, -1, 8)) { return 3; }\n'
            '  if (!as_span::fits(BIG, 0, BIG) || as_span::fits(BIG, 1, BIG)) { return 4; }\n'
            '  if (as_span::end(4, 4, 8) != 8 || as_span::end(4, 5, 8) != -1) { return 5; }\n'
            '  if (as_span::end(BIG, 0, BIG) != BIG || as_span::end(BIG, 1, BIG) != -1) { return 6; }\n'
            '  return 42;\n}\n').encode("ascii"))
        run_fixture(span.name, "--module-source=../compiler/as_span.zcr")
        arm_data = work / "lawful-arm-data.cas"
        data_bytes = 2 * 1024 * 1024 - 8
        arm_data.write_bytes(
            b'.text\n_start:\n    ret\n.data\nordinary_data:\n    .ascii "'
            + b"a" * data_bytes + b'"\n'
        )
        arm_info = assembler_usage(assembler, arm_data, "--target=macos-aarch64", work)
        if (arm_info["data_bytes"] != (data_bytes, None) or
                arm_info["rodata_bytes"] != (0, None) or arm_info["image_bytes"][1] is not None):
            raise ValueError("ordinary ARM data was not measured without a fixed image or section cap")
        print("Assembler output spans: arithmetic and exact measured ARM data", flush=True)
        branch_fits = work / "arm-branch-width.zcr"
        branch_fits.write_bytes((
            'use as_branch;\n'
            'fn main() i64 {\n'
            '  let cond = as_branch::A64_COND_REACH;\n'
            '  let branch = as_branch::A64_BRANCH_REACH;\n'
            '  if (!as_branch::fits(-1048576, cond) || '
            '!as_branch::fits(1048572, cond)) { return 1; }\n'
            '  if (as_branch::fits(-1048580, cond) || '
            'as_branch::fits(1048576, cond)) { return 2; }\n'
            '  if (!as_branch::fits(-134217728, branch) || '
            '!as_branch::fits(134217724, branch)) { return 3; }\n'
            '  if (as_branch::fits(-134217732, branch) || '
            'as_branch::fits(134217728, branch)) { return 4; }\n'
            '  if (as_branch::fits(-2, cond) || '
            'as_branch::fits(2, branch)) { return 5; }\n'
            '  return 42;\n}\n').encode('ascii'))
        run_fixture(branch_fits.name, "--module-source=../compiler/as_branch.zcr")
        first, last = (
            ".text\n.globl _start\n_start:\n    cbnz x0, forward\n"
            "back:\n    b done\nsubr:\n    ret\n",
            ".text\nforward:\n    cbnz x1, back\n    bl subr\n    b done\n"
            "done:\n    ret\n",
        )
        # Match the compiler's LF-only assembly on every host.
        (work / "arm-flat.cas").write_bytes((first + last).encode("ascii"))
        (work / "arm-head.cas").write_bytes(first.encode("ascii"))
        (work / "arm-tail.s").write_bytes(last.encode("ascii"))
        arm = "--target=macos-aarch64"
        flat = invoke([assembler, "arm-flat.cas", arm], cwd=work).stdout
        split = invoke([assembler, "arm-head.cas", "--source=arm-tail.s", arm], cwd=work).stdout
        if flat != split:
            raise ValueError("defined ARM branches changed across companion-source layout")
        offset = 32  # mach_header_64
        entry = None
        for _ in range(struct.unpack_from("<I", flat, 16)[0]):
            cmd, size = struct.unpack_from("<II", flat, offset)
            if cmd == 0x80000028:  # LC_MAIN
                entry = struct.unpack_from("<Q", flat, offset + 8)[0]
                break
            offset += size
        expected = (0xB5000060, 0x14000005, 0xD65F03C0, 0xB5FFFFC1,
                    0x97FFFFFE, 0x14000001, 0xD65F03C0)
        if entry is None or struct.unpack_from("<7I", flat, entry) != expected:
            raise ValueError("ARM forward/backward branches emitted unexpected instructions")
        invalid_branch = work / "invalid-arm-immediate.cas"
        invalid_branch.write_bytes(b".text\n_start:\n    b.ge #2\n")
        branch_error = invoke([assembler, invalid_branch.name, "--target=macos-aarch64"],
                              cwd=work, check=False)
        if (branch_error.returncode != 1 or branch_error.stdout or
                b"conditional branch displacement is unaligned or out of range" not in branch_error.stderr):
            raise ValueError("ARM immediate branch accepted a noninstruction-aligned displacement")
        print("Assembler branch checks: signed ARM edges, alignment and diagnostic", flush=True)
        token_file.write_bytes(token_source.replace("keep(x);", "keep(x,);").encode("ascii"))
        grown = parse_usage(invoke([compiler, token_file.name, flag, "--capacity-usage"],
                                   cwd=work).stdout)
        if list(grown[2:4]) != [token_cap + 1, None]:
            raise ValueError(f"token growth fixture missed historical cap +1: {grown}")
        run_fixture(token_file.name)
        print(f"Token growth: historical {token_cap} and +1 both executed", flush=True)

        # Deliberately leave room for additional downstream assembler symbols.
        # Exceeding the old compiler label limit is not a promise that the new
        # label maximum can be assembled together with function/data symbols.
        branches = HISTORICAL_LABEL_MAX // 3 + 1
        labels = 3 * branches
        source = "many-labels.zcr"
        (work / source).write_bytes(label_program(branches))
        usage = parse_usage(invoke([compiler, source, flag, "--capacity-usage"], cwd=work).stdout)
        if not HISTORICAL_LABEL_MAX < usage[6] == labels or usage[7] is not None:
            raise ValueError(f"expected {labels} generated labels without a separate limit: {usage[6:8]}")
        ir = invoke([compiler, source, flag, "--emit=ir", "--no-opt"], cwd=work).stdout
        # IR label identifiers are function-local. Compare scoped
        # definitions and ignore the reserved L0 function entry.
        ids = []
        fn = None
        for line in ir.splitlines():
            decl = re.match(rb"fn ([a-z0-9_]+)\(", line)
            label = re.fullmatch(rb"L([1-9][0-9]*):", line)
            if decl:
                fn = decl[1]
            elif label:
                ids.append((fn, int(label[1])))
        if len(ids) != labels or len(set(ids)) != labels or any(fn is None for fn, _ in ids):
            raise ValueError("lowered label definitions were lost, duplicated, or unscoped")
        run_fixture(source)
        print(f"Capacity fixture: {labels} distinct IR labels crossed the old limit and assembled; "
              "native execution returned 42 (assembler symbols are a separate limit)",
              flush=True)
        # Retain the mixed program at the former IR-label limit, not a
        # label-only assembler microfixture. Each named data function lowers
        # three additional labels; a one-iteration loop adds one vs if/else.
        data_funcs = 900
        mixed_branches, extra = divmod(FORMER_LIVE_LABEL_MAX - data_funcs * 3, 3)
        mixed_bytes = label_program(mixed_branches).replace(
            b"if (x) { x = 0; } else { x = 1; }",
            b"for (var j = 0; j < 1; j = j + 1) { x = 1 - x; }", extra)
        mixed_bytes += b"".join(
            f'\nfn p{i}() {{ let s = "body{i}-name"; return len(s); }}'.encode("ascii")
            for i in range(data_funcs)
        )
        mixed = work / "mixed-symbol-budget.zcr"
        mixed.write_bytes(mixed_bytes)
        measured = parse_usage(invoke([compiler, mixed.name, flag, "--capacity-usage"],
                                      cwd=work).stdout)
        if measured[6:8] != [FORMER_LIVE_LABEL_MAX, None]:
            raise ValueError(f"mixed workload did not reach the former label limit: {measured}")
        mixed_cas = work / "mixed-symbol-budget.cas"
        mixed_cas.write_bytes(invoke([compiler, mixed.name, flag, "--no-opt"], cwd=work).stdout)
        used, ceiling = assembler_usage(assembler, mixed_cas, flag, work)["symbol_slots"]
        if used <= FORMER_LIVE_LABEL_MAX or ceiling is not None:
            raise ValueError(f"mixed workload did not exercise dynamic growth: {used}/{ceiling}")
        run_fixture(mixed.name)
        print(f"Capacity fixture: exact {FORMER_LIVE_LABEL_MAX} IR labels, {used} assembler symbols; "
              "native execution returned 42", flush=True)

        if target == "linux-x86_64":
            print(invoke(["sh", "tools/check-label-growth.sh", compiler, assembler]).stdout.decode(),
                  end="", flush=True)

        # Exercise the historic boundary, one beyond it, and a larger tree
        # whose pinned path names cross the former 64 KiB pool.
        # Native Windows executes the same checks.
        names = ["n0.zcr"] + [f"n{i:04d}-{'p' * 80}.zcr" for i in range(1, 1024)]
        for i, name in enumerate(names):
            leaf = work / name
            if i in (511, 512, len(names) - 1):
                leaf.write_bytes(main)
                run_fixture(names[0])
            if i + 1 < len(names):
                leaf.write_bytes(f'include "{names[i + 1]}";\n'.encode("ascii"))
        leaf.write_bytes(f'include "{names[0]}";\n'.encode("ascii"))
        failed = invoke([compiler, names[0], flag], cwd=work, check=False)
        if failed.returncode != 1 or failed.stdout or b"circular include" not in failed.stderr:
            raise ValueError(f"deep include cycle failed without normal diagnostic: {failed!r}")
        print("Source growth: 512, 513, and 1024 active files executed; deep cycle rejected", flush=True)

        # Exact former decoded capacity and a byte beyond remain valid;
        # verify plain and escaped literals with native execution.
        string_budget = 256 * 1024
        blob = work / "decoded.zcr"
        prefix = b'fn main() i64 { let a: str = "' + b'a' * string_budget
        tail = b'"; let b: str = "'
        blob.write_bytes(prefix + tail + b'"; return 42; }')
        run_fixture(blob.name)
        finish = b'"; if (len(a) != 262144 || b != "b") { return 1; } return 42; }'
        for extra in (b"b", b"\\x62"):
            blob.write_bytes(prefix + tail + extra + finish)
            run_fixture(blob.name)
        blob.write_bytes(prefix + tail + b"\\x0G" + finish)
        failed = invoke([compiler, blob.name, flag], cwd=work, check=False)
        if failed.returncode != 1 or failed.stdout or b"hexadecimal digits" not in failed.stderr:
            raise ValueError(f"invalid decoded escape did not diagnose: {failed!r}")
        print("Source growth: former decoded string budget and next plain/escaped byte executed",
              flush=True)

        run_fixture("at-limit.zcr")
        run_fixture("over-limit.zcr")
        # This single file crosses two 256 KiB transfers; an exact receipt
        # must describe the whole raw file, including its last probe byte.
        invoke([compiler, "over-limit.zcr", flag, "--source-receipt=growth.receipt"], cwd=work)
        receipt = (work / "growth.receipt").read_bytes()
        record = receipt[40:]
        if (len(record) != 1056 or struct.unpack_from("<Q", receipt)[0] != 1 or
                receipt[8:40] != hashlib.sha256(record).digest() or
                record[:1024].rstrip(b"\0") != b"over-limit.zcr" or
                record[1024:] != hashlib.sha256(exact + b"\n").digest()):
            raise ValueError("multi-chunk source receipt differs from complete raw file bytes")
        print("Source growth: historical raw limit +1 executes and preserves its receipt", flush=True)
        print(f"Capacity fixture: native execution at {SINGLE_SOURCE_MAX} single-file bytes returned 42",
              flush=True)
        for expected in (420 * 1024, 600 * 1024, EXPANDED_SOURCE_SCALE, EXPANDED_SOURCE_SCALE + 1):
            fragments(expected)
            expanded = invoke([compiler, "expanded.zcr", flag, "--capacity-usage"], cwd=work)
            expanded_bytes = int(expanded.stdout.split()[0])
            if expanded_bytes != expected:
                raise ValueError(f"expanded fixture measured {expanded_bytes}; expected {expected}")
            run_fixture("expanded.zcr")
            print(f"Capacity fixture: expanded {expanded_bytes} bytes, native execution returned 42", flush=True)


if __name__ == "__main__":
    target, compiler, assembler = sys.argv[1:]
    verify(target, Path(compiler).resolve(), Path(assembler).resolve())
