"""IR test-side CLI: run main from stdin and trace backing memory operations.

The syscall override stays within the interpreter layer. Test drivers consume
the JSON event trace through a subprocess, not through an interpreter import.
"""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ir.interp import Interp
from ir.model import parse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--want", type=int, required=True, help="expected main result")
    parser.add_argument("--oom-size", type=int, help="inject ENOMEM at this allocation size")
    parser.add_argument("--oom-match", type=int, default=0,
                        help="inject only on the Nth matching size (0: all)")
    args = parser.parse_args()
    if args.oom_match < 0:
        parser.error("--oom-match must be nonnegative")
    model = Interp(parse(sys.stdin.read()))
    alloc, free = model.syscalls["mem_alloc"], model.syscalls["mem_free"]
    events, live = [], {}

    same_size = 0

    def track_alloc(size):
        nonlocal same_size
        if size == args.oom_size:
            same_size += 1
            if not args.oom_match or args.oom_match == same_size:
                events.append(("oom", size))
                return -12
        ptr = alloc(size)
        assert ptr > 0 and ptr not in live, (ptr, size)
        live[ptr] = size
        events.append(("alloc", size))
        return ptr

    def track_free(ptr, size):
        assert live.pop(ptr) == size, (ptr, size)
        code = free(ptr, size)
        assert code == 0, code
        events.append(("free", size))
        return code

    model.syscalls.update(mem_alloc=track_alloc, mem_free=track_free)
    result = model.call("main", [])
    assert result == args.want, (result, events)
    assert not live and not model.mappings, (live, model.mappings)
    print(json.dumps(events))


if __name__ == "__main__":
    main()
