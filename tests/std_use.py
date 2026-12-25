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
       'use local_io\n')
REPEATED = 'use std.option;\nuse std.result;\n'

FLOAT = """
use std.math
use std.math;
use std.transcend
use std.f64_parse;
use std.f32_parse

fn fp_ub(v: i64) u64 { return v.trunc_u64(); }
fn fp_close(got: u64, want: u64, max: i64) bool {
    var d = got.trunc_i64() - want.trunc_i64();
    if (d < 0) { d = 0 - d; }
    return d <= max;
}
fn main() i64 {
    if (math::f64_sqrt(4611686018427387904) != 4609047870845172685) { return 1; }
    if (math::f32_sqrt(1073741824) != 1068827891) { return 2; }
    if (math::f32_round(1056964608) != 1065353216) { return 3; }
    if (math::f64_fma(4607182418800017408, 4599075939470750515,
                      fp_ub(-4616189618054758400)) != fp_ub(-4618891777831180698)) { return 4; }
    match (f64_parse::parse_bits(str_view("1.5"))) {
        case Value(bits) { if (bits != 4609434218613702656) { return 5; } }
        case Invalid(_) { return 6; }
    }
    match (f64_parse::parse_bits(str_view("1e+"))) {
        case Value(_) { return 7; }
        case Invalid(at) { if (at != 3) { return 8; } }
    }
    match (f32_parse::parse_bits(str_view("0.1"))) {
        case Value(bits) { if (bits != 1036831949) { return 9; } }
        case Invalid(_) { return 10; }
    }
    if (f32_parse::MAX_SIGNIFICANT_DIGITS != 160 || f32_parse::QNAN != 0x7fc00000) { return 11; }
    if (!fp_close(transcend::f64_sin(4607182418800017408), 4605754516372524270, 2)) { return 12; }
    if (!fp_close(transcend::f64_cos(4607182418800017408), 4603041830072026764, 2)) { return 13; }
    if (!fp_close(transcend::f64_exp(4607182418800017408), 4613303445314885481, 2)) { return 14; }
    if (!fp_close(transcend::f64_log(4611686018427387904), 4604418534313441775, 2)) { return 15; }
    if (!fp_close(transcend::f64_pow(4611686018427387904, 4602678819172646912), 4609047870845172685, 4)) { return 16; }
    if (transcend::f64_cos(0) != 4607182418800017408) { return 17; }
    if (!fp_close(transcend::f32_pow(1091567616, 1056964608), 1077936128, 2)) { return 18; }
    return 42;
}
"""


DATA_REGEX = """
use std.hashmap
use std.regex
fn main() i64 {
    var table: [512]u8 = [];
    if (hashmap::init(table, 16) != 0) { return 1; }
    if (hashmap::add(table, 7, 3) != 3) { return 2; }
    if (hashmap::put(table, 9, 4) != 1) { return 3; }
    if (hashmap::get(table, 7, 0) != 3) { return 4; }
    if (hashmap::has(table, 9) != 1) { return 5; }
    if (hashmap::del(table, 7) != 1) { return 6; }
    if (hashmap::has(table, 7) != 0) { return 7; }
    if (hashmap::len(table) != 1) { return 8; }
    if (hashmap::capacity_for(1000) != 2048) { return 9; }
    if (hashmap::bytes_for_cap(16) != 304) { return 10; }
    var dense: [512]u8 = [];
    if (hashmap::init(dense, 16) != 0 || hashmap::add_dense(dense, 5, 2) != 2 ||
        hashmap::add_dense(dense, 5, 3) != 5 || hashmap::get(dense, 5, 0) != 5 ||
        hashmap::len(dense) != 1) { return 20; }
    var prog: [regex::PROG_BYTES]u8 = [];
    var stack: [64]i64 = [];
    if (regex::compile("ab|cd[0-9]+", prog) != 0) { return 11; }
    var src: [16]u8 = [120,97,98,121,99,100,52,50,122,0,0,0,0,0,0,0];
    match (regex::find(src, prog, 0, stack)) {
        case Found(a, b) { if (a != 1 || b != 3) { return 12; } }
        case None() { return 13; }
        case Error(e) { return 14; }
    }
    if (regex::count(src[0..9], prog, stack) != 2) { return 15; }
    var out: [32]u8 = [];
    var repl: [1]u8 = [95];
    if (regex::replace_all(src[0..9], prog, repl, out, stack) != 5) { return 16; }
    if (out[1] != 95u8 || out[3] != 95u8 || out[4] != 122u8) { return 17; }
    var prog2: [regex::PROG_BYTES]u8 = [];
    if (regex::compile("(ab|cd)?[^x]*", prog2) != 0) { return 18; }
    if (regex::compile("[z-a]", prog2) == 0) { return 19; }
    var prog3: [regex::PROG_BYTES]u8 = [];
    if (regex::compile("abcdefgh|hgfedcba", prog3) != 0) { return 21; }
    var fixed: [16]u8 = [120,97,98,99,100,101,102,103,104,0,0,0,0,0,0,0];
    match (regex::find(fixed[0..9], prog3, 0, stack)) {
        case Found(a, b) { if (a != 1 || b != 9) { return 22; } }
        case None() { return 23; }
        case Error(e) { return 24; }
    }
    if (regex::count(fixed[0..9], prog3, stack) != 1) { return 25; }
    if (regex::count(fixed[0..7], prog3, stack) != 0) { return 26; }
    var out3: [32]u8 = [];
    var repl3: [2]u8 = [88, 88];
    if (regex::replace_all(fixed[0..9], prog3, repl3, out3, stack) != 3) { return 27; }
    if (out3[0] != 120u8 || out3[1] != 88u8 || out3[2] != 88u8) { return 28; }
    return 42;
}
"""


def exercise(compiler, root, target, work, *, build, env=None, relative=lambda p: p):
    work = Path(work) / "std-use"
    work.mkdir()
    local_file = work / "std.io"
    local_file.write_text(
        "module local_io;\npub fn answer() i64 { return 42; }\n", encoding="ascii")
    # A same-named relative file must not supply a nonexistent standard module.
    (work / "not_registered.zcr").write_text("module not_registered;\n", encoding="ascii")
    std_root = "--stdlib-root=" + (root / "lib").as_posix()
    local_flag = "--module-source=" + str(relative(local_file))

    def source(label, text):
        f = work / (label + ".zcr")
        f.write_bytes(text.encode("ascii"))
        return f

    def preview(f, *args, standard=True, local=True, modules=()):
        options = [std_root] if standard else []
        if local:
            options.append(local_flag)
        options.extend(modules)
        return subprocess.run([compiler, relative(f), "--safe", "--emit=ir",
                               "--target=" + target, *options, *args],
                              cwd=root, env=env, capture_output=True, timeout=45)

    for label, imports, flags in (("use-std-pure", USE, ()),
                                  ("use-std-mixed", REPEATED + USE, ("--opt",))):
        f = source(label, imports + BODY)
        p = preview(f, *flags)
        assert p.returncode == 0 and p.stdout and not p.stderr, p
        exe = build(label, relative(f), *flags, module_sources=(relative(local_file),))
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"use std.io\n", b""), p
    missing = preview(source("unconfigured-root", "use std.io\nfn main() i64 { return 0; }\n"),
                      standard=False, local=False)
    assert missing.returncode == 1 and b"configured absolute --stdlib-root" in missing.stderr, missing
    missing_math = preview(source("unconfigured-math", "use std.math\nfn main() i64 { return 0; }\n"),
                           standard=False, local=False)
    assert missing_math.returncode == 1 and b"configured absolute --stdlib-root" in missing_math.stderr, missing_math
    unlisted = preview(source("unlisted-local", "use not_registered\nfn main() i64 { return 0; }\n"))
    assert unlisted.returncode == 1 and b"unknown local module" in unlisted.stderr, unlisted

    float_source = source("std-float", FLOAT)
    for label, flags in (("std-float", ()), ("std-float-opt", ("--opt",))):
        p = preview(float_source, *flags)
        assert p.returncode == 0 and p.stdout and not p.stderr, p
        exe = build(label, relative(float_source), *flags)
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    data_regex_source = source("std-data-regex", DATA_REGEX)
    for label, flags in (("std-data-regex", ()), ("std-data-regex-opt", ("--opt",))):
        p = preview(data_regex_source, *flags)
        assert p.returncode == 0 and p.stdout and not p.stderr, p
        exe = build(label, relative(data_regex_source), *flags)
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    # A public std module is not shadowed by an explicit local module source;
    # selecting both is a duplicate module declaration.
    fake_math = work / "explicit-math.zcr"
    fake_math.write_text(
        "module math;\npub fn f64_sqrt(bits: u64) u64 { return 0; }\n", encoding="ascii")
    conflict = source("std-module-conflict", "use std.math\nuse math\nfn main() i64 { return 0; }\n")
    failure = preview(conflict, modules=("--module-source=" + str(relative(fake_math)),))
    assert failure.returncode == 1 and not failure.stdout, failure
    assert b"duplicate or reserved module name" in failure.stderr, failure

    # Internal providers keep the explicit --module-source override rule:
    # std.io uses the substituted f64_format provider instead of its companion.
    fake_format = work / "explicit-f64-format.zcr"
    fake_format.write_text(
        "module f64_format;\n"
        "pub fn write_bits(fd: i64, bits: u64) i64 {\n"
        '    unsafe { sys_write(fd, ptr("!"), 1); }\n'
        "    return 0;\n"
        "}\n", encoding="ascii")
    override = source("std-io-provider-override",
                      'use std.io\nfn main() i64 {\n'
                      '    let one = f64_from_i64(1);\n'
                      '    if io::println(f"{one}") != 0 { return 1; }\n'
                      '    return 42;\n'
                      '}\n')
    p = preview(override, modules=("--module-source=" + str(relative(fake_format)),))
    assert p.returncode == 0 and p.stdout and not p.stderr, p
    exe = build("std-io-provider-override", relative(override),
                module_sources=(relative(fake_format),))
    p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
    assert (p.returncode, p.stdout, p.stderr) == (42, b"!\n", b""), p

    main = "\nfn main() i64 { return 0; }\n"
    for label, text, line, diagnostic in (
        ("unknown", "use std.not_registered" + main, 1, b"unknown standard module"),
        ("case-sensitive", "use std.IO" + main, 1, b"unknown standard module"),
        ("internal-f64-format", "use std.f64_format" + main, 1, b"unknown standard module"),
        ("internal-f32-format", "use std.f32_format" + main, 1, b"unknown standard module"),
        ("internal-float-parse", "use std.float_parse" + main, 1, b"unknown standard module"),
        ("internal-float-bigint", "use std.float_bigint" + main, 1, b"unknown standard module"),
        ("internal-shortest-decimal", "use std.shortest_decimal" + main, 1, b"unknown standard module"),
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

    for label, text, line, diagnostic in (
        ("legacy-import-std", 'import "std:io";' + main, 1, b"error:"),
        ("legacy-import-file", 'import "std.io";' + main, 1, b"error:"),
        ("legacy-import-local", 'fn main() i64 {\n    import "std.io";\n    return 0;\n}\n',
         2, b"error:"),
        ("legacy-import-inline", 'fn main() i64 { import "std.io"; return 0; }\n',
         1, b"lexical error:"),
    ):
        f = source(label, text)
        failure = preview(f)
        assert failure.returncode == 1 and not failure.stdout, failure
        assert b"legacy import directive is no longer supported" in failure.stderr, failure
        assert b"use 'use <module>;'" in failure.stderr, failure
        assert b'include "path";' in failure.stderr, failure
        assert diagnostic in failure.stderr, failure
        assert (f.name + ":" + str(line) + ":").encode() in failure.stderr, failure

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
    fake = work / "fake-option.zcr"
    fake.write_text(
        "module option;\npub enum Option<T> { None, Some(T) }\n", encoding="ascii")
    f = source("file-carrier",
               'use option\n'
               'fn f() option::Option<i64> { let n = option::Option<i64>.Some(7)?; '
               'return option::Option<i64>.Some(n); }' + main)
    failure = preview(f, "--module-source=" + str(relative(fake)))
    assert failure.returncode == 1 and b"use match for other types" in failure.stderr, failure
