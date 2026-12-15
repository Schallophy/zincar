"""Lexer differ: feed the same random byte string to both implementations and compare the return value, stdout and stderr.

Why random at all: hand-written cases only cover "what I could think of", while the lexer's
boundaries are exactly where one does not think —— the three real bugs (Chinese length counted
by hand, the overflow check on one side only, the order of a bad escape versus an unterminated
string) were all hit by random strings, not constructed.

But a random test cannot stay "random" in the regression: the seed is fixed and failures are
reproducible. One seed always runs the same batch of inputs, so it is a deterministic test.
Usage: python3 tools/lexdiff.py <zincar-lex executable> <seed> <count>
Exit codes: 0 = all agree; 1 = mismatch (printed one by one); 2 = usage error.
"""

from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cc.front.lexer import LexError, tokenize  # noqa: E402
from tools.dumplex import dump  # noqa: E402

# The alphabet is ordered by "how easily it breaks": comment start, quote, backslash, 0x,
# i64 boundary, Chinese (multi-byte), NUL, 0xff, CRLF.
ALPHA = [
    b"fn", b"let", b"var", b"if", b"else", b"while", b"return", b"break", b"continue",
    b"abc", b"x9", b"_", b"0", b"9", b"0x", b"0X1f", b'"', b"\\", b"n", b"t", b"r",
    b"x", b"41", b"/", b"*", b"=", b"<", b">", b"&", b"|", b"(", b")", b"{", b"}",
    b"[", b"]", b",", b";", b":", b"+", b"-", b"%", b"^", b"~", b".", b" ", b"\n",
    b"\t", b"\r", b"#", b"$", b"@", b"\x80", b"\x00", b"\xff", b"\n\n", b"//c\n",
    b"/*c*/", b'"a\\n"', b'"\\x4"', b'"\x80"', "\u4e2d".encode("utf-8"),
    b"9223372036854775807", b"9223372036854775808", b"0x7fff",
    b"0xffffffffffffffff", b"00", b"1_2",
]


def ref(src: bytes) -> tuple[int, bytes, bytes]:
    """Reference side: pass bytes directly to the Python lexer as latin-1."""
    try:
        return 0, dump(tokenize(src.decode("latin-1"))).encode("latin-1"), b""
    except LexError as e:
        return 1, b"", f"/dev/stdin:{e.line}:{e.col}: lexical error: {e.msg}\n".encode("utf-8")


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print("Usage: lexdiff.py <zincar-lex> <seed> <n>", file=sys.stderr)
        return 2
    exe, seed, n = argv[1], int(argv[2]), int(argv[3])
    rng = random.Random(seed)
    path = Path("/tmp/.lexdiff-input.zcr")     # fixed path: the file name in the error message must line up

    bad = 0
    for _ in range(n):
        src = b"".join(rng.choice(ALPHA) for _ in range(rng.randint(1, 8)))
        path.write_bytes(src)
        rc, out, err = ref(src)
        p = subprocess.run([exe, str(path)], capture_output=True)
        err2 = p.stderr.replace(str(path).encode(), b"/dev/stdin")
        if rc != p.returncode or out != p.stdout or err != err2:
            bad += 1
            print(f"Mismatch input={src!r} exit code ref={rc} zincar={p.returncode}")
            if out != p.stdout:
                print(f"  stdout ref={out[:200]!r}")
                print(f"  stdout zincar={p.stdout[:200]!r}")
            if err != err2:
                print(f"  stderr ref={err!r}")
                print(f"  stderr zincar={err2!r}")
            if bad >= 5:
                print("(printed 5, stopping)")
                return 1
    if bad:
        return 1
    print(f"{n} cases (seed {seed}) all match")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
