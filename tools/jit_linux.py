"""Linux native single-file run using an anonymous, sealed ELF image."""
import argparse
import errno
import fcntl
import hashlib
import json
import os
import platform
from pathlib import Path
import resource
import runpy
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
from time import monotonic, sleep

DEFAULT_TARGET = "linux-x86_64"
ARM_TARGET = "linux-aarch64"
ARM_INSTALL = "python3 tools/jit_linux.py --install-cross PACKAGE"
ELF_TARGETS = {
    "linux-x86_64": (62, "x86-64"),     # EM_X86_64
    "linux-aarch64": (183, "AArch64"),  # EM_AARCH64
}
MANIFEST = "jit-linux-tools.json"
TOOLS = ("zincar1", "zincar-as")
# Added in Linux 6.3; Python 3.9+ need not expose the flag names.
MFD_NOEXEC_SEAL = 0x0008
MFD_EXEC = 0x0010
# Stable Linux F_LINUX_SPECIFIC_BASE + 9 and seal bits. Some Python builds
# expose memfd_create but do not expose the fcntl seal names.
F_ADD_SEALS = 1033
IMMUTABLE_SEALS = 0x000F


def tool_names(target):
    return TOOLS + ("mkexe",) if target == ARM_TARGET else TOOLS


def source_state(root, cache, target=DEFAULT_TARGET):
    if target not in ELF_TARGETS:
        raise ValueError("unsupported Linux JIT target: " + target)
    root = Path(root)
    hash_file = runpy.run_path(str(root / "tools/jit_tools.py"))["file_sha256"]
    paths = [root / name for name in ("bin/zincar", "tools/jit_linux.py",
                                     "lib/source.zcr", "lib/sha256.zcr")]
    for folder in ("compiler", "rt"):
        paths.extend(sorted((root / folder).glob("*.zcr")))
    if target == ARM_TARGET:
        paths += [root / "tools/mkexe.zcr", root / "bootstrap.lock"]
        paths += [p for p in sorted((root / "lib").glob("*.zcr")) if p not in paths]
    h = hashlib.sha256()
    for path in paths:
        h.update(path.relative_to(root).as_posix().encode() + b"\0")
        h.update(bytes.fromhex(hash_file(path)))
    return {
        "schema": 1, "target": target, "version": h.hexdigest(),
        "tools": {name: hash_file(Path(cache) / name) for name in tool_names(target)},
    }

def write_manifest(root, cache, target=DEFAULT_TARGET):
    cache = Path(cache)
    state = source_state(root, cache, target)
    fd, tmp = tempfile.mkstemp(prefix=".jit-linux-tools-", dir=cache)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as dst:
            json.dump(state, dst, sort_keys=True)
            dst.write("\n")
            dst.flush()
            os.fsync(dst.fileno())
        os.replace(tmp, cache / MANIFEST)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def validate_installed(root, cache, target=DEFAULT_TARGET):
    cache = Path(cache)
    manifest = cache / MANIFEST
    if not manifest.is_file() or any(not (cache / n).is_file() for n in tool_names(target)):
        raise ValueError("installed JIT tools are missing")
    if any(not os.access(cache / n, os.X_OK) for n in tool_names(target)):
        raise ValueError("installed JIT tools are not executable")
    if json.loads(manifest.read_text(encoding="utf-8")) != source_state(root, cache, target):
        raise ValueError("installed JIT tools have a version mismatch")
    return tuple(str(cache / name) for name in tool_names(target))


def memfd(name, mode):
    flags = os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING
    try:
        return os.memfd_create(name, flags | mode)
    except OSError as exc:
        # Old kernels reject the new flag with EINVAL. Do not bypass an
        # explicit executable-memfd denial (e.g. vm.memfd_noexec strict mode).
        if exc.errno != errno.EINVAL:
            raise
        return os.memfd_create(name, flags)


def seal(fd):
    fcntl.fcntl(fd, F_ADD_SEALS, IMMUTABLE_SEALS)


def check_elf(fd, target=DEFAULT_TARGET):
    """Validate a native standalone ELF image with no writable executable LOAD."""
    expected_machine, arch = ELF_TARGETS[target]
    header = os.pread(fd, 64, 0)
    if len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError("assembler did not produce ELF64")
    kind, machine = struct.unpack_from("<HH", header, 16)
    entry, offset = struct.unpack_from("<QQ", header, 24)
    size, count = struct.unpack_from("<HH", header, 54)
    if kind != 2 or machine != expected_machine or size != 56 or not 1 <= count <= 16:
        raise ValueError("assembler did not produce a standalone %s ELF" % arch)
    table = os.pread(fd, size * count, offset)
    if len(table) != size * count:
        raise ValueError("truncated ELF program header")
    code = False
    for i in range(count):
        kind, flags, _, vaddr, _, _, memsz, _ = struct.unpack_from("<IIQQQQQQ", table, i * size)
        # Refuse an interpreter and an explicitly executable stack as well.
        if (kind == 1 and flags & 3 == 3) or kind == 3 or (kind == 0x6474E551 and flags & 1):
            raise ValueError("unexpected ELF interpreter or writable executable mapping")
        if kind == 1 and flags & 1 and vaddr <= entry < vaddr + memsz:
            code = True
    if not code:
        raise ValueError("ELF entry is not executable")


def stop_after_interrupt(pid):
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        # SIGINT can be delivered to both processes while waitpid is
        # returning; its result may already have reaped the child.
        if os.waitpid(pid, os.WNOHANG)[0]:
            return
        os.kill(pid, signal.SIGINT)
        limit = monotonic() + 5
        while monotonic() < limit:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
            sleep(0.03)
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except (ChildProcessError, ProcessLookupError):
        pass
    finally:
        signal.signal(signal.SIGINT, old)


def exec_image(image, argv):
    # Exec in a child, like the installed Darwin runner. The descriptor and
    # its executable mapping cannot be inherited by grandchildren as an fd.
    pid = os.fork()
    if pid == 0:
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            for name in ("SIGPIPE", "SIGXFZ", "SIGXFSZ"):
                sig = getattr(signal, name, None)
                if sig is not None:
                    signal.signal(sig, signal.SIG_DFL)
            os.execve(image, argv, os.environ)
        except (OSError, ValueError) as exc:
            os.write(2, ("zincar: cannot execute the anonymous JIT image (%s); "
                         "use zincar run --native if your kernel forbids executable memfd\n" %
                         exc).encode(errors="replace"))
        finally:
            os._exit(1)

    def forward(sig, _frame=None):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass

    prior = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            prior[sig] = signal.signal(sig, forward)
        _, status = os.waitpid(pid, 0)
    except KeyboardInterrupt:
        stop_after_interrupt(pid)
        return 130
    finally:
        for sig, handler in prior.items():
            signal.signal(sig, handler)
    rc = os.waitstatus_to_exitcode(status)
    if rc < 0:
        sig = -rc
        if sig != signal.SIGINT:
            sys.stderr.write("zincar: JIT script terminated by signal %d\n" % sig)
        return 128 + sig
    return rc


def run_single_file(root, cache, src, cwd, flags, prog_args, target=DEFAULT_TARGET):
    try:
        compiler, assembler = validate_installed(root, cache, target)[:2]
    except (OSError, ValueError) as exc:
        command = ARM_INSTALL if target == ARM_TARGET else "python3 tools/bootstrap.py --install"
        sys.stderr.write("zincar: %s; provision with '%s'\n" % (exc, command))
        return 1

    if not hasattr(os, "memfd_create") or os.execve not in os.supports_fd:
        sys.stderr.write("zincar: native single-file run needs Linux memfd execution; use zincar run --native\n")
        return 1
    assembly = image = None
    try:
        assembly = memfd("zincar-assembly", MFD_NOEXEC_SEAL)
        image = memfd("zincar-jit", MFD_EXEC)
        rc = subprocess.run([compiler, src, "--target=" + target, "--emit=elf-asm",
                             "--stdlib-root=" + str(Path(root) / "lib"), "--source-cwd=" + cwd,
                             *flags], stdout=assembly).returncode
        if rc != 0:
            return rc if rc > 0 else 128 - rc
        seal(assembly)
        os.lseek(assembly, 0, os.SEEK_SET)
        rc = subprocess.run([assembler, "--stdin", "--target=" + target],
                            stdin=assembly, stdout=image).returncode
        if rc != 0:
            return rc if rc > 0 else 128 - rc
        os.close(assembly)
        assembly = None
        seal(image)
        check_elf(image, target)
        return exec_image(image, [src, *prog_args])
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, OverflowError) as exc:
        sys.stderr.write("zincar: cannot prepare an anonymous JIT image (%s); "
                         "use zincar run --native if your kernel forbids executable memfd\n" % exc)
        return 1
    finally:
        for fd in (assembly, image):
            if fd is not None:
                os.close(fd)


def install_cross(root, package):
    """Publish a fresh version-paired ARM checkout from a trusted cross-build."""
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        raise ValueError("cross-package installation requires native Linux AArch64")
    root, package = Path(root), Path(package)
    cache = root / ".build"
    if os.path.lexists(cache):
        raise ValueError("cross-package installation needs a fresh checkout without .build")
    supplied = json.loads((package / MANIFEST).read_text(encoding="utf-8"))
    if supplied != source_state(root, package, ARM_TARGET):
        raise ValueError("cross-package source or tool fingerprint mismatch")
    # Check actual machine type and safe segment permissions before publishing.
    # The incoming archive need not preserve executable mode bits.
    with tempfile.TemporaryDirectory(prefix=".arm-cross-install-", dir=root) as work:
        staged = Path(work) / "products"
        staged.mkdir()
        for name in tool_names(ARM_TARGET):
            dst = staged / name
            shutil.copyfile(package / name, dst)
            with dst.open("rb") as provisional:
                check_elf(provisional.fileno(), ARM_TARGET)
            dst.chmod(0o755)
        # Retain the builder's manifest, not a new receipt that would sign
        # off on unexpected bytes observed after transfer.
        shutil.copyfile(package / MANIFEST, staged / MANIFEST)
        validate_installed(root, staged, ARM_TARGET)
        os.rename(staged, cache)
    print("Installed verified Linux AArch64 cross package:", cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-cross", type=Path, required=True,
                        help="trusted same-source Linux AArch64 cross package")
    args = parser.parse_args()
    try:
        install_cross(Path(__file__).resolve().parents[1], args.install_cross.resolve())
    except (OSError, ValueError) as exc:
        parser.exit(1, "zincar: cannot install Linux AArch64 cross package (%s)\n" % exc)
