"""A module's short functions reuse the bounded frontend scratch arena."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, run

with TemporaryDirectory(prefix="zincar-value-region-") as directory:
    source = Path(directory) / "many-bodies.zcr"
    body = "".join(f"let v{n} = x + {n};" for n in range(32))
    source.write_text("".join(f"fn f{n}(x:i64) i64 {{{body}return v31;}}\n" for n in range(680))
                      + "fn main() i64 { return f0(11) + f679(-31); }\n")
    out = Path(directory) / "program"
    run(CLI, "build", source, "--safe", "-o", out)
    run(out, code=42)

    oversized = Path(directory) / "one-large-body.zcr"
    oversized.write_text("fn step(x:i64,y:i64) i64 { return x+y; }\n"
                         "fn huge() i64 { var x:i64=0;" + "x=step(x,1);" * 13200
                         + "return x;}\nfn main() i64 { return 42; }\n")
    assert "value record region 1024 KiB exhausted" in run(CLI, "check", oversized, "--safe", code=1).stderr
