"""Run the CLI build suite in private source trees."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE_DIRS = (
    "asm0", "bin", "bootstrap", "cc", "compiler", "examples",
    "ir", "lib", "limits", "rt", "seed", "tests", "tools",
)
NATIVE_SUFFIX = {
    "linux-x86_64": "", "macos-x86_64": ".macos", "macos-aarch64": ".aarch64",
}


def stage(root, fixture, historical):
    fixture.mkdir()
    ignore = shutil.ignore_patterns("__pycache__")
    for name in SOURCE_DIRS:
        if not historical and name in ("seed", "cc", "asm0"):
            continue
        if not historical and name == "bootstrap":
            shutil.copytree(root / "bootstrap/native", fixture / "bootstrap/native")
        else:
            shutil.copytree(root / name, fixture / name, ignore=ignore)
    if historical:
        shutil.copy2(root / "bootstrap.lock", fixture / "bootstrap.lock")
    else:
        # The independent IR printer uses the frozen capacity oracle, not
        # a retired seed compiler or production snapshot.
        (fixture / "seed").mkdir()
        shutil.copy2(root / "seed/limits.zcr", fixture / "seed/limits.zcr")


def cache_valid(root):
    return subprocess.run(
        ["/bin/sh", "tools/checkout-bootstrap-cache.sh", "check"],
        cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode == 0


def copy_verified_cache(root, fixture, target):
    """Copy only the exact native checkout receipt and its named tool inputs."""
    suffix = NATIVE_SUFFIX[target]
    tools = (f"zincar1{suffix}", f"zincar1.base{suffix}", f"zincar-as{suffix}",
             "test/zincar1", "test/zincar-as", "test/zincar-be")
    names = [f"native-checkout.{target}.sha256", f"native-checkout.{target}.sources"]
    names.extend(tools)
    names.extend(name + ".origin" for name in tools)
    for name in names:
        source = root / ".build" / name
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"prepared checkout input is not a regular file: {source}")
        destination = fixture / ".build" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if not cache_valid(fixture):
        raise ValueError("private prepared checkout does not match its source receipt")


def run_split(executable, tools, suite_args, root, directory, *, prepared_only=False):
    target = suite_args[0]
    jobs = []
    warm_roles = ("warm-invalidate-only", "warm-cli-only")
    roles = warm_roles if prepared_only else ("cold-only", *warm_roles)
    for role in roles:
        fixture = directory / (role + "-tree")
        stage(root, fixture, False)
        if (fixture / ".build").exists():
            raise ValueError("independent build fixture was not initially clean")
        private = directory / (role + "-scratch")
        private.mkdir()
        if role in warm_roles:
            copy_verified_cache(root, fixture, target)
        jobs.append((role, fixture, private, directory / (role + ".log")))

    def run_job(job):
        role, fixture, private, log = job
        with log.open("wb") as stream:
            return subprocess.run(
                [executable, tools, str(private), *suite_args, role],
                cwd=fixture, stdout=stream, stderr=subprocess.STDOUT,
            ).returncode

    # Empty-checkout, verified source invalidation, and ordinary CLI checks
    # each have an isolated source tree and native cache.
    with ThreadPoolExecutor(max_workers=len(roles)) as pool:
        futures = [pool.submit(run_job, job) for job in jobs]
        results = [future.result() for future in futures]
    for job, result in zip(jobs, results):
        role, _, _, log = job
        print(f"--- independent build lane {role} (exit {result}) ---", flush=True)
        print(log.read_text(errors="replace"), end="", flush=True)
    status = next((result for result in results if result != 0), 0)
    if status != 0:
        return status
    warm_images = [job[2] / "h1" for job in jobs if job[0] in warm_roles]
    if warm_images[0].read_bytes() != warm_images[1].read_bytes():
        raise AssertionError("independent warm build artifacts differ")
    if prepared_only:
        print("NOT RUN: four independent empty-checkout cold build assertions and cold/warm byte comparison; "
              "the protected main predecessor producer and full cold suite retain this proof", flush=True)
        return 0
    cold_image = jobs[0][2] / "h1"
    warm_image = warm_images[0]
    if cold_image.read_bytes() != warm_image.read_bytes():
        raise AssertionError("cold and prepared native build output differ")
    print("PASS: independent cold and prepared build artifacts are byte-identical", flush=True)
    return 0



def main():
    executable, tools, scratch, *suite_args = sys.argv[1:]
    prepared_only = len(suite_args) == 4 and suite_args[-1] == "prepared-only"
    if prepared_only:
        suite_args.pop()
    if len(suite_args) != 3:
        raise ValueError("invalid build fixture invocation")
    root = Path.cwd().resolve()
    with tempfile.TemporaryDirectory(prefix="build-tree-", dir=scratch) as directory:
        directory = Path(directory).resolve()
        historical = (root / "bootstrap.lock").exists()
        target = suite_args[0]
        if (not historical and target in NATIVE_SUFFIX and cache_valid(root)):
            return run_split(executable, tools, suite_args, root, directory, prepared_only=prepared_only)
        if prepared_only:
            raise ValueError("prepared-only build requires a verified native current checkout")
        # Preserve the complete serial contract when there is no verified
        # prepared pair. Never fabricate a receipt or skip cold validation.
        print("build fixture: no verified prepared pair, using full serial suite", flush=True)
        fixture = directory / "source"
        stage(root, fixture, historical)
        return subprocess.run(
            [executable, tools, scratch, *suite_args], cwd=fixture
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
