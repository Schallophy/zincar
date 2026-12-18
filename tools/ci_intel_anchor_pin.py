"""Emit a frozen Intel pin from the checked-out, verified base, never the PR."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy

ROOT = Path(__file__).resolve().parents[1]
ROUTE = runpy.run_path(str(ROOT / "tools/ci_platforms.py"))
REPO_ID = 1500105818
PIN_NAME = "ci-intel-anchor.json"
PIN_TYPES = {
    "repository": r"[1-9][0-9]*",
    "run": r"[1-9][0-9]*",
    "attempt": r"[1-9][0-9]*",
    "artifact": r"[1-9][0-9]*",
    "revision": r"[0-9a-f]{40}",
    "archive": r"[0-9a-f]{64}",
    "manifest": r"[0-9a-f]{64}",
}


def eligible_paths(paths):
    # A seed recipe input must still take the source path even when the
    # previous same-job install reuse route would accept it.
    return bool(paths) and all(not path.startswith(b"rt/") and path != b"examples/hello.zcr"
                               for path in paths)


def pin_outputs(doc):
    if not isinstance(doc, dict) or set(doc) != set(PIN_TYPES):
        raise ValueError("unexpected Intel predecessor pin fields")
    if any(not isinstance(doc[key], str) or not re.fullmatch(pattern, doc[key])
           for key, pattern in PIN_TYPES.items()):
        raise ValueError("invalid Intel predecessor coordinate")
    if doc["repository"] != str(REPO_ID):
        raise ValueError("Intel predecessor belongs to the wrong repository")
    return "".join(f"intel_{key}={value}\n" for key, value in doc.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "head", "merge"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--actions-output", required=True, type=Path)
    args = parser.parse_args()
    if os.environ.get("GITHUB_REPOSITORY_ID") != str(REPO_ID):
        return
    if ROUTE["intel_install"]("pull_request", args.base, args.head, args.merge, os.environ) != "receipt":
        return
    if not eligible_paths(ROUTE["changed_paths"](args.base, args.head, args.merge)):
        return
    pin = ROOT / "tools" / PIN_NAME
    if not pin.exists():
        return
    with args.actions_output.open("a", encoding="ascii") as out:
        out.write(pin_outputs(json.loads(pin.read_text(encoding="ascii"))))


if __name__ == "__main__":
    main()
