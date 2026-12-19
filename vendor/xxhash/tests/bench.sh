#!/bin/sh
# Unified C vs Zincar benchmark for the converted xxHash scalar subset.
# Usage: bench.sh [ITERS] [LEN]   (see bench.py for reported metrics)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
exec python3 "$HERE/bench.py" "$@"
