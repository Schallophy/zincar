# Checked-by-default rollout

Preview checked mode today with `zincar build FILE --safe`,
`zincar run FILE --safe -- ARGS...` or, on POSIX, `zincar check FILE --safe`.
The installed Windows launcher also supports `--safe` for build and run.
See the [checked hello example](../examples/hello-checked.zcr) and
[checking-mode documentation](quickstart.md#checking-mode).

Raw-only compiler tools and legacy bootstrap fixtures deliberately use
`--raw` when invoked through a public launcher. Keep bootstrap fixtures
that are emitted by a frozen compiler intact. The raw spelling is a public
driver option; do not pass it to frozen compilers or change their default.

A future default flip should be one change across the POSIX driver,
Windows batch driver, and installed Windows run launcher. Before making it:

- Exercise unqualified and explicit `--safe` build, JIT, native run,
  POSIX check and hosted emission on their supported native hosts. They
  must agree on raw-operation diagnostics and allow explicitly
  scoped `unsafe` without changing the underlying compiler checks.
- Check that `--raw` remains an escape hatch and cache keys do not collide
  between checked and raw compilation. A checked failure cannot publish or
  overwrite a prior raw artifact. Script arguments after `--` stay literal.
- Run installed launcher suites and source recovery on the ordinary four
  native platforms. Cross-compiled artifacts alone do not establish Windows
  launcher, quoting or installed JIT behavior.

These checks are about the default mode, not a promise of general memory
safety or sandboxing. This migration does not change integer conversions.
