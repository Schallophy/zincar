"""Installed Intel macOS native execution; both tool outputs travel by pipe."""
import os
import signal
import subprocess
import sys

TARGET = "macos-x86_64"
TARGET_FLAG = "--target=" + TARGET


def result(rc):
    if rc < 0:
        sig = -rc
        if sig != signal.SIGINT:
            sys.stderr.write("zincar: JIT script terminated by signal %d\n" % sig)
        return 128 + sig
    return rc


def run_single_file(tool_layout, root, cache, src, stdlib, cwd, flags, args):
    installed, error = tool_layout["validate_installed"](root, cache, TARGET)
    if error:
        sys.stderr.write("zincar: " + error + "\n")
        return 1
    script = None
    try:
        c = subprocess.run([installed["jitc"], src, TARGET_FLAG, "--emit=macho-intel-asm",
                            stdlib, cwd, *flags], stdout=subprocess.PIPE)
        if c.returncode:
            return result(c.returncode)
        a = subprocess.run([installed["assembler"], "--stdin", TARGET_FLAG],
                           input=c.stdout, stdout=subprocess.PIPE)
        if a.returncode:
            return result(a.returncode)

        # Reserve an extra private pipe for transport: the script still owns
        # its original stdin, stdout and stderr and can read/write normally.
        fd, sink = os.pipe()
        try:
            try:
                script = subprocess.Popen([installed["runner"], str(fd), str(len(a.stdout)),
                                           src, *args], pass_fds=(fd,))
            finally:
                os.close(fd)
            view = memoryview(a.stdout)
            while view:
                view = view[os.write(sink, view):]
        except BrokenPipeError:
            pass  # The child already closed the pipe; report its actual exit.
        finally:
            os.close(sink)
        return result(script.wait())
    except KeyboardInterrupt:
        if script is not None and script.poll() is None:
            try:
                script.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
            try:
                script.wait(timeout=5)
            except subprocess.TimeoutExpired:
                script.kill()
                script.wait()
        return 130
    except OSError as exc:
        sys.stderr.write("zincar: Intel JIT cannot start installed tools (%s)\n" % exc)
        return 1
