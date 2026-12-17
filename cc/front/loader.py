"""Source loading: handles `include "path";`, stitching several files into one.

This is a deliberately **minimal** scheme: textual expansion, not a module system.

Why not a module system: modules have to solve namespaces, visibility, circular dependencies and compile
order. Self-hosting has exactly one problem to solve — "pull the runtime's few dozen lines of functions
in". A hundred lines of textual expansion do that, and its behaviour is transparent to the person writing
the compiler: the expanded source is everything the compiler sees.

The costs are stated plainly:
- **Error line numbers are the expanded ones**. rt has 60 lines, so the offset is a constant.
- **No include guard**; deduplication relies on the seen set (each file expands once), which is more
  reliable than C's macro guard — it does not depend on the programmer getting it right.
- It may only appear at the start of a line. An "include" inside a string is not misrecognised, because
  v0 strings do not allow a bare newline, so an include at the start of a line cannot be part of one.

## Comments are removed during expansion

The expanded text is the compiler's real input, so `expand` strips comments line by line before recognising
include and before recording line numbers (the same rules as `ld_strip` in compiler/loader.zcr):

- `//` to end of line is deleted, the newline is kept;
- `/* ... */` may span lines: a line entirely inside the comment becomes empty, and on a line with code
  before and after the comment the comment bytes become spaces of equal length (token columns do not move);
- `//` and `/*` inside a string are not comments; they are skipped following the `\"`, `\\`, `\\xNN` escape rules;
- the line count does not change, every original line still yields one line (blank lines included), and the line map is recorded as usual;
- an unterminated `/*` is reported at the line where the block started, instead of silently swallowing the rest of the file.

include is only recognised in the stripped code, so an `include "x";` written inside a block comment does not
expand. The source files in the repository keep their comments — stripping happens only in memory.

## Paths: textual normalisation, the filesystem is not touched

The file name in a diagnostic must be **the path the user gave**. Path.resolve() is not used here: it
resolves symlinks and prepends an absolute path, so the same source compiled under /a and /b would produce
two different diagnostic byte sequences and reproducibility would be gone on the spot. `_norm` corresponds
segment by segment to `ld_norm` in compiler/loader.zcr: an absolute path keeps its root slash, "." is skipped, ".." pops the previous segment.

## Capacity: the limit is part of the language

The limit is not an implementation detail. If a source file passes in the reference implementation but is
rejected by the self-hosting one, then there are two "compilable subsets of the language". So the
thresholds and the over-limit diagnostics must agree — see spec/v0.md §7 (Diagnostics and capacity).

The single source is `SRC_MAX` in `seed/limits.zcr`, read here from `limits/limits.py` — no second number written
down. The per-file limit is computed on the **original file** size, and after expansion on the byte count with the
comments removed: comments do not count against the compiler's input capacity, but the line/column numbers stay.
"""

from __future__ import annotations

import ntpath
import os
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from limits.limits import SRC_MAX  # noqa: E402

LIMIT = SRC_MAX      # a single source file, and the total after include expansion
LINE_LIMIT = 65536    # the number of lines after expansion


class IncludeError(Exception):
    def __init__(self, msg: str, path: str, line: int):
        super().__init__(msg)
        self.msg, self.path, self.line = msg, path, line


_INCLUDE_RE = re.compile(r'^\s*include\s+"([^"]+)"\s*;\s*(?://.*)?$')

# The same set as ld_ws in compiler/loader.zcr: space / tab / CR / FF / VT.
# Note that this is whitespace at the **byte** level, not Unicode \s.
_WS = " \t\r\f\v"


def _strip_line(line: str, in_block: bool, block_line: int,
                lineno: int) -> tuple[str, bool, int]:
    """Remove the comments from one line; return (stripped text, still in a block comment, block start line).

    It corresponds byte for byte to ld_strip in compiler/loader.zcr. `len(line)` is the byte count
    (the source is read as latin-1), so the slicing here is equivalent to zincar's pointer arithmetic.

    The in-place correspondence: zincar writes the output to the left of the input (w <= j), here a list is used;
    `end` records the position after the last **code byte**, so trailing whitespace and comment spaces are cut.
    """
    out: list[str] = []
    end = 0
    in_str = False
    i = 0
    n = len(line)
    while i < n:
        b = line[i]
        if in_block:
            if b == "*" and i + 1 < n and line[i + 1] == "/":
                out.append(" ")
                out.append(" ")
                i += 2
                in_block = False
                block_line = 0          # a new block may open again on the same line
            else:
                out.append(" ")
                i += 1
            continue
        if in_str:
            out.append(b)
            if b == "\\":
                if i + 1 < n:
                    out.append(line[i + 1])
                    i += 2
                else:
                    i += 1
            else:
                if b == '"':
                    in_str = False
                i += 1
            end = len(out)
        elif b == "/" and i + 1 < n and line[i + 1] == "/":
            break
        elif b == "/" and i + 1 < n and line[i + 1] == "*":
            out.append(" ")
            out.append(" ")
            i += 2
            in_block = True
            block_line = lineno
        elif b == '"':
            in_str = True
            out.append(b)
            i += 1
            end = len(out)
        else:
            out.append(b)
            i += 1
            if b not in _WS:
                end = len(out)
    return "".join(out)[:end], in_block, block_line


def _dir(path: str) -> str:
    """The directory part, with the trailing slash ("a/b.zcr" → "a/")."""
    k = path.rfind("/")
    return path[: k + 1] if k >= 0 else ""


def _base(path: str) -> str:
    k = path.rfind("/")
    return path[k + 1:]


def _norm(base: str, target: str) -> str:
    """Normalise target relative to base (a directory). Pure text, the filesystem is not touched."""
    if os.name == "nt":
        # Keep drive / UNC roots and recognize backslashes in explicit include
        # paths. This is still lexical; never resolve symlinks or an absolute cwd.
        return ntpath.normpath(ntpath.join(base, target)).replace("\\", "/")
    if target.startswith("/"):
        parts: list[str] = []
        absolute = True
    else:
        parts = [seg for seg in base.split("/") if seg]
        # The parent path is absolute, so the joined child path is absolute too — the root slash must
        # not be lost by splitting on "/" and joining again ("/tmp/x" + "b.zcr" ≠ "tmp/x/b.zcr").
        absolute = base.startswith("/")
    for seg in target.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            # Ignore it when the stack is empty: going above the root is not an error, there is simply no level to go back to.
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    out = "/".join(parts)
    if absolute:
        return "/" + out
    return out or "."


def expand(path: str, seen: set[str] | None = None,
           stack: tuple[str, ...] = ()) -> list[tuple[str, str, int]]:
    """Expand the includes; return a **per-line** list of (text, source file, source line number).

    Why per line rather than one big string: include splices in dozens or hundreds of lines up front,
    after which every line number is shifted. Measured, a syntax error on line 4 was reported on line
    165 — because `rt/zcr.zcr` expands to 161 lines.

    The line map must be recorded **at the moment of expansion**. Deriving afterwards from the text
    which lines came from which file means reimplementing the rules of include, and it will inevitably
    diverge from the real expansion — two truths.

    seen and stack are two different things: seen handles the "diamond" (two files both include C, C
    expands once), stack handles the "cycle" (A includes B, B includes A). Using seen for cycle detection
    too would swallow a cycle silently as if it were a diamond — the user sees "the file has no functions".

    Self-reference (A includes A) is deliberately **not** a cycle: it is in seen, and quietly becomes one
    empty line. The dividing line is "is the target on the ancestor chain", and that chain does not
    contain itself — so A→A is deduplication and only A→B→A is a cycle, same effect as C's include guard.
    """
    seen = set() if seen is None else seen
    try:
        # Read by bytes: the include expansion must be exact at the byte level, otherwise the column
        # numbers drift apart from the zincar implementation (see the convention at the top of lexer.py).
        src = Path(path).read_bytes().decode("latin-1")
    except OSError:
        raise IncludeError("cannot read file", path, 1) from None

    if len(src) > LIMIT:
        raise IncludeError(f"File too large (limit {LIMIT // 1024} KiB)", path, 1)

    seen.add(path)
    rows: list[tuple[str, str, int]] = []
    in_block = False
    block_line = 0
    # Do not use splitlines(): it also breaks lines at \x0b \x0c \x1c-\x1e \x85, while zincar only
    # recognises \n. The definition has to be the same here.
    for lineno, line in enumerate(src.split("\n"), 1):
        # Strip the comments first, then recognise include: an include inside a block comment must not expand.
        line, in_block, block_line = _strip_line(line, in_block, block_line, lineno)
        m = _INCLUDE_RE.match(line)
        if not m:
            rows.append((line, path, lineno))
            continue
        target = m[1]
        if "$RT" in target:
            # The copy that ships with rt. Resolved against the **current directory** (base is empty, it does not
            # pick up the parent's relative position) — zincar has no __file__, so both sides can only line
            # up this way. Equivalent under the repository root; elsewhere both sides fail to find it together.
            sub = _norm("", "rt/zcr.zcr")
        else:
            sub = _norm(_dir(path), target)
        # A cycle must be caught before the expansion: once inside, seen treats the back edge as
        # "already expanded" and silently returns nothing, and the loop becomes a quiet hole. The stack
        # holds only the ancestors, so a self-reference falls through to the seen branch below.
        if sub in stack:
            raise IncludeError(f"cyclic include: {_base(sub)}", path, lineno)
        if sub in seen:
            # A repeated include still occupies one empty line: the line numbers are part of the existing goldens.
            rows.append(("", sub, 0))
        else:
            rows.extend(expand(sub, seen, stack + (path,)))
    if in_block:
        # An unterminated block comment would silently swallow the rest of the file — report the line where it began.
        raise IncludeError("Block comment not closed (missing */)", path, block_line)
    return rows


class Source(str):
    """The expanded source: text plus the origin of every line.

    It is a subclass of str, so compile_source / lexer / parser do not need to know it exists — only
    the error formatting step asks it for `where()`.
    """

    linemap: list[tuple[str, int]]

    def __new__(cls, text: str, linemap: list[tuple[str, int]]):
        self = super().__new__(cls, text)
        self.linemap = linemap
        return self

    def where(self, line: int, col: int) -> tuple[str, int, int]:
        """Map an **expanded** line number back to (original file, original line number, column).

        The column needs no mapping: an include occupies a whole line, never glued to another token. When the
        lookup fails it falls back to the expanded coordinates — the position may be inaccurate, not absent.
        """
        if 1 <= line <= len(self.linemap):
            path, orig = self.linemap[line - 1]
            if orig > 0:
                return path, orig, col
        return "<after expansion>", line, col


def load(path: Path) -> Source:
    # _dir/_base use forward slashes. WindowsPath's str() would drop the
    # parent directory from every sibling include.
    rows = expand(path.as_posix())
    # Accumulate line by line, with the same criterion as ld_row in loader.zcr: first the '\n', then
    # the line itself. Over the limit it is reported at the line where it was triggered — "the file is too
    # large" without naming the file or the line leaves the user of a project with nowhere to start.
    total = 0
    for i, (text, p, ln) in enumerate(rows):
        if i >= LINE_LIMIT:
            raise IncludeError("too many lines after expansion (limit 65536)", p, ln)
        if i > 0:
            if total >= LIMIT:
                raise IncludeError(f"Expanded source code is too large (limit {LIMIT // 1024} KiB)", p, ln)
            total += 1
        n = len(text)          # latin-1 decoding: one character is one byte
        if total + n > LIMIT:
            raise IncludeError(f"Expanded source code is too large (limit {LIMIT // 1024} KiB)", p, ln)
        total += n
    return Source("\n".join(r[0] for r in rows), [(r[1], r[2]) for r in rows])


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: loader.py <file.zcr>", file=sys.stderr)
        return 2
    try:
        # Write by bytes: the source is decoded as latin-1, and the default stdout encoding would
        # re-encode it as UTF-8, turning string literals with non-ASCII bytes into mojibake (not matching zincar-flat).
        sys.stdout.buffer.write(load(Path(argv[1])).encode("latin-1"))
    except IncludeError as e:
        print(f"{e.path}:{e.line}: error: {e.msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
