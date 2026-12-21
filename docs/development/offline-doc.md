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

Keep the Markdown in the original documentation files. The guide mappings in
`tools/doc-catalog.sh` point to those files; regenerate
after modifying the source documentation.

The compiler registry supplies every `std.<module>` topic in registry order.
The real loader and parser extract public functions, records, enums, constants
and globals. Adjacent `///` text is used as English prose when present; an
undocumented declaration still has a signature. Authored guides such as
`time-guide` are separate topics. The canonical `use std.<name>` directive
and the legacy quoted `std:` spelling refer to the same registry row, not
duplicate topics.
Entries use the canonical `std.<module>::<symbol>` heading, independent
of the spelling of the source path or any legacy import alias. Use the
module topic to read its declarations, and the guide topic for examples.

The builder uses the existing source compiler launcher. To install the native
viewer into an existing directory on PATH, run:

```sh
mkdir -p "$HOME/.local/bin"
./tools/build-doc.sh --install-dir "$HOME/.local/bin"
zincar-doc --list
```

The installer does not edit PATH or shell profiles. You can copy just the
viewer to another directory on the same platform; no checkout, toolchain or
Python is required to run it. A failed rebuild does not replace a working
viewer. Source installation does not automatically build this optional tool,
and the current launchers do not have a `zincar doc` subcommand. The native
`doc_cli::dispatch` module can be reused by a future native command driver.

Run `./bin/zincar test docs --strict` on Linux or macOS to verify the standalone
binary in a separate working directory, with no compiler or Python in PATH.

## Optional description catalogs

`./tools/build-doc.sh LOCALE CATALOG` embeds one optional locale alongside
English. The standalone viewer uses English unless invoked with
`zincar-doc --locale LOCALE std.args` or the corresponding `std.io` lookup. Markdown guide pages and CLI diagnostics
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
