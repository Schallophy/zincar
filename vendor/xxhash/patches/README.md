# Persistent manual patches for xxHash

`0001-upstream-provenance.patch` records the pinned upstream URL, commit and
translated subset in the generated source header. This is the only manual edit;
it is captured automatically from `baseline/xxhash.zcr` -> `src/xxhash.zcr` and
replayed by `vendor/tools/text-patch.sh apply`.

No semantic patches are needed for the current XXH32/XXH64 scalar subset: the
converter output compiles with the pinned Zincar compiler and passes the
differential tests in `vendor/xxhash/tests/`. Elements intentionally excluded
from this snapshot (streaming state APIs, XXH3, SIMD/dispatch, xxhsum CLI) are
not silently dropped from C semantics; they are excluded by explicit upstream
configuration macros in `vendor/xxhash/convert.sh` and tracked in `vendor.lock`.
