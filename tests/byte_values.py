"""Native behavior, sealed aliases and allocator-fault trace for byte values."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/byte-values.zcr")
RANGE = Path("tests/fixtures/byte-snapshot-range.zcr")
TRACE = ROOT / "ir" / "test_memory_events.py"

CASES = (
    ("let a=byte_value(); let s=byte_snapshot(a); return bytes_write(s, 0, 2);",
     b"cannot modify a read-only byte snapshot"),
    ("let a=byte_value(); let s=byte_snapshot(a); let pair: [2]u8 = [1, 2]; return bytes_append(s, pair);",
     b"cannot modify a read-only byte snapshot"),
    ("let a=byte_value(); let escaped: readonly u8[]=bytes_view(a); return len(escaped);",
     b"must not escape"),
    ("let a=byte_value(); return bytes_write(a, 0, bytes_read(a, 0));",
     b"mutably borrowed"),
    ("let a=byte_value(); var copy=a; return 0;",
     b"may only be named directly"),
    ("let a=byte_value(); return bytes_reserve(a, 10);",
     b"expected a named local owned byte buffer"),
    ("let a=owned_bytes(); let s=byte_snapshot(a); return 0;",
     b"byte_snapshot requires a byte value or snapshot"),
    ("let a=byte_value(); return bytes_append(a, bytes_view(a));",
     b"mutably borrowed"),
    ("let a=byte_value(); if (1) { let snapshot=byte_snapshot(a); return 0; } return 1;",
     b"require a direct safe function body"),
    ("let a=byte_value(); return bytes_narrow(a, 0, 0);",
     b"expected a named ByteSnapshot owner"),
    ("let a=owned_bytes(); return bytes_narrow(a, 0, 0);",
     b"expected a named ByteSnapshot owner"),
    ("let a=byte_value(); let s=byte_snapshot(a); let wrong: bool = true; return bytes_narrow(s, wrong, 0);",
     b"byte snapshot start must be integer"),
    ("let a=byte_value(); let s=byte_snapshot(a); return bytes_narrow(s, 0, bytes_len(s));",
     b"mutably borrowed"),
    ("let a=byte_value(-1); return 0;",
     b"nonnegative integer literal"),
)


def exercise(compiler, root, target, work, *, build, env=None):
    def process(args, *, cwd=work, data=None):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True,
                              input=data, timeout=90)

    def emit(source, flags=()):
        return process([compiler, source.as_posix(), "--safe", "--emit=ir", "--target=" + target,
                        "--stdlib-root=" + (root / "lib").as_posix(), *flags], cwd=root)

    def traces(ir, *cases):
        flags = [part for want, size, match in cases
                 for part in ("--case", str(want), str(size), str(match))]
        p = process([sys.executable, "-I", "-B", TRACE, *flags], data=ir)
        assert (p.returncode, p.stderr) == (0, b""), p
        return json.loads(p.stdout)

    for name, flags in (("byte-values", ()), ("byte-values-opt", ("--opt",))):
        exe = build(name, FIXTURE, *flags)
        result = process([exe])
        assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), result

        ir = emit(FIXTURE, flags)
        assert (ir.returncode, ir.stderr) == (0, b"") and ir.stdout, ir
        prefix = [["alloc", 18], ["alloc", 20], ["free", 18], ["alloc", 24], ["free", 20]]
        # Retain/read and exclusive set/push within capacity add no mappings.
        # Two shared edits each detach once; final owners release each map.
        normal, first_oom, shared_oom = traces(ir.stdout, (42, -1, 0),
                                                (2, 18, 0), (7, 24, 2))
        assert normal == prefix + [
            ["alloc", 24], ["alloc", 24], ["free", 24], ["free", 24], ["free", 24],
            ["alloc", 18], ["free", 18], ["alloc", 18],
            ["alloc", 19], ["alloc", 22], ["free", 19], ["free", 22], ["free", 18],
        ]
        assert first_oom == [["oom", 18]]
        assert shared_oom == prefix + [
            ["oom", 24], ["free", 24],
        ]

    # Allocation-free retains/narrowing and the exact base address passed
    # to free are validated by track_free in the interpreter harness.
    for name, flags in (("byte-snapshot-range", ()), ("byte-snapshot-range-opt", ("--opt",))):
        exe = build(name, RANGE, *flags)
        result = process([exe])
        assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), result
        ir = emit(RANGE, flags)
        assert (ir.returncode, ir.stderr) == (0, b"") and ir.stdout, ir
        prefix = [["alloc", 28], ["alloc", 28], ["free", 28], ["alloc", 17]]
        observed, first_oom, second_oom = traces(ir.stdout, (42, -1, 0),
                                                 (7, 19, 0), (8, 20, 1))
        assert observed == prefix + [
            ["alloc", 19], ["alloc", 20], ["free", 17], ["free", 20], ["free", 19],
            ["free", 28], ["alloc", 20], ["alloc", 17], ["free", 17], ["free", 20],
        ], observed
        assert first_oom == prefix + [
            ["oom", 19], ["free", 17], ["free", 28],
        ]
        assert second_oom == prefix + [
            ["alloc", 19], ["oom", 20], ["free", 17], ["free", 19], ["free", 28],
        ]
    print("BYTE SNAPSHOT RANGE PASS: zero-copy retain, bounds, provenance, compact OOM")

    source = work / "byte-values-reject.zcr"
    for body, diag in CASES:
        source.write_text("fn main() i64 {" + body + "}\n", encoding="ascii")
        failed = emit(source)
        assert failed.returncode == 1 and not failed.stdout and diag in failed.stderr, failed

    source.write_text(
        "fn wrong() ByteSnapshot { let rows=byte_value(); return rows; }\n"
        "fn main() i64 { return 0; }\n", encoding="ascii")
    failed = emit(source)
    assert failed.returncode == 1 and b"expected a named ByteSnapshot owner" in failed.stderr, failed

    source.write_text(
        "fn probe(a: scoped readonly u8[], v: i64) i64 { return v; }"
        "fn main() i64 { let a = byte_value();"
        " return probe(bytes_view(a), bytes_write(a, 0, 42)); }\n",
        encoding="ascii")
    failed = emit(source)
    assert failed.returncode == 1 and b"in use by a scoped byte view" in failed.stderr, failed
    source.write_text(
        "fn probe(a: scoped readonly u8[], v: i64) i64 { return v; }"
        "fn main() i64 { let a=byte_value(); let s=byte_snapshot(a);"
        " return probe(bytes_view(s), bytes_narrow(s, 0, 0)); }\n",
        encoding="ascii")
    failed = emit(source)
    assert failed.returncode == 1 and b"in use by a scoped byte view" in failed.stderr, failed
    print("BYTE VALUES PASS: native/IR copy-on-write, sealed owning snapshot, OOM atomicity")


def main():
    target, compiler = {
        ("linux", "x86_64"): ("linux-x86_64", "zincar1"),
        ("darwin", "arm64"): ("macos-aarch64", "zincar1.aarch64"),
        ("darwin", "x86_64"): ("macos-x86_64", "zincar1.macos"),
    }[(sys.platform, platform.machine())]
    with tempfile.TemporaryDirectory(prefix="zincar-byte-values-") as directory:
        work = Path(directory)

        def build(name, source, *flags):
            exe = work / name
            subprocess.run([ROOT / "bin/zincar", "build", source, "--safe", *flags, "-o", exe],
                           cwd=ROOT, check=True, timeout=90)
            return exe

        exercise(ROOT / ".build" / compiler, ROOT, target, work, build=build)


if __name__ == "__main__":
    main()
