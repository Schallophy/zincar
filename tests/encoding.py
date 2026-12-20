"""Check portable byte codecs against independent reference encoders."""
import base64
from pathlib import Path
import random
import struct
import subprocess
import sys
from urllib.parse import quote_from_bytes

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/encoding.zcr"


def corpus():
    rand = random.Random(4648)
    vectors = [b"", b"f", b"fo", b"foo", b"foob", b"fooba", b"foobar",
               b" !~*+/%\0", "\u4f60🌍".encode(), b"\xfb\xff\xef",
               bytes(range(255)), bytes(range(255, 0, -1))]
    vectors += [bytes(rand.randrange(256) for _ in range(rand.randrange(96)))
                for _ in range(14)]
    payload = bytearray()
    for src in vectors:
        form = b"".join(
            bytes([c]) if c in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789*._-"
            else b"+" if c == 32 else f"%{c:02X}".encode()
            for c in src)
        standard = base64.b64encode(src)
        url = base64.urlsafe_b64encode(src)
        expected = (standard, standard.rstrip(b"="), url, url.rstrip(b"="),
                    quote_from_bytes(src, safe="").encode(), form)
        for i, result in enumerate(expected):
            kind, mode = (0, i) if i < 4 else (1, i - 4)
            payload += struct.pack("<BBBH", kind, mode, len(src), len(result))
            payload += src + result
    return bytes(payload)


def exercise(compiler, root, target, work, *, build, env=None):
    data = corpus()
    fixture = FIXTURE.relative_to(ROOT)
    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        exe = build("encoding" + suffix, fixture, *flags)
        result = subprocess.run([exe], cwd=work, env=env, input=data,
                                capture_output=True, timeout=30)
        assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), result
        ir = work / ("encoding" + suffix + ".ir")
        result = subprocess.run(
            [compiler, fixture.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90, check=True)
        assert result.stdout and not result.stderr, result
        ir.write_bytes(result.stdout)
        # The interpreter reads fd 0 through os.read. Keep the test transport
        # byte-exact even on a Windows CRT started in text mode.
        driver = ("import importlib,os,sys\n"
                  "if sys.platform == 'win32':\n"
                  "    import msvcrt\n"
                  "    msvcrt.setmode(0, os.O_BINARY)\n"
                  "sys.path.insert(0,sys.argv[1])\n"
                  "sys.exit(importlib.import_module('ir.interp').main(['interp.py',sys.argv[2]]))")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), ir],
                                cwd=work, env=env, input=data, capture_output=True, timeout=90)
        assert (result.returncode, result.stdout, result.stderr) == (42, b"", b""), result
