"""Host-independent observations of the installed single-file JIT CLI.

Adapters own host launch, sandbox, process signals and timeout policy.
This module checks real observable behavior; it never falls back to native.
"""

ARGS_SCRIPT = """import "std:io";
import "std:args";
fn main() i64 {
    let n = args::count();
    var i = 1;
    while (i < n) {
        if (io::write_line(io::STDOUT, args::get(i)) < 0) { return 2; }
        i = i + 1;
    }
    return 42;
}
"""

FILTER_SCRIPT = """fn main() i64 {
    var buf: [4096]u8 = [];
    while (1) {
        var n = 0;
        unsafe { n = sys_read(0, ptr(buf), 4096); }
        if (n <= 0) { break; }
        var off = 0;
        while (off < n) {
            var w = 0;
            unsafe { w = sys_write(1, ptr(buf) + off, n - off); }
            if (w <= 0) { return 1; }
            off = off + w;
        }
    }
    return 0;
}
"""


def exercise(work, run_default, *, run_native=None, cache_snapshot=None):
    """Callbacks accept (source, *program_arguments, input_bytes=None)."""
    args_src = work / "args with space.zcr"
    args_src.write_text(ARGS_SCRIPT, encoding="utf-8")
    filt = work / "filter.zcr"
    filt.write_text(FILTER_SCRIPT, encoding="utf-8")
    argv = ("with space", "", "--flag", 'quote"x', "unicodé", "-")
    expected = 'with space\n\n--flag\nquote"x\nunicodé\n-\n'.encode()
    cases = [("arguments", args_src, argv, None, 42, expected)]
    cases += [("binary stdio", filt, (), data, 0, data)
              for data in (b"", b"hello filter\nline2", bytes(range(256)) * 20)]

    before = cache_snapshot() if cache_snapshot is not None else None
    for label, src, args, data, code, stdout in cases:
        reply = run_default(src, *args, input_bytes=data)
        actual = (reply.returncode, reply.stdout, reply.stderr)
        if actual != (code, stdout, b""):
            raise AssertionError((label, "default JIT", reply.returncode,
                                  reply.stdout[:200], reply.stderr))
    if cache_snapshot is not None and cache_snapshot() != before:
        raise AssertionError("default JIT changed the installed tool cache")

    if run_native is not None:
        for label, src, args, data, code, stdout in cases:
            reply = run_native(src, *args, input_bytes=data)
            if (reply.returncode, reply.stdout) != (code, stdout):
                raise AssertionError((label, "native reference", reply.returncode,
                                      reply.stdout[:200], reply.stderr))
