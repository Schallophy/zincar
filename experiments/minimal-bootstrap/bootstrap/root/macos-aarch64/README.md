# Auditable native Apple Silicon root

The 16,448-byte pre-sign Mach-O byte decoder in `hex0.hex` decodes the
restricted native seed directly. The adjacent assembly listing is an audit
aid, not a required assembler input.

| Artifact | Pre-sign SHA-256 |
| --- | --- |
| hex0 | 51a1cc0cbd6a1127ecd57ebabc5689082f0921306878bf7faf2995a28590cc58 |
| restricted seed | b2019502e31f8476f34a777da6867297d52731cd96e4dae8fd9d09714d6d491e |

Replay uses normal system ad-hoc code signing and verifies deterministic
bytes before signing. The CPU, kernel, dyld and system signing implementation
remain trusted. From the repository root:

    sh experiments/minimal-bootstrap/tests/replay_seed0_macos_arm64.sh

Two independent native cold roots verify the seed source, shared compiler,
page-boundary and large image handling, and live production compiler and
assembler fixed points without historical compiler anchors.
