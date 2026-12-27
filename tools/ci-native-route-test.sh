#!/usr/bin/env bash
# Synthetic Git history; verify that only known regular text edits narrow CI.
set -euo pipefail
helper=$(cd "$(dirname "$0")" && pwd -P)/ci-native-route.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
git init -q
git config user.name "CI test"
git config user.email "ci-test@example.invalid"
mkdir -p docs examples compiler tests rt lib .github/workflows
for file in README.md docs/quickstart.md examples/fib.zcr examples/hello.zcr compiler/opt.zcr tests/bytes.zcr rt/rt.zcr lib/source.zcr .github/workflows/ci.yml; do
    printf 'base\n' > "$file"
done
git add .
git commit -qm base
base=$(git rev-parse HEAD)
expect() {
    local wanted=$1 actual
    shift
    actual=$(bash "$helper" "$@")
    [[ $wanted == "$actual" ]] || { printf 'expected %s, got %s (%s)\n' "$wanted" "$actual" "$*" >&2; exit 1; }
}
push_edit() {
    local file=$1 wanted=$2 revision
    git checkout -q --detach "$base"
    printf 'changed\n' >> "$file"
    git add "$file"
    git commit -qm edit
    revision=$(git rev-parse HEAD)
    git checkout -q --detach "$base"
    expect "$wanted" push "$base" '' "$revision"
}
push_edit README.md daily
push_edit docs/quickstart.md daily
push_edit examples/fib.zcr daily
push_edit tests/bytes.zcr daily
push_edit examples/hello.zcr full
push_edit compiler/opt.zcr full
push_edit rt/rt.zcr full
push_edit lib/source.zcr full
push_edit .github/workflows/ci.yml full
git checkout -q --detach "$base"
git rm -q tests/bytes.zcr
git commit -qm deletion
deleted=$(git rev-parse HEAD)
git checkout -q --detach "$base"
expect full push "$base" '' "$deleted"
chmod +x tests/bytes.zcr
git update-index --chmod=+x tests/bytes.zcr
git commit -qm mode
mode=$(git rev-parse HEAD)
git checkout -q --detach "$base"
expect full push "$base" '' "$mode"
printf 'new\n' > unusual.txt
git add unusual.txt
git commit -qm unknown
unknown=$(git rev-parse HEAD)
git checkout -q --detach "$base"
expect full push "$base" '' "$unknown"
# A valid two-parent merge is required for the pull request event.
git checkout -q --detach "$base"
printf 'pr\n' >> README.md
git add README.md
git commit -qm pr
head=$(git rev-parse HEAD)
git checkout -q --detach "$base"
git merge --no-ff -qm merge "$head"
merge=$(git rev-parse HEAD)
git checkout -q --detach "$base"
expect daily pull_request "$base" "$head" "$merge"
expect full pull_request "$base" "$base" "$merge"
expect full pull_request "$base" "$head" "$head"
expect full push "$base" '' "$base"
expect full workflow_dispatch "$base" '' "$merge"
printf 'Native CI routing: synthetic history checks passed.\n'
