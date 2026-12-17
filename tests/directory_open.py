"""Native mixed File/directory behavior and descriptor identity in real IR."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
IR = r'''
import errno
import importlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
m = Interp(parse(sys.stdin.read()))
name = m.mem_floor
buf = name + 256
m.mem.write(name, b"source\0")
open_dir = m.syscalls["open_dir"]
getdents = m.syscalls["getdents"]
close = m.syscalls["close"]
if os.name == "nt":
    assert open_dir(name) == -38
    assert getdents(0, buf, 4096) == -38
    sys.exit(0)
fd = open_dir(name)
assert fd >= 0, fd
Path("source").rename("moved")
Path("source").mkdir()
Path("source/replacement").write_bytes(b"NEW")
assert getdents(fd, buf, 1) == -22
n = getdents(fd, buf, 4096)
assert n == 3 + len("original"), n
assert m.mem.read(buf, n) == b"\x08\x08original\0"
assert getdents(fd, buf, 4096) == 0
assert getdents(fd, buf, 4096) == 0
assert close(fd) == 0 and not m.dir_iters and not m.dir_pending
assert getdents(fd, buf, 4096) == -errno.EBADF
fd = open_dir(name)
assert fd >= 0
class BrokenCursor:
    def __iter__(self): return self
    def __next__(self): raise OSError(errno.EIO, "injected directory read failure")
    def close(self): raise OSError(errno.EIO, "injected cursor close failure")
m.dir_iters[fd] = BrokenCursor()
ent = SimpleNamespace(name="good", is_dir=lambda **kw: False,
                      is_file=lambda **kw: True, is_symlink=lambda: False)
m.dir_pending[fd] = ent
assert getdents(fd, buf, 4096) == 7
assert m.mem.read(buf, 7) == b"\x04\x08good\0"
assert getdents(fd, buf, 4096) == -errno.EIO
assert close(fd) == -errno.EIO and not m.dir_errors
try:
    os.fstat(fd)
except OSError as e:
    assert e.errno == errno.EBADF
else:
    raise AssertionError("failed iterator close left directory descriptor open")
'''


def exercise(compiler, root, target, fixture, work, *, build, env=None):
    tree = work / "tree"
    tree.mkdir()
    (tree / "member").write_bytes(b"entry")
    (work / "plain.txt").write_bytes(b"K")
    file_arg = "plain.txt"
    flag = "plain"
    try:
        os.symlink("tree", work / "tree-link", target_is_directory=True)
        flag = "links"
    except OSError as exc:
        if sys.platform != "win32" or exc.winerror not in (5, 1314):
            raise
        # Junction creation usually needs no symlink privilege. A caller
        # that cannot create any reparse fixture still gets assembly proof.
        p = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", "tree-link", "tree"],
                           cwd=work, env=env, capture_output=True, timeout=30)
        if p.returncode == 0:
            flag = "links"
    try:
        os.symlink("plain.txt", work / "file-link")
        file_arg = "file-link"
    except OSError as exc:
        if sys.platform != "win32" or exc.winerror not in (5, 1314):
            raise

    for suffix, flags in (("", []), ("-opt", ["--opt"])):
        exe = build("directory-open" + suffix, fixture, *flags)
        p = subprocess.run([exe, flag, file_arg], cwd=work, env=env,
                           capture_output=True, timeout=30)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    prefix = [compiler, fixture.as_posix(), "--safe", "--stdlib-root=" + (root / "lib").as_posix()]
    # Stable code shape on every host: normal open and create contain no
    # directory flags, regardless of whether creating symlinks is permitted.
    asm = subprocess.check_output([*prefix, "--target=windows-x86_64", "--emit=coff-asm"],
                                  cwd=root, env=env, text=True, timeout=60)
    ordinary = asm.split("__zincar_win_open:\n", 1)[1].split("__zincar_win_open_dir:\n", 1)[0]
    special = asm.split("__zincar_win_open_dir:\n", 1)[1].split("__zincar_win_open_dir_reject:", 1)[0]
    assert "35651584" not in ordinary and "[rsp+40], 128" in ordinary
    assert "35651584" in special and "GetFileInformationByHandleEx" in special

    text = subprocess.check_output([*prefix, "--target=" + target, "--emit=ir"],
                                   cwd=root, env=env, timeout=60)
    assert b"syscall open_dir" in text and b"syscall getdents" in text
    source = work / "source"
    source.mkdir()
    (source / "original").write_bytes(b"OLD")
    subprocess.run([sys.executable, "-I", "-B", "-c", IR, str(ROOT)], cwd=work,
                   input=text, env=env, check=True, timeout=60)
    print(f"Directory opener: native default/opt, Windows flag isolation, IR "
          f"{'explicit ENOSYS' if sys.platform == 'win32' else 'descriptor identity'}, "
          f"file link={file_arg == 'file-link'}, directory link={flag == 'links'} PASS", flush=True)
