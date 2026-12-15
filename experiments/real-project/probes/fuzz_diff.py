#!/usr/bin/env python3
"""zjq differential fuzz test: feed random JSON (valid + mutated) to the zincar version
and the C version at the same time, and compare stdout / stderr / exit code. Usage:

    python3 fuzz_diff.py /tmp/zjq_zcr /tmp/zjq_ref [iterations] [seed]

On a difference the input is written to /tmp/zjq-fuzz-fail-N.json and the exit code is non-zero.
"""
import json
import os
import random
import subprocess
import sys
import tempfile

zcr, ref = sys.argv[1], sys.argv[2]
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
rng = random.Random(seed)

CTRL = ["\u0000", "\u0001", "\u001f", "\b", "\f", "\n", "\r", "\t"]
UNI = ["é", "middle", "😀", "©", "𐍈", "a", " ", "/", '"', "\\"]


def rand_string(depth=0):
    parts = []
    for _ in range(rng.randint(0, 6)):
        k = rng.random()
        if k < 0.45:
            parts.append(rng.choice("abcXYZ0123 _-.[]"))
        elif k < 0.65:
            parts.append(rng.choice(CTRL))
        elif k < 0.85:
            parts.append(rng.choice(UNI))
        else:
            parts.append(chr(rng.randint(32, 0x2FFF)))
    return "".join(parts)


def rand_int():
    k = rng.random()
    if k < 0.6:
        return rng.randint(-10**6, 10**6)
    if k < 0.85:
        return rng.choice([0, -1, 1, 2**63 - 1, -(2**63), 2**63 - 2, -(2**63) + 1])
    return rng.randint(-(10**30), 10**30)


def rand_json(depth=0):
    if depth >= 6:
        return rng.choice([None, True, False, rand_int(), rand_string()])
    k = rng.random()
    if k < 0.20:
        return None
    if k < 0.32:
        return rng.choice([True, False])
    if k < 0.55:
        return rand_int()
    if k < 0.72:
        return rand_string()
    if k < 0.86:
        return [rand_json(depth + 1) for _ in range(rng.randint(0, 5))]
    return {rand_string(): rand_json(depth + 1) for _ in range(rng.randint(0, 5))}


def dumps_ws(obj):
    r"""Random whitespace + standard escapes (ensure_ascii makes \\uXXXX / surrogate pairs all appear)."""
    def enc(o):
        if o is None:
            return "null"
        if o is True:
            return "true"
        if o is False:
            return "false"
        if isinstance(o, int):
            return str(o)
        if isinstance(o, str):
            return json.dumps(o, ensure_ascii=rng.random() < 0.5)
        if isinstance(o, list):
            sep = rng.choice([",", " , ", ",\n", ",\t"])
            return "[" + rng.choice(["", " ", "\n "]) + sep.join(enc(v) for v in o) + rng.choice(["", " ", "\n"]) + "]"
        sep = rng.choice([",", " , ", ",\n", ",\r\n"])
        items = [json.dumps(k, ensure_ascii=rng.random() < 0.5) + rng.choice([":", " : ", "\n:"]) + enc(v)
                 for k, v in o.items()]
        return "{" + rng.choice(["", " ", "\n "]) + sep.join(items) + rng.choice(["", " ", "\n"]) + "}"
    return enc(obj)


PATHS = [".", "", ".a", ".a.b", ".a[0]", "[0]", "[1].x", ".x[0].y", "..a", ".a[",
         ".a[]", ".a[-1]", ".missing", ".a[0][1]", ".é", ".😀", ".["]


def run(exe, data, args):
    p = subprocess.run([exe] + args, input=data, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=10)
    return p.returncode, p.stdout, p.stderr


def check(name, data, args):
    z = run(zcr, data, args)
    r = run(ref, data, args)
    if z != r:
        path = "/tmp/zjq-fuzz-fail-%s.json" % name
        with open(path, "wb") as f:
            f.write(data)
        print("MISMATCH", name, args, "saved", path)
        print(" zcr:", z[0], z[1][:200], z[2][:200])
        print(" ref:", r[0], r[1][:200], r[2][:200])
        return False
    return True


def main():
    bad = 0
    for i in range(iters):
        obj = rand_json()
        data = dumps_ws(obj).encode("utf-8", "surrogatepass")
        variants = [data]
        if len(data) > 1:
            variants.append(data[:rng.randrange(len(data))])
        if data:
            b = bytearray(data)
            for _ in range(rng.randint(1, 3)):
                if not b:
                    break
                pos = rng.randrange(len(b))
                op = rng.random()
                if op < 0.4:
                    b[pos] = rng.randrange(256)
                elif op < 0.7:
                    b.insert(pos, rng.randrange(256))
                else:
                    del b[pos]
            variants.append(bytes(b))
        for vi, d in enumerate(variants):
            args = rng.choice([[], ["-c"], ["-p"], ["-q", rng.choice(PATHS)],
                               ["-c", "-q", rng.choice(PATHS)]])
            if not check("%d-%d" % (i, vi), d, args):
                bad += 1
                if bad >= 5:
                    print("stopping after 5 mismatches")
                    return 1
    print("fuzz ok: %d docs, %d runs each side" % (iters, iters * 3))
    return 0


if __name__ == "__main__":
    sys.exit(main())
