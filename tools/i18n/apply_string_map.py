#!/usr/bin/env python3
"""Apply the English rebaseline string map to string literals.

usage: apply_string_map.py [path-prefix ...]

Without arguments it walks the whole repository. Only string literals are
rewritten: comments are never touched, so this can be re-run safely on a
tree whose comments are already English. The map is keyed by exact Chinese
fragments (in the order they appear in string literals) and translated as a
whole fragment, which keeps cc/, seed/, compiler/ and the test harnesses
byte-identical.

The map is a starting point for a merged tree: after merging, re-run this,
then translate any remaining Chinese strings/comments manually (see
README.md in this directory).
"""
import ast, io, json, re, sys, tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAP = Path(__file__).with_name("string_map.json")
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
STR_RE = re.compile(r"(?is)^([rubf]*)('''|\"\"\"|'|\")(.*)\2$")
mapping = json.loads(MAP.read_text(encoding="utf-8"))
ITEMS = sorted(mapping.items(), key=lambda kv: -len(kv[0]))

def tr(s):
    for k, v in ITEMS:
        if k and k in s:
            s = s.replace(k, v)
    return s

def docstring_spans(text):
    spans = set()
    try:
        tree = ast.parse(text)
    except Exception:
        return spans
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
                    and isinstance(b[0].value.value, str):
                spans.add((b[0].lineno, b[0].col_offset, b[0].end_lineno, b[0].end_col_offset))
    return spans

def process_py(text):
    spans = docstring_spans(text)
    starts = [0]
    for line in text.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    def off(pos):
        return starts[pos[0] - 1] + pos[1]
    repls = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.STRING and HAN.search(tok.string):
            if (tok.start[0], tok.start[1], tok.end[0], tok.end[1]) in spans:
                continue
            m = STR_RE.match(tok.string)
            if not m:
                continue
            repls.append((off(tok.start), off(tok.end),
                          m.group(1) + m.group(2) + tr(m.group(3)) + m.group(2)))
        elif getattr(tokenize, "FSTRING_MIDDLE", None) and tok.type == tokenize.FSTRING_MIDDLE \
                and HAN.search(tok.string):
            repls.append((off(tok.start), off(tok.end), tr(tok.string)))
    for a, b, new in sorted(repls, reverse=True):
        text = text[:a] + new + text[b:]
    return text

def c_spans(src):
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c == '"':
            j = i + 1
            while j < n:
                if src[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if src[j] == '"':
                    break
                j += 1
            out.append((i + 1, j))
            i = j + 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i < n and not (src[i] == "*" and i + 1 < n and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        i += 1
    return out

def process_c(src):
    for a, b in sorted(c_spans(src), reverse=True):
        body = src[a:b]
        if HAN.search(body):
            src = src[:a] + tr(body) + src[b:]
    return src

def sh_spans(line):
    out = []
    i = 0
    n = len(line)
    while i < n:
        c = line[i]
        if c == "\\":
            i += 2
            continue
        if c == "#" and (i == 0 or line[i - 1].isspace()):
            break
        if c in "'\"":
            q = c
            j = i + 1
            while j < n and line[j] != q:
                if q == '"' and line[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                j += 1
            out.append((i + 1, j))
            i = j + 1
            continue
        i += 1
    return out

def process_sh(text):
    lines = text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        body = line
        for a, b in sorted(sh_spans(line), reverse=True):
            frag = body[a:b]
            if HAN.search(frag):
                body = body[:a] + tr(frag) + body[b:]
        lines[idx] = body
    return "".join(lines)

def process_toml(text):
    lines = text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        for m in list(re.finditer(r'"([^"]*)"', line)):
            if HAN.search(m.group(1)):
                line = line[:m.start(1)] + tr(m.group(1)) + line[m.end(1):]
        lines[idx] = line
    return "".join(lines)

def main():
    prefixes = tuple(sys.argv[1:]) or ("",)
    changed = []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if not p.is_file() or rel.startswith((".git/", ".build/", ".cache/")):
            continue
        if p.suffix not in (".py", ".zcr", ".c", ".cas", ".sh", ".toml"):
            continue
        if not any(rel.startswith(x) for x in prefixes):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        if not HAN.search(text):
            continue
        if p.suffix == ".py":
            new = process_py(text)
        elif p.suffix in (".zcr", ".c", ".cas"):
            new = process_c(text)
        elif p.suffix == ".sh":
            new = process_sh(text)
        else:
            new = process_toml(text)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed.append(rel)
    print(f"changed {len(changed)} files")
    for c in changed:
        print("  ", c)

if __name__ == "__main__":
    main()
