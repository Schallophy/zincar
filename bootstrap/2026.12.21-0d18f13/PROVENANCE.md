# Bootstrap anchor 2026.12.21-0d18f13

- Source commit: 0d18f136206abc82b631a853197dcf7b1a759c80
- Frozen: 2026-12-21
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr, byte-for-byte.
- Previous stage: 2026.12.17-a826ad7 compiles this compact transition inside its 16,384 generated-label limit.
- Purpose: eliminate the live standalone generated-label count limit while preserving shared IR arena resource checks.
- Native transition and a 20,481-label program were checked on Apple Silicon. The frozen predecessor and existing stages are unchanged.
- Never edit this directory; append and document a new source stage instead.
