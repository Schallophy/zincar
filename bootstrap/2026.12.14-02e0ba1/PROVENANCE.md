# Bootstrap anchor 2026.12.14-02e0ba1

- Language: v0
- Source commit: 02e0ba1995bed986f6abe3cec9a6f5cc07982e72
- Frozen: 2026-12-14
- Source snapshot: `src/zincar` + `src/rt` (the compiler and the runtime it includes)
- Root of trust: the previous anchor (2026.12.14-fbcc640) builds this one; no binaries are stored.
- Build: `bin/zincar` builds the chain in `bootstrap.lock` order, caches it in `.build/anchor/`, and uses the last anchor to build the current `zincar/`.
- Purpose: advances the floor past the string type checks, `[N]str`/`[]str`, null-string semantics, and the LICM multiple-back-edge fix. The next source may use these features and the corrected optimizer.
- Rule: never edit this directory. Cut a new anchor (`YYYY.MM.DD-<shortsha>`) and append it to `bootstrap.lock`'s `chain`.
