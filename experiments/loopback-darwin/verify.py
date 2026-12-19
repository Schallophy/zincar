"""Real arm64 Darwin hosted compiler and loopback probe acceptance."""
import ctypes
import errno
import fcntl
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ADDR = "127.0.0.1"


def run(*args, **kw):
    return subprocess.run(args, cwd=ROOT, check=True, timeout=120, **kw)


def native_lib(asm, target, define=None):
    cmd = ["clang", "-target", "arm64-apple-macos14", "-dynamiclib", asm, HERE / "veneer.S", "-o", target]
    if define:
        cmd.append("-D" + define)
    run(*cmd)
    lib = ctypes.CDLL(target.as_posix())
    bind, listen = lib.loopback_port_bindable, lib.loopback_port_listening
    bind.argtypes = [ctypes.c_int64]
    listen.argtypes = [ctypes.c_int64, ctypes.c_int64]
    bind.restype = listen.restype = ctypes.c_int64
    return lib, bind, listen


def open_fds():
    valid = set()
    for fd in range(1024):
        try:
            fcntl.fcntl(fd, fcntl.F_GETFD)
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
        else:
            valid.add(fd)
    return valid


def real_probe(bind, listen):
    before = open_fds()
    for port in (-1, 0, 65536, 2**32 + 1, 2**63 - 1):
        assert bind(port) == listen(port, 150) == -errno.EINVAL
    for ms in (-1, 2**31, 2**63 - 1):
        assert listen(1, ms) == -errno.EINVAL
    # Hold a real bound port without a listener, removing selection races
    # from both the occupied-port and immediate-connection-refused cases.
    with socket.socket() as s:
        s.bind((ADDR, 0))
        port = s.getsockname()[1]
        for _ in range(128):
            assert bind(port) == 0
            assert listen(port, 150) == 0
    assert bind(port) == 1
    assert listen(port, 150) == 0
    # A successful zero deadline means connect succeeded or was writable
    # during the initial poll. Positive deadline must succeed.
    with socket.socket() as s:
        s.bind((ADDR, 0))
        s.listen(16)
        s.settimeout(2.0)
        port = s.getsockname()[1]
        for _ in range(128):
            assert listen(port, 150) == 1
            with s.accept()[0] as accepted:
                assert accepted.getpeername()[0] == ADDR
    assert open_fds() == before


def timed_probe(lib, listen):
    interruptions = ctypes.c_uint64.in_dll(lib, "loop_test_eintr")
    received = []
    old = signal.signal(signal.SIGALRM, lambda *args: received.append(time.monotonic_ns()))
    try:
        start = time.monotonic()
        assert listen(1, 0) == 0
        assert time.monotonic() - start < 0.2
        signal.setitimer(signal.ITIMER_REAL, .008, .008)
        start = time.monotonic()
        assert listen(1, 75) == 0
        elapsed = time.monotonic() - start
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    assert received and interruptions.value > 0 and .060 <= elapsed < .45, (interruptions.value, elapsed)
    return interruptions.value, elapsed


def verify_sdk():
    # No C component is linked; these check the selected SDK only.
    run("clang", "-target", "arm64-apple-macos14", "-fsyntax-only", "-x", "c", "-",
        input=b"""
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <stddef.h>
#include <sys/socket.h>
_Static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, "LE target");
_Static_assert(sizeof(struct sockaddr_in) == 16 &&
               offsetof(struct sockaddr_in, sin_len) == 0 &&
               offsetof(struct sockaddr_in, sin_family) == 1 &&
               offsetof(struct sockaddr_in, sin_port) == 2 &&
               offsetof(struct sockaddr_in, sin_addr) == 4, "IPv4 sockaddr layout");
_Static_assert(sizeof(struct pollfd) == 8 &&
               offsetof(struct pollfd, fd) == 0 &&
               offsetof(struct pollfd, events) == 4 &&
               offsetof(struct pollfd, revents) == 6, "pollfd layout");
_Static_assert(sizeof(nfds_t) == 4 && sizeof(socklen_t) == 4 &&
               sizeof(int) == 4, "syscall field widths");
_Static_assert(AF_INET == 2 && SOCK_STREAM == 1 && SOL_SOCKET == 65535 &&
               SO_REUSEADDR == 4 && SO_ERROR == 4103 &&
               POLLOUT == 4 && POLLNVAL == 32, "socket constants");
_Static_assert(F_SETFD == 2 && FD_CLOEXEC == 1 && F_GETFL == 3 &&
               F_SETFL == 4 && O_NONBLOCK == 4, "fcntl constants");
_Static_assert(EIO == 5 && EINTR == 4 && EBADF == 9 && EINVAL == 22 &&
               EADDRINUSE == 48 && EISCONN == 56 && EINPROGRESS == 36 &&
               EALREADY == 37 && ETIMEDOUT == 60 && ECONNREFUSED == 61, "Darwin errno");
""")


def verify_mode(work, mode, opt):
    asm = work / (mode + ".s")
    with asm.open("wb") as f:
        run(ROOT / "bin/zincar", "emit-c-abi", "--target=macos-aarch64",
            "--" + mode, *opt, HERE / "net.zcr", stdout=f)
    production = work / (mode + ".dylib")
    _, bind, listen = native_lib(asm, production)
    exports = subprocess.check_output(["nm", "-gU", production], text=True)
    assert {row.split()[-1] for row in exports.splitlines() if row.strip()} == {
        "_loopback_port_bindable", "_loopback_port_listening",
    }, exports
    real_probe(bind, listen)
    test, _, wait = native_lib(asm, work / (mode + "-time.dylib"), "LOOP_PROBE_TIMEOUT_TEST")
    _, bad_bind, bad_listen = native_lib(asm, work / (mode + "-fail.dylib"), "LOOP_PROBE_FLAGS_FAIL")
    before = open_fds()
    interruptions, elapsed = timed_probe(test, wait)
    for _ in range(256):
        assert bad_bind(1) == bad_listen(1, 150) == -errno.EIO
    assert open_fds() == before
    print(f"Darwin arm64 {mode} {'optimized' if opt else 'plain'} PASS: real loopback, errno, "
          f"{interruptions} kernel EINTRs in {elapsed*1000:.1f}ms, no fd leaks", flush=True)


def main():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("native Apple Silicon macOS required")
    if len(sys.argv) == 3:
        with tempfile.TemporaryDirectory(prefix="loopback-darwin-proof-") as temp:
            verify_mode(Path(temp), sys.argv[1], ("--opt",) if sys.argv[2] == "opt" else ())
        return
    verify_sdk()
    for mode in ("safe", "raw"):
        for opt in ("plain", "opt"):
            run(sys.executable, "-I", "-B", __file__, mode, opt)


if __name__ == "__main__":
    main()
