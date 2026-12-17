# Bootstrap anchor 2026.12.17-a826ad7

- Source commit: a826ad76418a77c84962dd31dd50e4ae4829c2bc
- Frozen: 2026-12-17
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr, byte-for-byte.
- Previous stage: `2026.12.17-4a819fd` compiles this snapshot within its fixed 1,024-signature capacity.
- Purpose: freeze the compiler with input-sized function signatures, generic instantiation metadata and native function analysis tables, so the next compiler sources can cross the old producer limit.
- Cold validation compiles and runs the same 1,101-function program with the new stage, and verifies the historical stage rejects it with its specific function-signature diagnostic. Historical lexer and AST transition tests still use their original pair.
- Windows: built through the existing native/compatibility chain.
- Never edit this directory; append and document a new source stage instead.
