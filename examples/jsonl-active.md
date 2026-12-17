# Streaming JSON Lines: set `active`

```sh
./bin/zincar build examples/jsonl-active.zcr --safe --opt -o /tmp/jsonl-active
printf '%s\n' '{"id":1,"nested":{"active":false}}' '{"id":2,"active":null}' | /tmp/jsonl-active
python3 -I -B tests/jsonl_active.py /tmp/jsonl-active
```

The filter requires one JSON object per physical line on stdin.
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

The first bad record stops processing with status 1 and a diagnostic on
stderr. The physical line number and, for malformed JSON or a duplicate
`active`, the 1-based byte column identify the failure. Earlier complete
records stay written; a bad input record itself is not emitted. A stdout
I/O error can interrupt any write, so this is not a guarantee of atomic
output on I/O failure. The reader reports allocation or I/O errors rather
than skipping an input record.

The local regression covers byte-exact output, physical line counts,
escaped duplicates, >256 KiB objects, malformed long records, real pipes
with split CRLF, and on POSIX intentionally unusable descriptors. For an
end-to-end native measurement that redirects all input/output and checks
every output byte, pass `--bench --mib 8 --runs 7` to the test runner. With a
similarly compiled fixed-capacity reference, pass `--reference /path/to/reference`
for paired runs. Timings include parsing, validation, field selection and
stdout writes, not just line scanning.
