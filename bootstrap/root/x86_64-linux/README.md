# Linux x86-64 machine-code root (P1)

Status: P1 prototype. This directory contains the first executable, auditable
Linux x86-64 chain built from hex text only. It is **not** wired into
`tools/bootstrap.py` or the default bootstrap root, which remains the existing
Python seed; T5 is not reached. The existing Linux x86-64 CI job runs this
experiment only when its paths change.

## Chain

```text
manual byte entry / test loader
  -> hex0                      (decoded from root/x86_64-linux/hex0.hex)
  -> hex1                      (hex0 converts stages/hex1/hex1.hex)
  -> as0                       (hex1 converts stages/assembler/as0.hex1)
  -> hello / semi              (as0 assembles asm0/hello.cas, asm0/semi.cas)
```

Each stage is a native Linux x86-64 ELF64 executable using only raw syscalls.
No Python, Clang, system assembler/linker or old Zincar compiler artifact is
invoked after the initial hex0 load. The host CPU, kernel and ELF loader remain
the trust boundary.

## Pinned bytes

| Artifact | Normative text input | Decoded bytes | SHA-256 of decoded bytes |
| --- | --- | ---: | --- |
| `hex0` | `hex0.hex` | 461 | `a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798` |
| `hex1` | `bootstrap/stages/hex1/hex1.hex` | 855 | `02aedd8acbd305eb04fb904c3b11e34b272128d2c6e5c243a82f6004e4cef241` |
| `as0` | `bootstrap/stages/assembler/as0.hex1` | 1769 | `dc795955b0ecc16918f006904b13bd0d19f049eede2ea511bbd489e2c897857f` |
| `hello` (reference) | `seed0/hello.hex` / `asm0/hello.cas` | 164 | `aba9bee1b4319d4305059df2438feca769dbf80b043b82a074cc72da0e52ac88` |
| `semi` (reference) | `asm0/semi.cas` assembled by `asm0/zincaras.py` | 177 | `bc3415c72d8b47581d5a6f6181785ffd16d41119bbcd980c6aca9387b586646c` |

`hex0.hex`, `hex1.hex`, and `as0.hex1` are the normative source texts. The
`*.s` files next to them are non-normative assembly listings for review; no
bootstrap step or test invokes an assembler or compiler on them.

## Loading `hex0.hex`

`hex0.hex` is machine-code text, not itself executable. The declared initial
loading procedure is manual byte entry:

1. Create a file of exactly 461 bytes from the hex pairs in `hex0.hex`
   (whitespace and `#` comments ignored), for example with a local hex editor
   or any local decoder you are willing to trust for this one step.
2. Verify the size is 461 and SHA-256 is
   `a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798`.
3. `chmod 0755 hex0` and run it.

The automated test `tests/hex_root.py` uses a small Python decoder for this
one initial load so it can start the chain; that decoder is test-only and is
not part of the bootstrap root (it is not used to build any later stage).
On native Linux x86-64 the test executes every stage directly; on non-Linux
hosts its execution cases skip and are not an acceptance result. In CI, the
existing Linux x86-64 job runs it natively on Ubuntu x86-64 only when a pull
request changes the experimental hex root paths.

## Commands

Native Linux x86-64, after loading `hex0`:

```sh
./hex0 bootstrap/stages/hex1/hex1.hex hex1
./hex1 bootstrap/stages/assembler/as0.hex1 as0
./as0 asm0/hello.cas hello
./as0 asm0/semi.cas semi
./hello
./semi
```

Automated check:

```sh
python3 -I -B tests/hex_root.py
```

`tests/hex_root.py` verifies the pinned stage hashes, builds `hex1` and `as0`
only through the previous stage, checks that `as0` reproduces `hello` and
`semi` byte-for-byte against the reference (`seed0/hello` bytes and
`asm0/zincaras.py` output), runs both programs, and also checks `hex1` on a
`@label` base-address fixture derived from `seed0/hello`.

## Scope and gaps

- `hex1` already performs label collection and forward/backward `@name`
  resolution to 4-byte absolute addresses (`0x400000 + file offset`), so a
  separate `hex2` stage is not split out yet.
- `as0` is a minimal `.cas` assembler for the subset used by `hello.cas` and
  `semi.cas`: `mov r32, imm|label`, `xor r32, r32`, `syscall`, `.data`,
  `.ascii` with simple escapes, and labels. Jumps, calls, stack operations,
  64-bit operands, arithmetic and `sum.cas` are not implemented yet.
- CI is limited to a path-gated step inside the existing Linux x86-64 job;
  this prototype is not wired into `tools/bootstrap.py`, the P0 manifest
  audit, or other platforms. macOS/Windows targets and cross-build are out of
  scope for P1.
