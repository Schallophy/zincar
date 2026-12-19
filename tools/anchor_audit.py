"""Audit and describe byte-exact bootstrap snapshots without requiring Git."""

import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile


ANCHOR = re.compile(r"\d{4}\.\d{2}\.\d{2}-[a-f0-9]{7,40}")
PINS = "tools/bootstrap_anchors.json"
SEED_PINS = "tools/bootstrap_seed.json"
# Reserved bootstrap layout names that are not frozen anchor snapshots.
RESERVED_BOOTSTRAP_DIRS = frozenset({"root", "stages", "anchors", "legacy"})


def verify_seed(root):
    """Check the frozen Zincar sources built by Python before the first anchor."""
    pins = json.loads((root / SEED_PINS).read_text(encoding="utf-8"))
    if (not isinstance(pins, dict) or not pins or
            not all(re.fullmatch(r"seed/[a-z0-9_]+\.zcr", name) and
                    isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest)
                    for name, digest in pins.items())):
        raise ValueError("invalid bootstrap seed pin inventory")
    seed = root / "seed"
    if not seed.is_dir() or seed.resolve() != seed:
        raise ValueError("expected regular bootstrap seed directory")
    actual = {p.relative_to(root).as_posix() for p in seed.glob("*.zcr")}
    if actual != set(pins):
        missing = ", ".join(sorted(set(pins) - actual)) or "none"
        extra = ", ".join(sorted(actual - set(pins))) or "none"
        raise ValueError(f"bootstrap seed inventory mismatch: missing {missing}; extra {extra}")
    for name, digest in sorted(pins.items()):
        path = root / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"expected regular bootstrap seed file: {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"bootstrap seed pin mismatch: {name}; do not rewrite frozen sources")


def describe_anchor(root, name):
    if not ANCHOR.fullmatch(name):
        raise ValueError(f"invalid bootstrap anchor name: {name!r}")
    anchor = root / "bootstrap" / name
    if not anchor.is_dir() or anchor.resolve() != anchor:
        raise ValueError(f"expected regular bootstrap directory: {name}")
    provenance = anchor / "PROVENANCE.md"
    if not provenance.is_file() or provenance.resolve() != provenance:
        raise ValueError(f"expected regular provenance file: {name}")
    commits = re.findall(r"^- Source commit: ([a-f0-9]{40})$",
                         provenance.read_text(encoding="utf-8"), re.MULTILINE)
    if len(commits) != 1 or not commits[0].startswith(name.split("-", 1)[1]):
        raise ValueError(f"missing or mismatched source commit: {name}")
    directories = {p.relative_to(anchor).as_posix() for p in anchor.iterdir()}
    if directories != {"PROVENANCE.md", "src"}:
        raise ValueError(f"unexpected bootstrap anchor paths: {name}")
    src = anchor / "src"
    if not src.is_dir() or src.resolve() != src:
        raise ValueError(f"expected regular bootstrap source directory: {name}")
    subdirs = {p.name for p in src.iterdir()}
    if subdirs not in ({"compiler", "rt"}, {"compiler", "rt", "lib"}, {"zincar", "rt"}):
        raise ValueError(f"unexpected bootstrap source trees: {name}")
    files = [provenance]
    for path in src.rglob("*"):
        if path.resolve() != path:
            raise ValueError(f"symlink in bootstrap snapshot: {path.relative_to(root)}")
        if not path.is_dir():
            if not path.is_file() or path.suffix != ".zcr":
                raise ValueError(f"expected Zincar source: {path.relative_to(root)}")
            files.append(path)
    if len(files) < 2:
        raise ValueError(f"empty bootstrap source snapshot: {name}")
    digest = hashlib.sha256()
    source_bytes = 0
    for path in sorted(files, key=lambda p: p.relative_to(anchor).as_posix()):
        payload = path.read_bytes()
        if b"\0" in payload:
            raise ValueError(f"binary bootstrap input: {path.relative_to(root)}")
        payload.decode("utf-8")
        # Each path is NUL-terminated and followed by one fixed-width digest.
        digest.update(path.relative_to(anchor).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(payload).digest())
        if path != provenance:
            source_bytes += len(payload)
    return {"name": name, "source_commit": commits[0], "sha256": digest.hexdigest(),
            "zcr_files": len(files) - 1, "source_bytes": source_bytes}


def inventory(root):
    chain = re.findall(r"^chain = (.+)$", (root / "bootstrap.lock").read_text(
        encoding="utf-8"), re.MULTILINE)
    if len(chain) != 1:
        raise ValueError("expected one bootstrap.lock chain")
    names = chain[0].split()
    if not names or len(set(names)) != len(names) or not all(ANCHOR.fullmatch(n) for n in names):
        raise ValueError("invalid or duplicate bootstrap.lock anchors")
    actual_dirs = {p.name for p in (root / "bootstrap").iterdir() if p.is_dir()}
    extra_dirs = actual_dirs - set(names) - RESERVED_BOOTSTRAP_DIRS
    missing_dirs = set(names) - actual_dirs
    if extra_dirs or missing_dirs:
        raise ValueError("bootstrap directories must exactly match the lock chain: "
                         f"missing {sorted(missing_dirs)}; extra {sorted(extra_dirs)}")
    pins = json.loads((root / PINS).read_text(encoding="utf-8"))
    if not isinstance(pins, list) or not all(isinstance(pin, dict) for pin in pins):
        raise ValueError("invalid bootstrap anchor pin inventory")
    return names, pins


def verify_existing(root, pins):
    for entry in pins:
        observed = describe_anchor(root, entry["name"])
        if observed != entry:
            raise ValueError(f"bootstrap anchor pin mismatch: {entry['name']}; do not rewrite frozen sources")


def verify(root):
    verify_seed(root)
    names, pins = inventory(root)
    if [pin.get("name") for pin in pins] != names:
        raise ValueError("bootstrap anchor inventory/lock order mismatch; append new pins explicitly")
    verify_existing(root, pins)
    return pins


def append_new(root):
    verify_seed(root)
    names, pins = inventory(root)
    if not pins or [pin.get("name") for pin in pins] != names[:len(pins)]:
        raise ValueError("existing pins must remain the prefix of the lock chain")
    verify_existing(root, pins)
    new = [describe_anchor(root, name) for name in names[len(pins):]]
    if not new:
        return 0
    destination = root / PINS
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            with handle:
                handle.write((json.dumps(pins + new, indent=2) + "\n").encode("ascii"))
            tmp.replace(destination)
        finally:
            tmp.unlink(missing_ok=True)
    return len(new)


def report(root, stream):
    pins = verify(root)
    print("Bootstrap source audit: frozen seed and anchor pins verified", file=stream, flush=True)
    for pin in pins:
        print(f"Bootstrap anchor inputs: {pin['name']} {pin['zcr_files']} files, "
              f"{pin['source_bytes']} bytes", file=stream, flush=True)


def main(args):
    root = Path(__file__).resolve().parents[1]
    try:
        if not args:
            report(root, sys.stdout)
        elif args == ["--append-new"]:
            count = append_new(root)
            print(f"Appended {count} new bootstrap anchor pins")
        elif len(args) == 2 and args[0] == "--describe":
            print(json.dumps(describe_anchor(root, args[1]), indent=2))
        else:
            sys.stderr.write("usage: tools/anchor_audit.py [--append-new | --describe ANCHOR]\n")
            return 2
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"bootstrap anchor audit failed: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
