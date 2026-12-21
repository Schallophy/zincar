"""Pinned AST chunks and growing standalone source and directory storage."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from generic_functions import CLI, COMPILER, ROOT, run, write


def check():
    with TemporaryDirectory(prefix="zincar-ast-chunks-") as d:
        work = Path(d)
        src = write(work, "cross-chunk", """const N = 5;
enum Slot<T> { V(T) }
fn width<T>(x:T) i64 { return sizeof(T); }
fn answer() Slot<i32> {
""" + ("    0;\n" * 126) + """
    let data:[-(-N) + sizeof(i8)]u8 = [];
    let v:i8 = 0;
    return Slot<i32>.V((len(data) + width(v) + 35).trunc_i32());
}
fn main() i64 {
    match (answer()) { case V(x) { return x; } }
}
""")
        # Both compiler entry points see expression-bound nodes straddling chunks.
        exe = work / "native"
        run(CLI, "build", src, "--safe", "--opt", "-o", exe)
        run(exe, code=42)
        dump = work / "astdump"
        run(CLI, "build", ROOT / "compiler/astdump.zcr", "--raw", "--stack=compiler", "-o", dump)
        output = run(dump, src).stdout
        assert "un -" in output and "var-ref N" in output and "sizeof i8" in output, output[-1500:]
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", src, "--target=" + target, "--safe", "-o", work / target)
        # The fixed body prefix and tail account for six nodes. Each
        # additional flat expression statement accounts for two nodes.
        for total in (81920, 98304):
            body = "fn main() i64 {\n" + ("0;\n" * ((total - 6) // 2)) + "{}\n"
            maximum = write(work, "maximum", body + "return 42;\n}\n")
            used = run(COMPILER, maximum, "--capacity-usage").stdout.split()
            assert used[3:6] == ["-", str(total), "-"], used
            run(CLI, "build", maximum, "-o", exe)
            run(exe, code=42)
        # Deep unary recursion and the slab budget are independent. The
        # parser and pretty-printer must not rely on the ordinary app stack.
        deep = write(work, "deep", "fn main(x) { return " + "-" * 98000 + "x; }\n")
        assert "var-ref x" in run(dump, deep).stdout
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", maximum, "--target=" + target, "-o", work / ("max-" + target))
        over = write(work, "overflow", body + "{}\nreturn 42;\n}\n")
        usage = run(COMPILER, over, "--capacity-usage").stdout.split()
        assert int(usage[4]) > 98304 and usage[5] == "-", usage
        run(CLI, "build", over, "-o", exe)
        run(exe, code=42)
        assert "(return\n(int 42))" in run(dump, over).stdout

        # Padding crosses both former raw-source quotas without changing the tree.
        baseline = write(work, "small", "fn main() i64 { return 42; }\n")
        expected = run(dump, baseline).stdout
        for size in (524288, 524289, 1048576, 1048577, 2 * 1048576):
            padded = work / "padded.zcr"
            code = baseline.read_text()
            padded.write_text(code + "//" + "x" * (size - len(code) - 2))
            for mode in ((), ("--expanded",)):
                assert run(dump, padded, *mode).stdout == expected, (size, mode)

        # A pipe has no regular-file size hint and exercises repeated growth.
        streamed = subprocess.run([str(dump), "/dev/stdin"],
                                  input=baseline.read_text() + "//" + "x" * (2 * 1048576),
                                  capture_output=True, text=True, timeout=90)
        assert streamed.returncode == 0, streamed.stderr
        assert streamed.stdout == expected
        invalid = write(work, "large-invalid", "//" + "x" * 1048577 +
                        "\nfn main() { return }\n")
        result = run(dump, invalid, code=1)
        assert "syntax error" in result.stderr and ":2:" in result.stderr, result.stderr

        # More than two former node budgets, several directory doublings and
        # array-bound ordinals that refer to nodes in the newly added pages.
        statements = 100000
        growing = write(work, "growing", "const N = 5;\nfn main() i64 {\n" +
                        "0;\n" * statements +
                        "let a:[-(-N) + sizeof(i8)]u8 = [];\nreturn 42;\n}\n")
        output = run(dump, growing).stdout
        assert output.count("(int 0)") == statements, output[-2000:]
        assert "var-ref N" in output and "sizeof i8" in output, output[-2000:]
        assert "(return\n(int 42))" in output, output[-2000:]
        assert run(dump, growing, "--expanded").stdout == output

        missing = run(dump, work / "missing.zcr", code=1)
        assert "cannot read file" in missing.stderr, missing.stderr


if __name__ == "__main__":
    check()
