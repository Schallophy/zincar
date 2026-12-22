# Intel Mac auditable hexadecimal root

The 4,160-byte pre-sign Mach-O root contains 655 bytes of native code.
It combines the common x86 hexadecimal decoder with the Darwin checked
workspace. Its literal is the only initial host materialization.
It decodes its own literal and the single Intel seed; validation precedes
publishing output even for a malformed token at the end of a large input.

All paths use ordinary macOS code signing before execution. The native
replay requires a true Intel Mac and rejects Rosetta. The separate
Linux development listing audit never supplies input to cold replays.
