#!/usr/bin/env python3
"""Run the local prototype against real native Zincar and pair stage timings."""
import json
from pathlib import Path
import runpy
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter


API = runpy.run_path(str(Path(__file__).with_name("module_capsules.py")))
ROOT = API["ROOT"]
ENGINE = API["Engine"]
BASE = ("leaf", "bridge", "top")


def stages(result, built=(), reused=()):
    assert result["built"] == list(built), result
    assert result["reused"] == list(reused), result


def native_main(dst, label, expected):
    driver = dst / "program.zcr"
    driver.write_text('import "top.zcr";\nfn main() i64 { return top::result(); }\n',
                      encoding="ascii")
    binary = dst / label
    API["run"]([API["DRIVER"], "build", driver, "--safe", "-o", binary], ROOT)
    result = subprocess.run([binary], cwd=dst, capture_output=True, timeout=5)
    assert result.returncode == expected and not result.stdout and not result.stderr, result


def main(work):
    probe = work / "probe"
    compiler, target = API["build_probe"](probe)
    modules = work / "modules"
    shutil.copytree(ROOT / "bench/fixtures/module-capsules", modules)
    leaf = modules / "leaf.zcr"
    original = leaf.read_text(encoding="ascii")
    changed = original.replace("return 10;", "return 11;")
    changed_abi = changed.replace("marker() i64", "marker() i32")
    engine = ENGINE(work / "cache", probe, compiler, target)

    def write(content):
        leaf.write_text(content, encoding="ascii")

    def check(e=engine):
        return e.inspect(modules, "top")

    first = check()
    stages(first, built=BASE)
    stages(check(), reused=BASE)
    native_main(modules, "initial", 42)
    write(changed)
    private = check()
    stages(private, built=("leaf",), reused=("bridge", "top"))
    assert first["interfaces"] == private["interfaces"]
    native_main(modules, "after-private-edit", 43)

    write(changed_abi)
    public = check()
    stages(public, built=BASE)
    assert public["interfaces"]["leaf"] != private["interfaces"]["leaf"]
    assert public["interfaces"]["bridge"] == private["interfaces"]["bridge"]
    assert public["interfaces"]["top"] == private["interfaces"]["top"]
    groups = {}
    for path in engine.cache.glob("*.json"):
        doc = json.loads(path.read_bytes())
        groups.setdefault(doc["key"]["name"], []).append((path, doc))
    assert sorted(len(v) for v in groups.values()) == [2, 2, 3], groups
    tops = [v["key"] for _, v in groups["top"]]
    assert all(k["imports"] == ["bridge"] for k in tops)
    assert {k["dependency_interfaces"]["leaf"] for k in tops} == {
        private["interfaces"]["leaf"], public["interfaces"]["leaf"]}
    assert all(k["dependency_interfaces"]["bridge"] == public["interfaces"]["bridge"] for k in tops)

    # A used-symbol break must not publish bridge or top receipts.
    write(changed_abi.replace("fn base()", "fn renamed()"))
    before = set(engine.cache.glob("*.json"))
    try:
        check()
    except ValueError as e:
        assert "native command failed" in str(e) and "bridge.zcr:" in str(e) and "unknown module symbol" in str(e), e
    else:
        raise AssertionError("used export removal was accepted")
    after = set(engine.cache.glob("*.json")) - before
    assert len(after) == 1 and json.loads(after.pop().read_bytes())["key"]["name"] == "leaf"

    # A malformed receipt is rejected, not a cache hit or silent fallback.
    write(changed_abi)
    top_receipt = next(path for path, doc in groups["top"]
                       if doc["key"]["dependency_interfaces"]["leaf"] == public["interfaces"]["leaf"])
    good = top_receipt.read_bytes()
    top_receipt.write_bytes(good.replace(b'"receipt":"', b'"receipt":"X', 1))
    try:
        check()
    except ValueError as e:
        assert "invalid capsule digest" in str(e), e
    else:
        raise AssertionError("corrupt receipt was reused")
    top_receipt.write_bytes(good)
    stages(check(), reused=BASE)

    # Both sides check the same edited sources. Alternate execution order;
    # cache/probe/tool preparation and initial baseline check are outside timing.
    timings = {"empty receipt cache": [], "after private edit": []}
    for i in range(9):
        warm = ENGINE(work / f"warm-{i}", probe, compiler, target)
        cold = ENGINE(work / f"cold-{i}", probe, compiler, target)
        write(original)
        stages(check(warm), built=BASE)
        write(changed)
        cases = [("empty receipt cache", cold), ("after private edit", warm)]
        for label, candidate in cases[::(-1 if i % 2 else 1)]:
            start = perf_counter()
            result = check(candidate)
            timings[label].append(1000 * (perf_counter() - start))
            if candidate is cold:
                stages(result, built=BASE)
            else:
                stages(result, built=("leaf",), reused=("bridge", "top"))
    print("PASS: native 42 -> 43; private reuse; transitive ABI invalidation; failed resolution; corruption")
    for label, values in timings.items():
        print(f"{label}: {median(values):.2f} ms median ({min(values):.2f}–{max(values):.2f}, n=9)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zincar-capsule-test-") as base:
        main(Path(base))
