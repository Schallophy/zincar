#!/usr/bin/env bash
# Classify a verified event tree using the helper from the base checkout.
# Only a small, explicit set of ordinary text edits may take the daily path.
set -euo pipefail
export LC_ALL=C
full() { printf '%s\n' full; exit 0; }
[[ $# == 4 ]] || full
event=$1 base=$2 head=$3 revision=$4
[[ $base =~ ^[0-9a-f]{40}$ && $revision =~ ^[0-9a-f]{40}$ ]] || full
[[ $base != "$revision" ]] || full
[[ $(git rev-parse HEAD 2>/dev/null) == "$base" ]] || full
header=$(git cat-file commit "$revision" 2>/dev/null) || full
parents=()
while IFS= read -r line; do
    [[ -n $line ]] || break
    if [[ $line == 'parent '* ]]; then parents+=("${line#parent }"); fi
done <<< "$header"
case "$event" in
    pull_request)
        [[ $head =~ ^[0-9a-f]{40}$ && ${#parents[@]} == 2 &&
           ${parents[0]} == "$base" && ${parents[1]} == "$head" ]] || full ;;
    push)
        # Multi-commit pushes or events with a stale first parent stay full.
        [[ ${#parents[@]} -ge 1 && ${parents[0]} == "$base" ]] || full ;;
    *) full ;;
esac

# Raw NUL-separated changes include type/mode changes and both rename paths.
# No failure of Git or handling an unexpected path may select fewer hosts.
delta=$(mktemp)
trap 'rm -f -- "$delta"' EXIT
git diff --raw -z --no-abbrev --no-renames --no-ext-diff --no-textconv \
    --ignore-submodules=none "$base" "$revision" -- > "$delta" || full
[[ -s $delta ]] || full
count=0
while IFS= read -r -d '' meta; do
    IFS= read -r -d '' path || full
    [[ $meta =~ ^:(100644|000000)\ 100644\ [0-9a-f]{40}\ [0-9a-f]{40}\ (M|A)$ ]] || full
    [[ $path =~ ^[A-Za-z0-9_-]+(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*([.][A-Za-z0-9_-]+)?$ ]] || full
    # Platform, ABI, CI, trust, compiler, runtime and unknown files are full.
    # Narrative docs are deliberately explicit; executable docs are tested
    # by the native docs suite. The high-level semantic tests below contain
    # no native-host acceptance or bootstrap assertions.
    case "$path" in
        README.md|ARCHITECTURE.md|docs/quickstart.md|docs/repository-map.md|docs/formatting.md|docs/language-alignment.md|docs/translation.md|examples/*.zcr|tests/bytes.zcr|tests/data.zcr|tests/f32_format.zcr|tests/f32_parse.zcr|tests/f64_format.zcr|tests/f64_parse.zcr|tests/math.zcr|tests/transcend.zcr|tests/docs.zcr|tests/fmt.zcr|tests/semantics.zcr|tests/stdlib.zcr) ;;
        *) full ;;
    esac
    # Bootstrap's hello source has special acceptance obligations.
    [[ $path != examples/hello.zcr && $path != examples/hello-checked.zcr ]] || full
    count=$((count + 1))
done < "$delta"
[[ $count -gt 0 ]] || full
printf '%s\n' daily
