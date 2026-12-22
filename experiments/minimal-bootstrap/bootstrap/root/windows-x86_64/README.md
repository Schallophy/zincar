# Windows x86-64 auditable hexadecimal root

The 2,560-byte PE32+ literal image contains 818 bytes of native code:
a small hexadecimal parser and the existing checked Windows workspace.
It uses standard input and output, accepts ASCII hex pairs, whitespace
and hash comments, and dynamically grows decoded output. It does not
publish bytes on malformed input, even after a large valid prefix.
Actual OS I/O failure may occur during output and is reported separately.

Only the initial literal is materialized by the host's byte decoder.
The source-built image then decodes its own annotated hex and subsequent
hexadecimal stages. No historical production anchor is introduced.
Unlike the earlier bounded Windows prototype, this route has no preset
input or output-size ceiling. The checked growable workspace uses
read/write memory; code remains in the normal read/execute PE section.

For audit, hex0.s and exit.s provide the platform entry and exit; concatenate with the common x86 hex0_core.s and
the Windows workspace.s listing (local labels, no relocations). The
source-written PE image writer constructs the image from the reference
code. Native validation starts from hex0.hex, never from assembler
output. Exact reproduction of this root, ordinary and malformed input,
and a large decode are checked by replay_windows_hex0.ps1. The root is the first stage of the independent native replay.

The portable seed replay connects this root directly to the single
restricted seed image (with the source-based PE packer included) and then
the shared scalar compiler and live production source bridge. All native
acceptance is performed by the replay, not by the cross-output check;
no historical production anchor is required.
