#!/usr/bin/env python3
"""hex2bin.py — convert *.hex text to binary

Format: several hexadecimal bytes per line, with `#` starting a comment.
This is the earliest form of the stage0 "assembler": it understands nothing, only bytes.
"""
import sys

def main(src, dst):
    out = bytearray()
    with open(src) as f:
        for lineno, line in enumerate(f, 1):
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            for tok in line.split():
                if len(tok) != 2:
                    sys.exit(f"{src}:{lineno}: invalid byte {tok!r}")
                out.append(int(tok, 16))
    with open(dst, 'wb') as f:
        f.write(out)
    print(f"{dst}: {len(out)} bytes")

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
