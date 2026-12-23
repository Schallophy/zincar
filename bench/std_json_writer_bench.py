#!/usr/bin/env python3
r"""Paired benchmark: original #83 Writer vs migrated safe std:json Writer.

Same host, same inputs, same native --opt build. Workloads:
  small-object          Synthetic object (construct API pure write; parse+write_value)
  zjq-big            experiments/real-project/corpus/valid/big.json
  reescape-strings   array of 1,800 escaped strings (from std_json_bench.py)

Reports pure write and parse+write us/doc, peak RSS (wait4/getrusage) and
allocation (0 B: writer state and buffers are caller/stack owned). Verifies
that the emitted bytes are identical for every workload.
"""
import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
REF = ROOT / "tests/fixtures/json_writer_ref.zcr"
PAIRS = 7

SMALL_DOC = {
    "id": "item-1234567890abcdef",
    "name": "Example \u540d\u79f0",
    "addedAt": "2000-01-01T07:39:56.000001+00:00",
    "modifiedAt": "2000-01-01T08:00:00.000002+00:00",
    "category": 17,
    "registeredAt": "2000-01-01T07:39:56.000001+00:00",
}
WORKLOADS = {
    "small-object": {"iters": 50000, "pure": 2, "parsewrite": 1},
    "zjq-big": {"iters": 30, "pure": 0, "parsewrite": 1},
    "reescape-strings": {"iters": 30, "pure": 0, "parsewrite": 1},
}


def reescape_input():
    logical = [
        'line-%d: quote" slash\\ tab\t nl\n ff\f cr\r ctrl\x01 \u4e2d \U0001f600' % i
        for i in range(1800)
    ]
    parts = [json.dumps(s, ensure_ascii=(i % 2 == 0)) for i, s in enumerate(logical)]
    return ("[" + ",".join(parts) + "]").encode("utf-8")


def write_inputs(work):
    paths = {}
    p = work / "small-object.json"
    p.write_bytes(json.dumps(SMALL_DOC, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    paths["small-object"] = p
    paths["zjq-big"] = ROOT / "experiments/real-project/corpus/valid/big.json"
    p = work / "reescape-strings.json"
    p.write_bytes(reescape_input())
    paths["reescape-strings"] = p
    for path in paths.values():
        json.loads(path.read_bytes())
    return paths


def gen_program(variant):
    old = variant == "old"
    mod = "jsonref" if old else "json"
    L = []
    L.append('use jsonref' if old else 'use std.json')
    L.append('use std.time')
    L.append('include "../../lib/readfile.zcr";')
    L.append('const IN_CAP = 262144;')
    L.append('const OUT_CAP = 524288;')
    L.append(r'''
fn arg_u64(sp: i64, idx: i64) i64 {
    var v = 0;
    unsafe {
        let p = zcr_argv(sp, idx);
        if (p == 0) { return 0 - 1; }
        var i = 0;
        while (get8(p + i) != 0) {
            let c = get8(p + i);
            if (c < 48 || c > 57) { return 0 - 1; }
            v = v * 10 + (c - 48);
            i = i + 1;
        }
    }
    return v;
}

fn emit(name: str, value: i64) {
    unsafe {
        zcr_print(name);
        zcr_print(" ");
        zcr_putn(value);
        zcr_print("\n");
    }
}
''')
    if old:
        L.append(r'''
fn bench_write(root: jsonref::Value, input: readonly u8[], out: u8[], iters: i64) i64 {
    var w_raw: [jsonref::WRITER_BYTES]u8 = [];
    let w = w_raw[0..len(w_raw)];
    var total = 0;
    var i = 0;
    while (i < iters) {
        if (jsonref::writer_init_buffer(w, out, 0) != 0) { return 0 - 1; }
        if (jsonref::write_value(w, input, root) != 0) { return 0 - 2; }
        if (jsonref::writer_finish(w) != 0) { return 0 - 3; }
        total = jsonref::writer_used(w);
        i = i + 1;
    }
    return total;
}

fn bench_parsewrite(input: readonly u8[], out: u8[], iters: i64) i64 {
    var w_raw: [jsonref::WRITER_BYTES]u8 = [];
    let w = w_raw[0..len(w_raw)];
    var total = 0;
    var i = 0;
    while (i < iters) {
        let root = jsonref::parse(input);
        if (root.kind == jsonref::TYPE_ERROR) { return 0 - 4; }
        if (jsonref::writer_init_buffer(w, out, 0) != 0) { return 0 - 1; }
        if (jsonref::write_value(w, input, root) != 0) { return 0 - 2; }
        if (jsonref::writer_finish(w) != 0) { return 0 - 3; }
        total = jsonref::writer_used(w);
        i = i + 1;
    }
    return total;
}

fn construct_doc(out: u8[]) i64 {
    var w_raw: [jsonref::WRITER_BYTES]u8 = [];
    let w = w_raw[0..len(w_raw)];
    if (jsonref::writer_init_buffer(w, out, 0) != 0) { return 0 - 1; }
    if (jsonref::writer_begin_object(w) != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "id") != 0) { return 0 - 2; }
    if (jsonref::writer_string(w, "item-1234567890abcdef") != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "name") != 0) { return 0 - 2; }
    if (jsonref::writer_string(w, "Example \xe5\x90\x8d\xe7\xa7\xb0") != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "addedAt") != 0) { return 0 - 2; }
    if (jsonref::writer_string(w, "2000-01-01T07:39:56.000001+00:00") != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "modifiedAt") != 0) { return 0 - 2; }
    if (jsonref::writer_string(w, "2000-01-01T08:00:00.000002+00:00") != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "category") != 0) { return 0 - 2; }
    if (jsonref::writer_i64(w, 17) != 0) { return 0 - 2; }
    if (jsonref::writer_key(w, "registeredAt") != 0) { return 0 - 2; }
    if (jsonref::writer_string(w, "2000-01-01T07:39:56.000001+00:00") != 0) { return 0 - 2; }
    if (jsonref::writer_end_object(w) != 0) { return 0 - 2; }
    if (jsonref::writer_finish(w) != 0) { return 0 - 3; }
    return jsonref::writer_used(w);
}

fn bench_construct(out: u8[], iters: i64) i64 {
    var total = 0;
    var i = 0;
    while (i < iters) {
        total = construct_doc(out);
        if (total < 0) { return total; }
        i = i + 1;
    }
    return total;
}
''')
    else:
        L.append(r'''
fn bench_write(root: json::Value, input: readonly u8[], out: u8[], iters: i64) i64 {
    var seen_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    let seen = seen_b[0..len(seen_b)];
    let kind = kind_b[0..len(kind_b)];
    let want = want_b[0..len(want_b)];
    var ws = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    var total = 0;
    var i = 0;
    while (i < iters) {
        if (json::writer_init_buffer(mut ws, seen, kind, want, out, 0) != 0) { return 0 - 1; }
        if (json::write_value(mut ws, seen, kind, want, out, -1, input, root) != 0) { return 0 - 2; }
        if (json::writer_finish(mut ws, out, -1) != 0) { return 0 - 3; }
        total = json::writer_used(mut ws);
        i = i + 1;
    }
    return total;
}

fn bench_parsewrite(input: readonly u8[], out: u8[], iters: i64) i64 {
    var seen_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    let seen = seen_b[0..len(seen_b)];
    let kind = kind_b[0..len(kind_b)];
    let want = want_b[0..len(want_b)];
    var ws = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    var total = 0;
    var i = 0;
    while (i < iters) {
        let root = json::parse(input);
        if (root.kind == json::TYPE_ERROR) { return 0 - 4; }
        if (json::writer_init_buffer(mut ws, seen, kind, want, out, 0) != 0) { return 0 - 1; }
        if (json::write_value(mut ws, seen, kind, want, out, -1, input, root) != 0) { return 0 - 2; }
        if (json::writer_finish(mut ws, out, -1) != 0) { return 0 - 3; }
        total = json::writer_used(mut ws);
        i = i + 1;
    }
    return total;
}

fn construct_doc(out: u8[]) i64 {
    var seen_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    let seen = seen_b[0..len(seen_b)];
    let kind = kind_b[0..len(kind_b)];
    let want = want_b[0..len(want_b)];
    var ws = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    if (json::writer_init_buffer(mut ws, seen, kind, want, out, 0) != 0) { return 0 - 1; }
    if (json::writer_begin_object(mut ws, seen, kind, want, out, -1) != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "id") != 0) { return 0 - 2; }
    if (json::writer_string(mut ws, seen, kind, want, out, -1, "item-1234567890abcdef") != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "name") != 0) { return 0 - 2; }
    if (json::writer_string(mut ws, seen, kind, want, out, -1, "Example \xe5\x90\x8d\xe7\xa7\xb0") != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "addedAt") != 0) { return 0 - 2; }
    if (json::writer_string(mut ws, seen, kind, want, out, -1, "2000-01-01T07:39:56.000001+00:00") != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "modifiedAt") != 0) { return 0 - 2; }
    if (json::writer_string(mut ws, seen, kind, want, out, -1, "2000-01-01T08:00:00.000002+00:00") != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "category") != 0) { return 0 - 2; }
    if (json::writer_i64(mut ws, seen, kind, want, out, -1, 17) != 0) { return 0 - 2; }
    if (json::writer_key(mut ws, seen, kind, want, out, -1, "registeredAt") != 0) { return 0 - 2; }
    if (json::writer_string(mut ws, seen, kind, want, out, -1, "2000-01-01T07:39:56.000001+00:00") != 0) { return 0 - 2; }
    if (json::writer_end_object(mut ws, seen, kind, want, out, -1) != 0) { return 0 - 2; }
    if (json::writer_finish(mut ws, out, -1) != 0) { return 0 - 3; }
    return json::writer_used(mut ws);
}

fn bench_construct(out: u8[], iters: i64) i64 {
    var total = 0;
    var i = 0;
    while (i < iters) {
        total = construct_doc(out);
        if (total < 0) { return total; }
        i = i + 1;
    }
    return total;
}
''')
    L.append(r'''
fn main(h, sp) i64 {
    var file: str = 0;
    unsafe { file = zcr_argv(sp, 1); }
    let iters = arg_u64(sp, 2);
    let mode = arg_u64(sp, 3);
    if (file == 0 || iters <= 0) { return 2; }
    var inbuf: [IN_CAP]u8 = [];
    let src_mut = inbuf[0..len(inbuf)];
    let n = fl_get(file, src_mut);
    if (n <= 0) { return 3; }
    let input: readonly u8[] = inbuf[0..n];
    var outbuf: [OUT_CAP]u8 = [];
    let out = outbuf[0..len(outbuf)];
    if (mode == 4) {
        let used = construct_doc(out);
        if (used <= 0) { return 4; }
        write_view(1, out[0..used]);
        return 0;
    }
    if (mode == 2) {
        let t0 = time::monotonic_ns();
        let used = bench_construct(out, iters);
        let t1 = time::monotonic_ns();
        if (used <= 0) { return 6; }
        emit("ns", t1 - t0);
        emit("iterations", iters);
        emit("bytes_out", used);
        return 0;
    }
    let root = MOD::parse(input);
    if (root.kind == MOD::TYPE_ERROR) { return 5; }
    if (mode == 3) {
        let used = bench_write(root, input, out, 1);
        if (used <= 0) { return 6; }
        write_view(1, out[0..used]);
        return 0;
    }
    let t0 = time::monotonic_ns();
    var used = 0;
    if (mode == 0) { used = bench_write(root, input, out, iters); }
    else { used = bench_parsewrite(input, out, iters); }
    let t1 = time::monotonic_ns();
    if (used <= 0) { return 7; }
    emit("ns", t1 - t0);
    emit("iterations", iters);
    emit("bytes_out", used);
    return 0;
}
'''.replace('MOD', mod))
    return '\n'.join(L)


def build(work, variant):
    if variant == "old":
        shutil.copyfile(REF, work / "jsonref.zcr")
    src = gen_program(variant)
    (work / ("bench_" + variant + ".zcr")).write_text(src, encoding="utf-8")
    exe = work / ("bench_" + variant)
    module_flags = ["--module-source", str(work / "jsonref.zcr")] if variant == "old" else []
    p = subprocess.run([str(CLI), "build", str(work / ("bench_" + variant + ".zcr")),
                        "--opt", *module_flags, "-o", str(exe)], cwd=ROOT,
                       capture_output=True, timeout=180)
    if p.returncode:
        raise RuntimeError((variant, p.stderr.decode("utf-8", "replace")[:4000]))
    return exe


def run_emit(exe, path, mode):
    p = subprocess.run([str(exe), str(path), "1", str(mode)], capture_output=True, timeout=60)
    if p.returncode:
        raise RuntimeError((exe, p.returncode, p.stderr[:500]))
    return p.stdout


def timed(exe, path, iters, mode):
    p = subprocess.Popen([str(exe), str(path), str(iters), str(mode)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    out, err = p.communicate(timeout=120)
    if p.returncode:
        raise RuntimeError((exe, p.returncode, err[:500]))
    vals = {}
    for line in out.decode().splitlines():
        k, v = line.split()
        vals[k] = int(v)
    return vals


def rss_and_time(exe, path, iters, mode):
    # Run into a temporary output file so wait4 can report peak RSS.
    with tempfile.TemporaryFile() as f:
        pid = os.fork()
        if pid == 0:
            try:
                os.dup2(f.fileno(), 1)
                os.dup2(f.fileno(), 2)
                os.execv(str(exe), [str(exe), str(path), str(iters), str(mode)])
            finally:
                os._exit(127)
        _, status, usage = os.wait4(pid, 0)
        if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
            raise RuntimeError((exe, status))
        rss = usage.ru_maxrss / 1024.0 if sys.platform == "darwin" else float(usage.ru_maxrss)
        f.seek(0)
        data = f.read().decode()
    vals = {}
    for line in data.splitlines():
        k, v = line.split()
        vals[k] = int(v)
    return vals, rss


def main():
    if sys.platform == "win32":
        raise SystemExit("benchmark requires a POSIX host (fork/wait4)")
    build_dir = ROOT / ".build"
    build_dir.mkdir(exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="writer-bench-", dir=str(build_dir)))
    try:
        paths = write_inputs(work)
        exes = {v: build(work, v) for v in ("old", "new")}
        outputs = {}
        for name in WORKLOADS:
            outputs[name] = {}
            for v in ("old", "new"):
                mode = WORKLOADS[name]["pure"]
                emit_mode = 4 if mode == 2 else 3
                payload = run_emit(exes[v], paths[name], emit_mode)
                outputs[name][v] = payload
                # Also verify parse+write_value output matches construct output.
                payload2 = run_emit(exes[v], paths[name], 3)
                if payload2 != payload:
                    raise AssertionError((name, v, "write paths differ"))
            if outputs[name]["old"] != outputs[name]["new"]:
                raise AssertionError((name, "old/new output differs",
                                      len(outputs[name]["old"]), len(outputs[name]["new"])))
            if name == "small-object":
                if outputs[name]["new"] != paths[name].read_bytes():
                    raise AssertionError("small-object construct output differs from input")
            print("output %-17s %7d bytes identical" % (name, len(outputs[name]["new"])), flush=True)

        rows = {}
        for name in WORKLOADS:
            iters = WORKLOADS[name]["iters"]
            for mode_name in ("pure", "parsewrite"):
                mode = WORKLOADS[name][mode_name]
                for v in ("old", "new"):
                    # warm
                    timed(exes[v], paths[name], 2, mode)
                samples = {v: [] for v in ("old", "new")}
                rss = {v: 0.0 for v in ("old", "new")}
                for pair in range(PAIRS):
                    order = ("old", "new") if pair % 2 == 0 else ("new", "old")
                    for v in order:
                        vals = timed(exes[v], paths[name], iters, mode)
                        samples[v].append(vals["ns"] / 1000.0 / iters)
                for v in ("old", "new"):
                    _, rss[v] = rss_and_time(exes[v], paths[name], iters, mode)
                for v in ("old", "new"):
                    rows[(name, mode_name, v)] = (statistics.median(samples[v]), rss[v])
                print("measured %s %s" % (name, mode_name), flush=True)

        print()
        print("Host: %s %s, Python %s, native --opt, paired median of %d runs." % (
            sys.platform, os.uname().machine, sys.version.split()[0], PAIRS))
        print()
        print("| workload | implementation | mode | us/doc | peak RSS KiB | alloc B |")
        print("|---|---|---|---:|---:|---:|")
        for name in WORKLOADS:
            for mode_name in ("pure", "parsewrite"):
                for v, label in (("old", "#83 original"), ("new", "safe Writer")):
                    us, rss = rows[(name, mode_name, v)]
                    print("| %s | %s | %s | %.3f | %.0f | 0 |" % (name, label, mode_name, us, rss))
        print()
        for name in WORKLOADS:
            for mode_name in ("pure", "parsewrite"):
                old_us, _ = rows[(name, mode_name, "old")]
                new_us, _ = rows[(name, mode_name, "new")]
                print("%s %s ratio new/old = %.3fx" % (name, mode_name, new_us / old_us))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
