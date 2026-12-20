# Native offline documentation prototype

From an installed source checkout on Linux or macOS, run:

```sh
./tools/build-doc.sh
.build/zincar-doc
.build/zincar-doc --list
.build/zincar-doc reference
.build/zincar-doc std.io
```

The standalone binary embeds the current checkout's canonical English
Markdown pages. It does not read a documentation folder, use the network,
launch a pager, or write files at runtime; it prints the original Markdown
to stdout. An unknown topic returns exit status 2 with guidance on stderr.
A command name resembling a path is just an unknown topic.

Keep the Markdown in the original documentation files. The catalog in
`tools/build-doc.sh` only maps topic names to those files; regenerate
after modifying the source documentation.

The `std.io` topic is generated with the real module resolver and parser.
It lists the current public function signatures with adjacent source
`///` descriptions. It does not yet list constants or other modules.
Each entry has a stable qualified heading such as `std.io::println`.

The builder currently uses the source compiler launcher, but the finished binary does not require that
launcher or Python. This does not yet add `zincar doc` to the installed CLI.

Run `./bin/zincar test docs --strict` on Linux or macOS to verify the standalone
binary in a separate working directory, with no compiler or Python in PATH.

## Optional description catalogs

`./tools/build-doc.sh LOCALE CATALOG` embeds one optional locale alongside
English. The standalone viewer uses English unless invoked with
`zincar-doc --locale LOCALE std.io`. Markdown guide pages and CLI diagnostics
remain English in this prototype.

A UTF-8 catalog is a tab-separated file with one row per entry: canonical
module/item key (for example `std.io::println`), the English source
description against which the translation was reviewed, then translated
description. Both descriptions use `\\n` for newlines, `\\t` for tabs and
`\\\\` for a backslash. Include the final `\\n` in each nonempty description.
Use LF row endings. The original signature and heading are emitted once,
are not translatable, and never appear in a translation catalog. If the
reviewed English differs from the source comment, or an entry or its
translation is absent, the English description is used for that entry.
