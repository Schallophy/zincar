"""Native release smoke inventory shared by Linux, macOS arm64 and Windows x64.

Windows invokes run_core with the source-installed compiler in windows_install.py.
The independent cold bootstrap never consumes that installation.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import platform
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path("tests/fixtures")
PROJECT = Path("experiments/real-project")
LINE_READER_EXAMPLES = Path("experiments/line-reader")
GROWING_LINE_EXAMPLE = Path("experiments/growing-line-reader/growing-probe.zcr")
JSONL_ACTIVE = Path("examples/jsonl-active.zcr")
# name, source, whether the program exercises real file cleanup
CHECKED = (
    ("generic-functions", FIXTURES / "generics-first.zcr", False),
    ("generic-enums", FIXTURES / "generic-enums.zcr", False),
    ("generic-enum-templates", FIXTURES / "generic-enum-templates.zcr", False),
    ("record-local", FIXTURES / "record-local.zcr", False),
    ("range-for", FIXTURES / "range-for.zcr", False),
    ("range-legacy", FIXTURES / "range-legacy.zcr", False),
    ("compound-assignment", FIXTURES / "compound-assign.zcr", False),
    ("compound-widths", FIXTURES / "compound-widths.zcr", False),
    ("record-function", FIXTURES / "record-fn.zcr", False),
    ("record-nested", FIXTURES / "record-nested.zcr", False),
    ("value-semantics", FIXTURES / "value-semantics.zcr", False),
    ("defer", FIXTURES / "defer-first.zcr", True),
    ("propagation", FIXTURES / "propagation-first.zcr", True),
    ("safe-buffer", FIXTURES / "safe-buffer.zcr", False),
    ("slice-u16", FIXTURES / "slice-u16.zcr", False),
    ("borrow-mut", FIXTURES / "borrow-mut.zcr", False),
    ("borrow-try", FIXTURES / "borrow-try.zcr", False),
    ("borrow-fields", FIXTURES / "borrow-fields.zcr", False),
    ("methods", FIXTURES / "methods.zcr", False),
    ("owned-bytes", FIXTURES / "owned-bytes.zcr", False),
    ("zinui-headless", Path("experiments/zinui/smoke.zcr"), False),
)
DECIMAL = FIXTURES / "decimal.zcr"
F64_FORMAT = FIXTURES / "f64/format.zcr"
F64_FORMAT_CASE = FIXTURES / "f64/case_f64_format.zcr"
F64_PARSE = FIXTURES / "f64/parse.zcr"
F32_TYPED = FIXTURES / "f32/typed.zcr"
F32_FORMAT = FIXTURES / "f32/format.zcr"
F32_PARSE = FIXTURES / "f32/parse.zcr"
MATH_FIXTURE = FIXTURES / "math.zcr"
TRANSCEND_FIXTURE = FIXTURES / "transcend.zcr"
NUMERIC_GROUP = FIXTURES / "numeric_cases/group.zcr"
NUMERIC_MODULES = tuple(FIXTURES / "numeric_cases" / ("case_" + name + ".zcr")
                        for name in ("f32_parse", "f64_parse", "math", "transcend"))
CHECKED_INT = FIXTURES / "checked-int.zcr"
SCALAR_CONVERSIONS = FIXTURES / "scalar-conversions.zcr"
COMPOUND_WIDTHS = FIXTURES / "compound-widths.zcr"
U64_ORDER = FIXTURES / "u64-order.zcr"
U64_OPS = FIXTURES / "u64-ops.zcr"
STDIO = FIXTURES / "stdio-first.zcr"
FSTRING = FIXTURES / "fstring.zcr"
FSTRING_F64 = FIXTURES / "fstring_f64.zcr"
FSTRING_F32 = FIXTURES / "fstring_f32.zcr"
FSTRING_GROUP = FIXTURES / "fstring_cases/group.zcr"
FSTRING_MODULES = tuple(FIXTURES / "fstring_cases" / ("case_" + name + ".zcr")
                        for name in ("fstring", "fstring_f32", "fstring_f64"))
JSON = FIXTURES / "json.zcr"
UTC_TIMESTAMP = FIXTURES / "time_timestamp.zcr"
STDIO_FILE = FIXTURES / "stdio-file.zcr"
OWNED_VIEW = FIXTURES / "owned-bytes-view.zcr"
OWNED_FILE_WRITE = FIXTURES / "owned-file-write.zcr"
FILE_BORROW = FIXTURES / "file-borrow.zcr"
DIRECTORY_OPEN = FIXTURES / "directory-open.zcr"
PATH_BYTES = FIXTURES / "path-bytes.zcr"
LINE_FILTER = LINE_READER_EXAMPLES / "line-filter.zcr"
ARGS = FIXTURES / "startup-args.zcr"
ARGS_MANY = FIXTURES / "startup-args-many.zcr"
OPTION_RESULT = Path("examples/option-result.zcr")
JSONL = PROJECT / "zjsonl.zcr"
ZSCAN = PROJECT / "zscan.zcr"
ZCAT = Path("examples/zcat.zcr")
SOURCE_MODULES = {
    FSTRING.as_posix(): (FSTRING_MODULES[0].as_posix(),),
    FSTRING_F32.as_posix(): (FSTRING_MODULES[1].as_posix(),),
    FSTRING_F64.as_posix(): (FSTRING_MODULES[2].as_posix(),),
    FSTRING_GROUP.as_posix(): tuple(module.as_posix() for module in FSTRING_MODULES),
    "tests/fixtures/checked-int.zcr": ("lib/checked_int.zcr",),
    "tests/fixtures/f64/format.zcr": ("lib/f64_format.zcr", F64_FORMAT_CASE.as_posix()),
    "tests/fixtures/f32/format.zcr": ("lib/f32_format.zcr",),
    "tests/fixtures/f64/parse.zcr": ("lib/f64_parse.zcr", NUMERIC_MODULES[1].as_posix()),
    "tests/fixtures/f32/parse.zcr": ("lib/f32_parse.zcr", NUMERIC_MODULES[0].as_posix()),
    "tests/fixtures/math.zcr": ("lib/math.zcr", NUMERIC_MODULES[2].as_posix()),
    "tests/fixtures/transcend.zcr": ("lib/transcend.zcr", NUMERIC_MODULES[3].as_posix()),
    NUMERIC_GROUP.as_posix(): ("lib/f32_parse.zcr", "lib/f64_parse.zcr", "lib/math.zcr",
                              "lib/transcend.zcr", *(module.as_posix() for module in NUMERIC_MODULES)),
    "tests/fixtures/decimal.zcr": ("lib/decimal.zcr",),
    "tests/fixtures/local-tcp.zcr": ("lib/decimal.zcr",),
    "tests/fixtures/path-bytes.zcr": ("lib/path_bytes.zcr",),
    "tests/fixtures/line-reader.zcr": ("lib/line_reader.zcr",),
    "tests/fixtures/growing-line-fault.zcr": ("lib/line_reader.zcr",),
    "tests/fixtures/time_wall_decode.zcr": ("lib/time_wall_clock.zcr",),
    "tests/fixtures/owned-return.zcr": ("lib/utf8.zcr",),
    "tests/fixtures/owned-transfer.zcr": ("lib/utf8.zcr",),
    "tests/fixtures/utf8-owned.zcr": ("lib/utf8.zcr",),
    "tests/fixtures/utf8.zcr": ("lib/utf8.zcr",),
    "tests/fixtures/text-value.zcr": ("lib/utf8.zcr",),
    "experiments/line-reader/line-filter.zcr": ("lib/decimal.zcr", "lib/line_reader.zcr"),
    "experiments/line-reader/jsonl-transform.zcr": ("lib/line_reader.zcr",),
    "experiments/growing-line-reader/growing-probe.zcr": ("lib/line_reader.zcr",),
    "examples/jsonl-active.zcr": ("lib/decimal.zcr", "lib/line_reader.zcr"),
    "examples/text-lines.zcr": ("lib/line_reader.zcr",),
    "examples/utf8-count.zcr": ("lib/utf8.zcr",),
    "examples/zcat.zcr": ("lib/stream.zcr",),
    "experiments/real-project/zjsonl.zcr": (
        "experiments/real-project/jsonparse.zcr", "experiments/real-project/jsonchars.zcr"),
    "experiments/real-project/zjsonlint.zcr": (
        "experiments/real-project/jsonparse.zcr", "experiments/real-project/jsonchars.zcr"),
    "experiments/real-project/zjq.zcr": (
        "experiments/real-project/jsonparse.zcr", "experiments/real-project/jsonchars.zcr"),
    "vendor/xxhash/tests/portable.zcr": ("vendor/xxhash/src/xxhash.zcr",),
    "vendor/fastlz/tests/portable.zcr": ("vendor/fastlz/src/fastlz.zcr",),
    "experiments/zinui/smoke.zcr": (
        "experiments/zinui/zinui_draw.zcr", "experiments/zinui/zinui_font.zcr",
        "experiments/zinui/zinui_core.zcr", "experiments/zinui/zinui_sw.zcr",
        "experiments/zinui/zinui_gpu.zcr"),
}


def windows_sources():
    """Additional inputs absent from the source-only bootstrap staging list."""
    return (*[source for _, source, _ in CHECKED], STDIO, STDIO_FILE, FSTRING, FSTRING_F64, FSTRING_F32, FSTRING_GROUP, *FSTRING_MODULES, ARGS, ARGS_MANY, JSONL, ZSCAN,
            PROJECT / "jsonparse.zcr", PROJECT / "jsonchars.zcr",
            Path("tests/fixtures/lock.zcr"), Path("tests/fixtures/time.zcr"),
            FIXTURES / "owned-file.zcr", OWNED_FILE_WRITE, FIXTURES / "file-try.zcr",
            FILE_BORROW, DIRECTORY_OPEN, PATH_BYTES,
            JSON, OWNED_VIEW, DECIMAL, Path("lib/decimal.zcr"), CHECKED_INT, SCALAR_CONVERSIONS, F32_TYPED, F64_FORMAT, F64_FORMAT_CASE, Path("lib/f64_format.zcr"), F32_FORMAT, Path("lib/f32_format.zcr"), Path("lib/shortest_decimal.zcr"), F64_PARSE, F32_PARSE, MATH_FIXTURE, TRANSCEND_FIXTURE, NUMERIC_GROUP, *NUMERIC_MODULES, Path("lib/f64_parse.zcr"), Path("lib/f32_parse.zcr"), Path("lib/float_parse.zcr"), Path("lib/float_bigint.zcr"), Path("lib/math.zcr"), Path("lib/transcend.zcr"), Path("lib/hashmap.zcr"), Path("lib/regex.zcr"), U64_ORDER, U64_OPS, Path("lib/checked_int.zcr"),
            FIXTURES / "utf8.zcr", FIXTURES / "utf8-owned.zcr", FIXTURES / "owned-transfer.zcr", FIXTURES / "owned-return.zcr", FIXTURES / "text-value.zcr", FIXTURES / "text-swap.zcr", FIXTURES / "text-prepared-local.zcr", FIXTURES / "text-returned-snapshot.zcr",
            FIXTURES / "text-result.zcr", FIXTURES / "result-discard-explicit.zcr", FIXTURES / "text-match.zcr", Path("examples/text-prefix-result.zcr"), Path("examples/text-lines.zcr"), Path("examples/text-join.zcr"), Path("lib/utf8.zcr"), Path("examples/utf8-count.zcr"),
            FIXTURES / "encoding.zcr",
            Path("tests/fixtures/append.zcr"), FIXTURES / "atomic-replace.zcr",
            Path("tests/fixtures/time_duration.zcr"), Path("tests/fixtures/time_duration_fake.zcr"),
            Path("tests/fixtures/time_fake_clock.zcr"), UTC_TIMESTAMP,
            Path("tests/fixtures/time_wall_now.zcr"), Path("tests/fixtures/time_wall_fake.zcr"),
            Path("tests/fixtures/time_fake_wall_clock.zcr"), Path("tests/fixtures/time_wall_decode.zcr"),
            FIXTURES / "line-reader.zcr", LINE_FILTER,
            LINE_READER_EXAMPLES / "jsonl-transform.zcr",
            GROWING_LINE_EXAMPLE, FIXTURES / "growing-line-fault.zcr", JSONL_ACTIVE,
            FIXTURES / "local-tcp.zcr", Path("tests/local_tcp.py"), Path("lib/net.zcr"),
            Path("tests/std_use.py"), Path("tests/local_module_use.py"), Path("tools/now_ms.zcr"),
            Path("tests/optimizer_values.py"),
            Path("bench/developer_input.zcr"), Path("tools/pecheck.zcr"), FIXTURES / "byte-values.zcr",
            FIXTURES / "byte-snapshot-range.zcr",
            Path("vendor/xxhash/src/xxhash.zcr"), Path("vendor/xxhash/tests/portable.zcr"),
            Path("vendor/fastlz/src/fastlz.zcr"), Path("vendor/fastlz/tests/portable.zcr"),
            Path("experiments/zinui/zinui_draw.zcr"), Path("experiments/zinui/zinui_font.zcr"),
            Path("experiments/zinui/zinui_core.zcr"), Path("experiments/zinui/zinui_sw.zcr"),
            Path("experiments/zinui/zinui_gpu.zcr"))


def checkout_output(root, output):
    # Relative module/source paths belong to this installed checkout,
    # not to the parent process or a different shard.
    if not output.is_absolute():
        output = root / output
    # GetTempPath may return an 8.3 alias for ROOT, while resolving the
    # temporary output directory returns its long spelling. Canonicalize
    # both existing directories (the executable does not exist yet).
    parent = output.parent.resolve(strict=True)
    return (parent / output.name).relative_to(root.resolve(strict=True))


# Every installed case belongs to exactly one shard. Each shard receives a
# fresh copy of the same prepared source installation and its own scratch.
# Separate interpreter processes avoid runpy and process-environment races.
# Start the expensive independent interpreter workloads early rather than
# serializing them behind the other streaming and ownership assertions.
CORE_SECTIONS = ("growing-reader-ir", "cli-and-ownership", "growing-filter-ir",
                 "streaming-and-contracts", "numeric-and-modules",
                 "public-and-values", "resources")
CORE_LINUX_SECTIONS = (
    "growing-reader-ir", "cli-and-ownership", "growing-filter-ir",
    "streaming-and-contracts", "numeric", "modules", "public-and-values", "resources",
)
# These independent hosted runner lanes partition the ordinary Linux core
# inventory; each group still receives its own full prepared source copy.
CORE_LINUX_LANES = {
    "core-a": ("streaming-and-contracts", "modules", "public-and-values", "growing-filter-ir"),
    "core-b1": ("cli-and-ownership", "growing-reader-ir"),
    "core-b2": ("resources", "numeric"),
}


def linux_core_sections(lane):
    inventory = tuple(section for group in CORE_LINUX_LANES.values() for section in group)
    if sorted(inventory) != sorted(CORE_LINUX_SECTIONS) or len(set(inventory)) != len(inventory):
        raise ValueError("Linux core runner lanes must partition the complete section inventory")
    if lane == "core-b":
        return CORE_LINUX_LANES["core-b1"] + CORE_LINUX_LANES["core-b2"]
    return CORE_LINUX_LANES[lane]


def run_installed_core_shards(root, cli, *, env, compiler, growing_ir_workers,
                              native_fixture_driver, workers, linux_lane=None):
    started = time.monotonic()
    root = Path(root).resolve()
    daily_linux = sys.platform.startswith("linux") and platform.machine() == "x86_64"
    sections = CORE_LINUX_SECTIONS if daily_linux else CORE_SECTIONS
    if linux_lane is not None:
        if not daily_linux:
            raise ValueError("core runner lanes require native Linux x86-64")
        sections = linux_core_sections(linux_lane)
    compiler = Path(compiler).resolve()
    compiler_relative = compiler.relative_to(root)
    assembler = compiler.with_name(compiler.name.replace("zincar1", "zincar-as", 1))
    pair_paths = (compiler_relative, assembler.relative_to(root))
    if any(not (root / rel).is_file() or (root / rel).is_symlink() for rel in pair_paths):
        raise ValueError("installed core requires an ordinary compiler/assembler pair")
    pair_bytes = tuple((root / rel).read_bytes() for rel in pair_paths)

    def check_pair(staged):
        if any(not (staged / rel).is_file() or (staged / rel).is_symlink()
               for rel in pair_paths):
            raise AssertionError("installed core shard pair is not regular")
        if tuple((staged / rel).read_bytes() for rel in pair_paths) != pair_bytes:
            raise AssertionError("installed core shard changed the verified pair")
    with TemporaryDirectory(prefix="zincar-core-shards-") as directory:
        base = Path(directory).resolve()
        jobs = []
        for section in sections:
            staged = base / section
            # Ignore VCS metadata and interpreter bytecode only. In particular,
            # the real installed generation, manifests, sources and fixtures
            # are retained. No shard changes the original installation.
            shutil.copytree(root, staged, symlinks=True,
                            ignore=shutil.ignore_patterns(".git", "__pycache__"))
            check_pair(staged)
            relocated = []
            for item in cli:
                path = Path(item)
                if path.is_absolute():
                    try:
                        path = staged / path.resolve().relative_to(root)
                    except ValueError:
                        pass
                    relocated.append(str(path))
                else:
                    relocated.append(str(item))
            command = [sys.executable, "-I", "-B", str(ROOT / "tests/core_acceptance.py"),
                       "--installed-shard", str(staged), str(staged / compiler_relative),
                       section, str(growing_ir_workers), str(int(native_fixture_driver)),
                       *relocated]
            jobs.append((section, staged, command, base / (section + ".log")))

        def run_job(job):
            section, staged, command, log = job
            start = time.monotonic()
            with log.open("wb") as stream:
                result = subprocess.run(command, cwd=staged, env=env, stdout=stream,
                                        stderr=subprocess.STDOUT, timeout=1800)
            check_pair(staged)
            return result.returncode, time.monotonic() - start

        results = {}
        dispatch = jobs
        if daily_linux:
            # Separate the independent numeric and module/encoding workloads
            # (the previous longest local shard) and start long groups early.
            # Reports still follow the section inventory, not completion order.
            order = ("growing-reader-ir", "cli-and-ownership", "streaming-and-contracts",
                     "numeric", "modules", "public-and-values", "resources",
                     "growing-filter-ir")
            dispatch = sorted(jobs, key=lambda job: order.index(job[0]))
        with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
            pending = {job[0]: pool.submit(run_job, job) for job in dispatch}
            for section, future in pending.items():
                try:
                    results[section] = future.result()
                except Exception as exc:
                    results[section] = (1, 0.0)
                    print(f"CORE shard {section} execution failed: {exc}", flush=True)
        for section, _, _, log in jobs:
            status, elapsed = results[section]
            print(f"--- CORE shard {section} ({elapsed:.2f}s, exit {status}) ---", flush=True)
            if log.exists():
                print(log.read_text(errors="replace"), end="", flush=True)
        if any(status != 0 for status, _ in results.values()):
            raise AssertionError("one or more installed core shards failed")
    check_pair(root)
    print(f"CORE all {len(sections)} installed shards passed "
          f"({time.monotonic() - started:.2f}s elapsed)", flush=True)


def run_core(root, cli, *, env=None, compiler=None, growing_ir_workers=1,
             native_fixture_driver=False, workers=1, section=None):
    if section is not None and section not in CORE_SECTIONS + CORE_LINUX_SECTIONS:
        raise ValueError(f"unknown core section: {section}")
    if workers > 1 and section is None:
        if compiler is None:
            raise ValueError("parallel core requires an installed compiler")
        return run_installed_core_shards(
            root, cli, env=env, compiler=compiler, growing_ir_workers=growing_ir_workers,
            native_fixture_driver=native_fixture_driver, workers=workers)
    windows = sys.platform == "win32"
    system = (sys.platform, platform.machine().lower())
    target = {("win32", "amd64"): "windows-x86_64",
              ("win32", "x86_64"): "windows-x86_64",
              ("linux", "x86_64"): "linux-x86_64",
              ("darwin", "arm64"): "macos-aarch64",
              ("darwin", "x86_64"): "macos-x86_64"}.get(system)
    if target is None or sys.maxsize <= 2**32:
        raise RuntimeError(f"native core acceptance requires a supported host: {system}")
    # Put independent process checks on the shorter Linux
    # module section. Full sequential and other-platform layouts keep every check.
    process_section = "modules" if target == "linux-x86_64" else "streaming-and-contracts"
    # Existing Windows installation cases checked unoptimized output, while
    # the macOS smoke checked optimized output. Keep both existing contracts.
    language_flags = () if windows else ("--opt",)
    started = time.monotonic()
    source_installed = compiler is not None
    if compiler is None:
        compiler = root / ".build/test/zincar1"

    # Exercise the installed user executable itself for ordinary native fixtures.
    # Authenticate the isolated installation with the existing read-only validator.
    # Wrapper-specific acceptance and production checks are unchanged.
    native_driver = None
    validate_native = None
    mkexe = None
    mkexe_pair = None
    mkexe_bytes = None
    if source_installed and (native_fixture_driver or target == "macos-x86_64") and not windows:
        launcher = runpy.run_path(str(root / "bin/zincar"))
        if target in launcher["NATIVE_TARGETS"]:
            validate_native = launcher["validate_native_driver"]
            path, state, detail = validate_native(root, root / ".build", target)
            if state == "ok":
                native_driver = Path(path)
                print("CORE native fixture entry: validated installed native build driver", flush=True)
            elif state != "absent":
                raise AssertionError(f"installed native driver {state}: {detail}")
        # Without an installed native driver, use the same verified compiler,
        # assembler and mkexe as the public wrapper. Validate once per isolated
        # shard. The public CLI and LLVM cases still use the original wrapper,
        # and representative native outputs are compared.
        dispatch_disabled = (os.environ if env is None else env).get("ZINCAR_NO_NATIVE_DISPATCH") == "1"
        if (native_driver is None or dispatch_disabled) and not (root / "bootstrap.lock").exists():
            pair = (Path(compiler).resolve(),
                    Path(compiler).resolve().with_name(Path(compiler).name.replace("zincar1", "zincar-as", 1)))
            if any(not p.is_file() or p.is_symlink() for p in pair):
                raise AssertionError("installed fixture pair is not regular")
            pair_bytes = tuple(p.read_bytes() for p in pair)
            tools = launcher["Tools"](target, "native-auto")
            if tuple(Path(p).resolve() for p in (tools.c1, tools.asm)) != pair:
                raise AssertionError("fixture driver would use a different installed pair")
            tools.ensure_tools()
            mkexe = Path(tools.ensure_mkexe())
            if tuple(p.read_bytes() for p in pair) != pair_bytes or not mkexe.is_file() or mkexe.is_symlink():
                raise AssertionError("fixture driver preparation changed the installed pair")
            mkexe_pair = (pair, pair_bytes)
            mkexe_bytes = mkexe.read_bytes()
            print("CORE native fixture entry: validated installed pair and native build driver", flush=True)

    def passed(name):
        print(f"CORE PASS {name} ({time.monotonic() - started:.2f}s elapsed)", flush=True)

    def exercise(module):
        return runpy.run_path(str(ROOT / "tests" / module))["exercise"]

    with TemporaryDirectory(prefix="core acceptance ", dir=root if windows else None) as directory:
        work = Path(directory).resolve()

        def source_modules(source):
            source_path = Path(source)
            if not source_path.is_absolute():
                source_path = root / source_path
            try:
                rel = source_path.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                rel = source_path.as_posix()
            return SOURCE_MODULES.get(rel, ())

        def raw_module_flags(source):
            return ["--module-source=" + module for module in source_modules(source)]

        def build(name, source, *flags, module_sources=(), use_native_fixture=False):
            exe = work / (name + (".exe" if windows else ""))
            output = checkout_output(root, exe) if windows else exe
            listed = []
            seen = set()
            for module in (*source_modules(source), *module_sources):
                arg = str(checkout_output(root, Path(module))) if windows else str(module)
                key = os.path.normcase(os.path.abspath(root / module))
                if key not in seen:
                    seen.add(key)
                    listed.append(arg)
            module_flags = tuple(part for module in listed
                                 for part in ("--module-source", module))
            argv = [*cli, "build", source, "--safe", *flags, *module_flags, "-o", output]
            # Same argument subset as the source wrapper's native dispatch.
            # Keep LLVM, extra flags and CLI-specific callback users on the wrapper.
            if use_native_fixture and all(flag in ("--opt", "--no-opt") for flag in flags):
                if mkexe is not None:
                    argv = [mkexe, *mkexe_pair[0], target, source, output,
                            "--stdlib-root=" + str(root / "lib"), "--safe", *flags,
                            *("--module-source=" + item for item in listed)]
                elif native_driver is not None:
                    argv = [native_driver, "build", "-o", output, "--safe", *flags,
                            "--target=" + target, "--stdlib-root=" + str(root / "lib"),
                            *("--module-source=" + item for item in listed), source]
            p = subprocess.run(argv, cwd=root, env=env, capture_output=True, timeout=90)
            if p.returncode:
                raise AssertionError(
                    f"{name}: build failed ({p.returncode}): {p.stdout!r} {p.stderr!r}")
            if not exe.is_file():
                raise AssertionError(f"{name}: driver did not produce {exe}")
            return exe

        def fixture_build(name, source, *flags, module_sources=()):
            return build(name, source, *flags, module_sources=module_sources,
                         use_native_fixture=True)

        def verify(exe, *args, status=42, data=None, output=b"", errors=b""):
            p = subprocess.run([exe, *args], cwd=work, env=env, input=data,
                               capture_output=True, timeout=15)
            actual = (p.returncode, p.stdout, p.stderr)
            expected = (status, output, errors)
            if actual != expected:
                raise AssertionError(f"{exe.name} {args!r}: expected {expected!r}; got {actual!r}")

        if section is None or section == "public-and-values":
            full = work / "real ! input"
            empty = work / "empty file"
            missing = work / "missing file"
            full.write_bytes(b")")  # defer fixture expects this byte plus one
            empty.write_bytes(b"")
            if native_driver is not None or mkexe is not None:
                # Verify real wrapper dispatch and direct execution for both modes
                # and explicit modules before running the same fixture corpus.
                for name, source, flags in (
                        ("plain", FIXTURES / "record-local.zcr", ("--no-opt",)),
                        ("opt", FIXTURES / "record-local.zcr", ("--opt",)),
                        ("module", Path("vendor/xxhash/tests/portable.zcr"), ("--opt",))):
                    wrapped = build("wrapper-" + name, source, *flags)
                    direct = fixture_build("direct-" + name, source, *flags)
                    assert wrapped.read_bytes() == direct.read_bytes(), name
                    verify(wrapped)
                    verify(direct)
                print("CORE native fixture entry: wrapper/direct bytes and execution agree", flush=True)
            for name, source, uses_files in CHECKED:
                exe = fixture_build(name, source, *language_flags)
                verify(exe, *((full, empty, missing) if uses_files else ()))
                passed(name)

            # Exercise both native modes for record field address lowering.
            alternate = ("--opt",) if windows else ()
            verify(fixture_build("borrow-fields-other-mode", FIXTURES / "borrow-fields.zcr", *alternate))
            passed("borrow-fields-other-mode")

            native_tcp = runpy.run_path(str(ROOT / "tests" / "local_tcp.py"))["native_run"]
            for mode, flags in (("default", ("--no-opt",)), ("opt", ("--opt",))):
                native = fixture_build("local-tcp-" + mode, FIXTURES / "local-tcp.zcr", *flags)
                native_tcp(native, target, env=env)
            passed("local-tcp-unsupported" if windows else "local-tcp-native")

            option_file = work / "optional data"
            option_file.write_bytes(b"*")
            overlong = work / "optional oversized"
            overlong.write_bytes(b"x" * 1025)
            option = fixture_build("option-result", OPTION_RESULT)
            verify(option, option_file)
            verify(option, empty, status=0)
            verify(option, overlong, status=1)
            verify(option, missing, status=1)
            verify(option, status=2)
            passed("option-result")

            stdio = fixture_build("std-io", STDIO)
            for data in (b"", b"input", b"a\0b"):
                expected = b"|ok\n\n" + "\u8bcd😀\n\n\u8bcd😀\n\n".encode()
                verify(stdio, status=0, data=data, output=data + expected, errors=b"note\n")
            for blocked, status, prefix in (("stdout", 3, b""), ("stderr", 4, b"|ok\n")):
                with full.open("rb") as readonly:
                    streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
                    streams[blocked] = readonly
                    result = subprocess.run([stdio], input=b"", cwd=work, env=env,
                                            timeout=15, **streams)
                    assert result.returncode == status, result
                    assert (result.stdout or b"") == prefix and not result.stderr, result
            assert full.read_bytes() == b")"
            passed("std-io")
            fstring_out = (
                b"x = {pair.a}\n"
                b"x = 7\n"
                b"-128 -32768 -2147483648 -9223372036854775808\n"
                b"255 65535 4294967295 18446744073709551615\n"
                b"true false true false true\n"
                b"str=text nul=[ab]\n"
                b"field=9 idx=30\n"
                b"expr=54 call=42\n"
                b"cond=1\n"
                b"esc:\n\t\"\\A{}\n\n"
                b"text only\n"
                b"ABorder:1:3:3\n"
                b"out=3 line=6\n"
                b"raw {pair.a}\n"
                b"raw {pair.a}\n"
                b"build:-9223372036854775808:18446744073709551615:true:text:\n"
                b"CDE built=61\n"
            )
            fstring_err = b"err=3 end=4\nWtextL65535\nraw {pair.a}\n"
            if target in ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"):
                fstring_f64_out = (
                    b"0.3333333333333333\n"
                    b"4.2\n"
                    b"-0 inf -inf nan\n"
                    b"1.7976931348623157e+308 -1.7976931348623157e+308 5e-324\n"
                    b"10000\n"
                    b"bits=4607182418800017408 back=1\n"
                    b"half=0.5 paren=9\n"
                    b"0.0001 1e-05 1e+16\n"
                    b"0.3333333333333333 0.5\n"
                )
                fstring_f32_out = (
                    b"0.33333334\n"
                    b"4.2\n"
                    b"-0 inf -inf nan\n"
                    b"3.4028235e+38 -3.4028235e+38 1e-45\n"
                    b"10000\n"
                    b"bits=1065353216 back=1\n"
                    b"half=0.5 paren=9\n"
                    b"0.0001 1e-05 100000000\n"
                    b"-1.28031695e-36 -0.000106920765\n"
                    b"{x}=1\n"
                    b"ABorder=1:1:0.5\n"
                    b"0.33333334 0.5\n"
                )
                cases = ((b"fstring", fstring_out, fstring_err),
                         (b"fstring_f32", fstring_f32_out, b""),
                         (b"fstring_f64", fstring_f64_out, b""))
                group_out = b"".join(b"BEGIN " + name + b"\n" + out + b"END " + name + b"\n"
                                     for name, out, _ in cases)
                group_err = b"".join(b"BEGIN " + name + b"\n" + err + b"END " + name + b"\n"
                                     for name, _, err in cases)
                for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                    group_exe = fixture_build("fstring-group" + suffix, FSTRING_GROUP, *flags)
                    verify(group_exe, status=42, output=group_out, errors=group_err)
                passed("fstring")
                passed("fstring-f64")
                passed("fstring-f32")
            else:
                for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                    fstr_exe = fixture_build("fstring" + suffix, FSTRING, *flags)
                    verify(fstr_exe, status=42, output=fstring_out, errors=fstring_err)
                passed("fstring")
            file_io = fixture_build("std-io-file", STDIO_FILE)
            unicode_file = work / "\u8981\u8fc7\u6ee4 !.txt"
            unicode_file.write_bytes(b")")
            verify(file_io, unicode_file, missing, status=0)
            passed("std-io-file")
            file_owner_in = work / "owned-file-input"
            file_owner_in.write_bytes(b"*")
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                file_owner = fixture_build("owned-file" + suffix, FIXTURES / "owned-file.zcr", *flags)
                verify(file_owner, file_owner_in.name, "owned-file-missing", output=b"D")
            passed("owned-file")

            json_exe = fixture_build("std-json", JSON)
            verify(json_exe, status=0, output=b'{"ok":true}\n')
            passed("std-json")
            verify(fixture_build("owned-bytes-view", OWNED_VIEW, *language_flags), output=b'{"name":"Ada","ok":true}')
            passed("owned-bytes-view")

            # This runs on the actual host, including the source-installed
            # Windows driver, with the same normalized output handling as above.
            # The Windows entry must preserve quoting and normalize UTF-16 argv.
            payload = '\u8bcd 😀 "quote" ' + chr(92)
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                verify(fixture_build("std-args" + suffix, ARGS, *flags), "with space", "",
                       status=0, output=b"with space\n")
                verify(fixture_build("std-args-many" + suffix, ARGS_MANY, *flags),
                       *(["a"] * 2499), payload)
                passed("std-args" + suffix)

        if section is None or section == "resources":
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                verify(fixture_build("checked-decimal" + suffix, DECIMAL, *flags), "-42")
                passed("checked-decimal" + suffix)

            line_reader = exercise("line_reader.py")
            filter_checks = runpy.run_path(str(ROOT / "tests/line_filter.py"))
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                reader = fixture_build("line-reader" + suffix, FIXTURES / "line-reader.zcr", *flags)
                line_filter = fixture_build("line-filter" + suffix, LINE_FILTER, *flags)
                frames = fixture_build("jsonl-frames" + suffix, LINE_READER_EXAMPLES / "jsonl-transform.zcr", *flags)
                line_reader(reader, line_filter, frames, work, env=env)
                filter_checks["check_native"](line_filter, work, env)
                passed("line-reader" + suffix)

            grow_probe = runpy.run_path(str(ROOT / "experiments/growing-line-reader/verify_bench.py"))
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                grow_probe["verify_candidate"](fixture_build("growing-lines" + suffix, GROWING_LINE_EXAMPLE, *flags))
                passed("growing-line-reader" + suffix)
            jsonl_active = exercise("jsonl_active.py")
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                jsonl_active(fixture_build("jsonl-active" + suffix, JSONL_ACTIVE, *flags))
                passed("jsonl-active" + suffix)

            # Linux formerly ran both native modes plus LLVM; the LLVM leg remains
            # a separate richer/platform-specific gate. Run both native modes here.
            jsonl = exercise("jsonl_stats.py")
            for name, flags in (("jsonl", ("--no-opt",)), ("jsonl-opt", ("--opt",))):
                jsonl(fixture_build(name, JSONL, *flags))
                passed(name)

            scan = fixture_build("zscan", ZSCAN)
            exercise("zscan_smoke.py")(scan, root, work, "native core acceptance", env=env)
            passed("zscan")
            cat_work = work / "zcat smoke"
            cat_work.mkdir()
            exercise("zcat_smoke.py")(fixture_build("zcat", ZCAT), cat_work, env=env)
            passed("zcat")
            lock_exe = fixture_build("std-lock", Path("tests/fixtures/lock.zcr"), *language_flags)
            exercise("lock.py")(lock_exe, work, env=env)
            passed("std-lock")
            exercise("lock_ir.py")(sys.executable, ROOT, work, env=env)
            passed("ir-std-lock")
            time_exe = fixture_build("std-time", Path("tests/fixtures/time.zcr"), *language_flags)
            exercise("time.py")(time_exe, work, env=env)
            passed("std-time")
            duration = runpy.run_path(str(ROOT / "tests/time_duration.py"))
            real, fake, fake_modules = duration["sources"](root, work)
            cases = (("std-time-duration", real, True, ()),
                     ("std-time-injected", fake, False, fake_modules))
            for name, source, actual_clock, module_paths in cases:
                source_arg = checkout_output(root, source) if windows else source
                module_args = tuple(arg for path in module_paths
                                    for arg in ("--module-source",
                                                str(checkout_output(root, path) if windows else path)))
                exe = fixture_build(name, source_arg, *language_flags, *module_args)
                duration["run"]([exe], work, env, actual_clock)
                passed(name)
            duration["run_interpreted"](root, work, compiler, target, cases, env)
            if source_installed:
                exercise("now_ms.py")(root, cli, env=env)
                passed("now-ms-script")
                exercise("developer_input.py")(root, cli, env=env)
                passed("developer-input-script")
                exercise("pecheck_script.py")(root, cli, env=env)
                passed("pecheck-script")
        if section is None or section in ("numeric-and-modules", "numeric"):
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                verify(fixture_build("f64-format" + suffix, F64_FORMAT, *flags), status=42)
                passed("f64-format" + suffix)
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                verify(fixture_build("f32-format" + suffix, F32_FORMAT, *flags), status=42)
                passed("f32-format" + suffix)
            # Pure numeric fixtures retain their complete independent case bodies.
            # One compiled batch per mode verifies all four return 42 with no output.
            numeric_labels = ("f64-parse", "f32-parse", "math", "transcend")
            for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                verify(fixture_build("numeric-group" + suffix, NUMERIC_GROUP, *flags), status=42)
                for label in numeric_labels:
                    passed(label + suffix)
                if not windows:
                    verify(fixture_build("numeric-group" + suffix + "-llvm", NUMERIC_GROUP,
                                         "--backend=llvm", *flags), status=42)
                    for label in numeric_labels:
                        passed(label + suffix + "-llvm (LLVM)")
            for label, fixture, status in (("checked-int", CHECKED_INT, 0),
                                           ("scalar-conversions", SCALAR_CONVERSIONS, 42),
                                           ("compound-widths", COMPOUND_WIDTHS, 42),
                                           ("u64-order", U64_ORDER, 42),
                                           ("u64-ops", U64_OPS, 42)):
                for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                    name = label + suffix
                    verify(fixture_build(name, fixture, *flags), status=status)
                    ir = work / (name + ".ir")
                    result = subprocess.run(
                        [compiler, fixture.as_posix(), "--safe", "--emit=ir", "--target=" + target,
                         "--stdlib-root=" + (root / "lib").as_posix(), *flags,
                         *raw_module_flags(fixture)],
                        cwd=root, env=env, capture_output=True, timeout=90, check=True)
                    assert result.stdout and not result.stderr, result
                    ir.write_bytes(result.stdout)
                    driver = ("import importlib,sys; sys.path.insert(0,sys.argv[1]); "
                              "sys.exit(importlib.import_module('ir.interp').main(['interp.py',sys.argv[2]]))")
                    result = subprocess.run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), ir],
                                            cwd=work, env=env, capture_output=True, timeout=30)
                    assert (result.returncode, result.stdout, result.stderr) == (status, b"", b""), result
                    passed(name + " (native and interpreted)")
                if label in ("scalar-conversions", "compound-widths") and not windows:
                    for suffix, flags in (("-llvm", ("--backend=llvm", "--no-opt")),
                                          ("-llvm-opt", ("--backend=llvm", "--opt"))):
                        verify(fixture_build(label + suffix, fixture, *flags), status=status)
                        passed(label + suffix + " (LLVM)")
            if target in ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"):
                for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
                    name = "f32-typed" + suffix
                    verify(fixture_build(name, F32_TYPED, *flags), status=42)
                    passed(name)
                    ir = work / (name + ".ir")
                    result = subprocess.run(
                        [compiler, F32_TYPED.as_posix(), "--safe", "--emit=ir", "--target=" + target,
                         "--stdlib-root=" + (root / "lib").as_posix(), *flags],
                        cwd=root, env=env, capture_output=True, timeout=90, check=True)
                    assert result.stdout and not result.stderr, result
                    ir.write_bytes(result.stdout)
                    driver = ("import importlib,sys; sys.path.insert(0,sys.argv[1]); "
                              "sys.exit(importlib.import_module('ir.interp').main(['interp.py',sys.argv[2]]))")
                    result = subprocess.run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), ir],
                                            cwd=work, env=env, capture_output=True, timeout=30)
                    assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), result
                    passed(name + " (native and interpreted)")
                    if not windows:
                        verify(fixture_build(name + "-llvm", F32_TYPED, "--backend=llvm", *flags), status=42)
                        passed(name + "-llvm (LLVM)")
        if section is None or section in ("numeric-and-modules", "modules"):
            exercise("std_use.py")(compiler, root, target, work, build=build, env=env,
                                   relative=(lambda p: checkout_output(root, p)) if windows else (lambda p: p))
            passed("std-use")
            exercise("local_module_use.py")(
                compiler, root, target, work, cli=cli, env=env,
                relative=(lambda p: checkout_output(root, p)) if windows else (lambda p: p),
            )
            passed("local-module-use")
            exercise("encoding.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("std-encoding (native and interpreted, default and opt)")
            exercise("condition_parens.py")(
                compiler, root, target, work, build=build, env=env,
                relative_output=(lambda p: checkout_output(root, p)) if windows else (lambda p: p),
            )
            passed("optional-condition-parens (native and IR-equivalent, default and opt)")
            exercise("checked_arithmetic.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("checked-arithmetic (native and interpreted, default and opt)")
            exercise("optimizer_values.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("optimizer-values (native and interpreted, default and opt)")
        if section is None or section == "cli-and-ownership":
            exercise("public_checked.py")(root, cli, work, env=env)
            passed("public-checked-default")
            if not windows:
                exercise("llvm_run_cache.py")(root, cli, work, env=env)
                passed("llvm-run-cache")
            exercise("time_timestamp.py")(compiler, root, target, work, UTC_TIMESTAMP, build=fixture_build, env=env)
            passed("std-time-timestamp (native and interpreted, default and opt)")
            exercise("time_wall.py")(compiler, root, target, work, build=fixture_build, env=env,
                                     relative_output=(lambda p: checkout_output(root, p)) if windows else (lambda p: p))
            passed("std-wall-time")
            exercise("argv_view.py")(compiler, root, target, work, build=fixture_build,
                                     cli=cli if source_installed else None, env=env)
            passed("scoped-argv-bytes")
            exercise("str_view.py")(compiler, root, target, work, build=fixture_build,
                                    cli=cli if source_installed else None, env=env)
            passed("scoped-str-bytes")
            exercise("utf8.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("checked-utf8")
            exercise("owned_transfer.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-byte-transfer")
            exercise("owned_return.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-byte-return")
            exercise("text_value.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-text")
            exercise("text_prepared_local.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-text-prepared-local")
            exercise("byte_values.py")(compiler, root, target, work, build=fixture_build, env=env)
            if source_installed:
                for fixture in ("byte-values.zcr", "byte-snapshot-range.zcr"):
                    run = subprocess.run([*cli, "run", FIXTURES / fixture], cwd=root,
                                         env=env, capture_output=True, timeout=30)
                    assert (run.returncode, run.stdout, run.stderr) == (42, b"", b""), run
            passed("byte-values")
        if section is None or section == "streaming-and-contracts":
            file_borrow = runpy.run_path(str(ROOT / "tests/file_borrow.py"))
            cc_path = Path(compiler)
            assembler = cc_path.with_name(cc_path.name.replace("zincar1", "zincar-as", 1))
            exercise("branch_relax.py")(assembler, root, work, env=env)
            passed("x86-short-branches")
            xxhash = Path("vendor/xxhash/tests/portable.zcr")
            for name, flags in (("vendor-xxhash", ("--no-opt",)), ("vendor-xxhash-opt", ("--opt",))):
                app = fixture_build(name, xxhash, *flags)
                p = subprocess.run([app], cwd=work, env=env, capture_output=True, timeout=30)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
            if source_installed:
                p = subprocess.run([*cli, "check", xxhash, "--safe",
                                    *tuple(part for module in SOURCE_MODULES[xxhash.as_posix()]
                                           for part in ("--module-source", module))],
                                   cwd=root, env=env, capture_output=True, timeout=30)
                assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
            passed("vendor-xxhash")
            fastlz = Path("vendor/fastlz/tests/portable.zcr")
            for name, flags in (("vendor-fastlz", ("--no-opt",)), ("vendor-fastlz-opt", ("--opt",))):
                app = fixture_build(name, fastlz, *flags)
                p = subprocess.run([app], cwd=work, env=env, capture_output=True, timeout=30)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
            if source_installed:
                p = subprocess.run([*cli, "check", fastlz, "--safe",
                                    *tuple(part for module in SOURCE_MODULES[fastlz.as_posix()]
                                           for part in ("--module-source", module))],
                                   cwd=root, env=env, capture_output=True, timeout=30)
                assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
            passed("vendor-fastlz")

            exercise("text_stream.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-text-stream")
            exercise("text_result.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-text-result")
            exercise("result_discard.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("explicit-result-discard")
            exercise("text_match.py")(compiler, root, target, work, build=fixture_build, env=env)
            passed("owned-text-match")
            exercise("path_bytes.py")(compiler, root, target, PATH_BYTES, work, build=build,
                                      cli=cli if source_installed else None, env=env)
            passed("safe-path-bytes")
            exercise("raw_handle_authority.py")(compiler, root, target, env=env)
            passed("raw-handle-authority")
            check_file = runpy.run_path(str(ROOT / "tests/owned_file.py"))
            check_file["exercise"](compiler, root, target, env=env)
            check_file["check_try_native"](work, fixture_build, env=env)
            passed("owned-file-lifecycle")
            exercise("owned_file_write.py")(compiler, root, target, work, OWNED_FILE_WRITE,
                                            build=fixture_build, env=env)
            passed("owned-file-write")
            file_borrow["exercise"](compiler, root, target, work, FILE_BORROW, build=fixture_build, env=env)
            passed("file-borrow")
            exercise("directory_open.py")(compiler, root, target, DIRECTORY_OPEN, work, build=fixture_build, env=env)
            passed("explicit-directory-open")
            exercise("source_path_identity.py")(compiler, root, target, work, env=env, build=build)
            passed("source-path-identity")
            append_exe = fixture_build("std-append", Path("tests/fixtures/append.zcr"), *language_flags)
            exercise("append.py")(append_exe, work, env=env)
            passed("std-append")
            exercise("atomic_replace.py")(compiler, root, target, work, fixture_build, env=env)
            passed("atomic-file-replace")
            exercise("append_ir.py")(sys.executable, ROOT, work, env=env)
            passed("ir-std-append")

        if section is None or section == process_section:
            if windows:
                print("CORE SKIP std-process: native Windows subprocesses are unsupported", flush=True)
            else:
                exercise("process.py")(compiler, root, target, work, build=build, env=env)
                passed("std-process (native and interpreted, default and opt)")

        if section is None or section == "growing-filter-ir":
            exercise("line_filter.py")(compiler, root, target, LINE_FILTER, env=env)
            passed("ir-growing-line-filter")

        if section is None or section == "growing-reader-ir":
            exercise("growing_line_reader.py")(compiler, root, target, env=env, workers=growing_ir_workers)
            passed("ir-growing-line-reader")

    if section is None or section == "streaming-and-contracts":
        # Keep the full platform-aware argument/help contract, once.
        subprocess.run([sys.executable, "-I", "-B", ROOT / "tests/cli_usage.py"],
                       check=True, timeout=60)
        passed("public-cli")
    if mkexe is not None:
        pair, pair_bytes = mkexe_pair
        if mkexe.read_bytes() != mkexe_bytes or tuple(p.read_bytes() for p in pair) != pair_bytes:
            raise AssertionError("installed fixture driver or pair changed during acceptance")
        print("CORE native fixture entry: fixture driver and pair unchanged", flush=True)
    if native_driver is not None:
        path, state, detail = validate_native(root, root / ".build", target)
        if state != "ok" or Path(path) != native_driver:
            raise AssertionError(f"installed native driver changed during acceptance: {state}: {detail}")
        print("CORE native fixture entry: installation still validated", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--installed-shard"]:
        if len(sys.argv) < 8 or sys.argv[4] not in CORE_SECTIONS + CORE_LINUX_SECTIONS:
            raise SystemExit("invalid installed core shard invocation")
        run_core(Path(sys.argv[2]).resolve(), sys.argv[7:], compiler=Path(sys.argv[3]).resolve(),
                 section=sys.argv[4], growing_ir_workers=int(sys.argv[5]),
                 native_fixture_driver=sys.argv[6] == "1")
        raise SystemExit(0)
    if sys.platform == "win32":
        raise SystemExit("Use tests/windows_install.py to test the freshly source-installed pair.")
    run_core(ROOT, [ROOT / "bin/zincar"])
