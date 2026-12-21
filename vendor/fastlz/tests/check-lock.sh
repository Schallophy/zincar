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
assert upstream["url"] == "https://github.com/ariya/FastLZ"
assert re.fullmatch(r"[0-9a-f]{40}", upstream["commit"])
assert upstream["license"] == "MIT" and upstream["license_file"] == "LICENSE"
assert meta["conversion"]["entries"] == [
    "fastlz_compress_level", "fastlz_decompress", "fastlz_compress"
]
assert meta["conversion"]["defines"] == ["FASTLZ_USE_MEMMOVE=0"]
assert meta["conversion"]["module"] == "fastlz"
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
assert set(files) == {"LICENSE", "fastlz.c", "fastlz.h"}
for name, digest in files.items():
    check(name if name == "LICENSE" else f"upstream/{name}", digest)

patches = set()
for entry in meta["patches"]["files"]:
    path, digest = entry.split(" sha256=", 1)
    assert path.startswith("patches/") and path not in patches
    patches.add(path)
    check(path, digest)
assert patches == {str(p.relative_to(root)) for p in (root / "patches").glob("*.patch")}
assert not patches, "FastLZ conversion needs no persistent manual patches"
for section, required in (("baseline", "baseline/fastlz.zcr"), ("output", "src/fastlz.zcr")):
    item = meta[section]
    assert item["file"] == required
    check(item["file"], item["sha256"])
assert (root / "baseline/fastlz.zcr").read_bytes() == (root / "src/fastlz.zcr").read_bytes()

source = (root / "src/fastlz.zcr").read_text(encoding="utf-8")
assert "\nunsafe module fastlz;\n" in source
for name in ("fastlz_compress_level", "fastlz_decompress", "fastlz_compress"):
    assert re.search(rf"^pub fn {name}\(", source, re.MULTILINE), name
assert "fn fastlz_memmove(" in source and "fn flz_readu32(" in source
assert "ztr_" not in source
assert ".trunc_u32()" in source and ".trunc_u8()" in source
print("PASS lock provenance, compiler contract and generated entries")
PY
