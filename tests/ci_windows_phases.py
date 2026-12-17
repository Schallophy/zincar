"""Compare serial and overlapping Windows CI phases in independent checkouts."""
from pathlib import Path
from time import monotonic, sleep
import argparse
import os
import runpy
import subprocess
import sys

WORKERS = runpy.run_path(str(Path(__file__).with_name("windows_install_workers.py")))
PHASES = ("cold", "installed")
# No test code executes, and no grandchildren can exist, before Job assignment.
GATED = r"""import runpy, sys
if sys.stdin.buffer.readline() != b'RUN\n':
    sys.exit(125)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def exercise(roots, *, parallel, timeout=3500, job_factory=WORKERS["Job"]):
    if set(roots) != set(PHASES):
        raise ValueError("exactly cold and installed checkouts are required")
    roots = {role: path.resolve(strict=True) for role, path in roots.items()}
    cold, installed = (roots[phase] for phase in PHASES)
    if cold == installed or cold in installed.parents or installed in cold.parents:
        raise ValueError("Windows CI phases require disjoint source checkouts")
    for root in roots.values():
        if (root / ".build").exists():
            raise ValueError("Windows CI phase already has a checkout-local build")

    elapsed = {}
    processes = []
    start = monotonic()
    deadline = start + timeout
    with WORKERS["scratch"]() as scratch:
        try:
            with job_factory() as job:
                for phase in PHASES:
                    root = roots[phase]
                    temp = scratch / phase
                    temp.mkdir()
                    log = scratch / f"{phase}.log"
                    cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-c", GATED,
                           str(root / "tests/ci_source_install.py"), phase, "windows-x86_64"]
                    env = {**os.environ, "TEMP": str(temp), "TMP": str(temp),
                           "TMPDIR": str(temp), "BOOTSTRAP_DIR": "", "PY": ""}
                    with log.open("wb") as stream:
                        proc = subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.PIPE,
                                                stdout=stream, stderr=subprocess.STDOUT)
                    processes.append((phase, proc, log, monotonic()))
                    try:
                        job.assign(proc.pid)
                        with proc.stdin:
                            proc.stdin.write(b"RUN\n")
                    except BaseException:
                        if proc.poll() is None:
                            proc.kill()
                        raise
                    if not parallel:
                        wait_for(processes[-1:], elapsed, deadline)
                if parallel:
                    wait_for(processes[:], elapsed, deadline)
        finally:
            for phase, proc, log, _ in processes:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                finally:
                    proc.wait(timeout=15)
                print(f"--- Windows CI {phase} phase (exit {proc.returncode}) ---", flush=True)
                print(log.read_text(encoding="utf-8", errors="replace"), end="", flush=True)
    mode = "parallel" if parallel else "serial"
    wall = monotonic() - start
    print(f"WINDOWS PHASES PASS mode={mode} wall={wall:.3f}s "
          f"cold={elapsed['cold']:.3f}s installed={elapsed['installed']:.3f}s", flush=True)
    return elapsed, wall


def wait_for(pending, elapsed, deadline):
    while pending:
        for worker in pending[:]:
            phase, proc, _, start = worker
            status = proc.poll()
            if status is not None:
                elapsed[phase] = monotonic() - start
                pending.remove(worker)
                if status:
                    raise RuntimeError(f"Windows CI {phase} phase exited {status}")
        if pending:
            if monotonic() >= deadline:
                raise TimeoutError("Windows CI phases exceeded their deadline")
            sleep(0.025)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("serial", "parallel"))
    for phase in PHASES:
        parser.add_argument(phase, type=Path)
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("phase comparison requires native Windows")
    exercise({phase: getattr(args, phase) for phase in PHASES},
             parallel=args.mode == "parallel")


if __name__ == "__main__":
    main()
