#!/usr/bin/env python3
# Build seed0 — the bottom layer of the whole self-hosting chain.
#
# seed0 has to exist before Zincar does, so its build step is Python, like hex2bin.py.

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
subprocess.check_call([sys.executable, "hex2bin.py", "hello.hex", "hello"], cwd=HERE)
os.chmod(os.path.join(HERE, "hello"), 0o755)