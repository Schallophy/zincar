#!/bin/sh
# Exercise the actual inline plan and summary steps using isolated metadata.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir "$work/bin"
extract() {
    awk -v name="$1" '
        $0 == "      - name: " name { found=1; next }
        found && $0 == "        run: |" { body=1; next }
        body && /^          / { print substr($0,11); next }
        body { exit }
    ' "$root/.github/workflows/ci.yml" > "$2"
    test -s "$2"
}
extract 'Select independent daily Linux lanes' "$work/plan"
extract 'Require every scheduled Linux lane' "$work/summary"
export GITHUB_OUTPUT="$work/output" GITHUB_STEP_SUMMARY="$work/step-summary"
export GITHUB_REPOSITORY=example/zincar GITHUB_RUN_ID=12 GITHUB_RUN_ATTEMPT=2
export HEAD_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export JOBS_JSON="$work/jobs.json"
cat > "$work/bin/gh" <<'EOF'
#!/bin/sh
set -eu
test "$1" = api
test "$2" = 'repos/example/zincar/actions/runs/12/attempts/2/jobs?per_page=100'
cat "$JOBS_JSON"
EOF
chmod +x "$work/bin/gh"
export PATH="$work/bin:$PATH"
full='["full"]'
shards='["strict-core","strict-compiler","strict-build","installed-jit","installed-core-a","installed-core-b1","installed-core-b2","extra-a","extra-b","extra-c","extra-d","extra-e"]'
plan_case() {
    : > "$GITHUB_OUTPUT"
    GITHUB_EVENT_NAME="$1" LINUX="$2" COLD="$3" PREDECESSOR="$4" bash "$work/plan"
    test "$(cat "$GITHUB_OUTPUT")" = "lanes=$5"
}
plan_case pull_request run skip pin "$shards"
plan_case pull_request run skip '' "$full"
plan_case pull_request run run pin "$full"
plan_case pull_request skip skip pin "$full"
plan_case push run skip pin "$full"
plan_case schedule run run '' "$full"
# The script's full inventory must equal the union of all five extra lanes,
# including multiplicity. Each lane must be nonempty and Linux-only.
bash "$root/tools/ci_posix_extra.sh" linux-x86_64 --list | LC_ALL=C sort > "$work/all-extra"
for lane in extra-a extra-b extra-c extra-d extra-e; do
    bash "$root/tools/ci_posix_extra.sh" linux-x86_64 --list "$lane" > "$work/$lane"
    test -s "$work/$lane"
done
cat "$work/extra-a" "$work/extra-b" "$work/extra-c" "$work/extra-d" "$work/extra-e" | LC_ALL=C sort > "$work/partition-extra"
cmp "$work/all-extra" "$work/partition-extra"
if bash "$root/tools/ci_posix_extra.sh" macos-aarch64 --list extra-a >/dev/null 2>&1 ||
   bash "$root/tools/ci_posix_extra.sh" linux-x86_64 --list unknown >/dev/null 2>&1; then
    echo 'Unexpected extra shard selection' >&2
    exit 1
fi
jobs() {
    jq -n --argjson lanes "$1" --arg head "$HEAD_SHA" '
        {jobs: ([$lanes[] | {name:("Linux x86-64 / " + .),head_sha:$head,
          run_id:12,run_attempt:2,status:"completed",conclusion:"success"}] +
          [{name:"CI tool unit tests (auxiliary)",head_sha:$head,run_id:12,run_attempt:2,
            status:"completed",conclusion:"success"}])}
    ' > "$JOBS_JSON"
}
summary() {
    unit=success
    if [ "$2" = skip ]; then unit=skipped; fi
    SCOPE_RESULT="$1" LINUX_SELECTION="$2" LINUX_RESULT="$3" LINUX_PLAN="$4" \
        UNIT_RESULT="${5:-$unit}" bash "$work/summary"
}
reject() {
    if summary "$@" >/dev/null 2>&1; then
        echo 'Unexpected successful Linux summary' >&2
        exit 1
    fi
}
jobs "$full"
summary success run success "$full"
summary failure run success "$full"
jobs "$shards"
summary success run success "$shards"
reject success run failure "$shards"
reject success run cancelled "$shards"
reject success run success "$full"
reject success run success '["strict","extra"]'
reject success run success '["strict","installed","extra"]'
reject success run success '["strict","installed-jit","installed-core-a","installed-core-b","extra"]'
reject success run success '["strict","installed-jit","installed-core-a","installed-core-b","extra-a","extra-b","extra-c"]'
reject success run success '["strict-core","strict-build","installed-jit","installed-core-a","installed-core-b","extra-a","extra-b","extra-c"]'
reject success run success '["strict-core","strict-compiler","strict-build","installed-jit","installed-core-a","installed-core-b1","installed-core-b2","extra-a","extra-b","extra-c"]'
reject success run success "$shards" skipped
reject success run success "$shards" failure
for mutation in 'del(.jobs[1])' '.jobs[1].conclusion="failure"' \
    '.jobs[1].conclusion="skipped"' '.jobs[1].run_attempt=1' \
    '.jobs[1].head_sha="wrong"' '.jobs += [.jobs[0]]'; do
    jobs "$shards"
    jq "$mutation" "$JOBS_JSON" > "$work/mutated"
    mv "$work/mutated" "$JOBS_JSON"
    reject success run success "$shards"
done
for mutation in 'del(.jobs[-1])' '.jobs[-1].conclusion="skipped"' \
    '.jobs[-1].conclusion="failure"' '.jobs[-1].run_attempt=1' \
    '.jobs[-1].head_sha="wrong"' '.jobs += [.jobs[-1]]'; do
    jobs "$shards"
    jq "$mutation" "$JOBS_JSON" > "$work/mutated"
    mv "$work/mutated" "$JOBS_JSON"
    reject success run success "$shards"
done
jobs "$full"
reject success run success "$full" skipped
summary success skip skipped "$full"
reject success skip success "$full"
reject failure skip skipped "$full"
echo 'LINUX SUMMARY PASS: daily, full, explicit skip and failed/missing lane cases'
