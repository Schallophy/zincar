"""Verify shared-source macOS ARM64 assembly using Zincar and Apple tools."""
import argparse
import pathlib
import platform
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
TARGET = "--target=macos-aarch64"


def run(argv, cwd, code=0):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=60)
    assert p.returncode == code, (argv, p.returncode, p.stdout, p.stderr)
    return p


def verify(compiler, assembler, self_build):
    assert (platform.system(), platform.machine()) == ("Darwin", "arm64")
    with tempfile.TemporaryDirectory(prefix="zincar-macho-asm-") as tmp:
        work = pathlib.Path(tmp)
        for name in ("external.s", "companion.s"):
            (work / name).write_bytes((FIXTURES / "macho-asm" / name).read_bytes())
        compute = FIXTURES / "elf-asm" / "compute.zcr"
        (work / "compute.zcr").write_bytes(compute.read_bytes())
        shared = run([compiler, "compute.zcr", TARGET], work).stdout
        exported = run([str(REPO / "bin" / "zincar"), "emit-macho-asm",
                        "compute.zcr", TARGET], work).stdout
        assert shared and shared == exported
        (work / "compute.s").write_bytes(shared)

        def both(name, expected_status, expected_stdout, companion=False):
            source = name + ".s"
            native_args = [assembler, source, TARGET]
            if companion:
                missing = run(native_args, work, code=1)
                assert not missing.stdout and b"_macho_fixture_step" in missing.stderr
                duplicate = run(native_args + ["--source=" + source], work, code=1)
                assert not duplicate.stdout and b"duplicate label" in duplicate.stderr
                native_args.append("--source=companion.s")
            native = work / (name + "-native")
            native.write_bytes(run(native_args, work).stdout)
            native.chmod(0o755)
            object_paths = []
            for src in [source] + (["companion.s"] if companion else []):
                obj = src + ".o"
                run(["xcrun", "clang", "-arch", "arm64", "-c", src, "-o", obj], work)
                object_paths.append(obj)
            if companion:
                undefined = run(["xcrun", "nm", "-u", object_paths[0]], work).stdout
                assert b"_macho_fixture_step" in undefined
                reloc = run(["xcrun", "otool", "-rv", object_paths[0]], work).stdout
                assert b"_macho_fixture_step" in reloc
            external = work / (name + "-external")
            run(["xcrun", "clang", "-arch", "arm64", "-nostartfiles", "-Wl,-e,_start",
                 *object_paths, "-o", str(external)], work)
            for image in (native, external):
                run(["codesign", "--verify", str(image)], work)
                if expected_status is not None:
                    result = run([str(image)], work, code=expected_status)
                    assert result.stdout == expected_stdout and not result.stderr
            if expected_status is not None:
                print(f"macOS ARM64 shared assembly: {name}: native and external exit {expected_status}")
            return native, external

        both("compute", 42, b"")
        both("external", 37, b"ARM\n", companion=True)
        if self_build:
            modules = subprocess.check_output([sys.executable, "-I", "-B", "tools/tool_policy.py",
                                               "--live-main-module-args"], cwd=REPO).decode("ascii").splitlines()
            (work / "self.s").write_bytes(run(
                [compiler, "compiler/main.zcr", TARGET, "--stack=compiler", *modules], REPO).stdout)
            # The same compiler .s has two executable consumers and each can
            # compile a source program; invoke them directly, not via a mapper.
            selfpaths = both("self", None, b"")
            outputs = [run([str(exe), "compute.zcr", TARGET], work).stdout for exe in selfpaths]
            assert outputs[0] == outputs[1] and outputs[0]
            print("macOS ARM64 shared assembly: self-built compilers emitted identical assembly")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", type=lambda a: str(pathlib.Path(a).resolve()))
    p.add_argument("assembler", type=lambda a: str(pathlib.Path(a).resolve()))
    p.add_argument("--self-build", action="store_true")
    a = p.parse_args()
    verify(a.compiler, a.assembler, a.self_build)
