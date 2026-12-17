"""Prepare the three pre-macOS-15-fix assembler sources, never their binaries.

Only the seed and two named snapshots need the bridge. Their assembler reads
as_arm64.zcr relative to as.zcr; $RT still comes from the original working
directory. No current compiler source is used to build a historical stage.
"""
from hashlib import sha256
from pathlib import Path
import os
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "seed"
ANCHORS = ("2026.12.14-fbcc640", "2026.12.14-02e0ba1")
OLD = {ROOT / "bootstrap" / name / "src/zincar" for name in ANCHORS}


def publish(path, data):
    """Publish a complete cache file without truncating a concurrent reader's inode."""
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def prepare(src, out):
    folder = src.parent
    if folder != SEED and folder not in OLD:
        return src  # future snapshots already carry their own fix
    seed = folder == SEED
    expected = ("eb584fcacce3071f6431102840285dbf17ba14c0f4e14638af08aab3258de428" if seed
                else "aefcfaad89c7a7ef3965ff371da9ca42aaa2d79714f193686902312e86a40b88")
    original = (folder / "as_arm64.zcr").read_bytes()
    if sha256(original).hexdigest() != expected:
        raise ValueError(f"unexpected frozen arm64 assembler in {folder}")
    offset = "text_filesize" if seed else "link_off"
    segments = "3" if seed else "3 + b2(has != 0, 1, 0)"
    text = original.decode().replace("0x1B0200", "0x0F0000")
    text = text.replace("32;          // chained(28) + exports(4)", "64;          // chained(56) + exports(8)")
    text = text.replace("340, 28);" if seed else "b + 12, 28);", "340, 56);" if seed else "b + 12, 56);")
    text = text.replace(f"{offset} + 28);", f"{offset} + 56);")
    text = text.replace("356, 4);" if seed else "b + 28, 4);", "356, 8);" if seed else "b + 28, 8);")
    text = text.replace(f"{offset} + 32);", "sig_off);")
    before_sig = f"""    // No imports or exports. Even with zero imports, dyld requires a valid
    // DYLD_CHAINED_IMPORT format and a starts table for all segments.
    let fix = img + {offset};
    put32(fix + 4, 32);    // starts_offset: padded header
    put32(fix + 8, 52);    // imports_offset: room for up to four segments
    put32(fix + 12, 52);   // symbols_offset
    put32(fix + 20, 1);    // DYLD_CHAINED_IMPORT
    put32(fix + 32, {segments});  // each seg_info_offset is zero
"""
    text = text.replace("    arm_sig(g,", before_sig + "    arm_sig(g,")
    # Pin the result too: a partial textual edit must not quietly enter the chain.
    fixed = ("3011661b97dc04543441e9ab763467920d67f14a569723fe7a6fdf899aaf6374" if seed
             else "8b6e91484ef51534b53e4dd98c1d0efe27e71732de2afb5371f38d5e4d79ef2e")
    if sha256(text.encode()).hexdigest() != fixed:
        raise ValueError(f"incorrect arm64 bridge output for {folder}")
    out = out / ("seed" if seed else folder.parent.parent.name)
    out.mkdir(parents=True, exist_ok=True)
    # Publish the include first. Both paths always describe the same immutable
    # historical snapshot, so concurrent publishers have identical contents.
    publish(out / "as_arm64.zcr", text.encode())
    publish(out / "as.zcr", src.read_bytes())
    return out / "as.zcr"


if __name__ == "__main__":
    print(prepare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()))
