"""P1 Linux x86-64 hex bootstrap chain verification.

Run: python3 -I -B tests/hex_root.py

This test harness is not part of the bootstrap trust root. It decodes the
initial hex0.hex text with a minimal Python loader to start the chain; every
later stage is produced by executing the bytes emitted by the previous stage.
Execution cases require native Linux x86-64 and skip elsewhere.
"""

import hashlib
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ROOT_DIR = ROOT / "bootstrap/root/x86_64-linux"
HEX0_HEX = ROOT_DIR / "hex0.hex"
HEX1_HEX = ROOT / "bootstrap/stages/hex1/hex1.hex"
AS0_HEX1 = ROOT / "bootstrap/stages/assembler/as0.hex1"
SEED_HELLO_HEX = ROOT / "seed0/hello.hex"
HELLO_CAS = ROOT / "asm0/hello.cas"
SEMI_CAS = ROOT / "asm0/semi.cas"
ZINCARAS = ROOT / "asm0/zincaras.py"

HEX0_SIZE = 461
HEX0_SHA256 = "a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798"
HEX1_SIZE = 855
HEX1_SHA256 = "02aedd8acbd305eb04fb904c3b11e34b272128d2c6e5c243a82f6004e4cef241"
AS0_SIZE = 1769
AS0_SHA256 = "dc795955b0ecc16918f006904b13bd0d19f049eede2ea511bbd489e2c897857f"
HELLO_SIZE = 164
HELLO_SHA256 = "aba9bee1b4319d4305059df2438feca769dbf80b043b82a074cc72da0e52ac88"
SEMI_SIZE = 177
SEMI_SHA256 = "bc3415c72d8b47581d5a6f6181785ffd16d41119bbcd980c6aca9387b586646c"

LINUX_X86_64 = sys.platform.startswith("linux") and platform.machine().lower() in (
    "x86_64", "amd64")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def decode_hex_text(path):
    """Test-only loader for raw hex0/fixture text (comments and whitespace allowed)."""
    text = Path(path).read_text(encoding="ascii")
    out = bytearray()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        for token in line.split():
            if len(token) != 2:
                raise ValueError(f"{path}:{lineno}: invalid hex byte {token!r}")
            try:
                out.append(int(token, 16))
            except ValueError:
                raise ValueError(f"{path}:{lineno}: invalid hex byte {token!r}") from None
    return bytes(out)


def run(command, *, cwd=None):
    return subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=15)


class SourceTests(unittest.TestCase):
    def test_hex0_text_decodes_to_pinned_image(self):
        data = decode_hex_text(HEX0_HEX)
        self.assertEqual(len(data), HEX0_SIZE)
        self.assertEqual(sha256(data), HEX0_SHA256)

    def test_hex1_text_decodes_to_pinned_image(self):
        data = decode_hex_text(HEX1_HEX)
        self.assertEqual(len(data), HEX1_SIZE)
        self.assertEqual(sha256(data), HEX1_SHA256)

    def test_as0_hex1_has_audit_labels_and_pinned_header_shape(self):
        text = AS0_HEX1.read_text(encoding="ascii")
        self.assertIn(":reg_table", text)
        self.assertIn(":elf_template", text)
        first = [line for line in text.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")][0]
        self.assertEqual(first, "7f 45 4c 46 02 01 01 00 00 00 00 00 00 00 00 00")


class ChainFixture(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="zincar-hex-")
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.hex0 = self.write_stage("hex0", decode_hex_text(HEX0_HEX), HEX0_SHA256)
        self.hex1 = self.work / "hex1"
        self.as0 = self.work / "as0"
        self.build_chain()

    def write_stage(self, name, data, expected_sha):
        self.assertEqual(sha256(data), expected_sha)
        path = self.work / name
        path.write_bytes(data)
        path.chmod(0o755)
        return path

    def build_chain(self):
        result = run([str(self.hex0), str(HEX1_HEX), str(self.hex1)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(stat.S_IMODE(self.hex1.stat().st_mode) & 0o100)
        hex1 = self.hex1.read_bytes()
        self.assertEqual(len(hex1), HEX1_SIZE)
        self.assertEqual(sha256(hex1), HEX1_SHA256)
        result = run([str(self.hex1), str(AS0_HEX1), str(self.as0)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(stat.S_IMODE(self.as0.stat().st_mode) & 0o100)
        as0 = self.as0.read_bytes()
        self.assertEqual(len(as0), AS0_SIZE)
        self.assertEqual(sha256(as0), AS0_SHA256)

    def assemble_and_run(self, cas_path, out_name, expected, expected_sha, stdout):
        out = self.work / out_name
        result = run([str(self.as0), str(cas_path), str(out)])
        self.assertEqual(result.returncode, 0, result.stderr)
        data = out.read_bytes()
        self.assertEqual(len(data), expected[1], out_name)
        self.assertEqual(sha256(data), expected[0], out_name)
        self.assertEqual(data, expected[2], out_name)
        program = run([str(out)])
        self.assertEqual(program.returncode, 0, program.stderr)
        self.assertEqual(program.stdout, stdout)
        return out


@unittest.skipUnless(LINUX_X86_64, "execution requires native Linux x86-64")
class LinuxChainTests(ChainFixture):
    def test_as0_hello_matches_seed0_and_runs(self):
        reference = decode_hex_text(SEED_HELLO_HEX)
        self.assertEqual(len(reference), HELLO_SIZE)
        self.assertEqual(sha256(reference), HELLO_SHA256)
        self.assemble_and_run(HELLO_CAS, "hello", (HELLO_SHA256, HELLO_SIZE, reference),
                              HELLO_SHA256, b"hello, world\n")

    def test_as0_semi_matches_reference_and_runs(self):
        reference_path = self.work / "semi.reference"
        result = run([sys.executable, "-I", "-B", str(ZINCARAS), str(SEMI_CAS),
                      "-o", str(reference_path)])
        self.assertEqual(result.returncode, 0, result.stderr)
        reference = reference_path.read_bytes()
        self.assertEqual(len(reference), SEMI_SIZE)
        self.assertEqual(sha256(reference), SEMI_SHA256)
        self.assemble_and_run(SEMI_CAS, "semi", (SEMI_SHA256, SEMI_SIZE, reference),
                              SEMI_SHA256, b";!")

    def test_hex1_resolves_label_and_base_address(self):
        raw = decode_hex_text(SEED_HELLO_HEX)
        self.assertEqual(raw[0x83:0x87], bytes.fromhex("97004000"))
        def hexline(chunk):
            return " ".join(f"{b:02x}" for b in chunk)
        fixture = self.work / "hello.hex1"
        fixture.write_text("\n".join([
            "# seed0/hello with the msg address supplied by hex1 @msg",
            hexline(raw[:0x83]),
            "@msg",
            hexline(raw[0x87:0x97]),
            ":msg",
            hexline(raw[0x97:]),
        ]) + "\n", encoding="ascii")
        out = self.work / "hello.hex1.out"
        result = run([str(self.hex1), str(fixture), str(out)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out.read_bytes(), raw)
        program = run([str(out)])
        self.assertEqual(program.returncode, 0, program.stderr)
        self.assertEqual(program.stdout, b"hello, world\n")

    def test_as0_exit_status_reference_and_determinism(self):
        source = self.work / "exit42.cas"
        source.write_text("    mov eax, 60\n    mov edi, 42\n    syscall\n",
                          encoding="ascii")
        first = self.work / "exit42.a"
        second = self.work / "exit42.b"
        for out in (first, second):
            result = run([str(self.as0), str(source), str(out)])
            self.assertEqual(result.returncode, 0, result.stderr)
        data = first.read_bytes()
        self.assertEqual(data, second.read_bytes())
        reference = self.work / "exit42.reference"
        result = run([sys.executable, "-I", "-B", str(ZINCARAS), str(source),
                      "-o", str(reference)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(data, reference.read_bytes())
        program = run([str(first)])
        self.assertEqual(program.returncode, 42, program.stderr)
        self.assertEqual(program.stdout, b"")

    def test_rejections_are_nonzero(self):
        bad_hex = self.work / "bad.hex"
        bad_hex.write_text("00 0\n", encoding="ascii")
        self.assertEqual(run([str(self.hex0), str(bad_hex), str(self.work / "bad")]).returncode, 1)
        bad_cas = self.work / "bad.cas"
        bad_cas.write_text("unknown_instruction\n", encoding="ascii")
        self.assertEqual(run([str(self.as0), str(bad_cas), str(self.work / "bad.exe")]).returncode, 1)
        self.assertEqual(run([str(self.hex0)]).returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
