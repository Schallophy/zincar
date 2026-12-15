# Bootstrap anchor 2026.12.16-731d1c2

- Source commit: 731d1c27c2b3827761a3947749b1d2c28e8c05cd
- Frozen: 2026-12-16
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr from that commit.
- Previous stage: `2026.12.15-2cf07da` builds this source with its unchanged limits.
- Purpose: advance to the existing compiler with bounded dynamic source and AST
  storage before the original expanded-source and AST limits block newer sources.
- Windows: previous and current stages both compile directly as Win64.
- Never edit this directory; append and document a new source stage instead.
