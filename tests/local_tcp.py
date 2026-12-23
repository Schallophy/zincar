"""Single IPv4 localhost-port probes through the installed compiler and live IR."""
import argparse
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/local-tcp.zcr"
PYMODEL = r"""
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
path, mode, *args = sys.argv[2:]
def fresh():
    with open(path) as f:
        return Interp(parse(f.read()))
if mode == "real":
    r = fresh()
    # Optimized IR can inline exercise into main. Use the same live probe
    # entry as the injected checks and preserve the loop, expected result and
    # single interpreter instance for all repeated connections.
    port, ns, expected, repetitions = map(int, args)
    for i in range(repetitions):
        actual = r.call("probe_status", [port, ns])
        if actual != expected:
            print(f"loopback probe {i}: expected {expected}, got {actual}", file=sys.stderr)
            sys.exit(13)
    sys.exit(42)
def check(port, ns, opens, ticks, steps, closes, expected, wanted):
    r = fresh()
    events = []
    def canned(name, answers):
        it = iter(answers)
        def provide(*a):
            events.append((name, *a))
            return next(it)
        return provide
    r.syscalls["local_tcp_open"] = canned("open", opens)
    step = canned("step", steps)
    close = canned("close", closes)
    r.syscalls["local_tcp_step"] = lambda fd, arg, op: close(fd) if op == 3 else step(fd, arg, op)
    r.syscalls["monotonic_ns"] = canned("clock", ticks)
    got = r.call("probe_status", [port, ns])
    assert (got, events) == (expected, wanted), (got, events)
check(0, 1, [], [], [], [], -22, [])
check(65536, 1, [], [], [], [], -22, [])
check(5, -1, [], [], [], [], -22, [])
check(5, 1, [-24], [], [], [], -24, [("open",)])
check(5, 1, [0], [-5], [], [-4], -5, [("open",), ("clock",), ("close", 0)])
check(5, 1, [0], [0], [1], [-4], -4,
      [("open",), ("clock",), ("step", 0, 5, 0), ("close", 0)])
# EINTR is injected deterministically; two poll waits use the original deadline.
check(5, 3000000, [0], [0, 0, 1000000, 3000000], [2, -4, 0], [0], 0,
      [("open",), ("clock",), ("step", 0, 5, 0), ("clock",),
       ("step", 0, 3, 1), ("clock",), ("step", 0, 2, 1),
       ("clock",), ("close", 0)])
# Zero timeout still performs one non-blocking poll.
check(5, 0, [0], [0, 0], [2, 1, 1], [0], 1,
      [("open",), ("clock",), ("step", 0, 5, 0), ("clock",),
       ("step", 0, 0, 1), ("step", 0, 0, 2), ("close", 0)])
check(5, 0, [0], [0, 1, 2], [2, 0], [0], 0,
      [("open",), ("clock",), ("step", 0, 5, 0), ("clock",),
       ("step", 0, 0, 1), ("clock",), ("close", 0)])
"""
LIMIT = r"""
import os, resource, sys
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
os.execv(sys.argv[1], sys.argv[1:])
"""


def check_runner(run, listener, port, supported):
    if not supported:
        run(port, 0, -38, 1)
        return
    # A bound-but-not-listening socket is owned by this fixture; no third-party
    # port is chosen or queried and no release-to-bind race is needed.
    run(0, 0, -22, 1)
    run(port, -1, -22, 1)
    run(port, 10000000, 0, 64)
    # Request enough pending connections for the full burst even if a busy
    # host delays the accept thread. The one-second client deadline stays fixed.
    listener.listen(256)
    event = Event()
    ready = Event()
    listener.settimeout(.1)
    errors = []

    def drain():
        ready.set()
        while not event.is_set():
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(2)
                try:
                    data = conn.recv(1)
                    if data:
                        errors.append(data)
                except OSError as error:
                    errors.append(error)

    thread = Thread(target=drain)
    thread.start()
    try:
        assert ready.wait(timeout=3), "loopback accept thread did not start"
        run(port, 1000000000, 1, 128)
        # Native local connections can complete within the zero-poll budget on
        # real platforms; require readiness only with the positive budget.
    finally:
        event.set()
        thread.join(timeout=3)
        assert not thread.is_alive()
    assert not errors, errors


def exercise(base, supported, *, limit=False, env=None):
    def run(*args):
        cmd = [str(x) for x in (*base, *args)]
        if limit:
            cmd = [sys.executable, "-I", "-B", "-c", LIMIT, *cmd]
        result = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), (args, result)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        check_runner(run, listener, listener.getsockname()[1], supported)


def native_run(executable, target, env=None):
    supported = target in ("linux-x86_64", "macos-aarch64", "macos-x86_64")
    exercise([executable], supported, limit=os.name != "nt", env=env)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", default={
        ("Linux", "x86_64"): "linux-x86_64",
        ("Darwin", "arm64"): "macos-aarch64",
        ("Darwin", "x86_64"): "macos-x86_64",
        ("Windows", "AMD64"): "windows-x86_64",
    }.get((platform.system(), platform.machine())))
    parser.add_argument("--cli", default=ROOT / "bin/zincar")
    parser.add_argument("--compiler", default=ROOT / ".build" / {
        "arm64": "zincar1.aarch64", "x86_64": ("zincar1.macos" if sys.platform == "darwin" else "zincar1")
    }.get(platform.machine(), "zincar1.exe"))
    parser.add_argument("--native", action="store_true", help="run a prebuilt native fixture")
    parser.add_argument("--executable", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="zincar-checked-local-tcp-") as tmp:
        out = Path(tmp)
        if options.native:
            assert options.executable
            native_run(options.executable.resolve(), options.target)
            print(f"LOCAL TCP native PASS: {options.target}")
            return

        for index, flags in enumerate(([], ["--opt"])):
            name = out / f"local-tcp-{index}"
            if sys.platform == "win32":
                name = name.with_suffix(".exe")
            subprocess.run([options.cli, "build", FIXTURE, "--safe", *flags,
                            "--module-source", "lib/decimal.zcr", "-o", name],
                           cwd=ROOT, check=True, timeout=180)
            native_run(name, options.target)
            ir = name.with_suffix(".ir")
            execute = [options.compiler, FIXTURE, "--safe", "--emit=ir", "--stdlib-root=" + (ROOT / "lib").as_posix(),
                       "--target=" + options.target, "--module-source=lib/decimal.zcr", *flags]
            ir.write_bytes(subprocess.check_output(execute, cwd=ROOT, timeout=90))
            prefix = [sys.executable, "-I", "-B", "-c", PYMODEL, ROOT, ir]
            exercise([*prefix, "real"], os.name != "nt", limit=os.name != "nt")
            subprocess.run([*prefix, "injected"], cwd=ROOT, check=True, timeout=30)
        print(f"LOCAL TCP PASS: native plus live and injected IR, default/optimized ({options.target})")


if __name__ == "__main__":
    main()
