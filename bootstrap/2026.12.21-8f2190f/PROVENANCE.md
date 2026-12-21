# Bootstrap anchor 2026.12.21-8f2190f

- Source commit: 8f2190f65a01c3d7a7955e003f150ee634759b8b
- Frozen: 2026-12-21
- Exact source snapshot: compiler/, rt/, lib/source.zcr and lib/sha256.zcr, plus compiler/main.modules, compiler/as.modules and compiler/jitc.modules, byte-for-byte.
- Previous stage: 2026.12.21-0d18f13 compiles this snapshot's as.zcr and main.zcr with the manifest module sources.
- Limiting incompatibility: the previous anchor predates the named-module source manifests and the current use-migrated transition; its source snapshot and build path supply no snapshot-local module manifests.
- Purpose: freeze the compiler that understands use directives and named local module manifests before legacy quoted import support is retired and newer syntax is used in compiler sources.
- Previous-stage proof: on Linux x86-64, 2026.12.21-0d18f13 compiled the snapshot and live 8f2190f compiler/as.zcr and compiler/main.zcr with their module sources, producing identical assembly (as.cas sha256 890d006a8bb22bcf593af6d8aa104e2976317af0491a701259717c064658d8e9; main.cas sha256 da15931c61cca12237685c82c633f28aa8475c595144d78098d0deb6f27f0b34).
- Cold timing: source-only `tools/bootstrap.py --cold` passed on Linux x86-64 (4 CPUs, Python 3.14.4), 130.1 s total; the frozen predecessor built this anchor in 5.26 s.
- Never edit this directory; append and document a new source stage instead.
