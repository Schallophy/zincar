"""Decode an immutable Actions ZIP only after verifying the protected pin."""
import hashlib
import io
from pathlib import Path
import re
import stat
import zipfile

HEX = re.compile(r"[0-9a-f]{64}")
MAX_ARCHIVE = 24 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 24 * 1024 * 1024


def read_archive(path, pin, names):
    if not HEX.fullmatch(pin):
        raise ValueError("missing authoritative archive digest")
    st = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_ARCHIVE:
        raise ValueError("unexpected anchor archive size or type")
    with path.open("rb") as stream:
        raw = stream.read(MAX_ARCHIVE + 1)
    if len(raw) != st.st_size or hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("anchor archive digest mismatch")
    expected = {"manifest.json", *names}
    result = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if (len(entries) != len(expected) or {e.filename for e in entries} != expected
                or sum(e.file_size for e in entries) > MAX_TOTAL):
            raise ValueError("unexpected anchor archive inventory")
        for entry in entries:
            file_kind = stat.S_IFMT(entry.external_attr >> 16)
            limit = 128 * 1024 if entry.filename == "manifest.json" else MAX_FILE
            if (entry.is_dir() or file_kind not in (0, stat.S_IFREG) or entry.flag_bits & 1
                    or not 0 < entry.file_size <= limit):
                raise ValueError("invalid anchor archive entry")
            with archive.open(entry) as stream:
                data = stream.read(limit + 1)
            if len(data) != entry.file_size:
                raise ValueError("anchor archive entry changed size")
            result[entry.filename] = data
    return result


def stage(data, path):
    if any(not re.fullmatch(r"[a-z_.]+", name) for name in data):
        raise ValueError("invalid anchor artifact basename")
    path.mkdir(mode=0o700)
    for name, body in data.items():
        (path / name).write_bytes(body)
