"""Supervised exact-main snapshot experiment. No network, upload, or default CI path."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {"linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_TOOL = 16 * 1024 * 1024
MAX_MANIFEST = 128 * 1024


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], stderr=subprocess.DEVNULL, timeout=30)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def tree(path, commit):
    if not SHA.fullmatch(commit):
        raise ValueError("expected a complete source commit")
    raw = git(path, "ls-tree", "-r", "-z", "--full-tree", commit)
    result = {}
    for row in raw.split(b"\0")[:-1]:
        meta, name = row.split(b"\t", 1)
        mode, kind, blob = meta.split(b" ")
        if name in result or not re.fullmatch(b"[a-f0-9]{40}", blob):
            raise ValueError("unexpected Git tree inventory")
        result[name] = (mode, kind, blob)
    return result


def ordinary_data(path, item):
    # Only regular in-repo data may be excluded. Frozen snapshot provenance,
    # imported test support, tooling, config, and unknown paths stay included.
    if item[:2] != (b"100644", b"blob"):
        return False
    return ((path.startswith((b"docs/", b"spec/")) and path.endswith(b".md"))
            or path.startswith((b"tests/fixtures/", b"tests/golden/")))


def closure(state):
    h = sha256(b"zincar-ci-tool-inputs-v1\0")
    for path, item in sorted(state.items()):
        if not ordinary_data(path, item):
            h.update(b" ".join(item) + b"\t" + path + b"\0")
    return h.hexdigest()


def live_rebuild(path, before, after):
    if path in {b"compiler/limits.zcr", b"examples/hello.zcr"}:
        return False
    if not path.startswith((b"compiler/", b"lib/", b"examples/")) or not path.endswith(b".zcr"):
        return False
    return all(item is None or item[:2] == (b"100644", b"blob") for item in (before, after))


def decision(repo, base, head, merge, *, full=False):
    if full:
        return "full"
    if not all(SHA.fullmatch(value) for value in (base, head, merge)):
        return "full"
    try:
        parents = git(repo, "rev-list", "-n1", "--parents", merge).decode("ascii").split()
        if parents != [merge, base, head] or git(repo, "rev-parse", "HEAD").strip().decode("ascii") != merge:
            return "full"
        before, after = tree(repo, base), tree(repo, merge)
        if closure(before) == closure(after):
            return "direct"
        changed = [name for name in before.keys() | after.keys() if before.get(name) != after.get(name)]
        for name in changed:
            a, b = before.get(name), after.get(name)
            if all(item is None or ordinary_data(name, item) for item in (a, b)):
                continue
            if not live_rebuild(name, a, b):
                return "full"
        return "rebuild"
    except (ValueError, OSError, subprocess.SubprocessError):
        return "full"


def trusted_bytes(directory, target, base, expected_closure, expected_manifest):
    if target not in TARGETS or not DIGEST.fullmatch(expected_manifest):
        raise ValueError("expected a supported target and independently pinned manifest digest")
    anchor = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
    anchor["normal_entry"](directory, stat.S_ISDIR)
    want = {"compiler", "assembler", "manifest.json"}
    if {p.name for p in directory.iterdir()} != want:
        raise ValueError("invalid exact-main snapshot inventory")
    read = anchor["read_regular"]
    raw = read(directory / "manifest.json", MAX_MANIFEST)
    if digest(raw) != expected_manifest:
        raise ValueError("exact-main manifest failed independent authorization")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict) or canonical(parsed) != raw:
        raise ValueError("invalid exact-main manifest encoding")
    tools = parsed.pop("tools", None)
    identity = {"format": "zincar-exact-main-tools-v1", "target": target,
                "base": base, "closure": expected_closure, "role": "anchored-current-pair"}
    if parsed != identity or not isinstance(tools, dict) or set(tools) != {"compiler", "assembler"}:
        raise ValueError("wrong exact base, target, tool closure or role")
    result = {}
    for name in sorted(tools):
        data = read(directory / name, MAX_TOOL)
        if digest(data) != tools[name]:
            raise ValueError(f"invalid exact-main {name} digest")
        result[name] = data
    return result


def ensure_clean(repo, commit):
    if (git(repo, "rev-parse", "HEAD").strip().decode("ascii") != commit
            or git(repo, "status", "--porcelain", "--untracked-files=all", "--ignored=matching")):
        raise ValueError("prototype requires a clean checked-out exact commit")


def publish(directory, target, base, input_closure, pair):
    directory.mkdir(mode=0o700)
    tools = {}
    for name in ("compiler", "assembler"):
        path = directory / name
        path.write_bytes(pair[name])
        tools[name] = digest(pair[name])
    manifest = canonical({"format": "zincar-exact-main-tools-v1", "target": target, "base": base,
                          "closure": input_closure, "role": "anchored-current-pair", "tools": tools})
    (directory / "manifest.json").write_bytes(manifest)
    return digest(manifest)


def produce(repo, target, base, out):
    """Privileged identity is not asserted locally: a caller explicitly trusts the SHA and pin."""
    ensure_clean(repo, base)
    if out.is_relative_to(repo):
        raise ValueError("snapshot output must be outside its source checkout")
    supplied = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
    started = perf_counter()
    with tempfile.TemporaryDirectory(prefix="zincar-current-source-") as tmp:
        receipt = Path(tmp)
        supplied["cold"](repo, target, result=receipt)
        pair = {name: (receipt / name).read_bytes() for name in ("compiler", "assembler")}
    pin = publish(out, target, base, closure(tree(repo, base)), pair)
    print(f"LOCAL SNAPSHOT PRODUCER {perf_counter() - started:.3f} s; pin={pin}", flush=True)


def pair_in(work, target, pair):
    suffix = ".exe" if target == "windows-x86_64" else ""
    work = work / "snapshot-tools"
    work.mkdir(exist_ok=True)
    for name, data in pair.items():
        path = work / (name + suffix)
        path.write_bytes(data)
        path.chmod(0o700)
    return work / ("compiler" + suffix), work / ("assembler" + suffix)


def freshly_build(work, target, tool, asm):
    tag = "--target=" + target
    stack = runpy.run_path(str(work / "tools/tool_policy.py"))["COMPILER_STACK"]

    def rebuild(compiler, assembler, source, output):
        cmd = [compiler, source, tag, stack]
        with output.with_suffix(".s").open("wb") as out:
            subprocess.run(cmd, cwd=work, stdout=out, check=True, timeout=120)
        data = subprocess.check_output([assembler, output.with_suffix(".s"), tag], cwd=work, timeout=120)
        output.write_bytes(data)
        output.chmod(0o700)
        return data

    asm1, c1, c2, c3, asm2 = (work / name for name in ("a1", "c1", "c2", "c3", "a2"))
    a = rebuild(tool, asm, "compiler/as.zcr", asm1)
    v1 = rebuild(tool, asm1, "compiler/main.zcr", c1)
    v2 = rebuild(c1, asm1, "compiler/main.zcr", c2)
    v3 = rebuild(c2, asm1, "compiler/main.zcr", c3)
    a2 = rebuild(c3, asm1, "compiler/as.zcr", asm2)
    if not (a == a2 and v1 == v2 == v3 and a and v1):
        raise ValueError("latest-main bootstrap did not converge: never use a stale tool")
    return {"compiler": v3, "assembler": a2}


def probe(work, target, compiler, assembler):
    tag = "--target=" + target
    listing = work / "snapshot-probe.s"
    with listing.open("wb") as out:
        subprocess.run([compiler, "examples/fib.zcr", tag], cwd=work, stdout=out, check=True, timeout=120)
    binary = work / "snapshot-probe"
    binary.write_bytes(subprocess.check_output([assembler, listing, tag], cwd=work, timeout=120))
    binary.chmod(0o700)
    result = subprocess.run([binary], cwd=work, timeout=120)
    if result.returncode != 55:
        raise ValueError(f"current toolchain did not produce a working program: exit {result.returncode}")


def exercise(repo, target, base, head, merge, directory, expected, *, full=False, compare=False, expect_text=None):
    if target not in {"macos-aarch64", "linux-x86_64"}:
        full = True  # Native Intel/Windows direct/rebuild prototype not yet validated.
    route = decision(repo, base, head, merge, full=full)
    ensure_clean(repo, merge)
    anchor = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
    if route == "full" or not os.path.lexists(directory):
        print("LOCAL SNAPSHOT ROUTE full: protected scope or missing approved snapshot", flush=True)
        return anchor["cold"](repo, target)
    started = perf_counter()
    raw = trusted_bytes(directory, target, base, closure(tree(repo, base)), expected)
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp).resolve()
        anchor["stage"](work, target, repo)
        compiler, assembler = pair_in(work, target, raw)
        with anchor["isolated_process"](work, target):
            result = raw if route == "direct" else freshly_build(work, target, compiler, assembler)
            if expect_text is not None and expect_text.encode("ascii") not in result["compiler"]:
                raise ValueError("rebuilt compiler omitted the changed-source witness")
            compiler, assembler = pair_in(work, target, result)
            probe(work, target, compiler, assembler)
    print(f"LOCAL SNAPSHOT {route}: {perf_counter() - started:.3f} s incl. native probe", flush=True)
    if compare:
        started = perf_counter()
        with tempfile.TemporaryDirectory(prefix="zincar-current-cold-") as tmp:
            receipt = Path(tmp)
            anchor["cold"](repo, target, result=receipt)
            for name, data in result.items():
                if (receipt / name).read_bytes() != data:
                    raise ValueError(f"snapshot {route} != independent cold {name}; force full route")
        print(f"LOCAL SNAPSHOT {route} EXACT MATCH (independent cold: {perf_counter() - started:.3f} s)", flush=True)
    return 0


def main(argv):
    target = runpy.run_path(str(ROOT / "tools/bootstrap.py"))["host_target"]()
    if target not in TARGETS:
        raise ValueError("unsupported snapshot host")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    produce_cmd = commands.add_parser("produce")
    produce_cmd.add_argument("base")
    produce_cmd.add_argument("output", type=Path)
    for name in ("route", "exercise"):
        cmd = commands.add_parser(name)
        for key in ("base", "head", "merge"):
            cmd.add_argument(key)
        cmd.add_argument("--full", action="store_true")
        if name == "exercise":
            cmd.add_argument("snapshot", type=Path)
            cmd.add_argument("--manifest-sha256", required=True)
            cmd.add_argument("--compare-cold", action="store_true")
            cmd.add_argument("--expect-compiler-text", help="local benchmark witness, not an authorization signal")
    args = parser.parse_args(argv)
    source = args.source.resolve(strict=True)
    if args.command == "produce":
        produce(source, target, args.base, args.output.resolve())
        return 0
    if args.command == "route":
        print(decision(source, args.base, args.head, args.merge, full=args.full))
        return 0
    return exercise(source, target, args.base, args.head, args.merge, args.snapshot.absolute(),
                    args.manifest_sha256, full=args.full, compare=args.compare_cold,
                    expect_text=args.expect_compiler_text)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"exact-main snapshot: {exc}")
