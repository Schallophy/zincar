# Bootstrap anchor 2026.12.17-4a819fd

- Source commit: 4a819fd9046c6c763e19e32da49912f5e1da0a19
- Frozen: 2026-12-17
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr, byte-for-byte.
- Previous stage: `2026.12.16-af4dba5` compiles this snapshot with its fixed 163,840-token table.
- Purpose: freeze the on-demand lexer introduced in #73 so successors do not inherit that fixed token limit.
- The historical 167,936-token CI reference (with 10% headroom) and the real 163,840-token bound are checked on this snapshot. Other capacity checks are unchanged.
- Cold bootstrap verifies an oversize copy of this full source graph with both anchor executables. The fixture is never part of the snapshot.
- Windows: built through the existing native/compatibility chain.
- Never edit this directory; append and document a new source stage instead.
