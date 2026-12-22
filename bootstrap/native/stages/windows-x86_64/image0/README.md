# Shared-source Windows x86-64 image writer

The restricted bootstrap compiler builds this ordinary PE32+ image writer
from Zincar source. Input is a position-independent raw x86-64 instruction
body on stdin, output is the corresponding console executable on stdout.
The runtime's import address table is at a fixed RVA before the variable
length executable text; instruction sizes do not affect the import ABI.

The format uses initialized read/write (non-executable) imports and
read/execute (non-writable) text, ordinary loader imports, and an empty
base-relocation block. KERNEL32 import slots begin at RVA 0x10e0, the
SHELL32 CommandLineToArgvW slot is at 0x1190, and code begins at 0x2000.
No executable memory is allocated by the image writer. Input is dynamically
allocated by the common bootstrap workspace; bounds are determined by PE
32-bit fields and available memory, not a source-size ceiling.

The companion Linux replay builds the writer with two consecutive
independently built scalar compiler generations, verifies both emitted
writers, checks PE headers and section boundaries and compares the
payload bytes, including a payload over the prior Windows seed limit.
These tests establish file format and cross-generation reproducibility,
not native Windows loader acceptance. The new Windows runtime, independent
Windows root and production compiler fixed point remain to be validated
on actual Windows x64.
