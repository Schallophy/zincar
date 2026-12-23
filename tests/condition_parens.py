"""Compare legacy and optional condition delimiters on the live frontend."""
from pathlib import Path
import subprocess

# Marker pairs define precisely the parentheses removed for the bare spelling.
# The physical lines remain identical for source-mapped IR comparison.
PROGRAM = """struct Flag { x: i64 }
enum Choice { None, Some(i64) }
var calls: i64 = 0;
fn tick() i64 {
    calls = calls + 1
    return calls
}
fn set(f: Flag) i64 {
    return f.x
}
fn main() i64 {
    var n = 0
    while @Ltick() < 4@R {
        n = n + 1
    }
    while @Lfalse@R {}
    if @Ln@R {
        let answer = 40
        n = answer
    }
    if @Lfalse && tick()@R {
        return 1
    } else if @L
        n == 40 /* continuation */ &&
        set(Flag { x: 1 }) != 0
    @R
    {
        if @Lfalse@R {} else {
            n = n + 2
        }
    } else {
        return 2
    }
    if (Flag { x: 1 }.x != 1) {
        return 3
    }
    if @L!n || calls != 4@R {
        return 4
    }
    let choice = Choice.Some(n)
    match @Lchoice@R {
        case None() { return 5; }
        case Some(value) {
            if @Lvalue != n@R { return 6; }
        }
    }
    match @Lchoice@R {
        None() { return 8; }
        Some(other) {
            if @Lother != n@R { return 9; }
        }
    }
    switch @Ln@R {
        case 42 { }
        default { return 7; }
    }
    return n
}
"""

ARROW_PROGRAM = """enum Choice { None, Some(i64) }
var marked: i64 = 0
fn mark(value: i64) i64 {
    marked = value
    return 0
}
fn main() i64 {
    let value = Choice.Some(41)
    match value {
        None => return 1
        Some(found) => {
            mark(found + 1)
        }
    }
    if (marked != 42) { return 2; }
    match value {
        Some(found) => return found + 1
        None => return 3
    }
}
"""


def exercise(compiler, root, target, work, *, build, relative_output, env=None):
    source = work / "condition forms.zcr"
    arg = relative_output(source)

    def call(*flags):
        return subprocess.run(
            [compiler, Path(arg).as_posix(), "--safe", "--emit=ir",
             "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=45,
        )

    for suffix, flags in (("default", ()), ("opt", ("--opt",))):
        ir = []
        for style, left, right in (("legacy", "(", ")"), ("bare", " ", " ")):
            source.write_bytes(PROGRAM.replace("@L", left).replace("@R", right).encode("ascii"))
            result = call(*flags)
            assert result.returncode == 0 and result.stdout and not result.stderr, result
            ir.append(result.stdout)
            exe = build(f"condition-{style}-{suffix}", arg, *flags)
            ran = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
            assert (ran.returncode, ran.stdout, ran.stderr) == (42, b"", b""), ran
        assert ir[0] == ir[1], f"{suffix}: condition spellings lowered to different IR"

    for fragment, message in (
        ("if {}", b"Expected expression"),
        ("while {}", b"Expected expression"),
        ("if true {} else if {}", b"Expected expression"),
        ("if () {}", b"Expected expression"),
        ("while (true {}", b"Expected ')'(while condition)"),
        ("if true;", b"Expected '{'"),
        ("while true;", b"Expected '{'"),
        ("if 1 + {}", b"Expected expression"),
        ("if true {} else {}", None),
    ):
        source.write_text("fn main() i64 {\n    " + fragment + "\n    return 42\n}\n", encoding="ascii")
        result = call()
        if message is None:
            assert result.returncode == 0 and not result.stderr, result
        else:
            assert result.returncode != 0 and message in result.stderr, result

    enum_prefix = "enum E { A, B(i64) }\n"
    for fragment, message in (
        ("match (E.A()) { case A() {} case B(x) {} }", None),
        ("match E.A() { case A() {} case B(x) {} }", None),
        ("match E.A() { case A() {} }", b"missing match arm B"),
        ("match E.A() { A() {} B(x) {} }", None),
        ("match E.A() { A() {} case B(x) {} }", None),
        ("match E.A() { A() => { } B(x) => { } }", None),
        ("match E.A() { A => return 1; B(x) => return x; }", None),
        ("match E.A() { case A() => return 1; case B(x) => return x; }", None),
        ("match E.A() { A() = > { } B(x) => { } }", b"Expected '{'"),
        ("match E.A() { A() => }", b"Expected expression"),
        ("match E.A() { B() => { } A() => { } }", b"wrong payload count for B"),
        ("match () { case A() {} }", b"Expected expression"),
        ("match (E.A() { case A() {} }", b"Expected ')'(match)"),
        ("match { case A() {} }", b"Expected expression"),
        ("switch 1 { case 1 {} default {} }", None),
        ("switch (1) { case 1 {} default {} }", None),
        ("switch () { case 1 {} default {} }", b"Expected expression"),
        ("switch (1 { case 1 {} default {} }", b"Expected ')'(switch expression)"),
    ):
        source.write_text(enum_prefix + "fn main() i64 {\n    " + fragment + "\n    return 42\n}\n",
                          encoding="ascii")
        result = call()
        if message is None:
            assert result.returncode == 0 and not result.stderr, result
        else:
            assert result.returncode != 0 and message in result.stderr, result

    for suffix, flags in (("default", ()), ("opt", ("--opt",))):
        source.write_text(ARROW_PROGRAM, encoding="ascii")
        result = call(*flags)
        assert result.returncode == 0 and result.stdout and not result.stderr, result
        exe = build(f"match-arrow-{suffix}", arg, *flags)
        ran = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (ran.returncode, ran.stdout, ran.stderr) == (42, b"", b""), ran
