# Auditable Linux x86-64 machine-code root

The initial 461-byte ELF image is encoded in `hex0.hex`, with an adjacent
non-normative assembly listing for manual review. It decodes the 855-byte
hex1 image, which loads as1. As1 assembles the scalar compile0 from readable
source. As0 is also independently loaded and checked; it is not an
additional executable-generation stage in the production route.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| hex0 | 461 | a551939f52835132d03f8424a6ad75d9196d7328ebe1c7c02f07910a1869c798 |
| hex1 | 855 | 02aedd8acbd305eb04fb904c3b11e34b272128d2c6e5c243a82f6004e4cef241 |
| as0 | 1769 | dc795955b0ecc16918f006904b13bd0d19f049eede2ea511bbd489e2c897857f |
| as1 | 2378 | 10914a05bec38f8eee267b4c3ad7aac38f6f800b1cd830054481fb9219424e60 |
| compile0 | 8664 | 74ae2529845a31a4dc7f23152e59d68b378a12942535cb43f7ada5c0d069e103 |

The machine-code hex texts and compile0 source are normative. The assembly
listings serve only as an audit aid and are never assembled by host tools.
The initial loader can be replaced by manual byte entry; check the exact
hash and mark the result executable. The host CPU, kernel, and ELF loader
remain the trust boundary. From the experiment directory, `sh tests/replay.sh`
loads the root and verifies the entire chain against the live source checkout.
