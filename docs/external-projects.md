# Working outside the Zincar checkout (POSIX)

To keep your app separate, install Zincar using the [quickstart](quickstart.md)
in a checkout pinned to a commit. Run the compiler by absolute path from your
**application's root**, not from the toolchain checkout.

For programs using Zincar's libraries, expose the `lib/` **and** `rt/`
directories from that same toolchain revision. The current compiler resolves
`$RT` to `rt/zcr.zcr` relative to the working directory, not relative to
`bin/zincar`. Linking just `lib/` can therefore leave a standard-library
include unable to find the runtime. Avoid adding a separate `include "$RT";`
when a library already includes the runtime through another path: the current
loader can treat the relative and absolute spellings as distinct files.

For example, on Linux/macOS, in a new application directory:

```sh
ZINCAR=/absolute/path/to/pinned/zincar
git -C "$ZINCAR" rev-parse HEAD
ln -s "$ZINCAR/lib" lib
ln -s "$ZINCAR/rt" rt
mkdir -p src
```

These commands assume there are no existing `lib` and `rt` entries; do not
replace your own directories. Use repository-relative imports for your own
modules; for example, `import "count.zcr";` from `src/main.zcr` addresses
`src/count.zcr`, which needs a matching module declaration. Include the
Zincar library from source with a relative directive such as
`include "../lib/sliceio.zcr";`. The
[module specification](../spec/v0.md#324-modules) describes visibility and
name resolution.

With `entry = src/main.zcr` in the root's `zincar.pkg`:

```sh
"$ZINCAR/bin/zincar" check --safe
"$ZINCAR/bin/zincar" build --safe -o myapp
"$ZINCAR/bin/zincar" run --safe -- arg1
```

Run the built executable directly in your application's test script and check
its stdout, stderr, and exit status. `zincar test` runs **Zincar's own**
compiler tests; it does not discover or run an application's tests.

To try a different version, install it in a second pinned checkout. Change
the two dependency links and the driver's path together, then rebuild and
run your application tests. Keeping the previous checkout makes rollback
straightforward. This workflow does not require copying source into the
Zincar repo or installing anything globally.
