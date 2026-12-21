#!/bin/sh
# Verify the single provenance manifest against the committed source artifacts.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
exec python3 -I -B - "$HERE/.." <<'PY'
import hashlib
from pathlib import Path
import re
import sys
import tomllib

root = Path(sys.argv[1]).resolve()
meta = tomllib.loads((root / "vendor.lock").read_text(encoding="utf-8"))
upstream = meta["upstream"]
assert upstream["url"] == "https://github.com/Cyan4973/xxHash"
assert re.fullmatch(r"[0-9a-f]{40}", upstream["commit"])
assert upstream["license"] == "BSD-2-Clause" and upstream["license_file"] == "LICENSE"
assert meta["conversion"]["entries"] == ["XXH32", "XXH64"]
assert "unsafe module" in meta["zincar_compiler"]["required_language_features"]
assert meta["zincar_compiler"]["compiler_dependency_on_clang"].startswith("none ")

def check(relative, digest):
    assert re.fullmatch(r"[0-9a-f]{64}", digest), relative
    path = root / relative
    assert path.resolve().is_relative_to(root), relative
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, relative
    print("PASS lock hash", relative)

files = {}
for entry in upstream["files"]:
    name, digest = entry.split(" sha256=", 1)
    assert name not in files
    files[name] = digest
assert set(files) == {"LICENSE", "xxhash.c", "xxhash.h"}
for name, digest in files.items():
    check(name if name == "LICENSE" else f"upstream/{name}", digest)

patches = set()
for entry in meta["patches"]["files"]:
    path, digest = entry.split(" sha256=", 1)
    assert path.startswith("patches/") and path not in patches
    patches.add(path)
    check(path, digest)
assert patches == {str(p.relative_to(root)) for p in (root / "patches").glob("*.patch")}
for section, required in (("baseline", "baseline/xxhash.zcr"), ("output", "src/xxhash.zcr")):
    item = meta[section]
    assert item["file"] == required
    check(item["file"], item["sha256"])

source = (root / "src/xxhash.zcr").read_text(encoding="utf-8")
assert "\nunsafe module xxhash;\n" in source
assert re.search(r"^pub fn XXH32\(", source, re.MULTILINE)
assert re.search(r"^pub fn XXH64\(", source, re.MULTILINE)
assert "ztr_" not in source
assert re.search(r"^pub const XXH_unaligned: u32 = 1;$", source, re.MULTILINE)
assert "0xFFFFFFFFFFFFFFFFu64" in source or "11400714785074694791u64" in source
assert "(-9223372036854775807 - 1)" not in source
assert ".trunc_u32()" in source
print("PASS lock provenance, compiler contract and generated entries")
PY
