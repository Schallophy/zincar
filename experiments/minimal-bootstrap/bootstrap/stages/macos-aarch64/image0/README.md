# Native arm64 Mach-O image writer

Usage: `image0 RAW_PAYLOAD PRE_SIGN_MACHO`.

This source-only executable reads a regular raw binary payload, computes
the page-aligned Mach-O layout, and streams the header, payload, padding,
and metadata. The entry point is the first instruction of the payload,
with the standard Darwin LC_MAIN argument contract. It is not an assembler
or compiler; it does not produce code-signing bypasses or distribution
signatures. Normal local ad-hoc signing and verification follow image
creation.

The implementation uses a reusable 4 KiB streaming buffer, not a
fixed-sized output image. It checks actual u32 load-command offset
representability and ordinary I/O/size consistency, retries interrupted
reads/writes, and handles partial writes. The replay validates native
execution at both sides of the 16 KiB page boundary and well beyond 1 MiB.
