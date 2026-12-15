"""Syntax differ: feed "truncated, chewed-up" real sources to both implementations and compare all output.

Why not generate random token strings: that almost only yields the single error "only fn
definitions are allowed at top level", with tiny coverage. The parser's error paths only open
up when "reading breaks off halfway" —— missing closing paren, missing semicolon, unclosed
block, a half-written expression. So real source is the corpus: truncate at random, delete a
stretch at random, duplicate a stretch at random.

The closer the cut is to the end of the file, the more it tests the part that "can end
normally"; near the start it is all early errors. Both sides must give the same position and
the same sentence. The seed is fixed, failures are reproducible.

Usage: python3 tools/parsediff.py <zincar-ast> <seed> <n>
"""

from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cc.front.astdump import dump  # noqa: E402
from cc.front.lexer import LexError  # noqa: E402
from cc.front.loader import load  # noqa: E402
from cc.front.parser import ParseError, parse_source  # noqa: E402

CORPUS = ["examples/bits.zcr", "examples/fib.zcr", "examples/gcd.zcr",
          "examples/logic.zcr", "examples/sum.zcr", "examples/hello.zcr",
          "examples/wc.zcr", "rt/zcr.zcr"]


def ref(src: bytes) -> tuple[int, bytes, bytes]:
    try:
        return 0, dump(parse_source(src.decode("latin-1"))).encode("latin-1"), b""
    except LexError as e:
        return 1, b"", f"/dev/stdin:{e.line}:{e.col}: lexical error: {e.msg}\n".encode("utf-8")
    except ParseError as e:
        return 1, b"", f"/dev/stdin:{e.line}:{e.col}: syntax error: {e.msg}\n".encode("utf-8")


def mutate(rng: random.Random, src: bytes) -> tuple[bytes, str]:
    kind = rng.choice(["cut", "cut", "cut", "drop", "dup"])

    def cut(s: bytes) -> bytes:
        # Prefer cutting where there is content; a pure-whitespace cut tests nothing
        return s[:rng.randint(0, len(s))]

    if kind == "cut":
        return cut(src), f"truncate to {len(cut(src))}"
    if kind == "drop":
        if len(src) < 8:
            return cut(src), "Too short, truncating instead"
        a = rng.randrange(len(src) - 1)
        b = min(len(src), a + rng.randint(1, 24))
        return src[:a] + src[b:], f"Delete [{a},{b})"
    a = rng.randrange(len(src))
    b = min(len(src), a + rng.randint(1, 24))
    return src[:b] + src[a:b] + src[b:], f"Copy [{a},{b})"


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print("Usage: parsediff.py <zincar-ast> <seed> <n>", file=sys.stderr)
        return 2
    exe, seed, n = argv[1], int(argv[2]), int(argv[3])
    rng = random.Random(seed)
    path = Path("/tmp/.parsediff-input.zcr")

    corpus = []
    for rel in CORPUS:
        p = Path(rel)
        if not p.exists():
            continue
        corpus.append((rel, load(p).encode("latin-1")))
    if not corpus:
        print("The corpus is empty", file=sys.stderr)
        return 2

    bad = 0
    for _ in range(n):
        name, src = rng.choice(corpus)
        data, how = mutate(rng, src)
        path.write_bytes(data)
        rc, out, err = ref(data)
        p = subprocess.run([exe, str(path)], capture_output=True)
        err2 = p.stderr.replace(str(path).encode(), b"/dev/stdin")
        if rc != p.returncode or out != p.stdout or err != err2:
            bad += 1
            print(f"Mismatch {name}: {how} (exit code ref={rc} zincar={p.returncode})")
            if out != p.stdout:
                for i, (x, y) in enumerate(zip(out.split(b"\n"), p.stdout.split(b"\n"))):
                    if x != y:
                        print(f"  The first difference is on line {i+1}")
                        print(f"    ref : {x[:160]!r}")
                        print(f"    zincar: {y[:160]!r}")
                        break
                else:
                    print("    ref lines %d, zincar lines %d" % (out.count(b"\n"), p.stdout.count(b"\n")))
            if err != err2:
                print(f"  stderr ref : {err!r}")
                print(f"  stderr zincar: {err2!r}")
            if bad >= 5:
                print("(printed 5, stopping)")
                return 1
    if bad:
        return 1
    print(f"{n} cases (seed {seed}) all match")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
