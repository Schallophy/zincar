"""Choose native PR platforms from a verified merge-tree delta.

Kept in the base checkout when invoked by Actions. Only exact paths with
audited native owners can narrow acceptance. In particular, compiler/,
frozen inputs, shared tooling and all unknown paths imply every platform.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

PLATFORMS = ("linux", "macos_arm64", "macos_x64", "windows")
MACOS = ("macos_arm64", "macos_x64")
NATIVE_ONLY = {
    b"tests/jit_linux.py": ("linux",),
    b"tools/jit_runner.c": ("macos_arm64",),  # MAP_JIT runner rejects other architectures.
    b"tests/c_abi_macos.py": MACOS,
    b"tests/macho_asm_compat.py": MACOS,
    # This fixture is loaded only by verify_seed_parity, invoked on native
    # Intel. Do not scope the other macho-intel fixtures: Linux/ARM CI use
    # them for cross-assembly and Rosetta.
    b"tests/fixtures/macho-intel/seed-abi.zcr": ("macos_x64",),
    b"tools/jit_windows.c": ("windows",),
    b"tests/jit_windows.py": ("windows",),
    b"tests/c_abi_windows.py": ("windows",),
}

# These run after publication in native acceptance or the full strict suite.
# Do not admit arbitrary Python/test drivers: launcher, CI, package checks,
# bootstrap structure, native setup and installation tests remain protected.
INTEL_DOWNSTREAM_TESTS = frozenset({
    b"tests/argv_view.py", b"tests/core_acceptance.py", b"tests/dir.zcr",
    b"tests/owned_file.py", b"tests/raw_handle_authority.py",
    b"tests/syscalls.zcr", b"tests/windows_dir.zcr",
})
INTEL_PROTECTED_LIVE = frozenset({
    b"compiler/limits.zcr", b"lib/sha256.zcr", b"lib/source.zcr",
    b"tests/fixtures/macho-intel/seed-abi.zcr",
})


def intel_dependency_class(path):
    # Conservative ASCII normal path grammar and explicit typed source classes.
    # This only admits the independent BYTE check in the native job; naming a
    # path is not evidence it was staged or compiled into the installed pair.
    if (not re.fullmatch(rb"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", path)
            or any(part.startswith(b".") for part in path.split(b"/"))
            or path in INTEL_PROTECTED_LIVE):
        return None
    if path in INTEL_DOWNSTREAM_TESTS:
        return "downstream"
    if path.startswith((b"compiler/", b"lib/", b"rt/", b"examples/")) and path.endswith(b".zcr"):
        return "staged"
    if (path.startswith((b"docs/", b"spec/")) and path.endswith(b".md")
            or path.startswith((b"experiments/line-reader/", b"experiments/real-project/"))
               and path.endswith((b".md", b".zcr"))
            or path.startswith(b"tests/fixtures/") and path.endswith((b".zcr", b".ir", b".s", b".txt", b".json"))
            or path.startswith(b"tests/golden/") and path.endswith((b".sha256", b".tokens", b".txt"))):
        return "downstream"
    return None


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30
    ).stdout


def changed_paths(base, head, merge):
    if not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (base, head, merge)):
        raise ValueError("invalid PR commit ID")
    if git("rev-parse", "HEAD").strip() != base.encode("ascii"):
        raise ValueError("router checkout does not match the PR base")
    # Read the actual commit header; git's ancestry walk can hide parents
    # for a shallow commit. Do not execute or check out the candidate.
    header = git("cat-file", "commit", merge).split(b"\n\n", 1)[0]
    parents = [row[7:] for row in header.splitlines() if row.startswith(b"parent ")]
    if parents != [base.encode("ascii"), head.encode("ascii")]:
        raise ValueError("PR merge commit parents do not match the event")
    # Treat renames as delete + add. Both old and new paths contribute,
    # without depending on similarity guesses or GitHub API page limits.
    data = git("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
               "--no-textconv", "--ignore-submodules=none", base, merge, "--")
    if not data or not data.endswith(b"\0"):
        raise ValueError("empty or incomplete change list")
    paths = data[:-1].split(b"\0")
    if not all(paths):
        raise ValueError("empty path in change list")
    return paths


def choose(event, base=None, head=None, merge=None):
    if event != "pull_request":
        return set(PLATFORMS), "non-PR: full native verification"
    try:
        paths = changed_paths(base, head, merge)
    except (ValueError, OSError, subprocess.SubprocessError):
        return set(PLATFORMS), "unverified PR diff: full native verification"
    if any(path not in NATIVE_ONLY for path in paths):
        return set(PLATFORMS), "shared, frozen, or unclassified change: full native verification"
    return {platform for path in paths for platform in NATIVE_ONLY[path]}, "verified native-only paths"


def regular_blobs(revision, paths):
    rows = git("ls-tree", "-r", "-z", "--full-tree", revision)
    observed = set()
    for row in rows.split(b"\x00"):
        if not row:
            continue
        descriptor, sep, path = row.partition(b"\t")
        if not sep:
            raise ValueError("malformed trusted Git tree")
        if path in paths:
            if path in observed or not re.fullmatch(rb"100644 blob [0-9a-f]{40}", descriptor):
                return None
            observed.add(path)
    return observed


def intel_install(event, base, head, merge, env):
    """A separate admission decision, never a platform pass or a cache hit."""
    repo = env.get("GITHUB_REPOSITORY_ID", "")
    if (event != "pull_request" or env.get("CI_PR_BASE_REF") != "main"
            or not re.fullmatch(r"[1-9][0-9]*", repo)
            or env.get("CI_PR_BASE_REPO_ID") != repo):
        return "source"
    try:
        paths = changed_paths(base, head, merge)
        if any(intel_dependency_class(path) is None for path in paths):
            return "source"
        # Check tracked types in both verified trees with one bounded git
        # operation each. Admit regular source edits/additions only. A
        # deletion or rename (delete + add) deliberately keeps full install.
        want = set(paths)
        prior, current = (regular_blobs(revision, want) for revision in (base, merge))
        if current != want or prior is None:
            return "source"
    except (ValueError, OSError, subprocess.SubprocessError):
        return "source"
    return "receipt"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--merge", default="")
    parser.add_argument("--actions-output", type=Path)
    args = parser.parse_args()
    platforms, reason = choose(args.event, args.base, args.head, args.merge)
    print(f"{reason}: {', '.join(p for p in PLATFORMS if p in platforms)}", file=sys.stderr)
    values = [f"{name}={'run' if name in platforms else 'skip'}\n" for name in PLATFORMS]
    install = intel_install(args.event, args.base, args.head, args.merge, os.environ)
    print(f"Intel installation routing: {install}", file=sys.stderr)
    values.append(f"intel_install={install}\n")
    if args.actions_output:
        with args.actions_output.open("a", encoding="ascii") as output:
            output.writelines(values)
    else:
        sys.stdout.writelines(values)


if __name__ == "__main__":
    main()
