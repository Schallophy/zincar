"""Run both optional-value branches and real I/O result propagation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run

with TemporaryDirectory(prefix="zincar-option-result-") as directory:
    work = Path(directory)
    data = work / "data"
    data.write_bytes(b"*")
    empty = work / "empty"
    empty.write_bytes(b"")
    long = work / "too-long"
    long.write_bytes(b"x" * 1025)
    for opts in ((), ("--opt", "--backend=llvm")):
        exe = work / ("llvm" if opts else "native")
        run(CLI, "build", ROOT / "examples/option-result.zcr", "--safe", *opts, "-o", exe)
        run(exe, data, code=42)
        run(exe, empty)
        run(exe, long, code=1)
        run(exe, work / "absent", code=1)
        run(exe, code=2)
