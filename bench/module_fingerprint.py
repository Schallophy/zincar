#!/usr/bin/env python3
"""Observe function-interface and template-body fingerprints and record-layout fingerprints from Zincar's native AST."""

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
WRAPPER = b'use kernel\nfn main() i64 { return 0; }\n'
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


def module_files(cwd):
    found = []
    for path in sorted(Path(cwd).glob("*.zcr")):
        text = re.sub(rb"/\*.*?\*/", lambda m: b"\n" * m.group(0).count(b"\n"),
                      path.read_bytes(), flags=re.S)
        for line in text.splitlines():
            line = line.split(b"//", 1)[0].strip()
            if not line:
                continue
            if re.match(rb"(?:unsafe\s+)?module\s+[A-Za-z_][A-Za-z0-9_]*\s*;?$", line):
                found.append(path.resolve())
            break
    return found


def probe_modules(cwd):
    return ["--module-source=" + str(path) for path in module_files(cwd)]


def driver_modules(cwd):
    return [arg for path in module_files(cwd)
            for arg in ("--module-source", str(path))]


def hashes(probe, cwd, target):
    rows = run([probe, "probe-root.zcr", *probe_modules(cwd)], cwd).stdout.decode("ascii").splitlines()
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


RECORD_SCALAR = r"(?:[iu](?:8|16|32|64)|bool)"
FIELD = rf"{NAME}:{RECORD_SCALAR}@(0|[1-9][0-9]*)/[1248]"
RECORD_TYPE = rf"{QUALIFIED}\[(?:8|16|24|32)(?:,{FIELD})+\]"
CHAIN_TYPE = rf"(?:{RECORD_SCALAR}|{RECORD_TYPE})"
DEPENDENT = re.compile(rf"dependent ({QUALIFIED})(?: {CHAIN_TYPE})* -> {CHAIN_TYPE}")
CHAIN_ROOT = b'use bridge\nfn main() i64 { return bridge::exercise(); }\n'
CHAIN_BRIDGE = b"""module bridge;
use leaf
pub fn relay(value: leaf::Packet) leaf::Packet { return value; }
pub fn exercise() i64 {
    let sample = leaf::Packet { tag: 3, seq: 5, end: 7 };
    let output = self::relay(sample);
    if (output.tag == 3 && output.seq == 5 && output.end == 7) { return 0; }
    return 1;
}
"""
CHAIN_LEAF = b"""module leaf;
struct Hidden { field: u8 }
fn hidden() i64 { return 1; }
pub struct Packet { tag: u8, seq: u32, end: u16 }
pub struct Unused { value: u8 }
"""


def check_chain(probe, driver, scratch, target):
    def stage_chain(label, leaf=CHAIN_LEAF, bridge=CHAIN_BRIDGE, root=CHAIN_ROOT,
                    leaf_path="leaf.zcr"):
        dest = scratch / label
        dest.mkdir()
        (dest / "root.zcr").write_bytes(root)
        (dest / "bridge.zcr").write_bytes(bridge)
        (dest / leaf_path).write_bytes(leaf)
        return dest

    def observe(dest, layout):
        run([driver, "build", "root.zcr", "--safe", *driver_modules(dest),
             "-o", "exercise"], dest)
        run([dest / "exercise"], dest)
        rows = run([probe, "root.zcr", "--record-chain", *probe_modules(dest)],
                   dest).stdout.decode("ascii").splitlines()
        names = set()
        for row in rows:
            match = DEPENDENT.fullmatch(row)
            need(match is not None, f"unsupported dependent row: {row}")
            name = match.group(1)
            need(name not in names, f"duplicate dependent export {name}")
            names.add(name)
        records = tuple(sorted(rows))
        need(records == ("dependent mod.bridge.exercise -> i64",
                         f"dependent mod.bridge.relay {layout} -> {layout}"),
             f"{dest.name}: unexpected native record layout: {records!r}")
        raw = "\n".join((f"zincar-record-chain-probe-v1 dependent {target} checked", *records, ""))
        return hashlib.sha256(raw.encode("ascii")).hexdigest()

    baseline_layout = "mod.leaf.Packet[16,tag:u8@0/1,seq:u32@4/4,end:u16@8/2]"
    baseline = observe(stage_chain("record-baseline"), baseline_layout)
    print(f"dependent record interface {baseline}")
    edits = (
        ("record-private-body", b"return 1;", b"return 2;", baseline_layout),
        ("record-private-layout", b"field: u8", b"field: u64", baseline_layout),
        ("record-unused-export", b"value: u8", b"value: u64", baseline_layout),
        ("record-local-id-shift", b"struct Hidden", b"struct Earlier { x: u8 }\nstruct Hidden",
         baseline_layout),
        ("record-field-order", b"seq: u32, end: u16", b"end: u16, seq: u32",
         "mod.leaf.Packet[8,tag:u8@0/1,end:u16@2/2,seq:u32@4/4]"),
        ("record-field-width", b"tag: u8", b"tag: u16",
         "mod.leaf.Packet[16,tag:u16@0/2,seq:u32@4/4,end:u16@8/2]"),
        ("record-field-alignment", b"seq: u32", b"seq: u64",
         "mod.leaf.Packet[24,tag:u8@0/1,seq:u64@8/8,end:u16@16/2]"),
    )
    for label, old, new, expected in edits:
        bridge = CHAIN_BRIDGE
        if label == "record-field-order":
            bridge = change(bridge, b"seq: 5, end: 7", b"end: 7, seq: 5")
        result = observe(stage_chain(label, change(CHAIN_LEAF, old, new), bridge), expected)
        need((result == baseline) == (expected == baseline_layout), label)
        print(f"{label:25s} {'same' if result == baseline else 'changed'}")

    alternate = stage_chain("record-nominal", change(CHAIN_LEAF, b"module leaf;", b"module other;"),
                            CHAIN_BRIDGE.replace(b"use leaf", b"use other")
                            .replace(b"leaf::", b"other::"))
    need(observe(alternate, baseline_layout.replace("mod.leaf.", "mod.other.")) != baseline,
         "swapping nominal identity for an identical layout must change fingerprint")
    print("record-nominal            changed")

    moved = stage_chain("record relocation", b"// formatting only\n" + CHAIN_LEAF,
                        CHAIN_BRIDGE, leaf_path="renamed.zcr")
    for path in moved.glob("*.zcr"):
        os.utime(path, (123456789, 123456789))
    need(observe(moved, baseline_layout) == baseline, "path, mtime or comment affected record ABI")
    print("record-path-mtime         same")

    def reject(label, diagnostic, **kwargs):
        dest = stage_chain("reject-record-" + label, **kwargs)
        result = run([probe, "root.zcr", "--record-chain", *probe_modules(dest)], dest, wanted=2)
        need(diagnostic in result.stderr, f"wrong record-chain diagnostic: {result.stderr!r}")

    reject("extra-import", b"exactly root -> dependent -> leaf",
           root=b'use leaf\n' + CHAIN_ROOT)
    reject("pointer-field", b"record fields must be explicit",
           leaf=change(CHAIN_LEAF, b"tag: u8", b"tag: *u8"))
    nested = change(CHAIN_LEAF, b"struct Hidden", b"pub struct Hidden")
    reject("nested-field", b"record fields must be explicit",
           leaf=change(nested, b"tag: u8", b"tag: self::Hidden"))
    reject("slice-signature", b"dependent type must be a scalar or imported public record",
           bridge=CHAIN_BRIDGE + b"pub fn sample(s: readonly u8[]) i64 { return 0; }\n")
    reject("leaf-function", b"leaf exports must be scalar-field records",
           leaf=CHAIN_LEAF + b"pub fn sample() i64 { return 0; }\n")
    reject("bridge-local-record", b"dependent exports must be ordinary safe functions",
           bridge=CHAIN_BRIDGE + b"pub struct Local { x: u8 }\n")
    print("PASS: native record ABI, dependent edit matrix, and explicit unsupported forms")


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
        run([driver, "check", "main.zcr", "--safe", *driver_modules(original)], original)
        interface, templates, rows = hashes(probe, original, target)
        need(rows == EXPECTED, f"baseline export set differs: {rows!r}")
        print(f"interface {interface}\ntemplate bodies {templates}")
        for i, (label, old, new, interface_changed, templates_changed) in enumerate(CASES):
            case = stage(scratch / f"variant-{i}", change(baseline, old, new))
            run([driver, "check", "main.zcr", "--safe", *driver_modules(case)], case)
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
            result = run([probe, "probe-root.zcr", *probe_modules(case)], case, wanted=2)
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
                           change(baseline, b"module kernel;", b'module kernel;\nuse dep'))
        (dependency / "dep.zcr").write_bytes(b"module dep;\npub fn unused() i64 { return 1; }\n")
        result = run([probe, "probe-root.zcr", *probe_modules(dependency)], dependency, wanted=2)
        need(b"no dependency closure" in result.stderr, "accepted an unmodeled dependency")
        print("PASS: compiler AST export set, edit matrix, relocatability, and unsupported forms")
        check_chain(probe, driver, scratch, target)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        sys.exit(f"module fingerprint: {error}")
