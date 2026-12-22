# Restricted portable seed compiler

The restricted frontend in seed0.zcr is common to the native seeds.
It uses checked input-derived token and declaration storage and supports
modern scalar declarations, named modules, public imports, scoped locals,
calls, integer operations and control flow. Unsupported syntax fails
before publishing output. The frontend does not manipulate raw addresses.

Each seed contains only the selected instruction backend. The Darwin
AArch64 image is built from backend_a64.zcr, seed0.zcr, and main.zcr
(43,004 decoded bytes). Windows x64 uses the shared x86 scalar backend
backend_x86.zcr, the Windows adapter platform_windows.zcr, the same
frontend, image0.zcr, and main_windows.zcr (67,584-byte PE32+ image).
The Windows seed bundles the same source-based image writer, eliminating
a separate frozen packaging tool. Its ZCRW input compiles framed sources
directly into PE; ZCRP followed by raw text bytes packages the next
compiler's already-emitted body. Intel x86-64 uses the same scalar backend with platform_darwin_x86.zcr,
the common Darwin Mach-O writer and main_darwin_x86.zcr (65,600-byte
pre-sign image). Its seed also bundles the source-written image packer.

The literal hex files are restricted compiler seeds only, not frozen
production compilers. Function offsets in their comments are verified
from the source-generated audit map; PE annotations are file offsets
and include separately identified headers, imports, entry and data.

## Replay and audit

On Apple Silicon:

    sh experiments/minimal-bootstrap/tests/replay_seed0_macos_arm64.sh

On native Intel Mac:

    sh experiments/minimal-bootstrap/tests/replay_seed0_macos_x86_64.sh

On native Windows x64:

    pwsh -File experiments/minimal-bootstrap/tests/replay_seed0_windows_x64.ps1

Each script starts twice from its native literal hex0 root, decodes its
seed, compiles the actual shared scalar compiler and rebuilds it, then
reproduces the seed from the current source. The Windows route needs no
separate image0 predecessor: the seed contains the ordinary PE writer.
The macOS trust boundary includes ordinary system code signing.
These tests are intended to verify native generation; cross-output
consistency alone does not establish native execution.

On Linux x86-64:

    sh experiments/minimal-bootstrap/tests/replay.sh

The independent Linux root reconstructs all three seeds from the same shared
frontend with independent generations of the scalar compiler. It
compares the entire output, region maps and runtime helper, and verifies
the full Linux production compiler and assembler fixed points.
Reproducibility is evidence of consistency, not a proof of freedom
from malicious compiler behavior.

The Apple Silicon, Intel Mac and Windows cold replay scripts also build the shared source
adapters and live production compiler and assembler, verify three
production generations, and run ordinary sample programs. The experimental
paths do not replace the default installation path.

The Intel Mac extended production transport is compiled from the same
restricted seed and shared compiler source as its scalar transport.
No additional frozen predecessor is required.
