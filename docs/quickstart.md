# Your first Zincar program

Start in the root of a source checkout. You need Git and Python 3.9 or later.
Installation here is local to this checkout: it writes tools under `.build/`
and does not install a system command, change your PATH, or require pip.

```text
git clone https://github.com/Schallophy/zincar.git
cd zincar
git rev-parse HEAD
```

Keep the printed commit ID if you want someone else to reproduce your build.
Create `first.zcr` in this directory with the following contents:

```text
fn main() i64 {
    return 42;
}
```

This program prints nothing. Its exit status is 42, deliberately, to show
that the resulting native executable actually ran.

### Linux x86-64 and macOS

Run these commands from a POSIX shell:

```sh
python3 tools/bootstrap.py --install
./bin/zincar build first.zcr -o first
./first; echo "$?"
```

For programs that should report success, return `0` instead. To build and run
in one command, use `./bin/zincar run first.zcr`. To display usage, use
`./bin/zincar --help` (the usage command currently exits with status 2).

### Windows x64

Run these commands from PowerShell, from the checkout root:

```powershell
python tools/bootstrap.py --install
.\bin\zincar.cmd build first.zcr -o first.exe
.\first.exe
$LASTEXITCODE
```

Use `python --version` to check the interpreter. If you use the Python launcher
instead, use `py -3` in place of `python`. The Windows driver supports
`build` and `stack-report`; run the generated executable directly.

## Read a compiler diagnostic

From the checkout root, save each example as its indicated file and try to
build it with the same command as above, substituting its filename.
Errors point to `file:line:column`; the command returns a nonzero status.

In `undefined.zcr`:

```text
fn main() i64 { return missing; }
```

The compiler reports `undefined.zcr:1:24: semantic error: undefined variable missing`.
Define `missing` first or return an existing value.

In `semicolon.zcr`:

```text
fn main() i64 { return 1 }
```

The compiler reports `semicolon.zcr:1:26: syntax error` and says it expected
`;` but read `}`. Add the semicolon after `1`.

On Linux and macOS you can use `./bin/zincar check file.zcr` to check a
program without writing an executable.

## Tests and upgrades

- **Linux/macOS:** list suites with `./bin/zincar test --list`. Run the strict
  suite and trust checks with `./bin/zincar test -j 4 --strict --trust`.
  The full suite uses host developer tools such as Clang; see the repository's
  [workflows](../.github/workflows) and [macOS notes](../MAC.md).
- **Windows:** `python tools/bootstrap.py --cold` runs the native source
  bootstrap and Windows suite. `python -I -B tests/windows_install.py`
  is the separate source-installation and recovery check.

To upgrade or compare revisions, use a **fresh checkout** at a chosen commit,
repeat the install above and rebuild your program. This keeps the old
checkout and its compiled tools available if you need to compare or go back:

```text
git clone https://github.com/Schallophy/zincar.git zincar-next
cd zincar-next
git checkout --detach YOUR_COMMIT_SHA
```

To reproduce the compiler itself from source without reusing installed
tools, run `python3 tools/bootstrap.py --cold` on Linux/macOS or
`python tools/bootstrap.py --cold` on Windows.
