#!/usr/bin/env python3
"""Observe function-interface and template-body fingerprints from Zincar's native AST."""

import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "bench/fixtures/compile-feedback"
PROBE = ROOT / "bench/fixtures/module-fingerprint-probe.zcr"
TARGETS = {("Linux", "x86_64"): "linux-x86_64", ("Darwin", "arm64"): "macos-aarch64"}
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
QUALIFIED = rf"mod\.{NAME}\.{NAME}"
TYPES = r"(?:[iu](?:8|16|32|64)|bool|T)"
ROW = re.compile(rf"interface ({QUALIFIED}) (ordinary|generic)((?: {TYPES})*) -> ({TYPES})")
BODY = re.compile(rf"template ({QUALIFIED}) return-param (0|[1-9][0-9]*)")
WRAPPER = b'import "kernel.zcr";\nfn main() i64 { return 0; }\n'
EXPECTED = (
    "interface mod.kernel.base ordinary -> i64",
    "interface mod.kernel.marker ordinary -> i64",
    "interface mod.kernel.pick generic T T -> T",
)
CASES = (
    ("private body", b"return 10;", b"return 11;", False, False),
    ("public body", b"return 7;", b"return 8;", False, False),
    ("public signature", b"pub fn marker() i64", b"pub fn marker() i32", True, False),
    ("generic body", b"T { return left; }", b"T { return right; }", False, True),
)


def run(argv, cwd, *, wanted=0):
    out = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         timeout=600)
    if out.returncode != wanted or (wanted == 0 and out.stderr):
        raise RuntimeError(f"{argv!r}: exit {out.returncode}, wanted {wanted}\n"
                           f"stdout: {out.stdout!r}\nstderr: {out.stderr!r}")
    return out


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def stage(dest, data):
    shutil.copytree(FIXTURE, dest)
    (dest / "kernel.zcr").write_bytes(data)
    (dest / "probe-root.zcr").write_bytes(WRAPPER)
    return dest


def change(data, before, after):
    need(data.count(before) == 1, f"expected one edit point: {before!r}")
    return data.replace(before, after)


def hashes(probe, cwd, target):
    rows = run([probe, "probe-root.zcr"], cwd).stdout.decode("ascii").splitlines()
    signatures, templates = {}, {}
    for row in rows:
        m = ROW.fullmatch(row)
        if m:
            name, mode, args, result = m.groups()
            need(name not in signatures, f"duplicate export {name}")
            need(mode == "generic" or ("T" not in args.split() and result != "T"),
                 f"ordinary signature contains a type parameter: {row}")
            signatures[name] = (mode, args.split(), row)
        else:
            m = BODY.fullmatch(row)
            need(m is not None, f"unsupported output: {row}")
            name, index = m.groups()
            need(name not in templates, f"duplicate template {name}")
            templates[name] = (int(index), row)
    generic_names = {name for name, (mode, _, _) in signatures.items() if mode == "generic"}
    need(signatures and generic_names == templates.keys(), "incomplete export/template set")
    need(all(index < len(signatures[name][1]) for name, (index, _) in templates.items()),
         "template refers to a nonexistent parameter")
    interface = tuple(sorted(row for _, _, row in signatures.values()))
    bodies = tuple(sorted(row for _, row in templates.values()))

    def digest(domain, records):
        canonical = "\n".join((f"zincar-fingerprint-probe-v1 {domain} {target} checked", *records, ""))
        return hashlib.sha256(canonical.encode("ascii")).hexdigest()

    return digest("interface", interface), digest("template-bodies", bodies), interface


def main():
    target = TARGETS.get((platform.system(), platform.machine()))
    need(target is not None, "requires native Linux x86-64 or macOS arm64")
    driver = ROOT / "bin/zincar"
    baseline = (FIXTURE / "kernel.zcr").read_bytes()
    with tempfile.TemporaryDirectory(prefix="zincar-module-fingerprint-") as d:
        scratch = Path(d).resolve()
        probe = scratch / "probe"
        run([driver, "build", PROBE, "--raw", "--stack=compiler", "-o", probe], ROOT)
        original = stage(scratch / "baseline", baseline)
        run([driver, "check", "main.zcr", "--safe"], original)
        interface, templates, rows = hashes(probe, original, target)
        need(rows == EXPECTED, f"baseline export set differs: {rows!r}")
        print(f"interface {interface}\ntemplate bodies {templates}")
        for i, (label, old, new, interface_changed, templates_changed) in enumerate(CASES):
            case = stage(scratch / f"variant-{i}", change(baseline, old, new))
            run([driver, "check", "main.zcr", "--safe"], case)
            actual_i, actual_t, _ = hashes(probe, case, target)
            need(((actual_i != interface), (actual_t != templates)) ==
                 (interface_changed, templates_changed), f"{label}: wrong invalidation signal")
            print(f"{label:20s} interface={'changed' if interface_changed else 'same':7s}"
                  f"  template bodies={'changed' if templates_changed else 'same'}")
        relocated = stage(scratch / "different directory", b"// moved and reformatted\n" + baseline)
        os.utime(relocated / "kernel.zcr", (123456789, 123456789))
        need(hashes(probe, relocated, target) == (interface, templates, rows),
             "moving source, changing mtime or comments changed the fingerprints")

        # Fail closed, rather than emitting a misleading digest for unsupported forms.
        def rejected(label, data, diagnostic):
            case = stage(scratch / f"reject-{label}", data)
            result = run([probe, "probe-root.zcr"], case, wanted=2)
            need(diagnostic in result.stderr, f"wrong unsupported diagnostic for {label}")

        rejected("type", baseline + b"pub fn raw(input: *i64) i64 { return 1; }\n",
                 b"only explicit integer, bool or generic scalar signatures")
        rejected("export", baseline + b"pub const Flag = 1;\n",
                 b"only ordinary safe functions and simple templates")
        rejected("record", baseline + b"pub struct Layout { count: i64 }\n",
                 b"only ordinary safe functions and simple templates")
        rejected("template", change(baseline, b"T { return left; }",
                                     b"T { if (1) { return left; } return right; }"),
                 b"generic body must be a single return")
        dependency = stage(scratch / "reject-dependency",
                           change(baseline, b"module kernel;", b'module kernel;\nimport "dep.zcr";'))
        (dependency / "dep.zcr").write_bytes(b"module dep;\npub fn unused() i64 { return 1; }\n")
        result = run([probe, "probe-root.zcr"], dependency, wanted=2)
        need(b"no dependency closure" in result.stderr, "accepted an unmodeled dependency")
    print("PASS: compiler AST export set, edit matrix, relocatability, and unsupported forms")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        sys.exit(f"module fingerprint: {error}")
