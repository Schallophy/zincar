# Experimental native bootstrap

This isolated Linux x86-64 source-only proof starts from the 461-byte annotated
hex root. It builds hex1, as1, the minimal compiler, and a byte-identical
self-hosting compiler fixed point. Two small Zincar source adapters then
read the live compiler and assembler sources and convert their historical
scalar constructs into the bootstrap subset. The resulting native tools
compile the **unchanged** live sources, with no historical source anchors.

Run from a checkout on native Linux x86-64:

```sh
sh experiments/minimal-bootstrap/tests/replay.sh
```

The test independently runs the chain twice. Each run validates the auditable
root hashes, native compiler and source driver fixed points, manifest resolution
and loop migration, three byte-identical production compiler generations,
assembler self-reproduction, and actual production example execution.
The two runs compare the resulting tools and source units byte for byte.
Only the initial hex loader uses host Perl. The host shell orchestrates
native commands; no Python, installed Zincar, host compiler, assembler,
linker, historical source snapshots, or prebuilt compiler artifacts are
inputs to executable generation.

The migration tools are transitional, not extensions to the public language.
They read declared module names from the actual source manifest, annotate
historical scalar functions, preserve loop and continue semantics, add explicit
fallthrough returns and represent the generated embedded lookup table's
existing 64-bit layout. Production assembly is still an internal stage.
The experiment does not change the normal installation or cold-bootstrap
commands. Other native platform roots and replacement of the source adapter
with directly bootstrap-compatible live sources remain separate work.

## Apple Silicon root and target image writer

The native macOS arm64 root has its own platform-specific hex image and
dynamic AArch64 fixup decoder. A streaming Mach-O image writer removes
the original one-page output limit. Two cold replays verify pinned
pre-sign bytes, relocation execution, page-boundary behavior, large
source and image acceptance, and normal ad-hoc code-signing verification.

```sh
sh experiments/minimal-bootstrap/tests/replay_macos_arm64.sh
```

This is a root and target-image milestone, not yet complete macOS
compiler self-hosting. The Linux direct compiler proof remains unchanged.
