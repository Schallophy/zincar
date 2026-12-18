# Your first Zincar program

Start in the root of a source checkout. You need Git and Python 3.9 or later.
Installation here is local to this checkout: it writes tools under `.build/`
and does not install a system command, change your PATH, or require pip. On
POSIX, after installation you may add the checkout's `bin/` to your PATH or
link `bin/zincar` into an existing PATH directory. Keep the checkout with
its installed tools; the launcher is not a standalone binary.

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

For programs that should report success, return `0` instead. On Apple Silicon
macOS and Linux x86-64, `./bin/zincar run first.zcr` runs a single file through
the installed native JIT without creating a cache or executable. Use
`./bin/zincar run --native first.zcr` for the legacy build-and-run path. To
display usage, use `./bin/zincar --help`. See [the installed JIT contract](jit-run.md).

### Windows x64

With Clang/lld and the Windows SDK available for source installation, run
these commands from PowerShell in the checkout root:

```powershell
python tools/bootstrap.py --install
.\bin\zincar.cmd build first.zcr -o first.exe
.\first.exe
$LASTEXITCODE
```

Use `python --version` to check the interpreter. If you use the Python launcher
instead, use `py -3` in place of `python`. For usage, run `.\bin\zincar.cmd --help`.
Alternatively, `.\bin\zincar.cmd run first.zcr` runs the file through
the [installed Windows JIT](jit-windows.md) without creating an executable.

## Checking mode

Use `--safe` to enable the checked subset: raw operations such as naked
address access require an explicit `unsafe` block. `--raw` explicitly selects
the current raw default. This is a migration step, not a change to the
default, a runtime sandbox, or a guarantee of memory safety for all programs.

Both POSIX and Windows launchers accept either option for builds, emission
and runs, including native and JIT runs. The POSIX `check` command accepts
either as well. Do not mix them on one command. `--opt` works independently
of checking mode. For script arguments named `--safe` or `--raw`, place them
after the run command's `--` separator. Re-run source installation to use
the updated installed JIT launcher.

The explicit raw spelling and the current default share the same build
cache entries; a checked build cannot reuse a raw entry. To keep legacy
behavior explicit before a future default switch, migrate code that needs
raw mode to `--raw`. New application code should choose `--safe` and use
small, auditable `unsafe` scopes only where the checked APIs do not suffice.

## Values, views, and errors

`let` prevents rebinding. For a local record such as `Point { x: 1 }`,
`let copy = point;` copies the record's value; a `let` record's fields
cannot be assigned. By contrast, fixed array bindings share storage on
assignment, and a slice copies the view, not its elements. For example:

```zincar
let bytes: [1]u8 = [65];
let shared = bytes;
shared[0] = 66; // bytes[0] is now 66
```

For checked `?` propagation, use `import "std:option";` or
`import "std:result";` with `--safe`. A carrier imported by a file path or
declared by your own module still works with explicit `match`; it does not
enable `?`. The [language spec](../spec/v0.md#checked-early-return-bindings)
explains which functions and bindings support propagation.

For command-line arguments, import `std:args` and use `args::count()`
and `args::get(index)`; index 0 is the program name when present. You
do not need an unsafe startup-address reader in an ordinary program.
An out-of-range index returns null. See the
[standard library contract](../spec/stdlib.md) for argument lifetime and
host behavior.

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

- **Linux/macOS:** `python3 tools/bootstrap.py --install` builds and installs
the compiler, assembler and the installed script tools on Linux x86-64
  and Apple Silicon.
List suites with `./bin/zincar test --list`. Run the strict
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
