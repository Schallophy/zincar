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


def trace(module, want, oom_size=None, oom_match=0):
    # Every scenario starts with a fresh interpreter, memory and hooks.
    model = Interp(module)
    alloc, free = model.syscalls["mem_alloc"], model.syscalls["mem_free"]
    events, live = [], {}

    same_size = 0

    def track_alloc(size):
        nonlocal same_size
        if size == oom_size:
            same_size += 1
            if not oom_match or oom_match == same_size:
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
    assert result == want, (result, events)
    assert not live and not model.mappings, (live, model.mappings)
    return events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--want", type=int, help="expected main result")
    parser.add_argument("--oom-size", type=int, help="inject ENOMEM at this allocation size")
    parser.add_argument("--oom-match", type=int, default=0,
                        help="inject only on the Nth matching size (0: all)")
    parser.add_argument("--case", type=int, nargs=3, action="append",
                        metavar=("WANT", "OOM_SIZE", "OOM_MATCH"),
                        help="independent scenario; -1 size means no injected failure")
    args = parser.parse_args()
    if args.case:
        if args.want is not None or args.oom_size is not None or args.oom_match != 0:
            parser.error("--case cannot be combined with single-scenario options")
        if any(match < 0 for _, _, match in args.case):
            parser.error("OOM_MATCH must be nonnegative")
        module = parse(sys.stdin.read())
        print(json.dumps([trace(module, want, None if size == -1 else size, match)
                          for want, size, match in args.case]))
    else:
        if args.want is None:
            parser.error("--want or --case is required")
        if args.oom_match < 0:
            parser.error("--oom-match must be nonnegative")
        print(json.dumps(trace(parse(sys.stdin.read()), args.want,
                               args.oom_size, args.oom_match)))


if __name__ == "__main__":
    main()
