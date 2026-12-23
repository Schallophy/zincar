"""Exercise raw compiler source spelling and dependency identity on the installed tool."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def relative_include(where, source):
    return Path(os.path.relpath(source, where)).as_posix()


def exercise(compiler, root, target, work, *, env=None, build=None):
    project = work / "source paths !"
    project.mkdir()
    for folder in ("left", "right"):
        (project / folder).mkdir()
    write(project / "common.zcr", "fn common() i64 { return 10; }\n")
    write(project / "left/same.zcr", "fn left_value() i64 { return 12; }\n")
    write(project / "right/same.zcr", "fn right_value() i64 { return 20; }\n")

    def compile_raw(spelling, label, *, failure=False, source_cwd=False, code_target=target, safe=True, stdlib_root=None, module_sources=()):
        args = [compiler, spelling, "--emit=ir", "--target=" + code_target,
                "--stdlib-root=" + (stdlib_root or root / "lib").as_posix()]
        if safe:
            args.append("--safe")
        if source_cwd:
            args.append("--source-cwd=" + str(root.resolve()))
        for module in module_sources:
            args.append("--module-source=" + str(module))
        if sys.platform == "win32":
            assert "\\" in spelling, (label, spelling)
        proc = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=90)
        if failure:
            assert proc.returncode != 0 and not proc.stdout, (label, proc)
            return proc.stderr
        assert proc.returncode == 0 and proc.stdout and not proc.stderr, (
            label, proc.returncode, proc.stderr)
        ir = work / (label + ".ir")
        ir.write_bytes(proc.stdout)
        return subprocess.run([sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir],
                              cwd=work, env=env, capture_output=True, timeout=30)

    def expect(label, spelling, *, stdout=b"", source_cwd=False, code_target=target, safe=True):
        proc = compile_raw(spelling, label, source_cwd=source_cwd, code_target=code_target, safe=safe)
        assert (proc.returncode, proc.stdout, proc.stderr) == (42, stdout, b""), (label, proc)

    dot = write(project / "dot variants.zcr", """include "./common.zcr";
include "left/.././common.zcr";
include "left/same.zcr";
include "right/same.zcr";
fn main() i64 { return common() + left_value() + right_value(); }
""")
    # Path.__str__ intentionally passes native Windows separators, no as_posix().
    expect("relative-dot-basename", os.path.relpath(dot, root))
    expect("absolute-dot-basename", str(dot))

    legacy_writer = relative_include(project, root / "lib/writer.zcr")
    mixed = write(project / "mixed runtime.zcr", f"""use std.io
include "{legacy_writer}";
fn main() i64 {{
    var storage: [64]u8 = [];
    let out = storage[0..len(storage)];
    wr_init(out, io::STDOUT);
    wr_num(out, 42);
    wr_flush(out);
    return 42;
}}
""")
    # The relative legacy writer and the standard io module both include the
    # same installed rt/zcr.zcr despite distinct spellings. Verify the resulting code.
    expect("mixed-runtime-absolute", str(mixed), stdout=b"42")
    # An explicit physical cwd lets the absolute standard module path converge
    # with the relative source spelling. The installed wrapper supplies it.
    expect("mixed-runtime-relative-cwd", os.path.relpath(mixed, root),
           stdout=b"42", source_cwd=True)
    if build is not None:
        native = build("source-path-mixed-native", Path(os.path.relpath(mixed, root)))
        proc = subprocess.run([native], cwd=work, env=env, capture_output=True, timeout=30)
        assert (proc.returncode, proc.stdout, proc.stderr) == (42, b"42", b""), proc


    if sys.platform == "win32":
        # With a bare executable token there need not be a host path in argv[0].
        # Invoke through real CMD and exercise the documented raw fallback,
        # not the explicit-driver code path.
        compiler = Path(compiler)
        operands = [compiler.name, str(mixed), "--emit=ir", "--safe",
                    "--target=" + target, "--stdlib-root=" + str(root / "lib"),
                    "--source-cwd=" + str(root)]
        cmd_env = dict(os.environ if env is None else env)
        path_key = next((key for key in cmd_env if key.upper() == "PATH"), "PATH")
        cmd_env[path_key] = str(compiler.parent) + os.pathsep + cmd_env.get(path_key, "")
        process = subprocess.run(["cmd.exe", "/d", "/v:off", "/c", *operands], cwd=root,
                                 env=cmd_env, capture_output=True, timeout=90)
        assert process.returncode == 0 and process.stdout and not process.stderr, process
        ir = work / "windows-raw-bare.ir"
        ir.write_bytes(process.stdout)
        result = subprocess.run([sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir],
                                cwd=work, env=env, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (42, b"42", b""), result

    rt = relative_include(project, root / "rt/zcr.zcr")
    sd = relative_include(project, root / "lib/source.zcr")
    boundaries = write(project / "windows root boundaries.zcr", f"""include "{rt}";
include "{sd}";

unsafe fn matches(cwd: str, entered: str, expected: str) bool {{
    let out = alloc(SD_PATH);
    let n = sd_win_path(out, cwd, entered, -1, entered, zcr_strlen(entered));
    return n >= 0 && zcr_strcmp(out, expected) == 0;
}}
fn main() i64 {{
    unsafe {{
        if (!matches("D:/project/base", "D:/project/base/./one.zcr", "one.zcr")) {{ return 11; }}
        if (!matches("D:/project/base", "d:/one/../../unit.zcr", "d:/unit.zcr")) {{ return 12; }}
        if (!matches("D:/project/base", "/unit.zcr", "d:/unit.zcr")) {{ return 13; }}
        if (!matches("//srv/share/base", "//srv/share/../../unit.zcr", "//srv/share/unit.zcr")) {{ return 14; }}
        if (!matches("//srv/share/base", "/unit.zcr", "//srv/share/unit.zcr")) {{ return 15; }}
        if (matches("D:/base", "D:unit.zcr", "unit.zcr")) {{ return 16; }}
        if (matches("D:/base", "//?/D:/unit.zcr", "d:/unit.zcr")) {{ return 17; }}
        return 42;
    }}
    return 18;
}}
""")
    expect("windows-root-boundaries", str(boundaries), safe=False)

    missing = write(project / "bad source.zcr", """// diagnostic check
include "left/../missing relative.zcr";
fn main() i64 { return 42; }
""")
    def missing_at(spelling, origin, line, column, child, **kwargs):
        stderr = compile_raw(spelling, "missing-source", failure=True, **kwargs)
        site = f"{origin.name}:{line}:{column}: error: cannot read file: ".encode()
        assert site in stderr and stderr.rstrip().endswith(child.encode()), stderr

    missing_at(str(missing), missing, 2, 9, "missing relative.zcr")
    direct = project / "bad include.zcr"
    # The loader strips the comment without moving the filename on the
    # physical line. Use a multibyte comment so byte and character columns differ.
    include_line = '  /* \u96ea */ include "./left/../missing relative.zcr";'
    direct.write_bytes(("module entry;\r\n" + include_line + "\r\n").encode())
    include_column = include_line.encode().index(b'"') + 1
    missing_at(str(direct), direct, 2, include_column, "missing relative.zcr")
    nested = write(project / "left/nested module.zcr",
                   'module nested;\n\n    include "nested missing.zcr";\n')
    top = write(project / "transitive missing.zcr",
                'use nested\nfn main() i64 { return 42; }\n')
    missing_at(str(top), nested, 3, 13, "nested missing.zcr", module_sources=[nested])

    # A selected standard module still reports the caller if its installed
    # module file is unavailable. The override is an existing, empty directory.
    empty_stdlib = project / "empty stdlib"
    empty_stdlib.mkdir()
    missing_std = write(project / "missing std.zcr", '// leading line\nuse std.io\n')
    missing_at(str(missing_std), missing_std, 2, 5, "stdio.zcr", stdlib_root=empty_stdlib)

    # Retired quoted import directives are compile errors and name the live
    # alternatives; none may parse as an expression or identifier.
    for label, text, line, kind in (
        ("legacy-file-import", '// comment\nimport "common.zcr";\n', 2, b"error:"),
        ("legacy-std-import", '// comment\nimport "std:io";\n', 2, b"error:"),
        ("legacy-inline-import", 'fn main() i64 { import "common.zcr"; return 0; }\n', 1, b"lexical error:"),
    ):
        f = write(project / (label + ".zcr"), text)
        stderr = compile_raw(str(f), label, failure=True)
        assert b"legacy import directive is no longer supported" in stderr, stderr
        assert b"use 'use <module>;'" in stderr and b'include "path";' in stderr, stderr
        assert kind in stderr and (f.name + ":" + str(line) + ":").encode() in stderr, stderr
    broken = write(project / "left/bad semantic.zcr", """// first line
fn broken() i64 { return nonexistent_path_test_symbol; }
""")
    imported_broken = write(project / "source origin.zcr", """include "./left/bad semantic.zcr";
fn main() i64 { return broken(); }
""")
    stderr = compile_raw(str(imported_broken), "included-source-origin", failure=True)
    assert b"bad semantic.zcr:2:" in stderr and b"nonexistent_path_test_symbol" in stderr, (
        broken, stderr)

    if os.name == "posix":
        literal_backslash = write(project / "literal\\slash.zcr", """include "common.zcr";
fn main() i64 { return common() + 32; }
""")
        expect("posix-literal-backslash", str(literal_backslash))
        expect("cross-target-literal-backslash", str(literal_backslash), code_target="windows-x86_64")
        # This is the inherited lexical path convention. The OS would
        # traverse left/link/.. into right; the loader resolves left first.
        (project / "right/nested").mkdir()
        (project / "left/link").symlink_to("../right/nested", target_is_directory=True)
        write(project / "left/probe.zcr", "fn pick() i64 { return 42; }\n")
        write(project / "right/probe.zcr", "fn pick() i64 { return 5; }\n")
        through_link = write(project / "link-parent.zcr",
                             'include "left/link/../probe.zcr";\n'
                             'fn main() i64 { return pick(); }\n')
        expect("posix-lexical-parent-of-symlink", str(through_link))
        upper = write(project / "Case.zcr", "fn upper_value() i64 { return 13; }\n")
        if not (project / "case.zcr").exists():
            write(project / "case.zcr", "fn lower_value() i64 { return 29; }\n")
            assert not upper.samefile(project / "case.zcr")
            case = write(project / "case distinct.zcr", """include "Case.zcr";
include "case.zcr";
fn main() i64 { return upper_value() + lower_value(); }
""")
            expect("posix-case-distinct", str(case))
            print("SOURCE PATH PASS: distinct case on case-sensitive filesystem", flush=True)
        else:
            print("SOURCE PATH NOTE: POSIX filesystem is case-insensitive", flush=True)
    print("SOURCE PATH PASS: raw path spellings, dot segments, distinct basenames, mixed runtime, "
          "missing dependency and physical source diagnostic", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("compiler", type=Path)
    parser.add_argument("target")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="raw paths ! ", dir=ROOT) as tmp:
        exercise(args.compiler.resolve(), ROOT, args.target, Path(tmp).resolve())
