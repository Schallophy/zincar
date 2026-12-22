"""Exercise checked-by-default selection through the installed public launcher."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def exercise(root, cli, work, env=None):
    windows = os.name == "nt"

    def relative(path):
        # Resolve existing directories: Windows may spell the same install
        # root differently in GetTempPath and the command's checkout path.
        return (path.parent.resolve(strict=True) / path.name).relative_to(root.resolve(strict=True))

    def arg(path):
        return relative(path).as_posix() if windows else path

    def invoke(verb, source, *options):
        source_env = dict(os.environ if env is None else env)
        source_env["ZINCAR_NO_NATIVE_DISPATCH"] = "1"
        return subprocess.run([*cli, verb, arg(source), *options], cwd=root, env=source_env,
                              capture_output=True, timeout=90)

    naked = work / "public-raw-load.zcr"
    scoped = work / "public-scoped-load.zcr"
    naked.write_text('fn main() i64 { return get8(ptr("A")) - 28; }\n', encoding="ascii")
    scoped.write_text('fn main() i64 { unsafe { return get8(ptr("A")) - 28; } }\n',
                      encoding="ascii")
    image = work / ("public-checked.exe" if windows else "public-checked")
    output = ("-o", arg(image))
    stamp = image.with_name(image.name + (".zincar-cache" if windows else ".mkexe"))

    def no_temps(phase):
        leftovers = sorted(p.name for p in work.iterdir()
                           if p.name.startswith("-") or ".mkexe." in p.name
                           or ".new." in p.name or p.name.endswith(".receipt")
                           or p.name.endswith(".stamp"))
        assert not leftovers, (phase, leftovers)

    def snapshot():
        return tuple((p.read_bytes(), p.stat().st_mtime_ns) for p in (image, stamp))

    raw = invoke("build", naked, *output, "--raw")
    assert raw.returncode == 0 and not raw.stderr, raw
    no_temps("raw build")
    before = snapshot()
    if windows:
        # Keep the input and first -o in slash spelling. Paths contain
        # spaces; a repeated build using cmd's native output spelling must
        # hit the same executable and cache sidecar.
        assert " " in str(relative(image))
        native_spelling = invoke("build", naked, "-o", str(relative(image)), "--raw")
        assert native_spelling.returncode == 0 and not native_spelling.stderr, native_spelling
        assert b"is up to date" in native_spelling.stdout, native_spelling
        assert snapshot() == before
        no_temps("native spelling")
    for mode in ((), ("--safe",)):
        checked = invoke("build", naked, *output, *mode)
        assert checked.returncode == 1 and b"requires an unsafe context" in checked.stderr, checked
        assert snapshot() == before
        no_temps("failed checked build")
    for mode in ((), ("--safe",), ("--raw",)):
        built = invoke("build", scoped, *output, *mode)
        assert built.returncode == 0 and not built.stderr, built
        no_temps("scoped build")
        script = subprocess.run([image], cwd=work, env=env, capture_output=True, timeout=10)
        assert (script.returncode, script.stdout, script.stderr) == (37, b"", b""), script
        if not mode:
            keyed = snapshot()
        elif mode == ("--safe",):
            assert snapshot() == keyed  # default and explicit checked share a receipt
    if not windows:
        stdout = invoke("build", scoped, "-o", "-", "--raw")
        assert stdout.returncode == 0 and not stdout.stderr and stdout.stdout == image.read_bytes(), stdout
        assert not (work / "-").exists() and not (work / "-.mkexe").exists()
        no_temps("stdout build")

    if not windows:
        assert invoke("check", naked, "--raw").returncode == 0
        for mode in ((), ("--safe",)):
            checked = invoke("check", naked, *mode)
            assert checked.returncode == 1 and b"requires an unsafe context" in checked.stderr, checked
            assert invoke("check", scoped, *mode).returncode == 0

    naked.write_text('export "C" fn value() i64 { return get8(ptr("A")); }\n', encoding="ascii")
    scoped.write_text('export "C" fn value() i64 { unsafe { return get8(ptr("A")); } }\n',
                      encoding="ascii")
    raw = invoke("emit-c-abi", naked, "--raw")
    assert raw.returncode == 0 and raw.stdout and not raw.stderr, raw
    no_temps("emit-c-abi")
    assembly = []
    for mode in ((), ("--safe",)):
        checked = invoke("emit-c-abi", naked, *mode)
        assert checked.returncode == 1 and not checked.stdout, checked
        assert b"requires an unsafe context" in checked.stderr, checked
        emitted = invoke("emit-c-abi", scoped, *mode)
        assert emitted.returncode == 0 and emitted.stdout and not emitted.stderr, emitted
        assembly.append(emitted.stdout)
    assert assembly[0] == assembly[1]
    no_temps("emit-c-abi modes")
    print("PUBLIC CHECKED PASS: build/cache, hosted emission" + ("" if windows else ", check") + ", stdout and temp-free builds")


if __name__ == "__main__":
    if os.name == "nt":
        raise SystemExit("Run via tests/windows_install.py to use the installed launcher.")
    with TemporaryDirectory(prefix="public default checked ") as directory:
        exercise(ROOT, [ROOT / "bin/zincar"], Path(directory))
