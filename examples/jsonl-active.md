# Streaming JSON Lines: set `active`

```sh
./bin/zincar build examples/jsonl-active.zcr --safe --opt \
    --module-source lib/decimal.zcr --module-source lib/line_reader.zcr \
    -o /tmp/jsonl-active
printf '%s\n' '{"id":1,"nested":{"active":false}}' '{"id":2,"active":null}' | /tmp/jsonl-active
/tmp/jsonl-active --max-line-bytes 1048576 input.jsonl
./bin/zincar test acceptance
```

The filter requires one JSON object per physical line. With no file or
with `-`, it reads stdin. A named file is opened read-only and closed
automatically, also when processing fails. Use `--` before a file name
starting with a dash. Invalid arguments print usage and exit 2.
Blank and whitespace-only lines are invalid records, not skipped lines.
LF, CRLF and a nonempty final line without a delimiter are accepted;
each emitted record ends in LF. If the top-level `active` member does
not exist, the filter adds `"active":true`. If it exists once, the value
is replaced with `true`, without changing the spelling of its key. If
it occurs twice, including via a JSON escape, the input record is rejected.
Nested keys and any other duplicate keys are left alone.

The input object is validated completely before output begins. Only the
new field or replacement value is written as new data. Unchanged ranges,
including number spellings, nested values, escapes and whitespace, are
written directly from the borrowed input bytes. The input buffer grows on
demand and is reused; output is not accumulated in a record-sized buffer.
Optionally pass `--max-line-bytes N` before the file name. This counts
payload bytes, excluding LF or CRLF, not characters or allocated capacity.
There is no default policy ceiling. An over-limit record fails at its
physical line, without emitting it or proceeding to later records.

The first bad record stops processing with status 1 and a diagnostic on
stderr. The physical line number and, for malformed JSON or a duplicate
`active`, the 1-based byte column identify the failure. Earlier complete
records stay written; a bad input record itself is not emitted. A stdout
I/O error can interrupt any write, so this is not a guarantee of atomic
output on I/O failure. The reader reports allocation or I/O errors rather
than skipping an input record.

The native acceptance suite covers byte-exact output, physical line counts,
escaped duplicates, large objects, malformed records, file and stdin parity,
and exact and exceeded limits; see `tests/acceptance.zcr`. The historical
standalone benchmark harness has been retired with the native acceptance
corpus.
