"""Native Windows x64 cold bootstrap. Run via tools/bootstrap.py --cold.

Only Python, Win32 and the staged text sources are inputs. In particular no
prebuilt Zincar tool (including a Linux cross-build) is run or downloaded.
"""
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
TOOL_POLICY = runpy.run_path(str(TOOLS / "tool_policy.py"))
tool_stack_args = TOOL_POLICY["tool_stack_args"]
PYTHON = [sys.executable, "-I", "-B", "-S", "-X", "utf8"]
LEGACY = "--target=linux-x86_64"
NATIVE = "--target=windows-x86_64"


def same(left, right):
    data = left.read_bytes()
    if not data or data != right.read_bytes():
        raise ValueError(f"bootstrap mismatch: {left.name} vs {right.name}")


def report(path):
    print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(ROOT), flush=True)


def anchor_modules(cwd, kind):
    flags = TOOL_POLICY["snapshot_module_args"](cwd, kind)
    # Keep snapshot module flags within the same cmd.exe test budget used for
    # the live compiler registry, including future manifest growth.
    if flags and len(" ".join(flags)) > 8000:
        raise ValueError("snapshot compiler module arguments exceed Windows command budget")
    return flags


def bridge(cas):
    """Adapt ONLY the known two-argument entry and five syscall sites.

    The historical tools have no Win64 backend. Their unoptimized x86-64
    functions can keep their original internal calling convention. Fail
    closed if their startup or syscall sequence changes; never touch .data.
    """
    start, sep, body = cas.partition("\n\n")
    if not sep or hashlib.sha256((start + sep).encode()).hexdigest() != (
            "9985345a5d8218b9f095cdb9154ee0e10e1d31621350b1d22cbeeb9f67b9fb06"):
        raise ValueError("unknown bootstrap entry; review windows_bridge.cas")
    stack = re.search(r"mov esi, (\d+)", start).group(1)
    adapter = (TOOLS / "windows_bridge.cas").read_text(encoding="utf-8")
    ops = {"0": "read", "1": "write", "2": "open", "3": "close", "60": "exit"}
    text, data, literals = body.partition("\n.data\n")
    for number, op in ops.items():
        pattern = f"    mov rax, {number}\n    syscall\n"
        if pattern not in text:
            raise ValueError(f"missing historical {op} syscall")
        text = text.replace(pattern, f"    call __boot_{op}\n")
    if re.search(r"(?im)^\s*syscall\b", text):
        raise ValueError("unsupported syscall in historical tool")
    return adapter.replace("@STACK_BYTES@", stack) + text + data + literals


def run(tool, src, target, out, cwd, *flags):
    # Relative, ASCII arguments only in the historical bridge. No absolute
    # path to the checkout or the temp directory enters the generated CAS.
    with out.open("wb") as f:
        subprocess.run([tool, src, target, *flags], cwd=cwd, stdout=f, check=True)


def asm0(cas, target, out):
    subprocess.run([*PYTHON, ROOT / "asm0/zincaras.py", cas, target, "-o", out],
                   cwd=ROOT, stdout=subprocess.DEVNULL, check=True)


def stage(name, cwd, prefix, previous):
    print(f"Building {name} from {previous[0].parent.name if previous else 'Python seed'}",
          flush=True)
    out = ROOT / "stages" / name
    out.mkdir(parents=True)
    assembler = out / "as.exe"
    compiler = out / "main.exe"
    for path in (assembler, compiler):
        src = prefix + path.stem + ".zcr"
        cas = cwd / (path.stem + ".cas")
        if previous is None:
            subprocess.run([*PYTHON, ROOT / "cc/main.py", src, LEGACY, "--emit=asm",
                            "-o", cas], cwd=cwd, check=True)
        else:
            modules = anchor_modules(cwd, path.stem) if prefix == "compiler/" else []
            run(previous[0], src, LEGACY, cas, cwd, *modules)
            # Follow the original assembler ladder: previous as builds as,
            # new as builds main. Verify the *unmodified* output against
            # asm0 before wrapping either tool. The ELF is never executed.
            by = previous[1] if path == assembler else assembler
            run(by, cas.name, LEGACY, out / "tool.elf", cwd)
            asm0(cas, LEGACY, out / "reference.elf")
            same(out / "tool.elf", out / "reference.elf")
        adapted = bridge(cas.read_text(encoding="utf-8"))
        wrapper = path.with_suffix(".cas")
        wrapper.write_bytes(adapted.encode())
        asm0(wrapper, NATIVE, path)
        report(path)
    return compiler, assembler


def native_stage(name, cwd, prefix, previous, previous_wrapped):
    """Advance an anchor that can already emit real Win64 code."""
    print(f"Building {name} directly as Win64", flush=True)
    out = ROOT / "stages" / name
    out.mkdir(parents=True)
    assembler = out / "as.exe"
    compiler = out / "main.exe"
    cas = cwd / "native-stage.cas"
    flags = tool_stack_args(previous[0], NATIVE, wrapped=previous_wrapped)
    for path, by in ((assembler, previous[1]), (compiler, assembler)):
        modules = anchor_modules(cwd, path.stem) if prefix == "compiler/" else []
        run(previous[0], prefix + path.stem + ".zcr", NATIVE, cas, cwd, *flags, *modules)
        run(by, cas.name, NATIVE, path, cwd)
        report(path)
    cas.unlink()
    return compiler, assembler


def verify_stack(image, reserve):
    data = image.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    opt = pe + 24
    if data[pe:pe + 4] != b"PE\0\0" or struct.unpack_from("<H", data, opt)[0] != 0x20B:
        raise ValueError(f"not a PE32+ image: {image.name}")
    actual = struct.unpack_from("<QQ", data, opt + 72)
    if actual != (reserve * 1024**2, 65536):
        raise ValueError(f"{image.name}: unexpected stack reserve/commit {actual}")


def verify_public_stack(root):
    print("[7] Public Win64 stack report and hard budget", flush=True)
    driver = [os.environ["COMSPEC"], "/d", "/v:off", "/c", r"bin\zincar.cmd"]
    source = "tests/windows_probe.zcr"
    report = subprocess.run([*driver, "stack-report", source, "--raw", "--stack", "48MiB"],
                            cwd=root, capture_output=True, timeout=45)
    if report.returncode != 0:
        raise ValueError(f"public stack-report (48 MiB): expected exit 0, got "
                         f"{report.returncode}; stdout={report.stdout!r}; stderr={report.stderr!r}")

    # The compiler writes raw LF; do not rely on findstr /x's text-file line
    # handling. Check complete lines and keep the report for useful failures.
    rows = report.stdout.splitlines()
    for expected in (b"target windows-x86_64", b"reserve_bytes 50331648",
                     b"explicit_budget 1", b"unknown_reason win32-boundary"):
        if expected not in rows:
            raise ValueError(f"public stack-report (48 MiB): missing exact line {expected!r}; "
                             f"stdout={report.stdout!r}")
    minimum = re.findall(rb"(?m)^proven_minimum_bytes ([0-9]+)\r?$", report.stdout)
    if len(minimum) != 1 or not 32 * 1024**2 < int(minimum[0]) <= 48 * 1024**2:
        raise ValueError(f"public stack-report (48 MiB): unexpected proven minimum {minimum!r}")

    # Section [3] built this exact artifact via zincar.cmd with a 48 MiB
    # reserve. Check it against the separately emitted and inspected fixture.
    output = root / "custom-probe.exe"
    same(root / "probe.exe", output)
    before = output.read_bytes()
    refused = subprocess.run([*driver, "build", source, "--raw", "--stack", "32MiB", "-o", output.name],
                             cwd=root, capture_output=True, timeout=45)
    if refused.returncode != 1:
        raise ValueError(f"public build (32 MiB): expected exit 1, got {refused.returncode}; "
                         f"stdout={refused.stdout!r}; stderr={refused.stderr!r}")
    rejection = (b"zincar1: explicit native stack budget 33554432 bytes is too small: "
                 b"the unconditional entry path requires at least " + minimum[0] + b" bytes")
    if rejection not in refused.stderr.splitlines():
        raise ValueError(f"public build (32 MiB): missing exact hard-budget diagnostic "
                         f"{rejection!r}; stderr={refused.stderr!r}")
    if not output.is_file() or output.read_bytes() != before:
        raise ValueError("public build (32 MiB): rejected rebuild replaced the previous 48 MiB PE")
    print("WINDOWS-STACK-CLI PASS: 48 MiB report, 32 MiB rejection, unchanged executable", flush=True)


def run_native_suite(root, module_args, as_module_args):
    # Use the already-validated source registries from this native build, not a
    # second manifest parser launched through cmd.exe's FOR /F subprocess.
    prefix = "--module-source="
    if any(not re.fullmatch(r"--module-source=compiler/[a-z0-9_]+\.zcr", option)
           for option in (*module_args, *as_module_args)):
        raise ValueError("invalid live compiler module argument for Windows native tests")
    main_cli = " ".join("--module-source " + option[len(prefix):] for option in module_args)
    main_raw = " ".join(module_args)
    as_cli = " ".join("--module-source " + option[len(prefix):] for option in as_module_args)
    as_raw = " ".join(as_module_args)
    if (not main_raw or not as_raw or len(main_cli) > 8000 or len(main_raw) > 8000
            or len(as_cli) > 8000 or len(as_raw) > 8000):
        raise ValueError("live compiler module arguments exceed the Windows test command budget")
    env = {**os.environ, "ZINCAR_TEST_LIVE_CLI_MODULES": main_cli,
           "ZINCAR_TEST_LIVE_RAW_MODULES": main_raw,
           "ZINCAR_TEST_LIVE_AS_CLI_MODULES": as_cli,
           "ZINCAR_TEST_LIVE_AS_RAW_MODULES": as_raw}
    subprocess.run([env["COMSPEC"], "/d", "/c", r"tests\windows-native.cmd",
                    "--validated-live-modules"], cwd=root, env=env, check=True)


def native(pair, previous_wrapped):
    # This pair can emit real Win64 code. The resulting compiler/assembler
    # never include the bootstrap bridge. Use them for every fixture.
    def build(src, dest, *flags):
        cas = ROOT / "native.cas"
        run(pair[0], src, NATIVE, cas, ROOT, *flags)
        run(pair[1], cas.name, NATIVE, ROOT / dest, ROOT)
        report(ROOT / dest)

    flags = tool_stack_args(pair[0], NATIVE, wrapped=previous_wrapped, live=True)
    as_modules = TOOL_POLICY["live_as_module_args"]()
    build("compiler/as.zcr", "bin/zincar-as.exe", *flags, *as_modules)
    assembler = ROOT / "bin/zincar-as.exe"
    # Keep the same ladder as native_stage: only the first live assembler
    # depends on the frozen assembler's input capacity. Before using it for
    # the larger compiler, replay its input and require the same PE bytes.
    replay = ROOT / "native-as-replay.exe"
    run(assembler, "native.cas", NATIVE, replay, ROOT)
    same(assembler, replay)
    replay.unlink()
    print("WINDOWS-AS-LADDER PASS: frozen and current assemblers produced identical tooling", flush=True)
    pair = pair[0], assembler
    live_modules = TOOL_POLICY["live_main_module_args"]()
    build("compiler/main.zcr", "bin/zincar1.exe", *flags, *live_modules)
    pair = ROOT / "bin/zincar1.exe", assembler
    for tool in pair:
        verify_stack(tool, TOOL_POLICY["live_stack_mib"]())
    build("examples/hello.zcr", "hello.exe")
    build("examples/fib.zcr", "fib.exe", "--opt")
    build("examples/rename.zcr", "rename.exe", "--safe")
    build("examples/stat.zcr", "stat.exe", "--safe")
    build("tests/windows_probe.zcr", "probe.exe", "--stack=48MiB")
    verify_stack(ROOT / "hello.exe", 32)
    verify_stack(ROOT / "probe.exe", 48)
    tests = ROOT / "tests"
    (tests / "hello.out").write_bytes(b'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n')
    (tests / "input").write_bytes(b"in\nok")
    (tests / "err.out").write_bytes(b"err\n")
    (tests / "move.out").write_bytes(b"move me\n")
    for path in (ROOT / "bin/zincar.cmd", tests / "windows-native.cmd"):
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    run_native_suite(ROOT, live_modules, as_modules)
    verify_public_stack(ROOT)
    for first, result in ((pair[0], "c2.exe"), (pair[0], "c3.exe"), (pair[1], "a2.exe"),
                          (ROOT / "hello.exe", "again.exe"), (tests / "hello.out", "again.out")):
        same(first, ROOT / result)
        report(ROOT / result)
    print((ROOT / "again.out").read_bytes().decode("ascii"), end="")


def frozen():
    chain = (ROOT / "bootstrap.lock").read_text(encoding="utf-8")
    entries = re.findall(r"^chain = (.+)$", chain, re.MULTILINE)
    transitions = re.findall(r"^windows_native_after = (.+)$", chain, re.MULTILINE)
    if len(entries) != 1 or not re.fullmatch(r"[\w.-]+(?: [\w.-]+)*", entries[0]):
        raise ValueError("missing or invalid bootstrap.lock chain")
    names = entries[0].split()
    if len(set(names)) != len(names):
        raise ValueError("duplicate bootstrap anchor")
    if len(transitions) != 1 or transitions[0] not in names:
        raise ValueError("bootstrap.lock must name a Win64-capable anchor")
    transition = transitions[0]
    # The frozen Python loader splits include paths at '/', never '\\'.
    # Give it plain filenames from seed/ and its own byte-exact copy of $RT.
    shutil.copytree(ROOT / "rt", ROOT / "seed/rt")
    start = perf_counter()
    pair = stage("seed", ROOT / "seed", "", None)
    print(f"Bootstrap timing: Win64 Python seed {(perf_counter() - start) * 1000:.0f} ms", file=sys.stderr, flush=True)
    native_ready = False
    previous_wrapped = True
    for name in names:
        if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}-[a-f0-9]+", name):
            raise ValueError(f"invalid bootstrap anchor: {name}")
        cwd = ROOT / "bootstrap" / name / "src"
        prefix = "compiler/" if (cwd / "compiler/as.zcr").is_file() else "zincar/"
        start = perf_counter()
        if native_ready:
            pair = native_stage(name, cwd, prefix, pair, previous_wrapped)
            previous_wrapped = False
        else:
            pair = stage(name, cwd, prefix, pair)
        print(f"Bootstrap timing: Win64 anchor {name} {(perf_counter() - start) * 1000:.0f} ms",
              file=sys.stderr, flush=True)
        if name == transition:
            native_ready = True
    if previous_wrapped:
        raise ValueError("last anchor must support native Win64")
    return pair


def verify_current(pair, token_previous, token_dynamic, function_pair):
    print("Building current compiler and assembler directly as Win64", flush=True)
    start = perf_counter()
    native(pair, False)
    print(f"Bootstrap timing: Win64 current tools and native verification "
          f"{(perf_counter() - start) * 1000:.0f} ms", file=sys.stderr, flush=True)
    check = runpy.run_path(str(ROOT / "tests/bootstrap_token_anchor.py"))
    check["verify"](ROOT, "windows-x86_64", token_previous, *token_dynamic)
    check["verify_functions"](ROOT, "windows-x86_64", token_dynamic[0], *function_pair)
    for gate in ("capacity_gate.py", "stack_gate.py", "frame_gate.py", "guard_gate.py"):
        subprocess.run([*PYTHON, "tools/" + gate, "windows-x86_64",
                        "bin/zincar1.exe", "bin/zincar-as.exe"], cwd=ROOT, check=True)



def main():
    if (sys.argv[1:] != ["--staged"] or not ROOT.name.startswith("zincar-cold-")
            or (ROOT / ".git").exists()):
        raise ValueError("use python tools/bootstrap.py --cold from the checkout")
    if sys.platform != "win32":
        raise ValueError("requires native Windows x64 Python")
    pair = frozen()
    check = runpy.run_path(str(ROOT / "tests/bootstrap_token_anchor.py"))
    stages = ROOT / "stages"
    token_dynamic = stages / check["DYNAMIC"]
    function_dynamic = stages / check["FUNCTION_DYNAMIC"]
    verify_current(pair, stages / check["OLD"] / "main.exe",
                   (token_dynamic / "main.exe", token_dynamic / "as.exe"),
                   (function_dynamic / "main.exe", function_dynamic / "as.exe"))


if __name__ == "__main__":
    main()
