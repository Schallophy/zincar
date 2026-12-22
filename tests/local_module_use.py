"""Explicit local source sets do not bind module names to paths."""
import os
from pathlib import Path
import subprocess


def exercise(compiler, root, target, work, *, cli, env=None, relative=lambda p: p):
    work = Path(work) / "local-module-use"
    work.mkdir()

    def source(path, body):
        f = work / path
        f.write_bytes(body.encode("ascii"))
        return f

    main = source("main.zcr", """use geometry
use decoy
use std.io
fn main() i64 {
    io::println("local source set");
    return geometry::value().geometry::add(decoy::value());
}
""")
    decoy = source("geometry.zcr", "module decoy;\npub fn value() i64 { return 2; }\n")
    geometry = source("oddname.zcr", """// not module decoy
/* header comment */
module geometry
use arithmetic;
pub fn value() i64 { return arithmetic::value(); }
pub fn add(a: i64, b: i64) i64 { return a + b; }
fn hidden() i64 { return 0; }
""")
    math = source("other.zcr", "module arithmetic;\npub fn value() i64 { return 40; }\n")
    unused = source("bad-unused.zcr", "module unused;\nthis is not a valid body!\n")

    def listed(paths):
        return ["--module-source=" + str(relative(p)) for p in paths]

    def preview(entry, paths, *flags):
        return subprocess.run(
            [compiler, relative(entry), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *listed(paths), *flags],
            cwd=root, env=env, capture_output=True, timeout=45,
        )

    def driver(*args):
        source_env = dict(os.environ if env is None else env)
        source_env["ZINCAR_NO_NATIVE_DISPATCH"] = "1"
        return subprocess.run([*cli, *args], cwd=root, env=source_env, capture_output=True, timeout=90)

    windows = target == "windows-x86_64"
    exe = work / ("app.exe" if windows else "app")
    stamp = exe.with_name(exe.name + (".zincar-cache" if windows else ".mkexe"))

    def cli_listed(paths):
        return [arg for p in paths for arg in ("--module-source", str(relative(p)))]

    for moved in (False, True):
        if moved:
            folder = work / "new place & space"
            folder.mkdir()
            geometry = geometry.rename(folder / "different name.zcr")
        paths = [math, unused, decoy, geometry]
        p = preview(main, paths)
        assert p.returncode == 0 and p.stdout and not p.stderr, p
        if cli:
            p = driver("check", relative(main), *cli_listed(paths))
            assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
            # Never reuse a stale artifact through this opt-in route.
            stamp.write_bytes(b"unrelated cache metadata")
            p = driver("build", relative(main), *cli_listed(paths), "-o", relative(exe))
            assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
            p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
            assert (p.returncode, p.stdout, p.stderr) == (42, b"local source set\n", b""), p
            assert not stamp.exists()

    # A module-shaped filename is not implicit input, including a real file
    # beside the entry. Bare use requires an explicit source registration.
    absent = source("missing.zcr", "use geometry\nfn main() i64 { return 0; }\n")
    p = preview(absent, [])
    assert p.returncode == 1 and b"unknown local module" in p.stderr, p

    private_method = source("private-method.zcr", "use geometry\nfn main() i64 { return 40.geometry::hidden(); }\n")
    p = preview(private_method, [math, geometry])
    assert p.returncode == 1 and b"module symbol is private" in p.stderr, p

    no_imports = source("empty.zcr", "fn main() i64 { return 0; }\n")
    duplicate = source("dup.zcr", "module arithmetic\n")
    p = driver("build", relative(no_imports), "-o", relative(exe))
    assert p.returncode == 0 and exe.is_file(), p
    old_executable = exe.read_bytes()
    for paths in ([math, duplicate], [duplicate, math]):
        p = preview(no_imports, paths)
        assert p.returncode == 1 and not p.stdout and b"duplicate listed module" in p.stderr, p
        assert b"first declared" in p.stderr and all(f.name.encode() in p.stderr for f in paths), p
        p = driver("build", relative(no_imports), *cli_listed(paths), "-o", relative(exe))
        assert p.returncode and b"duplicate listed module" in p.stderr, p
        assert exe.read_bytes() == old_executable

    for name, body, message in (
        ("bad-header.zcr", "fn f() i64 { return 0; }\nmodule late\n", b"must begin with module"),
        ("reserved.zcr", "module std;\n", b"reserved name"),
        ("keyword.zcr", "module fn;\n", b"reserved name"),
    ):
        p = preview(no_imports, [source(name, body)])
        assert p.returncode == 1 and name.encode() in p.stderr and message in p.stderr, p

    nested = source("nested.zcr", "fn main() i64 {\n use arithmetic\n return 0;\n}\n")
    p = preview(nested, [math])
    assert p.returncode == 1 and b"use must be at top level" in p.stderr, p

    malformed = source("malformed.zcr", "use arithmetic/file\nfn main() i64 { return 0; }\n")
    p = preview(malformed, [math])
    assert p.returncode == 1 and b"expected use <module>" in p.stderr, p

    for label, body in (
        ("legacy-file-import.zcr", 'import "raw-explicit.zcr"\nfn main() i64 { return 0; }\n'),
        ("legacy-std-import.zcr", 'import "std:option"\nfn main() i64 { return 0; }\n'),
    ):
        f = source(label, body)
        p = preview(f, [])
        assert p.returncode == 1 and not p.stdout, p
        assert b"legacy import directive is no longer supported" in p.stderr, p
        assert b"use 'use <module>;'" in p.stderr and b'include "path";' in p.stderr, p

    if cli:
        before = geometry.read_bytes()
        p = driver("build", relative(main), *cli_listed([geometry, math, decoy]), "-o", relative(geometry))
        assert p.returncode == 2 and b"points at a listed module source" in p.stderr, p
        assert geometry.read_bytes() == before
        if not windows:
            p = driver("run", main, *cli_listed([geometry]))
            assert p.returncode == 2 and b"--module-source requires build, check, emit-c-abi or run --native" in p.stderr, p

    # Explicit file-level raw authority never makes the functions safe to
    # call, and never transfers to adjacent modules or their users.
    unsafe_mod = source("raw-layout.zcr", """// allow raw operations only in this file
unsafe module raw_layout
fn backing() i64 {
    let p = alloc(8);
    put64(p, 42);
    let value = get64(p);
    return value;
}
pub fn value() i64 { return self::backing(); }
pub fn ordinary() i64 { return 42; }
""")
    checked = source("checked.zcr", """module checked
use raw_layout
pub fn forwarded() i64 {
    var result = 0;
    unsafe { result = raw_layout::value(); }
    return result;
}
""")
    mixed = source("mixed.zcr", """use checked
use raw_layout
fn main() i64 {
    var raw = 0;
    unsafe { raw = raw_layout::value(); }
    return checked::forwarded() + raw - 42;
}
""")
    raw_paths = [unsafe_mod, checked]
    p = preview(mixed, raw_paths)
    assert p.returncode == 0 and p.stdout and not p.stderr, p
    if cli:
        p = driver("build", relative(mixed), *cli_listed(raw_paths), "-o", relative(exe))
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    header_entry = source("explicit-entry.zcr", """use raw_explicit
fn main() i64 {
    var a = 0;
    unsafe { a = raw_explicit::value(); }
    return a;
}
""")
    explicit = source("raw-explicit.zcr", "unsafe module raw_explicit;\npub fn value() i64 { return 42; }\n")
    p = preview(header_entry, [explicit])
    assert p.returncode == 0 and p.stdout and not p.stderr, p

    for name, body, contains in (
        ("unsafe-caller.zcr", "use raw_layout\nfn main() i64 { return raw_layout::ordinary(); }\n",
         b"requires an unsafe context"),
        ("unsafe-unmarked.zcr", "use raw_layout\nfn main() i64 { return alloc(8); }\n",
         b"unsafe"),
        ("unsafe-entry.zcr", "unsafe module bad;\nfn main() i64 { return 0; }\n",
         b"unsafe"),
    ):
        p = preview(source(name, body), raw_paths)
        assert p.returncode == 1 and not p.stdout and contains in p.stderr, p

    bad_importer = source("bad-importer.zcr",
                          "module sibling\nuse raw_layout\npub fn bad() i64 { return raw_layout::ordinary(); }\n")
    imported = source("raw-transitive.zcr", 'use sibling\nfn main() i64 { return 0; }\n')
    p = preview(imported, [unsafe_mod, bad_importer])
    assert p.returncode == 1 and not p.stdout and b"requires an unsafe context" in p.stderr, p

    for body, contains in (
        ("unsafe\nmodule raw_explicit;\npub fn value() i64 { return 42; }\n",
         b"must begin with module"),
        ("unsafe module raw_explicit; pub fn value() i64 { return 42; }\n",
         b"must begin with module"),
        ("unsafe module raw_explicit;\npub fn value() i64 { return missing; }\n",
         b"undefined variable missing"),
        ("unsafe module raw_explicit;\nmodule second;\npub fn value() i64 { return 42; }\n",
         b"duplicate or reserved module name"),
    ):
        explicit.write_bytes(body.encode("ascii"))
        p = preview(header_entry, [explicit])
        assert p.returncode == 1 and not p.stdout and contains in p.stderr, p

    print("UNSAFE MODULE PASS: checked caller and module boundaries, listed and explicit headers")
