# zjsonl: JSON Lines statistics

Build the checked CLI using the ordinary Zincar driver. It reads stdin,
so shell redirection works for files and pipes:

```sh
bin/zincar build experiments/real-project/zjsonl.zcr --safe --opt \
    --module-source experiments/real-project/jsonparse.zcr \
    --module-source experiments/real-project/jsonchars.zcr -o /tmp/zjsonl
printf '%s\n' 'null' 'true' '{"latency":1.4}' | /tmp/zjsonl
```

```json
{"lines":3,"valid":3,"blank":0,"invalid":0,"too_long":0,"null":1,"boolean":1,"number":0,"string":0,"array":0,"object":1}
```

One output object has a fixed key order. A final record need not end in LF;
CRLF is accepted. Empty or JSON-whitespace-only records count as blank,
and do not fail a batch. Malformed or overlong records count separately,
and processing resumes at the next physical record. Status: 0 for clean
input, 1 if any invalid or overlong record is seen (or output fails),
and 2 for an input read error (no partial summary).

Input lines are limited to 256 KiB excluding LF. The reused parser
limits nesting to 256 and rejects malformed UTF-8 and isolated escaped
surrogates. Numeric tokens are recognized without evaluating them, so a
decimal/exponent does not need floating-point arithmetic. Only the
top-level type is counted; no tree or line survives the next iteration.
The CLI contains no unsafe block. The parser and buffered reader reuse
bounded, caller- or frame-owned storage regardless of total stream size.

`./bin/zincar test acceptance` covers the checked and optimized native cases,
including refill and line-cap boundaries, malformed Unicode and numbers, no
final newline, and a real stdin read error. The historical standalone
oracle has been retired with the old toolchain.
