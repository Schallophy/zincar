"""Raw numeric handle close/replace authority in checked compilation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def exercise(compiler, root, target=None, *, env=None):
    options = ["--stdlib-root=" + (root / "lib").as_posix()]
    if target:
        options.append("--target=" + target)
    with TemporaryDirectory(prefix="zincar-raw-handle-", dir=root) as tmp:
        source = Path(tmp) / "program.zcr"
        for prefix, call in (
            ("", "sys_close(-1)"),
            ("", "sys_dup2(0, 1)"),
            ("", "sys_create_exclusive(0, 384)"),
            ('import "std:io";', "io::close(-1)"),
            ('import "std:io";', "io::close_raw(-1)"),
            ('import "std:lock";', "lock::close(-1)"),
            ('import "std:lock";', "lock::close_raw(-1)"),
        ):
            def check(body, *flags):
                source.write_text(f"{prefix}\nfn main() i64 {{ {body} }}\n", encoding="ascii")
                return subprocess.run([compiler, source.relative_to(root).as_posix(), "--emit=ir", *options, *flags],
                                      cwd=root, env=env, capture_output=True, timeout=60)
            denied = check(f"return {call};", "--safe")
            assert denied.returncode and b"requires an unsafe context" in denied.stderr, denied
            allowed = check(f"unsafe {{ return {call}; }} return 42;", "--safe")
            assert allowed.returncode == 0, allowed
        prefix = 'include "../lib/dir.zcr";'
        for call in ("dr_next", "dr_close", "dr_close_raw", "dr_type"):
            body = f"var state:[48]u8=[]; return {call}(view_mut(state));"
            denied = check(body, "--safe")
            assert denied.returncode and b"requires an unsafe context" in denied.stderr, denied
        prefix, call = "", "sys_close(-1)"
        legacy = check("return sys_close(-1);")
        assert legacy.returncode == 0, legacy
        prefix = 'import "std:io";'
        normal = check("io::write_line(io::STDOUT, \"ordinary\"); return 42;", "--safe")
        assert normal.returncode == 0, normal


if __name__ == "__main__":
    subprocess.run([ROOT / "bin/zincar", "rebootstrap"], cwd=ROOT, check=True)
    exercise(ROOT / ".build/test/zincar1", ROOT)
    print("Checked raw handle authority and legacy compatibility PASS")
