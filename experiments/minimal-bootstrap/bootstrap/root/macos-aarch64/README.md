# Auditable native Apple Silicon root

This source-only experiment runs on native macOS arm64. The 16,448-byte
pre-sign Mach-O hex root loads the dynamic hex decoder, which materializes
the independent small as0 reference assembler and the streaming image
writer. The decoder supports named labels, absolute references, and
checked AArch64 instruction fixups; the image writer places a raw native
payload in a dynamically sized Mach-O executable.

| Artifact | Pre-sign SHA-256 |
| --- | --- |
| hex0 | 51a1cc0cbd6a1127ecd57ebabc5689082f0921306878bf7faf2995a28590cc58 |
| dynamic hex1 | cff62ffdda4449776c4184c1151ff4786477f974f4e2827e0425cbbb7ab88d45 |
| as0 | d843ccc6e1c2658d4d31c74b873d94b30e144bca6a29d9b8ceb20e1f2c2a475e |
| image0 | b8d57d4d564250cf0d0684591f8e2360f9a43ef2e178fd7ca6183ab873af21e5 |

The annotated hex texts are normative; their adjacent assembly listings
provide an audit aid and are not assembled during replay. The small as0
is a sibling reference, not an additional compiler anchor.

Apple Silicon requires a valid code signature for local execution.
Replay uses the normal system ad-hoc code-signing and verification tools
(`codesign --sign - --timestamp=none`). This is a declared platform trust
boundary, not a bypass of operating-system security. Determinism is checked
before signing. The CPU, kernel, dyld, system signing implementation and
normal platform execution policy remain trusted.

From the repository root:

```sh
sh experiments/minimal-bootstrap/tests/replay_macos_arm64.sh
```

Both runs begin at hex0 and compare pre-sign bytes, exercise the original
as0 executable, execute the new relocation fixture, reject invalid source,
and run native Mach-O payloads at the exact page boundary, one byte beyond
it, and over 1 MiB. No Python, host assembler, compiler, linker, existing
Zincar compiler, historical snapshots, Rosetta or emulation is used to
generate any executable in this replay.

This is the root/target image layer, not full macOS compiler self-hosting.
The next component is the AArch64 scalar compiler backend, shared by
macOS and Linux where their ISA permits. Portable compiler and source
adapter semantics should remain shared with the existing Linux proof.
