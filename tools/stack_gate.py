"""Inspect real native image reserves and exercise them after source bootstrap."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import runpy

SCRATCH = runpy.run_path(str(Path(__file__).with_name("bootstrap_scratch.py")))["bootstrap_scratch"]

MIB = 1024**2
TARGETS = ("linux-x86_64", "macos-x86_64", "macos-aarch64", "windows-x86_64")


def invoke(argv, code=0):
    result = subprocess.run(argv, capture_output=True, timeout=45)
    if result.returncode != code:
        raise ValueError(f"{argv}: exit {result.returncode}, wanted {code}: {result.stderr!r}")
    return result


def fields(fmt, image, off):
    return struct.unpack_from("<" + fmt, image, off)


def startup(image, target, span=80):
    if target == "linux-x86_64":
        if image[:7] != b"\x7fELF\x02\x01\x01":
            raise ValueError("expected a little-endian ELF64 image")
        entry, phoff = fields("QQ", image, 24)
        entsize, count = fields("HH", image, 54)
        for i in range(count):
            kind, _, off, va, _, file_size = fields("IIQQQQ", image, phoff + i * entsize)
            if kind == 1 and va <= entry < va + file_size:
                start = off + entry - va
                return image[start:start + span]
    else:
        if image[:4] != b"\xcf\xfa\xed\xfe":
            raise ValueError("expected a little-endian Mach-O 64 image")
        ncmds, = fields("I", image, 16)
        off = 32
        text = entry = start = None
        for _ in range(ncmds):
            cmd, size = fields("II", image, off)
            if cmd == 0x19 and image[off + 8:off + 24].rstrip(b"\0") == b"__TEXT":
                va, _, fileoff = fields("QQQ", image, off + 24)
                text = va, fileoff
            elif cmd == 0x80000028:  # LC_MAIN: file offset
                start, = fields("Q", image, off + 8)
            elif cmd == 0x5:  # LC_UNIXTHREAD, x86_THREAD_STATE64 RIP
                entry, = fields("Q", image, off + 16 + 16 * 8)
            off += size
        if start is None and entry is not None and text is not None:
            start = entry - text[0] + text[1]
        if start is not None:
            return image[start:start + span]
    raise ValueError(f"cannot locate startup in {target} image")


def expect_reserve(image, target, mib):
    size = mib * MIB
    if target == "windows-x86_64":
        pe, = fields("I", image, 0x3C)
        o = pe + 24
        if image[pe:pe + 4] != b"PE\0\0" or fields("H", image, o)[0] != 0x20B:
            raise ValueError("expected a PE32+ image")
        actual = fields("QQ", image, o + 72)
        if actual == (size, 65536):
            return
    elif target == "macos-aarch64":
        code = startup(image, target)
        # MOVZ/MOVK pairs set both the mmap size (x1) and stack top offset (x9).
        for reg in (1, 9):
            pair = struct.pack("<II", 0xD2800000 | reg,
                               0xF2A00000 | (size >> 16) << 5 | reg)
            if pair not in code:
                raise ValueError(f"{target}: no {mib} MiB reserve in startup register x{reg}")
        return
    else:
        code = startup(image, target)
        size_bytes = struct.pack("<I", size)
        if b"\xbe" + size_bytes in code and b"\x48\x81\xc0" + size_bytes in code:
            return
    raise ValueError(f"{target}: expected {mib} MiB startup reserve")


def expect_guard_reserve(image, target, mib):
    size = mib * MIB
    protected = 16384  # separately mapped; never part of the managed limit
    code = startup(image, target, 256)
    if target == "macos-aarch64":
        def pair(reg, value):
            return struct.pack("<II", 0xD2800000 | ((value & 65535) << 5) | reg,
                               0xF2A00000 | ((value >> 16) << 5) | reg)
        if pair(1, size + protected) in code and pair(9, size) in code:
            return
    else:
        if (b"\xbe" + struct.pack("<I", size + protected) in code
                and b"\x48\x81\xc0" + struct.pack("<I", size) in code):
            return
    raise ValueError(f"{target}: guard mapping changed the selected logical reserve")


def verify_auto(host, compiler, assembler, work):
    win = "windows-x86_64"
    auto = "--stack=auto"
    tiny = work / "auto-tiny.zcr"
    branch = work / "auto-branch.zcr"
    recursive = work / "auto-recursive.zcr"
    maximum = work / "auto-maximum.zcr"
    oversized = work / "auto-oversized.zcr"
    tiny.write_text("fn main() { return 42; }\n", encoding="ascii")
    branch.write_text("""
fn wide(v) { let b = alloc(2097152); put64(b, v); return get64(b); }
fn light(v) { let b = alloc(1572864); put64(b, v); return get64(b); }
fn main(h, args) {
    if (get64(args) == 1) { return wide(42); }
    return light(42);
}
""", encoding="ascii")
    recursive.write_text("""
fn visit(n) { if (n == 0) { return 42; } return visit(n - 1); }
fn main() { return visit(4); }
""", encoding="ascii")
    # Compile/inspect the near-cap fixtures only. There is no need to
    # execute a program that intentionally asks for about a GiB.
    maximum.write_text("""
fn main() { let b = alloc(1073676288); put64(b, 42); return get64(b); }
""", encoding="ascii")
    oversized.write_text("""
fn main() { let b = alloc(1073741824); put64(b, 42); return get64(b); }
""", encoding="ascii")

    def cc(source, target, *flags, code=0):
        return invoke([compiler, str(source), f"--target={target}", *flags], code)

    def assemble(source, target, name, *opts):
        cas = work / (name + ".cas")
        cas.write_bytes(cc(source, target, *opts).stdout)
        return invoke([assembler, str(cas), f"--target={target}"]).stdout

    def proposed(data):
        assert data.splitlines()[0] == b"native-stack-report 1"
        fields = dict(row.split(b" ", 1) for row in data.splitlines()[1:])
        assert fields[b"reservation_policy"] == b"auto" and fields[b"explicit_budget"] == b"0"
        reserve = int(fields[b"reserve_bytes"])
        high = int(fields[b"total_upper_bytes"])
        assert 0 < high <= reserve and reserve % MIB == 0
        assert reserve - high < MIB
        return reserve, high

    def refused(result, why):
        assert not result.stdout and b"--stack=auto" in result.stderr and why in result.stderr

    for target in TARGETS:
        if target == win:
            for opts in ((), ("--stack-report",), ("--stack-guard",)):
                refused(cc(tiny, target, auto, *opts, code=1), b"win32-boundary")
            expect_reserve(assemble(tiny, target, "win-explicit", "--stack=2MiB"), target, 2)
            print(f"Auto stack {target}: no false proof at the Win32 boundary")
            continue

        small_report = cc(tiny, target, auto, "--stack-report").stdout
        assert small_report == cc(tiny, target, auto, "--stack-report").stdout
        assert proposed(small_report)[0] == MIB
        for opts in ((), ("--opt", "--no-inline")):
            # Both branches are executable. A structural max is sufficient;
            # summing mutually exclusive callees would need more than 3 MiB.
            report = cc(branch, target, auto, "--stack-report", *opts).stdout
            reserve, high = proposed(report)
            assert 2*MIB < high < 3*MIB and reserve == 3*MIB
            expect_reserve(assemble(branch, target, "branch-" + target, auto,
                                    *opts), target, 3)
        raw = assemble(tiny, target, "tiny-" + target, auto, "--opt")
        expect_reserve(raw, target, 1)
        guarded = assemble(tiny, target, "tiny-guarded-" + target, auto, "--stack-guard")
        expect_guard_reserve(guarded, target, 1)
        max_report = cc(maximum, target, auto, "--stack-report").stdout
        assert proposed(max_report)[0] == 1024*MIB
        expect_reserve(assemble(maximum, target, "max-" + target, auto), target, 1024)
        for opts in ((), ("--stack-guard",), ("--stack-report",)):
            refused(cc(recursive, target, auto, *opts, code=1), b"recursion")
        refused(cc(oversized, target, auto, code=1), b"exceeds the supported native reserve")
        if target == host:
            plain = work / "native-auto-tiny"
            plain.write_bytes(raw)
            plain.chmod(0o755)
            invoke([str(plain.resolve())], 42)
            for flags in ((), ("--stack-guard", "--opt")):
                # Both continuations are valid under the selected cap.
                image = assemble(branch, target, "native-wide-auto", auto, *flags)
                exe = work / ("native-auto-guarded" if flags else "native-auto-wide")
                exe.write_bytes(image)
                exe.chmod(0o755)
                invoke([str(exe.resolve())], 42)
                invoke([str(exe.resolve()), "alternate"], 42)
        print(f"Auto stack {target}: 1 MiB tiny, 3 MiB branch max, unknown/out-of-range refusal")

    if host == win:
        # Windows stays fail-closed. Verify the actual batch entry accepts
        # the option and propagates the policy refusal rather than usage.
        public = [os.environ["COMSPEC"], "/d", "/c", r"bin\zincar.cmd", "build", str(tiny)]
        out = work / "auto-cli.exe"
        build = [*public, "-o", str(out), "--stack"]
        invoke(build + ["2MiB"])
        good = out.read_bytes()
        result = invoke(build + ["auto"], 1)
        assert b"win32-boundary" in result.stderr and out.read_bytes() == good
        expect_reserve(good, win, 2)
        return

    public = [sys.executable, "bin/zincar"]
    out = work / "auto-cli"
    def build(source, *flags, code=0):
        return invoke([*public, "build", str(source), "-o", str(out), *flags], code)

    for mib, flags in ((32, ()), (1, (auto,)), (2, ("--stack=2MiB",)), (32, ())):
        build(tiny, *flags)
        expect_reserve(out.read_bytes(), host, mib)
        invoke([str(out.resolve())], 42)
    good = out.read_bytes()
    denied = build(recursive, auto, code=1)
    assert b"recursion" in denied.stderr and out.read_bytes() == good
    report = invoke([*public, "stack-report", str(tiny), auto]).stdout
    assert proposed(report)[0] == MIB
    invoke([*public, "run", "--native", str(branch), auto, "--stack-guard", "--", "alternate"], 42)
    invoke([*public, "check", str(tiny), auto], 2)
    for flag in ("--emit=ir", "--backend=llvm"):
        rejected = cc(tiny, host, auto, flag, code=2)
        assert not rejected.stdout and b"native assembly output" in rejected.stderr
    print("Public POSIX auto stack: report/run, option-sensitive build and failure preservation")


def verify(host, compiler, assembler):
    with SCRATCH(prefix="zincar-stack-", dir=".") as tmp:
        work = Path(tmp)
        src, cas = work / "main.zcr", work / "main.cas"
        tiny = b"fn main() { return 42; }\n"
        src.write_bytes(tiny)

        def assemble(target, assembly):
            cas.write_bytes(assembly)
            return invoke([assembler, str(cas), f"--target={target}"]).stdout

        def image(target, *flags):
            assembly = invoke([compiler, str(src), f"--target={target}", *flags]).stdout
            return assemble(target, assembly)

        for target in TARGETS:
            for mib, flags in ((32, ()), (48, ("--stack=48MiB",)),
                               (384, ("--stack=compiler",)), (1, ("--stack=1MiB",)),
                               (1024, ("--stack=1024MiB",))):
                expect_reserve(image(target, *flags), target, mib)
            print(f"Stack {target}: 32 MiB default, 48 MiB override, 384 MiB compiler, 1/1024 MiB bounds")

        win = "windows-x86_64"
        win_args = [assembler, str(cas), f"--target={win}"]
        win_cas = invoke([compiler, str(src), f"--target={win}"]).stdout
        prefix, sep, legacy = win_cas.partition(b"\n")
        if prefix != b".stack 32" or not sep:
            raise ValueError("Win64 compiler did not declare its default")
        expect_reserve(assemble(win, legacy), win, 320)
        for directive in (b".stack 0\n", b".stack 1025\n", b".stack abc\n",
                          b".stack 32\n.stack 48\n"):
            cas.write_bytes(directive + legacy)
            result = invoke(win_args, 1)
            if result.stdout or b".stack" not in result.stderr:
                raise ValueError("invalid stack directive was not diagnosed cleanly")

        def run_image(data, name):
            path = work / (name + (".exe" if host == win else ""))
            path.write_bytes(data)
            path.chmod(0o755)
            invoke([str(path.resolve())], 42)

        run_image(image(host), "tiny")
        # The function needs 40 MiB and touches both ends; 32 MiB is not enough.
        frame = (b"fn main() { let p = alloc(41943040); "
                 b"put64(p, 19); put64(p + 41943032, 23); "
                 b"return get64(p) + get64(p + 41943032); }\n")
        src.write_bytes(frame)
        run_image(image(host, "--stack=48MiB"), "large")
        print("Stack execution: tiny/default and 40 MiB frame/override returned 42")

        verify_auto(host, compiler, assembler, work)

        for invalid in ("0MiB", "1025MiB", "12MB", "1.5MiB", "999999999999MiB", "01MiB"):
            result = invoke([compiler, str(src), f"--stack={invalid}"], 2)
            if result.stdout or b"--stack" not in result.stderr:
                raise ValueError("invalid compile stack flag was not diagnosed cleanly")
        invoke([compiler, str(src), "--backend=llvm", "--stack=48MiB"], 2)
        invoke([compiler, str(src), "--emit=ir", "--stack=48MiB"], 2)

        if host != win:
            public = [sys.executable, "bin/zincar", "build", str(src)]
            out = work / "public"
            args = public + ["-o", str(out)]
            # Reuse the exact source/output paths: changing/removing the option
            # must invalidate the build stamp rather than return a stale reserve.
            src.write_bytes(tiny)
            for mib, flags in ((32, ()), (48, ("--stack=48MiB",)), (32, ())):
                invoke(args + list(flags))
                expect_reserve(out.read_bytes(), host, mib)
                invoke([str(out.resolve())], 42)
            good = out.read_bytes()
            for invalid in ("0MiB", "1025MiB", "nope"):
                invoke(args + [f"--stack={invalid}"], 2)
            invoke(args + ["--backend=llvm", "--stack=48MiB"], 2)
            if out.read_bytes() != good:
                raise ValueError("a refused stack option altered the previous output")
            invoke([sys.executable, "bin/zincar", "run", "--native", str(src), "--stack=48MiB"], 42)
            print("Public POSIX build/run: validated reserve, option-sensitive cache and rejection")


if __name__ == "__main__":
    try:
        verify(*sys.argv[1:])
    except (AssertionError, KeyError, OSError, subprocess.TimeoutExpired, ValueError, struct.error) as exc:
        sys.exit(f"Stack policy verification failed: {exc}")
