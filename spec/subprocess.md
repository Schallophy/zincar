# Synchronous subprocesses (`std:process`)

```zincar
use std.process;

fn main() i64 {
    let args: [2]str = ["first argument", ""];
    let example: [1]str = ["LANG=C"];
    match (process::run("/path/to/tool", args, example)) {
        case Exited(code) { return code; }
        case Signaled(signal) { return 128 + signal; }
        case LaunchError(_) { return 1; }
        case WaitError(_) { return 1; }
    }
    return 1;
}
```

`run(path: str, args: readonly str[], environment: readonly str[]) Outcome` waits for one direct
child. The kernel receives `path` as the executable path and `argv[0]`; `args`
are appended, including empty strings. Relative paths are relative to the
current directory. The library does not search PATH, invoke a shell, expand
arguments, or fall back to interpreting an executable the OS rejected.
An explicit interpreter path is an executable like any other. As for other
`str` APIs, NUL terminates each string.

Standard input, output and error are inherited, including any closed standard
descriptor. The third argument is the complete child environment, not an
overlay and **not** implicit inheritance: an empty slice supplies zero
variables. Entries must have the form `NAME=VALUE`, with a nonempty unique
name. Values may be empty and may contain additional equals signs. Ambient
non-standard descriptors retain the OS exec-inheritance semantics; the
library only closes its own temporary descriptors. No thread, user data or
signal handler executes a Zincar callback in the child between fork and exec.

- `Exited(code)`: the child exited normally (including exit 127).
- `Signaled(signal)`: the child terminated due to the given signal.
- `LaunchError(error)`: input validation, child creation, or exec handoff
  failed. The payload is negative errno. In particular a missing executable
  returns `LaunchError(-2)`, not `Exited(127)`.
- `WaitError(error)`: reaping or post-fork descriptor handling failed.
  The payload is negative errno.

The parent reaps the direct child and owns all temporary storage, including
the argument pointer table and an eight-byte status pipe. The pipe is marked
close-on-exec, and the child can write at most one fixed-size exec error. The
parent may wait before reading that small status record without stalling the
child on a full pipe. A kernel signal that terminates the child without an
exec error is reported as a signal (not proof that exec succeeded).

This MVP targets standalone POSIX programs. Pipe creation plus setting
close-on-exec is not atomic; **do not mix it with concurrent process creation
in foreign threads or asynchronous signal handlers**. Likewise no other code
may reap this library's children. Low-level runtime wrappers are unchanged.
Windows native subprocess creation is not supported; Windows requires a
separate explicit process/argv contract. No timeout, pipes for user streams,
detachment, capture, supervision or child-tree management are provided.
