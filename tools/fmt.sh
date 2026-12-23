#!/bin/sh
# Build (when needed) and run the Zincar source formatter.
#
# The executable is cached under .build/zincar-fmt and rebuilt when either
# the formatter sources are newer. Arguments are passed through;
# relative paths keep the caller's working directory.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
exe="$root/.build/zincar-fmt"
need=0
if test ! -x "$exe"; then
    need=1
elif test "$root/tools/fmt.zcr" -nt "$exe" ||
     test "$root/tools/fmt_cli.zcr" -nt "$exe" ||
     test "$root/tools/fmt_cli_core.zcr" -nt "$exe" ||
     test "$root/tools/fmt_io_posix.zcr" -nt "$exe" ||
     test "$root/tools/fmt_core.zcr" -nt "$exe"; then
    need=1
fi

if test "$need" -eq 1; then
    mkdir -p "$root/.build"
    tmp="$root/.build/.zincar-fmt.$$"
    trap 'rm -f "$tmp"' EXIT HUP INT TERM
    (
        cd "$root"
        ./bin/zincar build tools/fmt.zcr -o "$tmp"
    )
    chmod 755 "$tmp"
    mv -f "$tmp" "$exe"
    trap - EXIT HUP INT TERM
fi

exec "$exe" "$@"
