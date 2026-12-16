"""Pinned AST chunks: boundary nodes, stable ordinals, and exact cap."""
from pathlib import Path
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
    return Slot<i32>.V(len(data) + width(v) + 35);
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
        run(CLI, "build", ROOT / "compiler/astdump.zcr", "--stack=compiler", "-o", dump)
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
            assert used[3] == "-" and list(map(int, used[4:6])) == [total, 98304], used
            run(CLI, "build", maximum, "-o", exe)
            run(exe, code=42)
        # Deep unary recursion and the slab budget are independent. The
        # parser and pretty-printer must not rely on the ordinary app stack.
        deep = write(work, "deep", "fn main(x) { return " + "-" * 98000 + "x; }\n")
        assert "var-ref x" in run(dump, deep).stdout
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", maximum, "--target=" + target, "-o", work / ("max-" + target))
        over = write(work, "overflow", body + "{}\nreturn 42;\n}\n")
        for tool in (COMPILER, dump):
            result = run(tool, over, code=1)
            assert "Too many AST nodes (limit 98304)" in result.stderr, result.stderr


if __name__ == "__main__":
    check()
