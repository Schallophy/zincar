"""Actual Windows x64 installed JIT acceptance (called by windows_install.py)."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).digest()
        for path in root.rglob("*") if path.is_file()
    }


def exercise(root, generation, env):
    contract = runpy.run_path(str(ROOT / "tests/jit_contract.py"))
    # The previous default no-JIT route is never used here. PATH has only
    # System32 and the working directory is not the installation directory.
    cmd = str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe")
    cli = root / "bin/zincar.cmd"
    runner = generation / "zincar-jit.exe"
    direct = [runner, generation / "zincar1.exe", generation / "zincar-as.exe", root / "lib", "run"]
    with tempfile.TemporaryDirectory(prefix="Zincar JIT script ! ") as tmp:
        work = Path(tmp)
        scripts = {
            "args.zcr": contract["ARGS_SCRIPT"],
            "filter.zcr": contract["FILTER_SCRIPT"],
            "write.zcr": runpy.run_path(str(ROOT / "tests/jit.py"))["WRITE_SCRIPT"],
            "logic.zcr": ("fn fib(n:i64) i64 { if (n < 2) { return n; } "
                          "return fib(n-1) + fib(n-2); }\n"
                          "fn main() i64 { if (fib(9) != 34) { return 9; } return 42; }\n"),
            "legacy-raw.zcr": "fn main() i64 { let storage = alloc(8); return 42; }\n",
            "bad.zcr": "fn main() i64 { return missing; }\n",
            "crash.zcr": "fn main() i64 { var p = 0; unsafe { return get64(p); } }\n",
        }
        for file, content in scripts.items():
            (work / file).write_text(content, encoding="utf-8")
        clean_env = dict(env, TMP=str(work / "nonexistent"), TEMP=str(work / "nonexistent"))

        def run_public(*args, data=b"", allow_temp=False):
            # Use CMD explicitly, quoting the launcher and shell-sensitive
            # tokens. %* is passed as-is, not rebuilt using batch 'shift'.
            quoted = " ".join('"' + str(x) + '"' for x in (cli, "run", *args))
            line = f'"{cmd}" /d /v:off /s /c "{quoted}"'
            return subprocess.run(line, executable=cmd, cwd=work,
                                  env=env if allow_temp else clean_env,
                                  input=data, capture_output=True, timeout=50)

        def require(p, code, out):
            assert (p.returncode, p.stdout, p.stderr) == (code, out, b""), p

        # Run the same native argument/stdin contract as the other hosts.
        # Direct runner launch preserves arbitrary Win32 argv (embedded
        # quotes); the public CMD entry additionally checks shell quoting.
        def run_contract(source, *args, input_bytes=None, native=False):
            return subprocess.run([*direct, *(("--native",) if native else ()),
                                   source, "--", *args], cwd=work,
                                  env=env if native else clean_env, input=input_bytes,
                                  capture_output=True, timeout=50)

        contract_work = work / "shared contract"
        contract_work.mkdir()
        contract["exercise"](contract_work, run_contract,
                             run_native=lambda *a, **kw: run_contract(*a, **kw, native=True),
                             cache_snapshot=lambda: snapshot(root))
        before = (snapshot(root), snapshot(work))
        require(run_public("--safe", "--opt", "logic.zcr"), 42, b"")
        require(run_public("args.zcr", "--", "with space", "", "--flag",
                           "unicodé", "amp&bang!", "--raw", "--safe"), 42,
                b"with space\n\n--flag\nunicod\xc3\xa9\namp&bang!\n--raw\n--safe\n")
        # Direct launcher path tests exact Win32 argv round trips, including
        # embedded literal quotes/trailing slashes outside CMD syntax.
        require(subprocess.run([*direct, "args.zcr", "--", 'quote"x', "tail\\", "-"],
                               cwd=work, env=clean_env, input=b"", capture_output=True, timeout=50),
                42, b'quote"x\ntail\\\n-\n')
        for payload in (b"", b"first\r\nsecond", bytes(range(256)) * 20):
            require(run_public("filter.zcr", data=payload), 0, payload)
        bad = run_public("bad.zcr")
        assert bad.returncode == 1 and b"undefined variable missing" in bad.stderr, bad
        crash = run_public("crash.zcr")
        assert crash.returncode == 139, crash
        require(run_public("logic.zcr"), 42, b"")
        for native in ((), ("--native",)):
            allow_temp = bool(native)
            for opt in (("--no-opt",), ("--opt",)):
                require(run_public(*native, *opt, "--raw", "legacy-raw.zcr",
                                   allow_temp=allow_temp), 42, b"")
                for mode in ((), ("--safe",)):
                    checked = run_public(*native, *opt, *mode, "legacy-raw.zcr",
                                         allow_temp=allow_temp)
                    assert checked.returncode == 1 and b"requires an unsafe context" in checked.stderr, checked
            for mode in (("--safe", "--raw"), ("--raw", "--safe")):
                conflict = run_public(*native, *mode, "legacy-raw.zcr", allow_temp=allow_temp)
                assert conflict.returncode == 2 and b"mutually exclusive" in conflict.stderr, conflict
        assert before == (snapshot(root), snapshot(work)), "JIT modified installed files or workdir"
        require(run_public("write.zcr", "--", "allowed script file.txt"), 7, b"")
        assert (work / "allowed script file.txt").read_bytes() == b"hello file\n"
        require(run_public("--native", "logic.zcr", allow_temp=True), 42, b"")
    print("WINDOWS JIT PASS: installed argv/stdio, native RX execution, faults, no toolchain output files")


def exercise_native_driver(root, generation, env):
    """Package, verify and exercise the standalone Windows native driver."""
    contract = runpy.run_path(str(ROOT / "tests/jit_contract.py"))
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    bash = None
    for candidate in (program_files / "Git/bin/bash.exe",
                      program_files / "Git/usr/bin/bash.exe",
                      shutil.which("bash"), shutil.which("sh")):
        if candidate and Path(candidate).is_file():
            bash = str(candidate)
            break
    assert bash, "native driver packaging requires Git Bash"
    clang = shutil.which("clang.exe") or str(program_files / "LLVM/bin/clang.exe")
    assert Path(clang).is_file(), clang
    bash_path = Path(bash).resolve()
    if bash_path.parent.name.lower() == "bin" and bash_path.parent.parent.name.lower() == "usr":
        git_root = bash_path.parent.parent.parent
    else:
        git_root = bash_path.parent.parent
    package_script = Path(root) / "tools/package-native.sh"
    assert package_script.is_file(), package_script

    with tempfile.TemporaryDirectory(prefix="Zincar native package ! ", dir=root) as build_tmp, \
            tempfile.TemporaryDirectory(prefix="Zincar native driver ! ") as work_tmp:
        out_rel = Path(build_tmp).relative_to(root).as_posix()
        pack_env = dict(env)
        tool_dirs = [str(Path(clang).parent), str(git_root / "usr/bin"),
                     str(git_root / "bin"), str(git_root / "mingw64/bin"),
                     str(git_root / "cmd"), os.environ.get("PATH", "")]
        pack_env.update({
            "PATH": os.pathsep.join(tool_dirs),
            "ZINCAR_C1": (generation / "zincar1.exe").as_posix(),
            "ZINCAR_AS": (generation / "zincar-as.exe").as_posix(),
            "CLANG": Path(clang).as_posix(),
        })
        started = perf_counter()
        built = subprocess.run([bash, "tools/package-native.sh", "build", out_rel],
                               cwd=root, env=pack_env, capture_output=True, timeout=300)
        assert built.returncode == 0, (
            "native driver package build failed", built.returncode,
            built.stdout.decode("utf-8", "replace"), built.stderr.decode("utf-8", "replace"))
        build_seconds = perf_counter() - started
        packages = [p for p in (Path(root) / out_rel).iterdir()
                    if p.is_dir() and p.name.startswith("zincar-native-")]
        assert len(packages) == 1, [p.name for p in packages]
        pkg = packages[0]
        assert pkg.name.endswith("-windows-x86_64"), pkg.name
        expected_entries = {"bin", "LICENSE", "native-manifest.json", "SHA256SUMS"}
        assert {p.name for p in pkg.iterdir()} == expected_entries, list(pkg.iterdir())
        manifest = json.loads((pkg / "native-manifest.json").read_text(encoding="utf-8"))
        assert manifest["schema"] == 1 and manifest["name"] == "zincar-native"
        assert manifest["target"] == "windows-x86_64", manifest
        assert manifest["version"] and manifest["commit"] and manifest["compiler_anchor"]
        assert manifest["toolchain"], manifest
        assert manifest["executable"] == "bin/zincar.exe", manifest
        recorded = {entry["path"]: entry for entry in manifest["files"]}
        assert set(recorded) == {"LICENSE", "bin/zincar.exe"}, recorded
        for rel, entry in recorded.items():
            data = (pkg / rel).read_bytes()
            assert entry["size"] == len(data), (rel, entry, len(data))
            assert entry["sha256"] == hashlib.sha256(data).hexdigest(), (rel, entry)
        assert (pkg / "bin/zincar.exe").read_bytes()[:2] == b"MZ"
        valid_sums = {}
        for line in (pkg / "SHA256SUMS").read_text(encoding="ascii").splitlines():
            digest, path = line.split("  ", 1)
            valid_sums[path] = digest
        assert valid_sums["bin/zincar.exe"] == recorded["bin/zincar.exe"]["sha256"]
        assert "native-manifest.json" in valid_sums
        started = perf_counter()
        verified = subprocess.run([bash, "tools/package-native.sh", "verify", pkg.relative_to(root).as_posix()],
                                  cwd=root, env=pack_env, capture_output=True, timeout=240)
        assert verified.returncode == 0, (
            "native driver package verify failed", verified.returncode,
            verified.stdout.decode("utf-8", "replace"), verified.stderr.decode("utf-8", "replace"))
        verify_seconds = perf_counter() - started
        print(f"WINDOWS NATIVE PACKAGE PASS build={build_seconds:.2f}s verify={verify_seconds:.2f}s",
              flush=True)

        clean_bin = Path(work_tmp) / "bin"
        clean_bin.mkdir()
        cli = clean_bin / "zincar.exe"
        shutil.copyfile(pkg / "bin/zincar.exe", cli)
        assert sorted(p.name for p in clean_bin.iterdir()) == ["zincar.exe"]
        work = Path(work_tmp) / "work"
        work.mkdir()
        tmp_probe = Path(work_tmp) / "tmp"
        tmp_probe.mkdir()
        clean_env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "SystemDrive")
                     if key in os.environ}
        clean_env.update({"PATH": str(clean_bin), "TEMP": str(tmp_probe),
                          "TMP": str(tmp_probe), "TMPDIR": str(tmp_probe),
                          "PATHEXT": ".COM;.EXE;.BAT;.CMD"})

        def drive(*args, cwd=work, input_bytes=None):
            return subprocess.run([str(cli), *map(str, args)], cwd=cwd, env=clean_env,
                                  input=input_bytes, capture_output=True, timeout=90)

        def checked(result, code, out=b"", err=b""):
            assert (result.returncode, result.stdout, result.stderr) == (code, out, err), (
                result.args, result.returncode, result.stdout[:400], result.stderr[:400])

        bwork = work / "buildwork"
        bwork.mkdir()
        (bwork / "trivial.zcr").write_text("fn main() i64 { return 42; }\n", encoding="utf-8")
        (bwork / "odd-name.zcr").write_text(
            "module greeting;\npub fn answer() i64 { return 40; }\n", encoding="utf-8")
        (bwork / "stdapp.zcr").write_text(
            'use std.io\nuse greeting\nfn main() i64 {\n'
            '    if (io::println("native driver std.io") != 0) { return 1; }\n'
            '    return greeting::answer() + 2;\n}\n', encoding="utf-8")
        (bwork / "fstr.zcr").write_text(
            'use std.io\nfn main() i64 {\n'
            '    io::println(f"answer={40 + 2}");\n    return 42;\n}\n', encoding="utf-8")
        (bwork / "timeapp.zcr").write_text(
            'use std.time\nfn main() i64 {\n'
            '    if (time::monotonic_ns() < 0) { return 1; }\n    return 42;\n}\n', encoding="utf-8")
        (bwork / "floatstd.zcr").write_text(
            'use std.math\nuse std.transcend\nuse std.f64_parse\nuse std.f32_parse\n'
            'fn main() i64 {\n'
            '    if (math::f64_sqrt(4611686018427387904) != 4609047870845172685) { return 1; }\n'
            '    if (math::f32_round(1056964608) != 1065353216) { return 2; }\n'
            '    if (transcend::f64_cos(0) != 4607182418800017408) { return 3; }\n'
            '    match (f64_parse::parse_bits(str_view("1.5"))) {\n'
            '        case Value(bits) { if (bits != 4609434218613702656) { return 4; } }\n'
            '        case Invalid(_) { return 5; }\n    }\n'
            '    match (f32_parse::parse_bits(str_view("1"))) {\n'
            '        case Value(bits) { if (bits != 1065353216) { return 6; } }\n'
            '        case Invalid(_) { return 7; }\n    }\n'
            '    return 42;\n}\n', encoding="utf-8")
        (bwork / "bad.zcr").write_text("fn main() i64 { return missing; }\n", encoding="utf-8")
        (bwork / "raw.zcr").write_text(
            "fn main() i64 { let p = alloc(8); return 42; }\n", encoding="utf-8")

        checked(drive("check", "trivial.zcr", cwd=bwork), 0)
        checked(drive("build", "trivial.zcr", "-o", "trivial.exe", cwd=bwork), 0)
        assert (bwork / "trivial.exe").read_bytes()[:2] == b"MZ"
        cmd_exe = str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe")
        by_name = subprocess.run(
            f'"{cmd_exe}" /d /v:off /s /c "zincar check trivial.zcr"',
            executable=cmd_exe, cwd=bwork, env=clean_env, capture_output=True, timeout=60)
        checked(by_name, 0)
        trivial_run = subprocess.run([str(bwork / "trivial.exe")], cwd=bwork,
                                     env=clean_env, capture_output=True, timeout=60)
        checked(trivial_run, 42)
        checked(drive("build", "stdapp.zcr", "--module-source", "odd-name.zcr",
                      "--opt", "--safe", "-o", "stdapp.exe", cwd=bwork), 0)
        std_run = subprocess.run([str(bwork / "stdapp.exe")], cwd=bwork,
                                 env=clean_env, capture_output=True, timeout=60)
        checked(std_run, 42, b"native driver std.io\n")
        checked(drive("build", "fstr.zcr", "-o", "fstr.exe", cwd=bwork), 0)
        fstr_run = subprocess.run([str(bwork / "fstr.exe")], cwd=bwork,
                                  env=clean_env, capture_output=True, timeout=60)
        checked(fstr_run, 42, b"answer=42\n")
        checked(drive("build", "timeapp.zcr", "-o", "timeapp.exe", cwd=bwork), 0)
        time_run = subprocess.run([str(bwork / "timeapp.exe")], cwd=bwork,
                                  env=clean_env, capture_output=True, timeout=60)
        checked(time_run, 42)
        checked(drive("build", "floatstd.zcr", "-o", "floatstd.exe", cwd=bwork), 0)
        float_run = subprocess.run([str(bwork / "floatstd.exe")], cwd=bwork,
                                   env=clean_env, capture_output=True, timeout=60)
        checked(float_run, 42)
        before = snapshot(bwork)
        checked(drive("check", "stdapp.zcr", "--module-source", "odd-name.zcr", cwd=bwork), 0)
        broken = drive("check", "bad.zcr", cwd=bwork)
        assert broken.returncode == 1 and broken.stdout == b"" and \
            b"undefined variable missing" in broken.stderr, broken
        old_std = (bwork / "stdapp.exe").read_bytes()
        bad_build = drive("build", "bad.zcr", "-o", "stdapp.exe", cwd=bwork)
        assert bad_build.returncode == 1 and bad_build.stdout == b"" and \
            b"compile failed" in bad_build.stderr, bad_build
        assert (bwork / "stdapp.exe").read_bytes() == old_std
        assert snapshot(bwork) == before, "check/failed build changed the working directory"
        rejected_raw = drive("build", "raw.zcr", "-o", "raw.exe", cwd=bwork)
        assert rejected_raw.returncode == 1 and rejected_raw.stdout == b"" and \
            b"requires an unsafe context" in rejected_raw.stderr and \
            not (bwork / "raw.exe").exists(), rejected_raw
        checked(drive("build", "raw.zcr", "--raw", "--target=windows-x86_64",
                      "-o", "raw.exe", cwd=bwork), 0)
        raw_run = subprocess.run([str(bwork / "raw.exe")], cwd=bwork,
                                 env=clean_env, capture_output=True, timeout=60)
        checked(raw_run, 42)
        default_work = work / "defaultwork"
        default_work.mkdir()
        (default_work / "default.zcr").write_text("fn main() i64 { return 42; }\n", encoding="utf-8")
        checked(drive("build", "default.zcr", cwd=default_work), 0)
        assert (default_work / "default.exe").is_file()
        default_run = subprocess.run([str(default_work / "default.exe")], cwd=default_work,
                                     env=clean_env, capture_output=True, timeout=60)
        checked(default_run, 42)
        bad_target = drive("build", "trivial.zcr", "--target=linux-x86_64",
                           "-o", "x.exe", cwd=bwork)
        assert bad_target.returncode == 2 and bad_target.stdout == b"" and \
            b"standalone driver target is windows-x86_64" in bad_target.stderr, bad_target
        print("WINDOWS NATIVE DRIVER PASS build/check embedded stdlib and diagnostics", flush=True)

        rwork = work / "runwork"
        rwork.mkdir()
        (rwork / "trivial.zcr").write_text("fn main() i64 { return 42; }\n", encoding="utf-8")
        (rwork / "helper.zcr").write_text("fn answer() i64 { return 40 + 2; }\n", encoding="utf-8")
        (rwork / "stdapp.zcr").write_text(
            'use std.io\nuse std.math\ninclude "helper.zcr";\nfn main() i64 {\n'
            '    if (io::write_line(io::STDOUT, "native run std") != 0) { return 1; }\n'
            '    if (math::f64_sqrt(4611686018427387904) != 4609047870845172685) { return 2; }\n'
            '    if (answer() != 42) { return 3; }\n    return 42;\n}\n', encoding="utf-8")
        (rwork / "errout.zcr").write_text(
            'fn main() i64 {\n'
            '    unsafe { sys_write(1, "out\\n", 4); sys_write(2, "err\\n", 4); }\n'
            '    return 7;\n}\n', encoding="utf-8")
        (rwork / "raw.zcr").write_text(
            "fn main() i64 { let p = alloc(8); return 42; }\n", encoding="utf-8")
        (rwork / "bad.zcr").write_text("fn main() i64 { return missing; }\n", encoding="utf-8")
        (rwork / "crash.zcr").write_text(
            "fn main() i64 {\n    var p = 0;\n    unsafe { return get64(p); }\n}\n",
            encoding="utf-8")

        package_before = snapshot(pkg)
        before_run = (snapshot(rwork), snapshot(clean_bin), snapshot(tmp_probe))
        checked(drive("run", "trivial.zcr", cwd=rwork), 42)
        checked(drive("run", "stdapp.zcr", cwd=rwork), 42, b"native run std\n")
        checked(drive("run", "errout.zcr", cwd=rwork), 7, b"out\n", b"err\n")
        checked(drive("run", "--raw", "--opt", "--stack=64MiB", "raw.zcr", cwd=rwork), 42)
        checked(drive("run", "--safe", "--opt", "--stack=compiler", "stdapp.zcr", cwd=rwork),
                42, b"native run std\n")
        checked(drive("run", "--target=windows-x86_64", "trivial.zcr", cwd=rwork), 42)
        rejected = drive("run", "raw.zcr", cwd=rwork)
        assert rejected.returncode == 1 and rejected.stdout == b"" and \
            b"requires an unsafe context" in rejected.stderr, rejected
        compile_error = drive("run", "bad.zcr", cwd=rwork)
        assert compile_error.returncode == 1 and compile_error.stdout == b"" and \
            b"undefined variable missing" in compile_error.stderr, compile_error
        crash = drive("run", "crash.zcr", cwd=rwork)
        assert crash.returncode == 139 and crash.stdout == b"" and \
            b"terminated by signal 11" in crash.stderr and b"Traceback" not in crash.stderr, crash
        checked(drive("run", "trivial.zcr", cwd=rwork), 42)

        contract_work = work / "contract work"
        contract_work.mkdir()

        def run_contract(source, *args, input_bytes=None):
            return subprocess.run([str(cli), "run", "--opt", "--safe", "--stack=64MiB",
                                   str(source), "--", *args], cwd=contract_work,
                                  env=clean_env, input=input_bytes, capture_output=True, timeout=90)

        contract["exercise"](contract_work, run_contract,
                             cache_snapshot=lambda: snapshot(contract_work))

        for option, needle in (
                ("--target=linux-x86_64", b"JIT"),
                ("--backend=llvm", b"backend=llvm"),
                ("--stack=auto", b"stack=auto"),
                ("--stack-guard", b"stack-guard"),
                ("--stack=4096MiB", b"expects 1MiB..1024MiB")):
            bad = drive("run", option, "trivial.zcr", cwd=rwork)
            assert bad.returncode == 2 and bad.stdout == b"" and needle in bad.stderr, (option, bad)
        bad_module = drive("run", "--module-source", "helper.zcr", "stdapp.zcr", cwd=rwork)
        assert bad_module.returncode == 2 and bad_module.stdout == b"" and \
            b"module-source" in bad_module.stderr, bad_module
        bad_out = drive("run", "-o", "unexpected", "trivial.zcr", cwd=rwork)
        assert bad_out.returncode == 2 and bad_out.stdout == b"" and \
            b"select build behavior" in bad_out.stderr, bad_out
        assert not (rwork / "unexpected").exists()
        bad_jit = drive("run", "--jit", "trivial.zcr", cwd=rwork)
        assert bad_jit.returncode == 2 and b"usage:" in bad_jit.stderr, bad_jit
        bare = drive("run", cwd=rwork)
        assert bare.returncode == 2 and b"project mode" in bare.stderr, bare
        conflict = drive("run", "--safe", "--raw", "trivial.zcr", cwd=rwork)
        assert conflict.returncode == 2 and b"mutually exclusive" in conflict.stderr, conflict
        help_result = drive("--help", cwd=rwork)
        assert help_result.returncode == 0 and b"usage: zincar build" in help_result.stdout, help_result
        after_run = (snapshot(rwork), snapshot(clean_bin), snapshot(tmp_probe))
        assert after_run == before_run, "run tests created or modified files"
        assert snapshot(pkg) == package_before, "clean runs modified the package directory"
        print("WINDOWS NATIVE DRIVER PASS in-memory run, argv/stdin, traps, options and no files",
              flush=True)
