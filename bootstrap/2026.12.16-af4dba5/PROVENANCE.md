# Bootstrap anchor 2026.12.16-af4dba5

- Source commit: af4dba568ea6f8e0888b80076f6a89c66c4ab2c8
- Source tree: 6c890dbae5073a6114eb4214bb9870400425aba8
- Frozen: 2026-12-16
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr from that tree.
- Previous stage: `2026.12.16-731d1c2` compiles the snapshot with its existing limits.
- Purpose: enable compilation of the next compiler generation by reusing value
  scratch storage between function bodies, with the same per-body bound.
- Windows: both stages compile directly as Win64.
- Never edit this directory; append and document a new source stage instead.
