#!/bin/sh
# Isolated router tests for the metadata contract; never publish CI evidence.
set -eu
export LC_ALL=C
script=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)/ci_reuse_main.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/repo" "$work/bin" "$work/metadata"
cd "$work/repo"
git init -q
git config user.email router@example.invalid
git config user.name 'CI router fixture'
mkdir compiler
printf 'base\n' > compiler/main.zcr
git add compiler
git commit -qm base
before=$(git rev-parse HEAD)
printf 'candidate\n' > compiler/main.zcr
git commit -qam candidate
revision=$(git rev-parse HEAD)
tree=$(git rev-parse HEAD^{tree})
head=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
number=12
run=314
attempt=1
export GITHUB_EVENT_NAME=push GITHUB_REF=refs/heads/main GITHUB_REPOSITORY_ID=1500105818
export GITHUB_REPOSITORY=Schallophy/zincar GITHUB_SHA="$revision"
export METADATA="$work/metadata"
jq -n --arg sha "$revision" --arg head "$head" --argjson n "$number" '
  [{number:$n,merge_commit_sha:$sha,merged_at:"2026-01-01T00:00:00Z",
    base:{ref:"main",repo:{id:1500105818}},head:{sha:$head,repo:{id:1500105818}}}]
' > "$METADATA/pulls"
jq -n --arg head "$head" --argjson run "$run" --argjson attempt "$attempt" '
  {workflow_runs:[{id:$run,run_attempt:$attempt,path:".github/workflows/ci.yml",
  event:"pull_request",status:"completed",conclusion:"success",head_sha:$head,
  repository:{id:1500105818},head_repository:{id:1500105818}}]}
' > "$METADATA/runs"
jq -n --arg head "$head" --argjson run "$run" --argjson attempt "$attempt" '
  {jobs:(["CI scope (auxiliary)","Linux x86-64","Windows x64","macOS arm64","macOS x86-64","Linux x86-64 / full","CI tool unit tests (auxiliary)"]
  | to_entries | map({id:(.key+11),name:.value,head_sha:$head,run_id:$run,
    run_attempt:$attempt,status:"completed",conclusion:"success"}))}
' > "$METADATA/jobs"
printf '2026-01-01T00:00:00.12345Z ZINCAR_PR_PROOF number=%s head=%s base=%s tree=%s run=%s attempt=%s\n' \
    "$number" "$head" "$before" "$tree" "$run" "$attempt" > "$METADATA/scope"
cat > "$work/bin/gh" <<'FAKE'
#!/bin/sh
set -eu
[ "$1" = api ] || exit 2
case "$2" in
    */commits/*/pulls*) file=pulls ;;
    */actions/workflows/ci.yml/runs*) file=runs ;;
    */actions/runs/314/attempts/1/jobs*) file=jobs ;;
    */actions/jobs/11/logs) file=scope ;;
    *) exit 2 ;;
esac
case "${CASE:-}/$file" in
    unavailable/*) exit 1 ;;
    no_pr/pulls) printf '[]\n' ;;
    ambiguous_pr/pulls) jq '. + .' "$METADATA/$file" ;;
    wrong_pr/pulls) jq '.[0].merge_commit_sha = "ffffffffffffffffffffffffffffffffffffffff"' "$METADATA/$file" ;;
    wrong_repo/runs) jq '.workflow_runs[0].repository.id = 1' "$METADATA/$file" ;;
    wrong_workflow/runs) jq '.workflow_runs[0].path = ".github/workflows/other.yml"' "$METADATA/$file" ;;
    wrong_event/runs) jq '.workflow_runs[0].event = "push"' "$METADATA/$file" ;;
    skipped/jobs) jq '.jobs[1].conclusion = "skipped"' "$METADATA/$file" ;;
    failure/jobs) jq '.jobs[2].conclusion = "failure"' "$METADATA/$file" ;;
    missing/jobs) jq 'del(.jobs[3])' "$METADATA/$file" ;;
    duplicate/jobs) jq '.jobs[4] = .jobs[3]' "$METADATA/$file" ;;
    wrong_attempt/jobs) jq '.jobs[4].run_attempt = 2' "$METADATA/$file" ;;
    aggregate_missing/jobs) jq 'del(.jobs[5])' "$METADATA/$file" ;;
    aggregate_failed/jobs) jq '.jobs[5].conclusion = "failure"' "$METADATA/$file" ;;
    aggregate_skipped/jobs) jq '.jobs[5].conclusion = "skipped"' "$METADATA/$file" ;;
    units_missing/jobs) jq 'del(.jobs[6])' "$METADATA/$file" ;;
    units_failed/jobs) jq '.jobs[6].conclusion="failure"' "$METADATA/$file" ;;
    units_skipped/jobs) jq '.jobs[6].conclusion="skipped"' "$METADATA/$file" ;;
    units_duplicate/jobs) jq '.jobs += [.jobs[6]]' "$METADATA/$file" ;;
    aggregate_shards/jobs) jq 'del(.jobs[5]) | .jobs += [(.jobs[1] | .id = 30 | .name = "Linux x86-64 / strict-core"),(.jobs[1] | .id = 38 | .name = "Linux x86-64 / strict-compiler"),(.jobs[1] | .id = 37 | .name = "Linux x86-64 / strict-build"),(.jobs[1] | .id = 31 | .name = "Linux x86-64 / installed-jit"),(.jobs[1] | .id = 32 | .name = "Linux x86-64 / installed-core-a"),(.jobs[1] | .id = 33 | .name = "Linux x86-64 / installed-core-b1"),(.jobs[1] | .id = 39 | .name = "Linux x86-64 / installed-core-b2"),(.jobs[1] | .id = 34 | .name = "Linux x86-64 / extra-a"),(.jobs[1] | .id = 35 | .name = "Linux x86-64 / extra-b"),(.jobs[1] | .id = 36 | .name = "Linux x86-64 / extra-c"),(.jobs[1] | .id = 40 | .name = "Linux x86-64 / extra-d"),(.jobs[1] | .id = 41 | .name = "Linux x86-64 / extra-e")]' "$METADATA/$file" ;;
    wrong_tree/scope) sed -E 's/tree=[0-9a-f]{40}/tree=ffffffffffffffffffffffffffffffffffffffff/' "$METADATA/$file" ;;
    wrong_base/scope) sed -E 's/base=[0-9a-f]{40}/base=ffffffffffffffffffffffffffffffffffffffff/' "$METADATA/$file" ;;
    wrong_head/scope) sed -E 's/head=[0-9a-f]{40}/head=ffffffffffffffffffffffffffffffffffffffff/' "$METADATA/$file" ;;
    wrong_number/scope) sed 's/number=12/number=13/' "$METADATA/$file" ;;
    stale_attempt/scope) sed 's/attempt=1/attempt=2/' "$METADATA/$file" ;;
    duplicate_proof/scope) cat "$METADATA/$file" "$METADATA/$file" ;;
    absent_proof/scope) printf 'no proof\n' ;;
    *) cat "$METADATA/$file" ;;
esac
FAKE
chmod +x "$work/bin/gh"
export PATH="$work/bin:$PATH"
passes=0
result=$(CASE=exact sh "$script" "$before" "$revision")
case "$result" in *"Reused exact PR #12 tree $tree"*) :;; *) exit 1;; esac
passes=$((passes+1))
for scenario in unavailable no_pr ambiguous_pr wrong_pr wrong_repo wrong_workflow wrong_event skipped failure missing duplicate wrong_attempt aggregate_missing aggregate_failed aggregate_skipped units_missing units_failed units_skipped units_duplicate aggregate_shards wrong_tree wrong_base wrong_head wrong_number stale_attempt duplicate_proof absent_proof; do
    if CASE="$scenario" sh "$script" "$before" "$revision" > "$work/out" 2>&1; then
        echo "Unexpected reuse for $scenario" >&2
        exit 1
    fi
    passes=$((passes+1))
done
if GITHUB_REF=refs/heads/topic CASE=exact sh "$script" "$before" "$revision" >/dev/null 2>&1; then
    echo 'Unexpected reuse outside main' >&2; exit 1
fi
passes=$((passes+1))
if CASE=exact sh "$script" "$head" "$revision" >/dev/null 2>&1; then
    echo 'Unexpected reuse for unrelated first parent' >&2; exit 1
fi
passes=$((passes+1))
mkdir tools
printf 'protected change\n' > tools/fixture
git add tools
git commit -qm protected
protected=$(git rev-parse HEAD)
if GITHUB_SHA="$protected" CASE=exact sh "$script" "$revision" "$protected" >/dev/null 2>&1; then
    echo 'Unexpected reuse for protected input' >&2; exit 1
fi
passes=$((passes+1))
echo "MAIN REUSE PASS: $passes exact-proof and fail-closed cases"
