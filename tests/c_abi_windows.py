"""Run hosted Windows x64 C ABI through the installed driver and real Clang."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile


def invoke(args, cwd, env=None):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=90)
    if p.returncode:
        raise AssertionError((args, p.returncode, p.stdout, p.stderr))
    return p.stdout


def coff_sections(payload, tag):
    machine, count = struct.unpack_from("<HH", payload)
    assert machine == 0x8664, (tag, "not x86-64 COFF", machine)
    start = 20 + struct.unpack_from("<H", payload, 16)[0]
    assert start + 40 * count <= len(payload), (tag, "truncated section table")
    return {payload[p:p + 8].rstrip(b"\0")
            for p in range(start, start + 40 * count, 40)}


def verify_unwind(clang, target, flags, source, obj, work, tag):
    sections = coff_sections(obj.read_bytes(), tag)
    unwind = {b".pdata", b".xdata"}
    if unwind <= sections:
        return
    # Windows x64 frameless leaf/thunk functions are unwound by simulating
    # a return. Optimized float forwarding and function-pointer casts
    # legitimately have no table; verify those functions are pure tail thunks.
    assert tag in ("float_bridge-llvm-1", "fncast-llvm-1") and not unwind & sections, (tag, sections)
    assembly = invoke([clang, target, *flags, "-S", source, "-o", "-"], work)
    instructions = []
    for raw in assembly.decode("ascii").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith(".") and not line.endswith(":"):
            insn = " ".join(line.split()).replace("retq", "ret").replace("jmpq ", "jmp ")
            instructions.append(insn)
    if tag == "float_bridge-llvm-1":
        assert sorted(instructions) == sorted(
            ["ret", "jmp c_f32", "jmp c_f64", "jmp c_mix", "jmp c_split"]
        ), (tag, "no unwind data for non-leaf code", instructions)
    else:
        assert instructions and not any(
            x.startswith("call") or x.startswith("push") or "rsp" in x
            for x in instructions), (tag, "no unwind data for non-leaf code", instructions)
    print("Windows hosted C ABI:", tag, "frameless leaf/tail calls verified", flush=True)


def verify(repo, fixtures, cmd, env):
    clang = shutil.which("clang.exe")
    if not clang:
        clang = Path(os.environ["ProgramFiles"]) / "LLVM" / "bin" / "clang.exe"
    target = "--target=x86_64-pc-windows-msvc"
    print(invoke([clang, "--version"], repo).decode().strip(), flush=True)
    with tempfile.TemporaryDirectory(prefix="zincar-c-abi-win-") as d:
        work = Path(d)
        bad = repo / "cabi-test-reject.zcr"
        bad.write_text('export "C" unsafe fn bad() i64 { sys_exit(1); return 0; }\n',
                       encoding="ascii")
        try:
            for backend in ("native", "llvm"):
                p = subprocess.run([*cmd, bad.name, "--backend", backend], cwd=repo,
                                   env=env, capture_output=True, timeout=90)
                assert p.returncode != 0 and not p.stdout, p
                assert b"does not support freestanding syscalls" in p.stderr, p
        finally:
            bad.unlink()
        # Pass literal quotes through cmd.exe: quoted equals options are one
        # batch token and must not swallow the following --safe or --opt.
        head = subprocess.list2cmdline([os.fspath(arg) for arg in cmd])
        sample = repo / "cabi-test-options.zcr"
        shutil.copyfile(fixtures / "windows_positions.zcr", sample)
        sibling = sample.with_suffix(".exe")
        sibling.mkdir()  # emission must not inspect an executable output path
        try:
            expected = invoke([*cmd, sample.name, "--backend", "llvm",
                               "--target", "windows-x86_64", "--safe", "--opt"], repo, env)
            plain = invoke([*cmd, sample.name, "--backend", "llvm", "--safe", "--no-opt"], repo, env)
            assert expected != plain, "fixture must expose --opt being skipped"
            for flags in ('"--backend=llvm" --opt "--target=windows-x86_64" --safe',
                          '"--target=windows-x86_64" --opt "--backend=llvm" --safe'):
                quoted = invoke(f"{head} {sample.name} {flags}", repo, env)
                assert quoted == expected, flags
        finally:
            sibling.rmdir()
            sample.unlink()
        unsafe = repo / "cabi-test-safe.zcr"
        unsafe.write_text('export "C" fn guarded(p:i64) i64 { return get64(p); }\n',
                          encoding="ascii")
        try:
            assert invoke([*cmd, unsafe.name, "--backend", "llvm", "--raw"], repo, env)
            for flags in ("", " --safe"):
                p = subprocess.run(f'{head} {unsafe.name} "--backend=llvm"{flags}',
                                   cwd=repo, env=env, capture_output=True, timeout=90)
                assert p.returncode == 1 and not p.stdout and b"unsafe" in p.stderr, p
        finally:
            unsafe.unlink()
        for name in ("windows_positions", "pointers", "fncast", "cstructs", "aggregates",
                     "extended", "float_bridge", "ffi_smoke", "ffi_out"):
            for backend in ("native", "llvm"):
                for opt in (False, True):
                    flags = ["--opt"] if opt else ["--no-opt"]
                    tag = f"{name}-{backend}-{int(opt)}"
                    src = work / (tag + (".s" if backend == "native" else ".ll"))
                    obj = work / (tag + ".obj")
                    exe = work / (tag + ".exe")
                    cmd_source = "cabi-test-source.zcr"
                    shutil.copyfile(fixtures / (name + ".zcr"), repo / cmd_source)
                    try:
                        out = invoke([*cmd, cmd_source, "--safe", "--backend", backend, *flags],
                                     repo, env)
                    finally:
                        (repo / cmd_source).unlink()
                    assert b"__imp_ExitProcess" not in out
                    if backend == "native":
                        assert b".seh_proc" in out and b".seh_endprologue" in out
                        assert b".note.GNU-stack" not in out and b"@function" not in out
                        assert b"__zincar_win_dirs" not in out
                        if name == "windows_positions" and not opt:
                            assert b"call __zincar_win_probe" in out
                    else:
                        assert b'x86_64-pc-windows-msvc' in out and b' uwtable' in out
                    src.write_bytes(out)
                    c_flags = ["-O2" if opt else "-O0"]
                    invoke([clang, target, *c_flags, "-c", src, "-o", obj], work)
                    verify_unwind(clang, target, c_flags, src, obj, work, tag)
                    invoke([clang, target, "-O2", "-fuse-ld=lld", fixtures / (name + ".c"),
                            obj, "-o", exe], work)
                    assert invoke([exe], work) == b""
                    print("Windows hosted C ABI:", tag, "PASS", flush=True)
        module_dir = repo / "cabi-test-modules"
        if module_dir.exists():
            shutil.rmtree(module_dir)
        shutil.copytree(fixtures / "modules", module_dir)
        module_flags = [arg for name in ("left.zcr", "right.zcr", "leaf.zcr",
                                         "ffi_shared.zcr", "ffi_peer.zcr")
                        for arg in ("--module-source", "cabi-test-modules/" + name)]
        try:
            for backend in ("native", "llvm"):
                for opt in (False, True):
                    flags = ["--opt"] if opt else ["--no-opt"]
                    for entry, host in (("named.zcr", "modules.c"),
                                        ("ffi_entry.zcr", "ffi_modules.c")):
                        tag = entry[:-4] + "-" + backend + "-" + str(int(opt))
                        src = work / (tag + (".s" if backend == "native" else ".ll"))
                        obj = work / (tag + ".obj")
                        exe = work / (tag + ".exe")
                        out = invoke([*cmd, "cabi-test-modules/" + entry, "--safe",
                                      *module_flags, "--backend", backend, *flags], repo, env)
                        assert b"__imp_ExitProcess" not in out
                        if backend == "native":
                            assert b".seh_proc" in out and b".note.GNU-stack" not in out
                        else:
                            assert b'x86_64-pc-windows-msvc' in out and b" uwtable" in out
                        src.write_bytes(out)
                        c_flags = ["-O2" if opt else "-O0"]
                        invoke([clang, target, *c_flags, "-c", src, "-o", obj], work)
                        invoke([clang, target, "-O2", "-fuse-ld=lld",
                                fixtures / "modules" / host, obj, "-o", exe], work)
                        assert invoke([exe], work) == b""
                        print("Windows hosted C ABI:", tag, "named module PASS", flush=True)
            for source, message in (
                ("transitive_cabi.zcr", b"module is not imported by this file"),
                ("private_cabi.zcr", b"module symbol is private"),
            ):
                p = subprocess.run([*cmd, "cabi-test-modules/" + source, "--safe",
                                    *module_flags],
                                   cwd=repo, env=env, capture_output=True, timeout=90)
                assert p.returncode != 0 and not p.stdout and message in p.stderr, p
            ordinary = work / "modules-ordinary.exe"
            p = subprocess.run([*cmd[:-1], "build", "cabi-test-modules/ordinary.zcr",
                                *module_flags, "-o", str(ordinary)], cwd=repo, env=env,
                               capture_output=True, timeout=180)
            assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
            p = subprocess.run([str(ordinary)], cwd=work, env=env, capture_output=True, timeout=30)
            assert p.returncode == 42, (p.returncode, p.stdout, p.stderr)
            for source, message in (
                ("transitive.zcr", b"module is not imported by this file"),
                ("private.zcr", b"module symbol is private"),
            ):
                p = subprocess.run([*cmd[:-1], "build", "cabi-test-modules/" + source,
                                    *module_flags, "-o", str(work / "modules-rejected.exe")],
                                   cwd=repo, env=env, capture_output=True, timeout=90)
                assert p.returncode != 0 and not p.stdout and message in p.stderr, p
            print("Windows hosted C ABI: named module resolution (ordinary + C ABI) PASS", flush=True)
        finally:
            shutil.rmtree(module_dir, ignore_errors=True)
