#!/usr/bin/env python3
"""Use the Python standard-library json as an independent oracle to check zjq's valid-corpus output.

    python3 oracle_check.py /tmp/zjq

Feed both the default and the -c output of corpus/valid/*.json to json.loads:
the exit code must be 0, and the parsed object must be semantically equal to the original file.
This cannot prove the byte format (that is run_compare.zcr's job), but it does prove the two C/zincar
versions are not "consistently wrong".
"""
import glob
import json
import subprocess
import sys

exe = sys.argv[1]
bad = []
ok = 0
for f in sorted(glob.glob("corpus/valid/*.json")):
    with open(f, "rb") as fh:
        raw = fh.read()
    want = json.loads(raw)
    for flags in ([], ["-c"]):
        p = subprocess.run([exe] + flags + [f], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        if p.returncode != 0:
            bad.append("%s %s: exit %d: %s" % (f, flags, p.returncode, p.stderr))
            continue
        try:
            got = json.loads(p.stdout)
        except Exception as e:
            bad.append("%s %s: output not JSON: %r" % (f, flags, e))
            continue
        if got != want:
            bad.append("%s %s: semantic mismatch" % (f, flags))
        else:
            ok += 1

print("oracle: %d checks passed, %d failed" % (ok, len(bad)))
for b in bad:
    print("  " + b)
sys.exit(1 if bad else 0)
