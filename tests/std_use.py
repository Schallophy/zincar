"""Live standard use declarations through the installed compiler and launcher."""
from pathlib import Path
import subprocess

BODY = """
fn maybe(ok: bool) option::Option<i64> {
    if (ok) { return option::some(18); }
    return option::Option<i64>.None();
}
fn pick_option(ok: bool) option::Option<i64> {
    let value = maybe(ok)?;
    return option::some(value + 1);
}
fn try_number(ok: bool) result::Result<i64,i64> {
    if (ok) { return result::Result<i64,i64>.Ok(21); }
    return result::Result<i64,i64>.Err(9);
}
fn pick_result(ok: bool) result::Result<i64,i64> {
    let value = try_number(ok)?;
    return result::Result<i64,i64>.Ok(value + 1);
}
fn use(n: i64) i64 { return n; }
fn main() i64 {
    if (option::get_or(pick_option(true), 0) != 19 || option::is_some(pick_option(false))) {
        return 1;
    }
    match (pick_result(true)) {
        case Ok(n) { if (n != 22) { return 2; } }
        case Err(_) { return 3; }
    }
    match (pick_result(false)) {
        case Ok(_) { return 4; }
        case Err(e) { if (e != 9) { return 5; } }
    }
    if (io::println("use std.io") < 0) { return 6; }
    return use(local_io::answer());
}
"""

USE = ('// use std.not_a_comment_directive\n'
       '/* use std.not_a_comment_directive */\n'
       '  use\tstd.io /* keep the module name intact */\n'
       'use std.option; // line-final semicolon is optional\n'
       'use std.result\n'
       'use std.io;\n'
       'import "std.io";\n')
OLD = 'import "std:io";\nimport "std:option";\nimport "std:result";\n'


def exercise(compiler, root, target, work, *, build, env=None, relative=lambda p: p):
    work = Path(work) / "std-use"
    work.mkdir()
    (work / "std.io").write_text(
        "module local_io;\npub fn answer() i64 { return 42; }\n", encoding="ascii")
    # A same-named relative file must not supply a nonexistent standard module.
    (work / "not_registered.zcr").write_text("module not_registered;\n", encoding="ascii")
    std_root = "--stdlib-root=" + (root / "lib").as_posix()

    def source(label, text):
        f = work / (label + ".zcr")
        f.write_bytes(text.encode("ascii"))
        return f

    def preview(f, *args, standard=True):
        options = [std_root] if standard else []
        return subprocess.run([compiler, relative(f), "--safe", "--emit=ir",
                               "--target=" + target, *options, *args],
                              cwd=root, env=env, capture_output=True, timeout=45)

    for label, imports, flags in (("use-std-pure", USE, ()),
                                  ("use-std-mixed", OLD + USE, ("--opt",))):
        f = source(label, imports + BODY)
        p = preview(f, *flags)
        assert p.returncode == 0 and p.stdout and not p.stderr, p
        exe = build(label, relative(f), *flags)
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"use std.io\n", b""), p
    missing = preview(source("unconfigured-root", "use std.io\nfn main() i64 { return 0; }\n"),
                      standard=False)
    assert missing.returncode == 1 and b"configured absolute --stdlib-root" in missing.stderr, missing

    main = "\nfn main() i64 { return 0; }\n"
    for label, text, line, diagnostic in (
        ("unknown", "use std.not_registered" + main, 1, b"unknown standard module"),
        ("case-sensitive", "use std.IO" + main, 1, b"unknown standard module"),
        ("nested-path", "use std.io.extra" + main, 1, b"expected use std.<module>"),
        ("path-separator", "use std.io/other" + main, 1, b"expected use std.<module>"),
        ("relative-dot", "use std..io" + main, 1, b"expected use std.<module>"),
        ("empty", "use std." + main, 1, b"expected use std.<module>"),
        ("trailing", "use std.io other" + main, 1, b"expected use std.<module>"),
        ("function-local", "fn main() i64 {\n    use std.io;\n    return 0;\n}\n",
         2, b"use must be at top level"),
    ):
        f = source(label, text)
        failure = preview(f)
        assert failure.returncode == 1 and not failure.stdout, failure
        assert diagnostic in failure.stderr and (f.name + ":" + str(line) + ":").encode() in failure.stderr, failure

    # A declared carrier still has to match the canonical shape under the
    # selected toolchain root; using a new spelling cannot bypass the check.
    bad_kit = work / "wrong standard root"
    bad_kit.mkdir()
    (bad_kit / "option.zcr").write_text(
        "module option;\npub enum Option<T> { None, Other(T) }\n", encoding="ascii")
    f = source("bad-standard-carrier", "use std.option" + main)
    failure = preview(f, "--stdlib-root=" + bad_kit.as_posix(), standard=False)
    assert failure.returncode == 1 and b"invalid standard carrier declaration" in failure.stderr, failure

    # A lookalike still has no standard carrier stamp.
    (work / "fake-option.zcr").write_text(
        "module option;\npub enum Option<T> { None, Some(T) }\n", encoding="ascii")
    f = source("file-carrier",
               'import "fake-option.zcr";\n'
               'fn f() option::Option<i64> { let n = option::Option<i64>.Some(7)?; '
               'return option::Option<i64>.Some(n); }' + main)
    failure = preview(f)
    assert failure.returncode == 1 and b"use match for other types" in failure.stderr, failure
