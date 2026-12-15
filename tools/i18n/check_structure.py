#!/usr/bin/env python3
"""Structural checker for the English rebaseline.

usage: check_structure.py BASE [paths...]
Ignores comments everywhere and string VALUES (they are being translated),
but verifies that code structure/tokens/whitespace outside strings is intact.
"""
from __future__ import annotations
import ast, os, re, subprocess, sys
from pathlib import Path

ROOT = Path.cwd()

def old_text(base, p):
    return subprocess.run(["git", "show", f"{base}:{p}"], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout

def mask_c(src):
    out = []; i = 0; n = len(src)
    while i < n:
        c = src[i]
        if c == '"':
            out.append('"'); out.append("#S#"); out.append('"')
            i += 1
            while i < n:
                if src[i] == "\\" and i + 1 < n: i += 2; continue
                if src[i] == '"': i += 1; break
                if src[i] == "\n": out.append("\n")
                i += 1
            continue
        if c == "'":
            out.append("'#C#'"); i += 1
            while i < n:
                if src[i] == "\\" and i + 1 < n: i += 2; continue
                if src[i] == "'": i += 1; break
                if src[i] == "\n": out.append("\n")
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i+1] == "/":
            while i < n and src[i] != "\n": i += 1
            continue
        if c == "/" and i + 1 < n and src[i+1] == "*":
            i += 2
            while i < n and not (src[i] == "*" and i+1 < n and src[i+1] == "/"):
                if src[i] == "\n": out.append("\n")
                i += 1
            i += 2; continue
        out.append(c); i += 1
    return "".join(out)

def mask_sh(src):
    out = []
    for line in src.splitlines(keepends=True):
        q = None; esc = False; buf = []; i = 0
        while i < len(line):
            ch = line[i]
            if q:
                if esc: esc = False
                elif q == '"' and ch == "\\": esc = True
                elif ch == q:
                    buf.append(q); q = None
                # drop content
                i += 1; continue
            if ch in "'\"":
                buf.append(ch); q = ch; i += 1; continue
            if ch == "#":
                break
            buf.append(ch); i += 1
        out.append("".join(buf).rstrip("\n") + "\n")
    return "".join(out)

def norm_ast(text):
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node.value = "<S>"
    return ast.dump(tree)

def md_structure(text):
    heads = [l for l in text.splitlines() if l.lstrip().startswith("#")]
    fences = text.count(chr(96) * 3)
    urls = re.findall(r"\]\(([^)]+)\)", text)
    return heads, fences, urls

def main():
    base = sys.argv[1]
    paths = sys.argv[2:]
    if not paths:
        out = subprocess.run(["git", "diff", "--name-only", base], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
        paths = [l for l in out.splitlines() if l]
    fails = []; warns = []
    for p in paths:
        f = ROOT / p
        if not f.exists(): continue
        old = old_text(base, p); new = f.read_text(encoding="utf-8")
        if old == new: continue
        if old.count("\n") != new.count("\n"):
            warns.append(f"{p}: line count {old.count(chr(10))} -> {new.count(chr(10))}")
        suf = f.suffix
        try:
            if suf == ".py":
                if norm_ast(old) != norm_ast(new):
                    fails.append(f"{p}: Python AST/structure changed")
            elif suf in (".zcr", ".c", ".cas"):
                if mask_c(old) != mask_c(new):
                    fails.append(f"{p}: code structure changed outside comments/strings")
            elif suf in (".sh", ".toml"):
                if mask_sh(old) != mask_sh(new):
                    fails.append(f"{p}: shell/toml structure changed outside comments/strings")
            elif suf == ".md":
                if md_structure(old) != md_structure(new):
                    fails.append(f"{p}: markdown headings/fences/URLs changed")
        except SyntaxError as e:
            fails.append(f"{p}: syntax error: {e}")
    for x in fails: print("FAIL", x)
    for x in warns: print("WARN", x)
    print(f"{len(fails)} failures, {len(warns)} warnings")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
