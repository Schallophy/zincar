# Bootstrap anchor 2026.12.14-fbcc640

- Language: v0
- Source commit: fbcc6405e8e19a1a7eb82e9715e3b38648f11105
- Frozen: 2026-12-14
- Source snapshot: `src/zincar` + `src/rt` (the compiler and the runtime it includes)
- Root of trust: the frozen Python seed (`seed/`, `cc/`) builds this anchor; no binaries are stored.
- Build: `bin/zincar` builds this snapshot with the Python seed, caches it in `.build/anchor/`, and uses it to build the current `zincar/`.
- Purpose: an advancing stage0. The next compiler source may use the features this anchor implements (`str`, content `==`, `len(str)`, ...), one generation after the feature was implemented here.
- Rule: never edit this directory. Cut a new anchor (`YYYY.MM.DD-<shortsha>`) and append it to `bootstrap.lock`'s `chain`.