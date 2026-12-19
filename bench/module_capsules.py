#!/usr/bin/env python3
"""Experimental reusable module-interface capsules, not a compiler cache."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin/zincar"
PROBE_SOURCE = ROOT / "bench/fixtures/module-fingerprint-probe.zcr"
TARGETS = {("Linux", "x86_64"): ("linux-x86_64", "zincar1"),
           ("Darwin", "arm64"): ("macos-aarch64", "zincar1.aarch64"),
           ("Darwin", "x86_64"): ("macos-x86_64", "zincar1.macos")}
SCHEMA = "zincar-local-interface-capsule-v1"
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
TYPE = r"(?:[iu](?:8|16|32|64)|bool)"
MODULE = re.compile(rf"module ({NAME});")
IMPORT = re.compile(rf'import "({NAME})\.zcr";')
FN = re.compile(rf"(?:pub\s+)?fn\s+{NAME}\s*\(\s*(?:{NAME}\s*:\s*{TYPE}\s*"
                rf"(?:,\s*{NAME}\s*:\s*{TYPE}\s*)*)?\)\s*{TYPE}\s*\{{")
ROW = re.compile(rf"interface mod\.({NAME})\.({NAME}) ordinary((?: {TYPE})*) -> ({TYPE})")
IDENT = re.compile(NAME)
RESERVED_FILE = "module_capsule_driver"
SOURCE_LIMIT = 64 * 1024
CAPSULE_LIMIT = 256 * 1024
MODULE_LIMIT = 64
FORBIDDEN_BODY = re.compile(r'["\x27\\]|/\*|\*/|\b(?:import|include|module)\b')


def need(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def regular(path, limit):
    # The experiment uses only exact same-directory names, never symlinks,
    # directories, devices, traversal paths or modules inferred from a filename.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_size <= limit, f"not a bounded regular file: {path}")
        out = f.read(limit + 1)
    need(len(out) <= limit, f"file exceeds bound: {path}")
    return out


def run(args, cwd):
    p = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=240)
    need(p.returncode == 0 and not p.stderr,
         f"native command failed ({p.returncode}): {p.stderr.decode(errors='replace')}"
         f"{p.stdout.decode(errors='replace')}")
    return p.stdout


@dataclass(frozen=True)
class Source:
    name: str
    data: bytes
    imports: tuple


def admit(name, data):
    # Closed admission envelope, not a replacement Zincar parser.
    # Every function body and signature is subsequently checked by Zincar.
    text = data.decode("ascii")
    need(all(c in "\t\n\r" or " " <= c <= "~" for c in text),
         f"{name}: unsupported control byte")
    # Only line comments are admitted; quotes are forbidden in bodies.
    lines = [line.split("//", 1)[0].strip() for line in text.split("\n")]
    lines = [x for x in lines if x]
    need(lines and MODULE.fullmatch(lines[0]) and MODULE.fullmatch(lines[0])[1] == name,
         f"{name}: expected explicit matching module header")
    deps = []
    i = 1
    while i < len(lines):
        m = IMPORT.fullmatch(lines[i])
        if not m:
            break
        deps.append(m[1])
        i += 1
    need(len(set(deps)) == len(deps) and RESERVED_FILE not in deps,
         f"{name}: duplicate or reserved import")
    body = "\n".join(lines[i:])
    need(body and not FORBIDDEN_BODY.search(body), f"{name}: unsupported body or directive")
    pos = 0
    while pos < len(body):
        while pos < len(body) and body[pos].isspace():
            pos += 1
        if pos == len(body):
            break
        m = FN.match(body, pos)
        need(m, f"{name}: only non-generic scalar functions are admitted")
        depth = 1
        pos = m.end()
        while depth and pos < len(body):
            c = body[pos]
            depth += (c == "{") - (c == "}")
            pos += 1
        need(depth == 0, f"{name}: incomplete function body")
    return Source(name, data, tuple(deps))


def graph(source_dir, entry):
    result, active = {}, set()

    def visit(name):
        need(name != RESERVED_FILE and IDENT.fullmatch(name), "invalid logical module name")
        need(name not in active, f"import cycle at {name}")
        if name in result:
            return
        need(len(result) + len(active) < MODULE_LIMIT, "prototype module budget exceeded")
        active.add(name)
        node = admit(name, regular(source_dir / (name + ".zcr"), SOURCE_LIMIT))
        for dep in node.imports:
            visit(dep)
        active.remove(name)
        result[name] = node

    visit(entry)
    return result


def exports(lines, name):
    records = {}
    for line in lines:
        m = ROW.fullmatch(line)
        need(m and m[1] == name and m[2] not in records, f"{name}: unsupported export row: {line}")
        records[m[2]] = {"arguments": m[3].split(), "result": m[4]}
    need(records, f"{name}: empty or unsupported interface")
    return records


def valid_exports(value):
    return (isinstance(value, dict) and bool(value)
            and all(IDENT.fullmatch(n) and isinstance(row, dict)
                    and set(row) == {"arguments", "result"}
                    and isinstance(row["arguments"], list)
                    and all(isinstance(t, str) and re.fullmatch(TYPE, t) for t in row["arguments"])
                    and isinstance(row["result"], str) and re.fullmatch(TYPE, row["result"])
                    for n, row in value.items()))


def stub(node, record):
    lines = [f"module {node.name};", *(f'import "{dep}.zcr";' for dep in node.imports)]
    for name, types in sorted(record.items()):
        args = ", ".join(f"p{i}: {t}" for i, t in enumerate(types["arguments"]))
        result = types["result"]
        zero = "false" if result == "bool" else "0"
        lines.append(f"pub fn {name}({args}) {result} {{ return {zero}; }}")
    return "\n".join(lines) + "\n"


def interface_hash(identity, name, record):
    return sha(canonical({"domain": "scalar-export-interface", "tools": identity,
                          "module": name, "exports": record}))


def decode(path, key, identity):
    raw = regular(path, CAPSULE_LIMIT)
    doc = json.loads(raw)
    need(isinstance(doc, dict) and doc.get("key") == key
         and set(doc) == {"key", "exports", "interface", "receipt"}
         and valid_exports(doc["exports"])
         and doc["interface"] == interface_hash(identity, key["name"], doc["exports"]),
         f"invalid capsule: {path.name}")
    value = {k: v for k, v in doc.items() if k != "receipt"}
    need(raw == canonical(doc) and doc["receipt"] == sha(canonical(value)),
         f"invalid capsule digest: {path.name}")
    return doc


def publish(path, doc):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".capsule-", delete=False) as f:
        temp = Path(f.name)
        try:
            data = canonical(doc)
            need(len(data) <= CAPSULE_LIMIT, f"capsule exceeds bound: {path.name}")
            f.write(data)
            f.flush()
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()


class Engine:
    def __init__(self, cache, probe, compiler, target):
        self.cache = cache
        self.probe = probe.resolve(strict=True)
        self.compiler = compiler.resolve(strict=True)
        self.target = target
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = cache.lstat()
        need(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and st.st_mode & 0o022 == 0,
             "capsule directory must be owned and not group/world-writable")
        # Probe, real code generator, schema and this prototype all participate in
        # the key. The checked native command uses a closed no-stdlib envelope.
        self.identity = sha(canonical({"schema": SCHEMA, "target": target, "mode": "checked",
                                       "probe": sha(self.probe.read_bytes()),
                                       "compiler": sha(self.compiler.read_bytes()),
                                       "client": sha(Path(__file__).read_bytes())}))

    def inspect(self, source_dir, entry):
        nodes = graph(source_dir, entry)
        manifests, closures = {}, {}
        built, reused = [], []
        with tempfile.TemporaryDirectory(prefix="zincar-capsule-check-") as work:
            root = Path(work)
            for name, node in nodes.items():
                closure = set(node.imports)
                for dep in node.imports:
                    closure.update(closures[dep])
                closures[name] = tuple(sorted(closure))
                key = {"schema": SCHEMA, "tools": self.identity, "name": name,
                       "source_sha256": sha(node.data), "imports": list(node.imports),
                       "dependency_interfaces": {d: manifests[d]["interface"] for d in closures[name]}}
                path = self.cache / (sha(canonical(key)) + ".json")
                if os.path.lexists(path):
                    manifests[name] = decode(path, key, self.identity)
                    reused.append(name)
                    continue
                # Build an isolated graph: the current body is real; every
                # dependency is regenerated only from its validated capsule.
                stage = root / name
                stage.mkdir()
                for d in closures[name]:
                    (stage / (d + ".zcr")).write_text(stub(nodes[d], manifests[d]["exports"]),
                                                        encoding="ascii")
                (stage / (name + ".zcr")).write_bytes(node.data)
                driver = RESERVED_FILE + ".zcr"
                (stage / driver).write_text(f'import "{name}.zcr";\nfn main() i64 {{ return 0; }}\n',
                                            encoding="ascii")
                run([self.compiler, driver, "--emit=ir", "--safe", f"--target={self.target}"], stage)
                out = run([self.probe, driver, "--with-stubs"], stage).decode("ascii")
                record = exports(out.splitlines(), name)
                payload = {"key": key, "exports": record,
                           "interface": interface_hash(self.identity, name, record)}
                doc = {**payload, "receipt": sha(canonical(payload))}
                publish(path, doc)
                manifests[name] = doc
                built.append(name)
        return {"built": built, "reused": reused, "interfaces":
                {key: value["interface"] for key, value in manifests.items()}}


def build_probe(out):
    component = TARGETS.get((platform.system(), platform.machine()))
    need(component is not None, "requires Linux x86-64 or macOS (Apple Silicon or Intel)")
    target, executable = component
    run([DRIVER, "build", PROBE_SOURCE, "--raw", "--stack=compiler", "-o", out], ROOT)
    return ROOT / ".build" / executable, target


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path, help="flat directory of explicitly named scalar modules")
    p.add_argument("entry", help="logical entry module name")
    p.add_argument("--cache", type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="zincar-capsule-probe-") as work:
        probe = Path(work) / "probe"
        compiler, target = build_probe(probe)
        engine = Engine(args.cache.absolute(), probe, compiler, target)
        start = perf_counter()
        result = engine.inspect(args.directory.resolve(strict=True), args.entry)
        print(json.dumps({**result, "seconds": perf_counter() - start}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(f"module capsule: {error}")
