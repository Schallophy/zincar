"""Run the Windows x64 minimal seed experiment without installing Zincar."""
import argparse
import hashlib
import os
from pathlib import Path
import shlex
import struct
import subprocess
import tempfile
import unittest

EXPERIMENT = Path(__file__).resolve().parents[1] / "experiments/bootstrap-windows-x64"
RUNNER = ()
def native_windows_x64():
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    dll = ctypes.WinDLL("kernel32")
    try:
        architecture = dll.IsWow64Process2
    except AttributeError:
        return False
    dll.GetCurrentProcess.restype = wintypes.HANDLE
    architecture.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT),
                             ctypes.POINTER(wintypes.USHORT))
    architecture.restype = wintypes.BOOL
    process = wintypes.USHORT()
    host = wintypes.USHORT()
    return bool(architecture(dll.GetCurrentProcess(), ctypes.byref(process),
                             ctypes.byref(host))) and (process.value, host.value) == (0, 0x8664)

NATIVE = native_windows_x64()

HASHES = {
    "hex0": "92a404079421dba5a7e3643c8cfadd3101a73d31e1f8b015fc2426554e3aaa68",
    "hex1": "a6d9ff8ef6f962bc506b24f372ee96fcff092a3a7d25f38a35a07db376ece0df",
    "as0": "2c469a0997a9d26c40aaa169d01d78d944abd3b289be569644d47d055afab895",
    "example": "f7bad3506c1b9c8869c2e8bcab7568f9a27e24512a469605405db63ffd8d5738",
}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def source(name):
    return (EXPERIMENT / name).read_bytes()

def pe_fields(test, data):
    test.assertEqual(len(data), 5120)
    test.assertEqual(data[:2], b"MZ")
    pe, = struct.unpack_from("<I", data, 0x3c)
    test.assertEqual(data[pe:pe+4], b"PE\0\0")
    machine, sections, stamp = struct.unpack_from("<HHI", data, pe+4)
    test.assertEqual((machine, sections, stamp), (0x8664, 2, 0))
    magic, = struct.unpack_from("<H", data, pe+24)
    entry, = struct.unpack_from("<I", data, pe+24+16)
    test.assertEqual((magic, entry), (0x20b, 0x1000))

class WindowsHexRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="windows-hex-root-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def executable(self, name, data):
        path = self.root / (name + ".exe")
        path.write_bytes(data)
        return path

    def stage(self, name, payload, rc=0):
        image = self.root / (name + ".exe")
        result = subprocess.run([*RUNNER, str(image)], input=payload,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(result.returncode, rc, (result.stdout[:200], result.stderr[:200]))
        if rc == 0:
            self.assertEqual(result.stderr, b"")
        return result.stdout

    def stage_failure(self, name, payload):
        self.assertEqual(self.stage(name, payload, rc=1), b"")

    def prepare_chain(self, prefix=""):
        root = bytes.fromhex(source("hex0.hex").decode("ascii"))
        p0, p1, p2 = (prefix + p for p in ("hex0", "hex1", "as0"))
        self.executable(p0, root)
        for before, after, text_input, pin in [(p0,p1,"hex1.hex","hex1"),
                                               (p1,p2,"as0.hex1","as0")]:
            data = self.stage(before, source(text_input))
            pe_fields(self, data)
            self.assertEqual(digest(data), HASHES[pin])
            self.executable(after, data)
        return p0, p1, p2

    def test_source_root(self):
        for key in ("hex0", "hex1"):
            data = bytes.fromhex(source(key + ".hex").decode("ascii"))
            pe_fields(self, data)
            self.assertEqual(digest(data), HASHES[key])
        self.assertIn(b"\n@read\n", source("as0.hex1"))
        self.assertIn(b"\n:read\n", source("as0.hex1"))

    def test_chain_determinism_and_executable(self):
        if not (NATIVE or RUNNER):
            self.skipTest("requires Windows x64 or explicit development runner")
        _, _, as0 = self.prepare_chain()
        _, _, other = self.prepare_chain("second-")
        sample = source("example.s")
        a = self.stage(as0, sample)
        b = self.stage(other, sample.replace(b"\n", b"\r\n"))
        self.assertEqual(a, b)
        pe_fields(self, a)
        self.assertEqual(digest(a), HASHES["example"])
        self.executable("example", a)
        self.assertEqual(self.stage("example", b"", rc=42), b"hello, win-x64\n")
        # Both changed values are observable in the executable, not a canned image.
        changed = sample.replace(b"hello, win-x64", b"again, win-x64").replace(
            b"mov ecx, 42", b"mov ecx, 77")
        self.executable("changed", self.stage(as0, changed))
        self.assertEqual(self.stage("changed", b"", rc=77), b"again, win-x64\n")

    def test_hex_and_rel32_edges(self):
        if not (NATIVE or RUNNER):
            self.skipTest("requires Windows x64 or explicit development runner")
        hex0, hex1, _ = self.prepare_chain()
        self.assertEqual(self.stage(hex0, b"\t00 ff\r\n# ignore\nA5"), b"\0\xff\xa5")
        for bad in (b"a", b"0G", b"a f", b" " * 65537):
            with self.subTest(hex0=bad[:10]):
                self.stage_failure(hex0, bad)
        # Jump forward over 0x90 then backward over 0xc3. Both offsets
        # use the end of the four-byte rel32 field as their origin.
        self.assertEqual(self.stage(hex1, b":start e9 @end 90 :end c3 e9 @start"),
                         b"\xe9\x01\0\0\0\x90\xc3\xe9\xf4\xff\xff\xff")
        for bad in (b":a :a", b"@missing", b":", b":abcdefghi",
                    b"@a! :a", b" ".join(b":x%d" % i for i in range(33))):
            with self.subTest(hex1=bad[:55]):
                self.stage_failure(hex1, bad)

    def test_assembler_rejects_without_output(self):
        if not (NATIVE or RUNNER):
            self.skipTest("requires Windows x64 or explicit development runner")
        _, _, as0 = self.prepare_chain()
        for bad in (
            b"",
            b".text\nnot_start:\n  jmp not_start\n",
            b".text\n_start:\n  jmp nowhere\n",
            b"_start:\n_start:\n  mov ecx, 1\n",
            b"_start:\n  mov ecx, 2147483648\n",
            b"_start:\n  mov ecx, -2147483649\n",
            b"_start:\n  mov ecx, --1\n",
            b"_start:\n  .ascii \"unterminated\n",
            b"_start:\n  .ascii \"bad\\q\"\n",
            b"_start:\n  .ascii \"" + b"x"*4097 + b"\"\n",
            b"_start:\n  syscall\n",
        ):
            with self.subTest(as0=bad[:60]):
                self.stage_failure(as0, bad)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-native", action="store_true",
                        help="Fail rather than skip when the host is not Windows x64.")
    parser.add_argument("--runner", help="Development-only PE runner prefix, e.g. Wine.")
    args, rest = parser.parse_known_args()
    if args.require_native and (not NATIVE or args.runner):
        parser.error("--require-native requires an unwrapped Windows x64 host")
    if args.runner:
        RUNNER = tuple(shlex.split(args.runner))
        if not RUNNER:
            parser.error("--runner must name an executable")
        print("Using a development PE runner; this is not native Windows validation.")
    unittest.main(argv=[__file__, *rest])
