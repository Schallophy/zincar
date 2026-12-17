"""Installed JIT tool layout and version validation for macOS.

The source installer writes two version-paired tools beside the installed compiler and assembler:

  .build/jitc.macos-aarch64
  .build/jit_runner.macos-aarch64
  .build/jit-tools.json

The launcher reads only these installed artifacts. It never builds tools, creates cache files or
falls back to a writable checkout at script-execution time.
"""
import hashlib
import json
import os
import tempfile
from pathlib import Path

TARGET = "macos-aarch64"
JITC_NAME = "jitc.macos-aarch64"
RUNNER_NAME = "jit_runner.macos-aarch64"
MANIFEST_NAME = "jit-tools.json"
INTEL_TARGET = "macos-x86_64"
INTEL_RUNNER = "jit_runner.macos-x86_64"
INTEL_MANIFEST = "jit-tools.macos-x86_64.json"


def tool_layout(target):
    if target == TARGET:
        return MANIFEST_NAME, (("jitc", JITC_NAME), ("runner", RUNNER_NAME))
    if target == INTEL_TARGET:
        return INTEL_MANIFEST, (("jitc", "zincar1.macos"), ("assembler", "zincar-as.macos"),
                                ("runner", INTEL_RUNNER))
    raise ValueError("unknown macOS JIT target: " + target)

SCHEMA = 1
INSTALL_COMMAND = "python3 tools/bootstrap.py --install"

_VERSION_FILES = (
    "bin/zincar",
    "tools/jit_tools.py",
    "tools/jit_runner.c",
    "lib/source.zcr",
    "lib/sha256.zcr",
)


def _version_paths(root):
    root = Path(root)
    paths = [root / rel for rel in _VERSION_FILES]
    paths += sorted((root / "compiler").glob("*.zcr"))
    paths += sorted((root / "rt").glob("*.zcr"))
    return paths


def source_version(root, target=TARGET):
    """Content hash of every source/protocol input that determines the installed JIT tools."""
    root = Path(root)
    h = hashlib.sha256()
    paths = _version_paths(root)
    if target == INTEL_TARGET:
        paths.extend(root / rel for rel in ("tools/jit_macos_intel.c", "tools/jit_macos_intel.py"))
    for path in paths:
        rel = path.relative_to(root).as_posix().encode("utf-8")
        data = path.read_bytes()
        h.update(rel)
        h.update(b"\0")
        h.update(len(data).to_bytes(8, "little"))
        h.update(data)
    return h.hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_manifest(root, cache, target=TARGET):
    root = Path(root)
    cache = Path(cache)
    manifest_name, names = tool_layout(target)
    entries = {}
    for key, name in names:
        path = cache / name
        entries[key] = {
            "file": name,
            "sha256": file_sha256(path),
            "size": path.stat().st_size,
        }
    manifest = {
        "schema": SCHEMA,
        "target": target,
        "version": source_version(root, target),
        "tools": entries,
    }
    fd, tmp = tempfile.mkstemp(prefix="jit-tools.", suffix=".tmp", dir=cache)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, cache / manifest_name)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    return manifest


def _fail(kind, detail):
    return None, ("installed JIT tools %s: %s; reinstall with '%s' from the source checkout"
                  % (kind, detail, INSTALL_COMMAND))


def validate_installed(root, cache, target=TARGET):
    """Return ({"jitc": path, "runner": path}, None) or (None, clear error). Read-only."""
    root = Path(root)
    cache = Path(cache)
    manifest_name, names = tool_layout(target)
    manifest_path = cache / manifest_name
    if not manifest_path.is_file():
        return _fail("are missing", "missing .build/%s" % manifest_name)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _fail("are invalid", "cannot read .build/%s (%s)" % (manifest_name, exc))
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        return _fail("have a version mismatch", "unsupported manifest schema")
    if manifest.get("target") != target:
        return _fail("have a version mismatch",
                     "target %r is not %s" % (manifest.get("target"), target))
    try:
        expected = source_version(root, target)
    except OSError as exc:
        return _fail("cannot be validated", "cannot hash the checkout sources (%s)" % exc)
    if manifest.get("version") != expected:
        return _fail("have a version mismatch",
                     "checkout/launcher version differs from the installed tools")
    tools = manifest.get("tools")
    if not isinstance(tools, dict):
        return _fail("are invalid", "manifest has no tools table")
    resolved = {}
    for key, name in names:
        entry = tools.get(key)
        if not isinstance(entry, dict) or entry.get("file") != name:
            return _fail("have a version mismatch", "manifest does not describe %s" % name)
        path = cache / name
        if not path.is_file():
            return _fail("are missing", "missing .build/%s" % name)
        if not os.access(path, os.X_OK):
            return _fail("are invalid", "%s is not executable" % name)
        try:
            size = path.stat().st_size
            digest = file_sha256(path)
        except OSError as exc:
            return _fail("cannot be read", "%s (%s)" % (name, exc))
        if size != entry.get("size") or digest != entry.get("sha256"):
            return _fail("have a version mismatch", "%s does not match the install manifest" % name)
        resolved[key] = str(path)
    return resolved, None
