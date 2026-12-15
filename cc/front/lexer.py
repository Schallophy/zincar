"""Lexing: source bytes → a token sequence.

It does one thing: cut the bytes into tokens. No type judgement, no semantic checks,
no knowledge of the world beyond the keywords.

## One hard rule: the source is **bytes**, not text

The caller must decode the file as latin-1 before handing it in — so that "one character" is
"one byte", the column number is a byte column, and the two implementations (Python and zincar)
need no agreement on UTF-8 in order to line up byte for byte.

It follows that:
- Non-ASCII bytes inside a string literal are kept as they are. Writing `"error"` gives you
  those five bytes, and the terminal decodes them as UTF-8. The compiler need not know the encoding.
- Bytes above 0x80 outside strings and comments are an error (v0 identifiers are ASCII only).
- Any byte inside a comment is skipped, so comments may contain Chinese freely.

v0.2 added string literals. It is not a new type but **an address** — `"abc"` evaluates to
the address of those three bytes in .data. So it is the same kind of thing as an integer (i64)
and needs no type system to tell them apart.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ir.model import IRParseError, esc_repr, esc_value, unescape


class LexError(Exception):
    def __init__(self, msg: str, line: int, col: int):
        super().__init__(msg)
        self.msg, self.line, self.col = msg, line, col


KEYWORDS = frozenset({
    "fn", "let", "var", "if", "else", "while", "return", "break", "continue",
    "const",
})

# Two-character operators must be tried before single-character ones, otherwise `<=` splits into `<` and `=`
TWO_CHAR = ("==", "!=", "<=", ">=", "<<", ">>", "&&", "||")
ONE_CHAR = frozenset("+-*/%<>=!&|^~(){}[],;:")

# Do not use str.isdigit/isalpha: they accept Unicode, and '²' in latin-1 is a digit
# too, while the zincar side only sees bytes. The classification must be hard-coded to ASCII.
DIGITS = frozenset("0123456789")
HEXDIG = frozenset("0123456789abcdefABCDEF")
ALPHA = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")
SPACE = frozenset(" \t\r\n")

MAX_I64 = 9223372036854775807


@dataclass(frozen=True)
class Token:
    kind: str          # "ident" | "int" | "str" | "kw" | "op" | "eof"
    text: str
    line: int
    col: int
    value: int = 0     # used by int only
    blob: bytes = b""  # used by str only

    def is_op(self, *texts: str) -> bool:
        return self.kind == "op" and self.text in texts

    def is_kw(self, *texts: str) -> bool:
        return self.kind == "kw" and self.text in texts

    def __str__(self) -> str:
        # This is what the "actually read «»" part of an error message uses. The raw text of a string
        # token may hold bytes above 0x80, and dumping it verbatim would let the two implementations
        # (UTF-8 versus raw bytes) diverge, so it is fixed to one sentence.
        if self.kind == "eof":
            return "end of file"
        if self.kind == "str":
            return "string literal"
        return self.text


def tokenize(src: str) -> list[Token]:
    toks: list[Token] = []
    i, n = 0, len(src)
    line, col = 1, 1

    def bump(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if src[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        c = src[i]

        if c in SPACE:
            bump()
            continue

        # Comments: // to end of line, /* */ across lines
        if c == "/" and src.startswith("//", i):
            while i < n and src[i] != "\n":
                bump()
            continue
        if c == "/" and src.startswith("/*", i):
            l0, c0 = line, col
            bump(2)
            while i < n and not src.startswith("*/", i):
                bump()
            if i >= n:
                raise LexError("Unterminated block comment", l0, c0)
            bump(2)
            continue

        if c in DIGITS:
            l0, c0 = line, col
            start = i
            # Overflow is caught at the lexical layer: a token's value is i64, and letting "does not fit"
            # silently wrap around is burying an unreported bug at the very bottom of the language. The
            # bound check uses v > (MAX - d) // base — the same string of i64 operations the zincar
            # implementation computes, so the verdict must agree.
            if src.startswith(("0x", "0X"), i):
                bump(2)
                s = i
                while i < n and src[i] in HEXDIG:
                    bump()
                if i == s:
                    raise LexError("Missing hexadecimal digit after 0x", l0, c0)
                val = 0
                for ch in src[s:i]:
                    d = int(ch, 16)
                    if val > (MAX_I64 - d) // 16:
                        raise LexError("Integer literal is out of i64 range", l0, c0)
                    val = val * 16 + d
            else:
                while i < n and src[i] in DIGITS:
                    bump()
                val = 0
                for ch in src[start:i]:
                    d = ord(ch) - 48
                    if val > (MAX_I64 - d) // 10:
                        raise LexError("Integer literal is out of i64 range", l0, c0)
                    val = val * 10 + d
            toks.append(Token("int", src[start:i], l0, c0, val))
            continue

        if c == '"':
            l0, c0 = line, col
            bump()
            s = i
            while True:
                if i >= n:
                    raise LexError("Unterminated string", l0, c0)
                b = src[i]
                if b == "\n":
                    raise LexError("Strings must not contain raw newlines (use \n)", l0, c0)
                if b == '"':
                    break
                if b == "\\":
                    if i + 1 >= n:
                        raise LexError("Unterminated string", l0, c0)
                    if src[i + 1] == "\n":
                        raise LexError("Strings must not contain raw newlines (use \n)", l0, c0)
                    # The two hex digits of \x are validated here: the error text of unescape carries the
                    # offending content, which zincar cannot reproduce, so the check moves forward.
                    if src[i + 1] == "x":
                        if not (set(src[i + 2:i + 4]) <= HEXDIG and len(src[i + 2:i + 4]) == 2):
                            raise LexError("\\x must be followed by two hexadecimal digits", l0, c0)
                    # An escape is judged as soon as it is scanned, not at the end. Otherwise for input like
                    # `"\*=` — "unterminated + invalid escape" — which diagnostic fires depends on the scan order.
                    elif esc_value(src[i + 1]) is None:
                        raise LexError(f"Unknown escape: {esc_repr(src[i + 1])}", l0, c0)
                    bump(2)
                else:
                    bump()
            raw = src[s:i]
            bump()
            try:
                blob = unescape(raw)
            except IRParseError as e:
                raise LexError(str(e), l0, c0) from None
            toks.append(Token("str", raw, l0, c0, 0, blob))
            continue

        if c in ALPHA:
            l0, c0 = line, col
            s = i
            while i < n and (src[i] in ALPHA or src[i] in DIGITS):
                bump()
            word = src[s:i]
            toks.append(Token("kw" if word in KEYWORDS else "ident", word, l0, c0))
            continue

        two = src[i:i + 2]
        if two in TWO_CHAR:
            toks.append(Token("op", two, line, col))
            bump(2)
            continue

        if c in ONE_CHAR:
            toks.append(Token("op", c, line, col))
            bump()
            continue

        raise LexError(f"Unrecognized character 0x{ord(c):02x}", line, col)

    toks.append(Token("eof", "", line, col))
    return toks


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: lexer.py <file.zcr>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        src = path.read_bytes().decode("latin-1")
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 2
    try:
        for t in tokenize(src):
            print(f"{t.line}:{t.col}\t{t.kind:5}\t{t.text}")
    except LexError as e:
        print(f"{path}:{e.line}:{e.col}: lexical error: {e.msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
