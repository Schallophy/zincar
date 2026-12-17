"""Advisory only: propose a reviewable allowlist for future Intel PR reuse.

The current workflow uses this for no default routing. Call it from a trusted
base checkout if a directly authorized PR pilot is added. Never treat this
answer as evidence the tests ran or as receipt authorization.
"""
from pathlib import Path
import runpy
import subprocess

ROOT = Path(__file__).resolve().parents[1]
# Validation programs kept out of the cold installer source staging closure.
# This intentionally does not include directories, wildcard paths, docs,
# live stdlib or compiler input, fixtures outside the named list, or test
# harnesses that choose/interpret cases.
ELIGIBLE = frozenset({
    b"tests/fixtures/line-reader.zcr",
    b"tests/fixtures/growing-line-fault.zcr",
})


def candidate_route(event, *, base="", head="", merge="",
                    reference_python=False, path_reader=None):
    if event != "pull_request" or reference_python is not True:
        return "full"
    if path_reader is None:
        path_reader = runpy.run_path(str(ROOT / "tools/ci_platforms.py"))["changed_paths"]
    try:
        paths = path_reader(base, head, merge)
    except (ValueError, OSError, subprocess.SubprocessError):
        return "full"
    if not isinstance(paths, list) or not paths or any(
            not isinstance(path, bytes) or path not in ELIGIBLE for path in paths):
        return "full"
    return "review-eligible"  # no executable route enabled
