# Auditable Linux x86-64 machine-code root

The 461-byte ELF byte decoder in `hex0.hex` loads the restricted seed directly;
the adjacent assembly listing provides a non-normative audit aid.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| hex0 | 461 | a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798 |
| restricted seed | 52202 | 3cdd871f55cfe1208dda1869aabb5a14f212f99415c2e98725da4097c354fa9b |

The initial byte loader can be replaced by manual byte entry; check the exact
hash and mark the result executable. The host CPU, kernel, and ELF loader
remain the trust boundary. From the experiment directory, `sh tests/replay.sh`
verifies the complete chain against the live source checkout.
