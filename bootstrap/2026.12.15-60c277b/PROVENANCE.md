# Bootstrap anchor 2026.12.15-60c277b

- Source commit: 60c277b25cc05d10be5dffe136c578fb5c85eee0
- Frozen: 2026-12-15
- Source snapshot: the byte-exact `compiler/` and `rt/` trees from that commit.
- Previous stage: `2026.12.14-02e0ba1` builds this source within its original
  budgets. The resulting compiler can accept larger later source inputs.
- Windows: the historical PE wrapper runs this last compatibility-built
  pair. The compiler and assembler can emit native Win64 for subsequent stages.
- Purpose: expand the live source, token and AST budgets without modifying a
  frozen historical input. The earlier anchors and seed remain the root.
- Rule: never edit this directory; append and document a new source anchor.
