#!/usr/bin/env python3
"""pecheck -- structural validation for the Windows milestone artifact.

Usage:  python3 tests/pecheck_reference.py FILE.exe [--run | --run-exit=N]

Checks the PE32+ headers, section table, import directory/IAT and DIR64 base
relocations. With --run, tries Wine and also requires exit 0 plus "hello, zincar"
on stdout. With --run-exit=N, only the exit code is checked (used by the
six-argument ABI probe). If no Wine runner is found it prints RUNTIME-SKIP and
still exits 0; exit 1 means the image is malformed or execution failed.
"""

import os
import shutil
import struct
import subprocess
import sys
import tempfile

IMAGE_BASE_EXPECTED = 0x140000000
MACHINE_AMD64 = 0x8664
PE32_PLUS = 0x20B
SUBSYSTEM_WINDOWS_CUI = 3
DIR_IMPORT = 1
DIR_BASERELOC = 5
DIR_IAT = 12
REQUIRED_IMPORTS = {"GetStdHandle", "WriteFile", "ExitProcess"}


class PEError(Exception):
    pass


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def align_up(n, a):
    return (n + a - 1) & ~(a - 1)


class PE:
    def __init__(self, blob):
        self.b = blob
        if len(blob) < 0x40 or blob[:2] != b"MZ":
            raise PEError("missing MZ header")
        self.pe = u32(blob, 0x3C)
        if self.pe + 24 > len(blob) or blob[self.pe:self.pe + 4] != b"PE\x00\x00":
            raise PEError("missing PE signature")
        (self.machine, self.nsec, _ts, _sym, _nsym,
         self.optsize, self.chars) = struct.unpack_from("<HHIIIHH", blob, self.pe + 4)
        if self.machine != MACHINE_AMD64:
            raise PEError("machine is not AMD64")
        self.opt = self.pe + 24
        if self.optsize < 240:
            raise PEError("optional header is too short")
        self.magic = u16(blob, self.opt)
        if self.magic != PE32_PLUS:
            raise PEError("optional header is not PE32+")
        self.entry = u32(blob, self.opt + 16)
        self.image_base = u64(blob, self.opt + 24)
        self.section_align = u32(blob, self.opt + 32)
        self.file_align = u32(blob, self.opt + 36)
        self.size_image = u32(blob, self.opt + 56)
        self.size_headers = u32(blob, self.opt + 60)
        self.subsystem = u16(blob, self.opt + 68)
        self.dllchars = u16(blob, self.opt + 70)
        self.num_dirs = u32(blob, self.opt + 108)
        if self.num_dirs < 16:
            raise PEError("expected 16 data directories")
        self.dirs = []
        for i in range(16):
            self.dirs.append(struct.unpack_from("<II", blob, self.opt + 112 + i * 8))
        self.sections = []
        so = self.opt + self.optsize
        for i in range(self.nsec):
            name, vsize, va, rawsize, rawptr = struct.unpack_from("<8sIIII", blob, so + i * 40)
            self.sections.append({
                "name": name.rstrip(b"\x00").decode("ascii", "replace"),
                "vsize": vsize, "va": va, "rawsize": rawsize, "rawptr": rawptr,
            })
        if self.image_base != IMAGE_BASE_EXPECTED:
            raise PEError("unexpected image base 0x%x" % self.image_base)
        if self.subsystem != SUBSYSTEM_WINDOWS_CUI:
            raise PEError("not a console subsystem image")
        if self.section_align != 0x1000 or self.file_align != 0x200:
            raise PEError("unexpected section/file alignment")

    def section(self, name):
        for s in self.sections:
            if s["name"] == name:
                return s
        raise PEError("missing section %s" % name)

    def rva_off(self, rva, n=1):
        for s in self.sections:
            span = max(s["vsize"], s["rawsize"])
            if s["va"] <= rva and rva + n <= s["va"] + span:
                off = s["rawptr"] + (rva - s["va"])
                if off + n > len(self.b):
                    raise PEError("RVA 0x%x points past EOF" % rva)
                if rva - s["va"] + n > s["rawsize"]:
                    raise PEError("RVA 0x%x points into virtual-only data" % rva)
                return off
        raise PEError("RVA 0x%x is not in any section" % rva)

    def cstr(self, rva):
        off = self.rva_off(rva, 1)
        end = self.b.find(b"\x00", off)
        if end < 0:
            raise PEError("unterminated string at RVA 0x%x" % rva)
        return self.b[off:end].decode("ascii", "replace")

    def check(self):
        if self.entry < 0x1000 or self.entry >= self.section(".text")["va"] + self.section(".text")["vsize"]:
            raise PEError("entry point is outside .text")
        if self.size_image % self.section_align:
            raise PEError("SizeOfImage is not section-aligned")
        if self.size_headers % self.file_align:
            raise PEError("SizeOfHeaders is not file-aligned")
        for s in self.sections:
            if s["rawsize"] and s["rawptr"] + s["rawsize"] > len(self.b):
                raise PEError("section %s extends past EOF" % s["name"])
            if s["va"] % self.section_align:
                raise PEError("section %s is not aligned" % s["name"])
            if s["va"] + max(s["vsize"], s["rawsize"]) > self.size_image:
                raise PEError("section %s exceeds SizeOfImage" % s["name"])
        if not (self.dllchars & 0x0100):
            raise PEError("NX_COMPAT is not set")

        imports = self.parse_imports()
        self._reloc_count = self.check_relocs()
        return imports

    def parse_imports(self):
        imp_rva, imp_size = self.dirs[DIR_IMPORT]
        if not imp_rva or not imp_size:
            raise PEError("no import directory")
        found = {}
        iat_first = None
        iat_last = 0
        off = self.rva_off(imp_rva, imp_size)
        for i in range(imp_size // 20):
            d = off + i * 20
            ilt, _ts, _fwd, name_rva, iat = struct.unpack_from("<IIIII", self.b, d)
            if ilt == 0 and name_rva == 0 and iat == 0:
                break
            dll = self.cstr(name_rva)
            if dll.lower() not in ("kernel32.dll", "shell32.dll"):
                raise PEError("unexpected import DLL %r" % dll)
            iat_first = iat if iat_first is None else min(iat_first, iat)
            iat_last = max(iat_last, iat)
            j = 0
            while True:
                ent = u64(self.b, self.rva_off(ilt + j * 8, 8))
                if ent == 0:
                    break
                if ent & (1 << 63):
                    raise PEError("ordinal imports are not expected here")
                name = self.cstr(ent + 2)
                if (dll.lower() == "shell32.dll") != (name == "CommandLineToArgvW"):
                    raise PEError("unexpected import %s!%s" % (dll, name))
                iat_val = u64(self.b, self.rva_off(iat + j * 8, 8))
                if iat_val != ent:
                    raise PEError("IAT entry for %s does not match the ILT" % name)
                found[name] = iat
                j += 1
            iat_last = max(iat_last, iat + (j + 1) * 8)
        missing = REQUIRED_IMPORTS - set(found)
        if missing:
            raise PEError("missing imports: %s" % ", ".join(sorted(missing)))
        iat_rva, iat_size = self.dirs[DIR_IAT]
        if iat_rva != iat_first or iat_size < iat_last - iat_first:
            raise PEError("IAT directory does not cover the import slots")
        return found

    def check_relocs(self):
        rel_rva, rel_size = self.dirs[DIR_BASERELOC]
        if not rel_rva or not rel_size:
            if self.dllchars & 0x0040:
                raise PEError("DYNAMIC_BASE is set but there is no base relocation directory")
            return 0
        off = self.rva_off(rel_rva, rel_size)
        end = off + rel_size
        text = self.section(".text")
        count = 0
        while off < end:
            page = u32(self.b, off)
            block = u32(self.b, off + 4)
            if block < 8 or off + block > end:
                raise PEError("malformed base relocation block")
            for p in range(off + 8, off + block, 2):
                ent = u16(self.b, p)
                if ent == 0:                  # block padding, not a relocation
                    continue
                typ = ent >> 12
                if typ != 10:                         # IMAGE_REL_BASED_DIR64
                    raise PEError("unexpected relocation type %d" % typ)
                rva = page + (ent & 0xFFF)
                if not (text["va"] <= rva < text["va"] + text["vsize"]):
                    raise PEError("relocation 0x%x is outside .text" % rva)
                val = u64(self.b, self.rva_off(rva, 8))
                if not (self.image_base <= val < self.image_base + self.size_image):
                    raise PEError("relocated absolute 0x%x is outside the image" % val)
                count += 1
            off += block
        if count == 0:
            raise PEError("base relocation directory is empty")
        return count


def find_wine():
    """A usable Wine runner, without requiring it to be on PATH.

    CrossOver ships a Wine binary under /Applications on macOS; using it is what lets this
    host verify execution instead of only structure. An explicit WINE=... always wins.
    """
    explicit = os.environ.get("WINE")
    if explicit:
        return explicit
    for name in ("wine", "wine64"):
        p = shutil.which(name)
        if p:
            return p
    if sys.platform == "darwin":
        for p in (
            "/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/lib/wine/x86_64-unix/wine",
            "/Applications/CrossOver.app/Contents/SharedSupport/CrossOver/CrossOver-Hosted Application/wine",
        ):
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    path = argv[1]
    run = "--run" in argv[2:]
    require_hello = "--run" in argv[2:]
    expect_exit = 0
    for a in argv[2:]:
        if a.startswith("--run-exit="):
            run = True
            try:
                expect_exit = int(a.split("=", 1)[1], 0)
            except ValueError:
                print("pecheck: --run-exit needs an integer", file=sys.stderr)
                return 2
    with open(path, "rb") as fh:
        blob = fh.read()
    try:
        pe = PE(blob)
        imports = pe.check()
    except (PEError, struct.error) as e:
        print("PE-INVALID: %s" % e, file=sys.stderr)
        return 1
    secs = " ".join("%s(0x%x)" % (s["name"], s["vsize"]) for s in pe.sections)
    print("PE-OK: PE32+ x86-64 console, %d bytes, sections %s, imports %s"
          % (len(blob), secs, ",".join(sorted(imports))))
    print("entry=0x%x image=0x%x image_size=0x%x relocs=%d"
          % (pe.entry, pe.image_base, pe.size_image, pe._reloc_count))
    if run:
        wine = find_wine()
        if not wine:
            print("RUNTIME-SKIP: wine/wine64 not found; execution was not verified")
            return 0
        prefix = tempfile.mkdtemp(prefix="zincar-wine-")
        env = os.environ.copy()
        env["WINEPREFIX"] = prefix
        env["WINEDEBUG"] = "-all"
        try:
            p = subprocess.run([wine, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=180, env=env)
        except (OSError, subprocess.TimeoutExpired) as e:
            print("RUNTIME-FAIL: %s" % e, file=sys.stderr)
            return 1
        finally:
            shutil.rmtree(prefix, ignore_errors=True)
        out = p.stdout.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
        if p.returncode != expect_exit:
            print("RUNTIME-FAIL: exit %d, expected %d\nstdout:%s\nstderr:%s"
                  % (p.returncode, expect_exit, out, err), file=sys.stderr)
            return 1
        if require_hello and "hello, zincar" not in out:
            print("RUNTIME-FAIL: expected output missing\nstdout:%s\nstderr:%s" % (out, err), file=sys.stderr)
            return 1
        print("RUNTIME-OK: wine exit %d%s" % (expect_exit,
              ", stdout contains hello, zincar" if require_hello else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))