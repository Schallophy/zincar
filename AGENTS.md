# Zincar repository instructions

## Use Zincar, not Python

- Do not add new Python scripts, tests, build tools, generators, or dependencies. Do not take shortcuts by writing ad hoc Python for repository work that can be done in Zincar or with the existing native tools.
- Prefer Zincar for new scripts, fixtures, and maintenance tools. If Zincar cannot express the task cleanly, identify the missing language or standard-library capability and address it in a focused change. Do not silently fall back to Python. A standard shell or an existing native tool can orchestrate bootstrap steps before a Zincar executable exists; do not build a second implementation around it.
- Existing Python bootstrapping, CI, and independent reference tests may be run to verify the baseline during migration. This is not permission to extend the Python production path or add new Python tests. Replace one entry point at a time, verify its behavior, and then remove the replaced production dependency. Keep independently useful oracles and existing verification until an equivalent replacement passes.

## Keep the language and tools in sync

- Update the specification, examples, and relevant tools when changing or retiring syntax. The C translator must target syntax supported by main, preserve source structure where equivalent, and report unsupported semantics rather than silently approximating them.
- Test the actual entry point and relevant supported backends. Prefer small semantic assertions over rolling source snapshots. Don't weaken checks, relax frozen bootstrap guarantees, or count skipped tests as passes to get green CI. A passing safety corpus is evidence, not a proof.
- Report what the change does in plain language before referencing a PR number. Distinguish local execution, CI, and anything not run.

## Optimize for first-contact learnability

- Treat "a capable LLM that has never seen Zincar source can write ordinary Zincar from the quickstart and specification with few compile-fix iterations" as a language design goal, alongside self-hosting, correctness, and measured performance.
- Prefer conventional, uniform syntax and predictable names. Extend an existing pattern instead of adding a parallel special case; reject or remove confusing legacy forms rather than silently coexisting with them.
- Diagnostics must name the offending source span, the expected form, and a concrete repair where possible. A rejection with a misleading message is still a language bug.
- When changing syntax, diagnostics, builtins, or library entry points, update the quickstart/specification/examples and consider a first-contact task using only those docs, without injecting Zincar examples into the prompt.
- Do not trade away checked semantics, explicit unsafe boundaries, frozen-bootstrap compatibility, or measured performance for ergonomics.

## Keep changes isolated

- Use a separate worktree or checkout. Keep the diff focused, preserve other contributors' uncommitted work, and use Conventional Commits.
- Review the exact head and base before merging. Do not place unrelated or private project material, data, identifiers, or links in public commits, branches, fixtures, or PRs.

## Keep English as the default

- Use English for source comments, documentation, commit messages, PRs, and default diagnostics. Put translations of user-facing messages in the project's internationalization layer, not inline in compiler code or mixed into English docs.
- Non-English text used explicitly as Unicode test data is not translated UI. Keep it limited to fixtures or examples demonstrating the exact text behavior; do not replace it with ASCII if that would remove coverage.

## Zinui / GUI layout and resize

Applies to `experiments/zinui/` and any GUI host or backend:

- Layout and resize state belong to `zinui_core`, not individual hosts. Never scale the whole UI, controls, or fonts to fit a window, and never add host-side layout/reflow. Controls keep logical sizes; only explicit auto/flex containers absorb extra space.
- Use `zinui_core::resize_begin`, `resize_event`, and `resize_end` for window resize. `resize_event` is coalesced/latest-wins and must not consume event-ring slots or be replaced with a queue of stale `EV_RESIZE` records. Hosts must submit the latest logical viewport and honor the final `resize_end` size.
- Keep OS/GPU presentation mechanics in the platform host (for example AppKit `setFrameSize:`/live-resize transaction synchronization, GLFW framebuffer callbacks, Win32 `WM_SIZE`/`WM_ENTERSIZEMOVE`, Web `ResizeObserver`/DPR). Keep DPI/backing scale separate from logical resize.
- When a resize or presentation workaround reveals a reusable invariant, add it to `zinui_core` (or the shared GUI contract) and cover it with a headless test in `tests/zinui.zcr` or the relevant backend suite; update `experiments/zinui/README.md` and keep platform-specific code documented. Do not leave divergent behavior only in one host without documenting and testing it.
- Before shipping GUI changes, run `./bin/zincar test -j 4 --strict --trust zinui zinui_widgets zinui_editing zinui_gpu zinui_metal` and the relevant real backend script (`experiments/zinui/run_metal_macos.sh`, `run_gl_linux.sh`).
