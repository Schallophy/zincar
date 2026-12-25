#!/bin/sh
# Reuse only a successful full PR check of the *identical* merged Git tree.
# This is a pre-compiler CI metadata check, not a test result or a trust proof.
set -eu
export LC_ALL=C
deny() { printf '%s\n' "No exact PR proof: $*" >&2; exit 1; }
repo=Schallophy/zincar
repo_id=1500105818
before=${1:-}
revision=${2:-}
valid_sha() { printf '%s\n' "$1" | grep -Eq '^[0-9a-f]{40}$'; }
valid_sha "$before" && valid_sha "$revision" || deny 'invalid push coordinates'
[ "${GITHUB_EVENT_NAME:-}" = push ] &&
    [ "${GITHUB_REF:-}" = refs/heads/main ] &&
    [ "${GITHUB_REPOSITORY_ID:-}" = "$repo_id" ] &&
    [ "${GITHUB_REPOSITORY:-}" = "$repo" ] &&
    [ "${GITHUB_SHA:-}" = "$revision" ] || deny 'not an upstream main push'
[ "$(git rev-parse HEAD)" = "$revision" ] || deny 'checkout differs from push'
# More than one first-parent commit or an unrecognized push requires the full
# main workflow. The PR proof must have tested exactly this first parent.
parents=$(git show -s --format=%P "$revision")
[ "${parents%% *}" = "$before" ] && [ -n "$parents" ] || deny 'push is not one first-parent commit'
git cat-file -e "$before^{commit}" || deny 'previous main commit unavailable'
tree=$(git rev-parse "$revision^{tree}")
valid_sha "$tree" || deny 'invalid tree'
# Do not reuse results for changes to the trust root, launcher, workflow,
# verification machinery or other bootstrap-critical inputs. Keep this
# conservative even if those PRs happened to run the full cold path.
if ! git diff --quiet "$before" "$revision" -- \
    .github bootstrap seed cc asm0 rt ir limits bootstrap.lock bin zincarc \
    tools tests/bootstrap.zcr tests/ci_source_install.py tests/ci_linux_phases.py \
    tests/ci_windows_phases.py tests/windows_install.py compiler/limits.zcr examples/hello.zcr; then
    deny 'bootstrap, CI, launcher or other protected inputs changed'
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
# Association must be unique and identify this exact merge commit, upstream
# base and head repository; never trust a PR number in a commit message.
gh api "repos/$repo/commits/$revision/pulls?per_page=100" > "$work/pulls" || deny 'PR association unavailable'
jq -e --arg sha "$revision" --argjson id "$repo_id" '
  if type != "array" or length >= 100 then error("incomplete PR associations") else . end |
  [.[] | select(.merge_commit_sha == $sha and .merged_at != null and
                 .base.ref == "main" and .base.repo.id == $id and .head.repo.id == $id)]
  | if length == 1 then .[0] else error("nonunique merged PR") end
' "$work/pulls" > "$work/pr" || deny 'no unique upstream merged PR'
number=$(jq -er '.number | select(type == "number" and . > 0 and floor == .)' "$work/pr") || deny 'invalid PR number'
head=$(jq -er '.head.sha' "$work/pr") || deny 'no PR head'
valid_sha "$head" || deny 'invalid PR head'
# Only the upstream Zincar CI workflow on a real PR can establish reuse.
gh api "repos/$repo/actions/workflows/ci.yml/runs?head_sha=$head&event=pull_request&status=success&per_page=20" > "$work/runs" || deny 'PR runs unavailable'
jq -er --arg head "$head" --argjson id "$repo_id" '
  .workflow_runs | map(select(.path == ".github/workflows/ci.yml" and
    .event == "pull_request" and .status == "completed" and .conclusion == "success" and
    .head_sha == $head and .repository.id == $id and .head_repository.id == $id and
    (.id|type) == "number" and (.run_attempt|type) == "number" and .id > 0 and .run_attempt > 0))
  | sort_by(.id) | reverse | .[:5][] | [.id,.run_attempt] | @tsv
' "$work/runs" > "$work/candidates" || deny 'no completed upstream PR run'
while IFS="$(printf '\t')" read -r run attempt; do
    case "$run:$attempt" in *[!0-9:]*|:*|*:) continue;; esac
    # Require every named platform to have actually succeeded in this exact
    # attempt; a skipped, neutral, cancelled, missing or duplicated job never
    # proves full coverage. Explicit partial reruns conservatively fall back.
    gh api "repos/$repo/actions/runs/$run/attempts/$attempt/jobs?per_page=100" > "$work/jobs" || continue
    jq -e --arg head "$head" --argjson run "$run" --argjson attempt "$attempt" '
      .jobs as $jobs |
      (([$jobs[].name] | sort) == (["CI scope (auxiliary)","Linux x86-64","Windows x64","macOS arm64","macOS x86-64"] | sort) or
       ([$jobs[].name] | sort) == (["CI scope (auxiliary)","Linux x86-64","Linux x86-64 / full","Windows x64","macOS arm64","macOS x86-64"] | sort)) and
      all($jobs[]; .head_sha == $head and .run_id == $run and .run_attempt == $attempt and
        .status == "completed" and .conclusion == "success" and (.id|type) == "number" and .id > 0)
    ' "$work/jobs" >/dev/null || continue
    scope=$(jq -er '.jobs[] | select(.name == "CI scope (auxiliary)") | .id' "$work/jobs") || continue
    gh api "repos/$repo/actions/jobs/$scope/logs" --allow-escape-sequences > "$work/scope" || continue
    # The trusted classifier logs this after resolving the actual merge ref,
    # checking both parents and scheduling the native checks. The workflow
    # itself is unchanged by the PR, and the platform jobs verify that SHA.
    proof="ZINCAR_PR_PROOF number=$number head=$head base=$before tree=$tree run=$run attempt=$attempt"
    count=$(sed -E 's/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+Z //' "$work/scope" | tr -d '\r' | grep -Fxc "$proof" || :)
    [ "$count" = 1 ] || continue
    printf 'Reused exact PR #%s tree %s from successful CI run %s attempt %s; all four native checks truly ran. https://github.com/Schallophy/zincar/actions/runs/%s\n' "$number" "$tree" "$run" "$attempt"
    exit 0
done < "$work/candidates"
deny 'no successful full run with an exact merge-tree proof'
