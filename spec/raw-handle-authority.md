# Explicit raw handle release in checked code

In `--safe` builds, caller-selected numeric release or replacement requires
`unsafe`: `sys_close`, `sys_dup2` (already raw), `io::close_raw`,
`lock::close_raw`, and legacy directory `dr_close_raw`. The previous
`close` and `dr_close` names remain as unsafe migration aliases. Ordinary
`io::read`, `io::write_all`, and standard output do not change, nor do safe
helpers that open and release their own descriptors without exposing them.

Only close a raw handle that you own, once. Do not retry a failing close:
the underlying number may already have been released or reused. The legacy
directory API still accepts caller-owned mutable state, not an opaque owner.
Initializing, iterating, inspecting or closing this state is unsafe: its bytes
can name arbitrary descriptors and addresses. Raw close clears the recorded
handle before attempting OS close.

This change only applies to checked compilation. Legacy/default bootstrap
still compiles unchecked sources as before. Prefer the [checked local file
owner](owned-file.md) for ordinary file reads and writes; it exposes neither the raw descriptor
nor an operation that can copy it.
