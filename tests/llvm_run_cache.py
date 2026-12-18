"""LLVM-backed runs must never read or publish the native run image."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]


def snapshot(*paths):
    return tuple((path.read_bytes(), path.stat().st_mtime_ns) for path in paths)


def exercise(root, cli, work, env=None):
    source = work / ("llvm-run-failure-" + work.name.replace(" ", "-") + ".zcr")
    source.write_text('fn main() i64 { return get8(ptr("A")) - 28; }\n', encoding="ascii")
    cache = root / ".build/run"
    image = cache / source.stem
    receipt = cache / (source.stem + ".mkexe")

    def invoke(*flags, run_env=env):
        return subprocess.run([*cli, "run", "--native", source, *flags], cwd=root,
                              env=run_env, capture_output=True, timeout=90)

    try:
        raw = invoke("--raw")
        assert (raw.returncode, raw.stdout, raw.stderr) == (37, b"", b""), raw
        prior = snapshot(image, receipt)
        entries = set(cache.iterdir())
        # The diagnostic must come from the real compiler, before invoking
        # clang. This failure regression does not require clang in PATH.
        for mode in ((), ("--safe",)):
            checked = invoke(*mode, "--backend=llvm")
            assert checked.returncode == 1 and not checked.stdout, checked
            assert b"raw built-in requires an unsafe context" in checked.stderr, checked
        assert snapshot(image, receipt) == prior
        assert set(cache.iterdir()) == entries
        cached = invoke("--raw")
        assert (cached.returncode, cached.stdout, cached.stderr) == (37, b"", b""), cached
        assert not cached.stderr and snapshot(image, receipt) == prior, cached

        # Let the real Zincar LLVM compiler succeed, then simulate an
        # external linker that leaves a partial binary and exits nonzero.
        shim = work / "clang"
        shim.write_text(
            '#!/bin/sh\nfor out do :; done\nprintf partial > "$out"\n'
            'echo "test link failure" >&2\nexit 1\n', encoding="ascii")
        shim.chmod(0o755)
        link_env = (os.environ if env is None else env).copy()
        link_env["PATH"] = str(work) + os.pathsep + link_env.get("PATH", os.defpath)
        linked = invoke("--raw", "--backend=llvm", run_env=link_env)
        assert (linked.returncode, linked.stdout, linked.stderr) == (1, b"", b"test link failure\n"), linked
        assert snapshot(image, receipt) == prior
        assert set(cache.iterdir()) == entries

        # Use the real compiler but a deterministic linker shim. The
        # resulting private image signals readiness while it is executing,
        # then waits for an overlapping native run before returning.
        shim.write_text('#!/bin/sh\nfor out do :; done\ncp "$LLVM_PROBE" "$out"\n',
                        encoding="ascii")
        probe = work / "llvm-image"
        probe.write_text(
            '#!/bin/sh\n[ "$1" = "--raw" ] && [ "$2" = "with spaces" ] || exit 98\n'
            'printf "%s\\n" "$0" > "$LLVM_READY"\n'
            'while [ ! -f "$LLVM_RELEASE" ]; do sleep 0.01; done\nexit 61\n',
            encoding="ascii")
        ready = work / "llvm-ready"
        release = work / "llvm-release"
        link_env.update(LLVM_PROBE=str(probe), LLVM_READY=str(ready), LLVM_RELEASE=str(release))
        llvm = subprocess.Popen([*cli, "run", "--native", source, "--raw", "--backend=llvm",
                                 "--", "--raw", "with spaces"], cwd=root, env=link_env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = monotonic() + 20
            while not ready.is_file() or not ready.stat().st_size:
                if llvm.poll() is not None or monotonic() >= deadline:
                    raise AssertionError(("LLVM image did not become ready", llvm.poll()))
                sleep(0.01)
            private_image = Path(ready.read_text(encoding="ascii").strip())
            assert private_image != image and private_image.is_file()
            native = invoke("--raw")
            assert (native.returncode, native.stdout, native.stderr) == (37, b"", b""), native
            assert snapshot(image, receipt) == prior
        finally:
            release.touch()
            stdout, stderr = llvm.communicate(timeout=15)
        assert (llvm.returncode, stdout, stderr) == (61, b"", b""), (llvm.returncode, stdout, stderr)
        assert not private_image.exists() and set(cache.iterdir()) == entries

        # A killed script still terminates the launcher by the same signal.
        probe.write_text('#!/bin/sh\nkill -TERM $$\n', encoding="ascii")
        signaled = invoke("--raw", "--backend=llvm", run_env=link_env)
        assert (signaled.returncode, signaled.stdout, signaled.stderr) == (-signal.SIGTERM, b"", b""), signaled
        assert snapshot(image, receipt) == prior and set(cache.iterdir()) == entries

        if shutil.which("clang", path=None if env is None else env.get("PATH")):
            llvm = invoke("--raw", "--backend=llvm")
            assert (llvm.returncode, llvm.stdout, llvm.stderr) == (37, b"", b""), llvm
            assert snapshot(image, receipt) == prior
            assert set(cache.iterdir()) == entries
            print("LLVM RUN CACHE PASS: Clang-linked script leaves native cache unchanged")
    finally:
        for path in (image, receipt):
            if path.exists():
                path.unlink()
    print("LLVM RUN CACHE PASS: compile/link failures, concurrent native/LLVM execution, and signal cleanup")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="llvm run cache ") as directory:
        exercise(ROOT, [ROOT / "bin/zincar"], Path(directory))
