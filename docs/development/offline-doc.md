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

Run `./tests/offline_doc.sh` on Linux or macOS to verify the standalone
binary outside the checkout, with no compiler or Python in PATH.
