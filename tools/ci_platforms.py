"""Choose native PR platforms from a verified merge-tree delta.

Kept in the base checkout for PRs. Ordinary shared language sources select
Linux; exact paths with audited native owners add their affected hosts.
Bootstrap-critical inputs and unclassified changes still select every host.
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

# Shared source changes that have a specifically affected native backend.
# Linux still exercises the common compiler and cross-target generation.
SHARED_NATIVE = {
    b"compiler/backend_windows.zcr": ("windows",),
    b"compiler/win_build_cache.zcr": ("windows",),
    b"compiler/backend_arm64.zcr": ("macos_arm64",),
    b"compiler/as_arm64.zcr": ("macos_arm64",),
    b"compiler/a64_codec.zcr": ("macos_arm64",),
    b"tests/windows_dir.zcr": ("windows",),
}

# Audited narrative-only documents, neither executable examples nor embedded
# doc pages nor source-root inputs. Only regular-file edits of these exact
# paths are neutral; unknown docs, additions/deletions, links and mode changes
# stay conservative.
NEUTRAL_DOCS = frozenset({
    b"docs/ci-phases.md", b"docs/repository-map.md",
    b"docs/bootstrap-history.md", b"docs/frozen-anchor-artifacts.md",
    b"docs/native-distribution-plan.md", b"docs/jit-windows.md",
})

# These run after publication in native acceptance or the full strict suite.
# Do not admit arbitrary Python/test drivers: launcher, CI, package checks,
# bootstrap structure, native setup and installation tests remain protected.
INTEL_DOWNSTREAM_TESTS = frozenset({
    b"tests/argv_view.py", b"tests/core_acceptance.py", b"tests/dir.zcr",
    b"tests/owned_file.py", b"tests/raw_handle_authority.py",
    b"tests/syscalls.zcr", b"tests/windows_dir.zcr",
})
# An optimized compiler is itself an optimizer input. A predecessor built
# before an optimizer change can legitimately emit different compiler bytes
# from the current compiler, even when the new compiler reaches a fixed point.
# The fast verifier requires all first-generation bytes to agree, so require
# independent source-root convergence for these changes instead of weakening
# that equality or accepting an old optimized tool as the new fixed point.
OPTIMIZER_SELF_HOST_INPUTS = frozenset({
    b"compiler/main_core.zcr", b"compiler/opt.zcr", b"compiler/dce.zcr",
    b"compiler/inline.zcr", b"compiler/licm.zcr", b"compiler/ind.zcr",
    b"compiler/cfg.zcr", b"compiler/regalloc.zcr",
})
INTEL_PROTECTED_LIVE = frozenset({
    b"compiler/limits.zcr", b"lib/sha256.zcr", b"lib/source.zcr",
    b"tests/fixtures/macho-intel/seed-abi.zcr",
}) | OPTIMIZER_SELF_HOST_INPUTS

# The frozen predecessor manifest hashes these source inputs, and the trusted
# verifier runs the remaining bootstrap and policy gates from the checkout.
# Any PR that can change the frozen-source recipe, chain replay, policy gates,
# or the CI/provenance machinery itself must run the complete cold proof.
COLD_PREFIXES = (
    b"bootstrap/", b"seed/", b"cc/", b"asm0/",
    b"rt/", b"ir/", b"limits/",
)
COLD_PATH_PREFIXES = (
    b"tools/bootstrap", b"tools/anchor", b"tools/ci_", b"tests/bootstrap",
    b"tests/anchor", b"tests/ci_", b"tests/windows_install",
)
COLD_PATHS = frozenset({
    # Only the native CI workflow and the trusted predecessor producer are in
    # the fast-path trust boundary. Other workflow edits still select all four
    # native checks through the unclassified-path rule, but may use fast mode.
    b".github/workflows/ci.yml", b".github/workflows/trusted-anchor.yml",
    b"bootstrap.lock", b"bin/zincar", b"zincarc", b"bin/zincar.cmd",
    b"compiler/limits.zcr", b"examples/hello.zcr", b"tools/tool_policy.py",
    b"tools/windows_cold.py", b"tools/windows_bridge.cas",
    b"tools/capacity_gate.py", b"tools/stack_gate.py", b"tools/frame_gate.py",
    b"tools/guard_gate.py", b"tools/ci-intel-anchor.json",
    b"tools/native-trust-gates.sh", b"tools/checkout-bootstrap-cache.sh",
    b"tests/windows-native.cmd", b"tests/build.zcr", b"tests/lib/build_fixture.py",
    b"tests/runner.zcr", b"tests/lib/suite.zcr",
}) | OPTIMIZER_SELF_HOST_INPUTS


def cold_path(path):
    return (path in COLD_PATHS or path.startswith(COLD_PREFIXES)
            or path.startswith(COLD_PATH_PREFIXES))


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
            or path.startswith(b"tests/fixtures/") and path.endswith((b".zcr", b".ir", b".s", b".txt", b".json"))):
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
    return tree_delta(base, merge)


def tree_delta(base, revision):
    data = git("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
               "--no-textconv", "--ignore-submodules=none", base, revision, "--")
    if not data or not data.endswith(b"\0"):
        raise ValueError("empty or incomplete change list")
    paths = data[:-1].split(b"\0")
    if not all(paths):
        raise ValueError("empty path in change list")
    return paths


def daily_source(path):
    return (re.fullmatch(rb"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+", path)
            and not any(part.startswith(b".") for part in path.split(b"/"))
            and (path.startswith((b"compiler/", b"lib/", b"examples/", b"tests/"))
                 and path.endswith((b".zcr", b".modules"))
                 or path in INTEL_DOWNSTREAM_TESTS))


def select_paths(paths, base, revision):
    if any(cold_path(path) for path in paths):
        return set(PLATFORMS), "bootstrap-critical change: full native verification"
    shared = {path for path in paths if path not in NATIVE_ONLY}
    if any(not daily_source(path) for path in shared):
        return set(PLATFORMS), "unclassified change: full native verification"
    # A deletion, symlink, executable or unexpected tree entry is not an
    # ordinary source edit. Additions are allowed only as regular blobs.
    if shared and (regular_blobs(revision, shared) != shared
                   or regular_blobs(base, shared) is None):
        return set(PLATFORMS), "non-regular or removed source: full native verification"
    selected = {platform for path in paths for platform in NATIVE_ONLY.get(path, ())}
    if shared:
        selected.add("linux")
        selected.update(platform for path in shared for platform in SHARED_NATIVE.get(path, ()))
        return selected, "daily Linux and affected native hosts"
    return selected, "verified native-only paths"


def choose(event, base=None, head=None, merge=None):
    if event == "push":
        # This schedules fresh checks, never reuses or asserts a PR result.
        # Restrict narrowing to a verified single-revision upstream main push.
        try:
            if (os.environ.get("GITHUB_REPOSITORY_ID") != "1500105818"
                    or os.environ.get("GITHUB_REF") != "refs/heads/main"
                    or os.environ.get("GITHUB_SHA") != merge
                    or not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (base, merge))
                    or git("rev-parse", "HEAD").strip() != merge.encode("ascii")
                    or os.environ.get("CI_FORCE_COLD") == "true"):
                raise ValueError("unverified main push")
            header = git("cat-file", "commit", merge).split(b"\n\n", 1)[0]
            parents = [row[7:] for row in header.splitlines() if row.startswith(b"parent ")]
            if not parents or parents[0] != base.encode("ascii"):
                raise ValueError("push is not one first-parent revision")
            platforms, reason = select_paths(tree_delta(base, merge), base, merge)
            return platforms, "main push, fresh cold checks: " + reason
        except (ValueError, OSError, subprocess.SubprocessError):
            return set(PLATFORMS), "unverified main push: full native verification"
    if event != "pull_request":
        return set(PLATFORMS), "non-PR: full native verification"
    if os.environ.get("CI_FORCE_COLD") == "true":
        return set(PLATFORMS), "explicit cold request: all native checks"
    try:
        paths = changed_paths(base, head, merge)
        neutral = set(paths) & NEUTRAL_DOCS
        if neutral:
            if (regular_blobs(base, neutral) == neutral
                    and regular_blobs(merge, neutral) == neutral):
                paths = [path for path in paths if path not in neutral]
    except (ValueError, OSError, subprocess.SubprocessError):
        return set(PLATFORMS), "unverified PR diff: full native verification"
    if not paths:
        return set(), "verified narrative-only edits: native checks not run"
    try:
        return select_paths(paths, base, merge)
    except (ValueError, OSError, subprocess.SubprocessError):
        return set(PLATFORMS), "unverified source types: full native verification"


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


def cold_proof(event, base, head, merge, env):
    """Decide whether the layered full cold bootstrap/trust proof must run."""
    if event != "pull_request":
        return True, "non-PR event: full cold bootstrap and trust proof"
    if env.get("CI_FORCE_COLD") == "true":
        return True, "cold proof requested by workflow input or PR label"
    try:
        paths = changed_paths(base, head, merge)
    except (ValueError, OSError, subprocess.SubprocessError):
        return True, "unverified PR diff: full cold proof"
    for path in paths:
        if cold_path(path):
            return True, "bootstrap-critical path: " + path.decode("utf-8", "replace")
    return False, "normal PR: trusted predecessor fast path when available"


def safe_output(text):
    return "".join(ch if 32 <= ord(ch) < 127 and ch not in "\r\n" else "?" for ch in text)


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
    cold, cold_reason = cold_proof(args.event, args.base, args.head, args.merge, os.environ)
    print(f"Cold proof routing: {'run' if cold else 'skip'}: {cold_reason}", file=sys.stderr)
    values.append(f"cold={'run' if cold else 'skip'}\n")
    values.append(f"cold_reason={safe_output(cold_reason)}\n")
    if args.actions_output:
        with args.actions_output.open("a", encoding="ascii") as output:
            output.writelines(values)
    else:
        sys.stdout.writelines(values)


if __name__ == "__main__":
    main()
