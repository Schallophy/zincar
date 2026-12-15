# Bootstrap anchor 2026.12.15-2cf07da

- Source commit: 2cf07da9d3bee3e37f741bd307786237e62df8ba
- Frozen: 2026-12-15
- Exact source snapshot: `compiler/` and `rt/` from that commit.
- Previous stage: `2026.12.15-60c277b`, using its unchanged code and budgets.
- Changes: format the name in a local buffer, intern/copy it into the IR arena,
  and cap generated labels at 16,384 rather than exhausting an 8,192-slot scratch
  pool. No language, machine ABI, stack policy or assembler capacity changes.
- The previous stage gives this compiler its historical large startup stack.
  Subsequent builds with this anchor explicitly select the compiler stack profile.
- Windows: compiled directly as Win64 by the Win64-capable previous stage; the
  compatibility adapter and `windows_native_after` do not change.
- Never edit this directory; add and document a new source stage instead.
