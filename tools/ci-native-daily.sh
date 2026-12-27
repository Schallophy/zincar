#!/usr/bin/env bash
# Split the native runner without changing how it selects suite variants.
# Prepared artifacts originate from the exact current tree in this CI attempt.
set -euo pipefail
export LC_ALL=C
mode=${1:-}
case "$mode" in
    inventory)
        [[ $# == 1 ]]
        work=$(mktemp -d)
        trap 'rm -rf -- "$work"' EXIT
        ./bin/zincar test --trust --list > "$work/full"
        ZINCAR_CI_PREPARED_BUILD_ONLY=1 ZINCAR_CI_STRICT_PARTITION=core ./bin/zincar test --list > "$work/core"
        ZINCAR_CI_PREPARED_BUILD_ONLY=1 ZINCAR_CI_STRICT_PARTITION=compiler ./bin/zincar test --list > "$work/compiler"
        ./bin/zincar test --list build native_driver > "$work/build"
        for lane in full core compiler build; do
            test -s "$work/$lane"
        done
        sort "$work/full" > "$work/expected"
        cat "$work/core" "$work/compiler" "$work/build" | sort > "$work/observed"
        cmp "$work/expected" "$work/observed"
        printf 'Suite inventory: %s entries covered exactly once.\n' "$(wc -l < "$work/full")"
        ;;
    pack)
        [[ $# == 2 && -n "${GITHUB_SHA:-}" && -n "${GITHUB_RUN_ID:-}" && -n "${GITHUB_RUN_ATTEMPT:-}" ]]
        directory=$2
        [[ $(git rev-parse HEAD) == "$GITHUB_SHA" && ! -e "$directory" && ! -L "$directory" ]]
        sh tools/checkout-bootstrap-cache.sh check
        [[ -d .build && ! -L .build ]]
        [[ -z $(find .build ! -type f ! -type d -print) ]]
        mkdir -p "$directory"
        printf '%s\n' "$GITHUB_SHA" "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT" > "$directory/revision"
        tar --exclude=.build/cold-export -cf "$directory/prepared.tar" .build
        (cd "$directory"; sha256sum revision prepared.tar > SHA256SUMS)
        ;;
    restore)
        [[ $# == 2 && -n "${GITHUB_SHA:-}" && -n "${GITHUB_RUN_ID:-}" && -n "${GITHUB_RUN_ATTEMPT:-}" ]]
        directory=$2
        [[ $(git rev-parse HEAD) == "$GITHUB_SHA" && ! -e .build && ! -L .build ]]
        awk '
            NR == 1 && NF == 2 && $2 == "revision" { next }
            NR == 2 && NF == 2 && $2 == "prepared.tar" { next }
            { invalid = 1 }
            END { if (invalid || NR != 2) exit 1 }
        ' "$directory/SHA256SUMS"
        (cd "$directory"; sha256sum -c --strict SHA256SUMS)
        receipt=$(printf '%s\n' "$GITHUB_SHA" "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT")
        [[ $receipt == "$(cat "$directory/revision")" ]]
        # The producer rejects non-regular entries and the received digest
        # binds the tar to that archive. Reject names outside the build tree.
        tar -tf "$directory/prepared.tar" | awk '
            !/^\.build\// || /(^|\/)\.\.(\/|$)/ { invalid = 1 }
            END { if (invalid || NR == 0) exit 1 }
        '
        tar -tvf "$directory/prepared.tar" | awk '
            !/^[-d]/ { invalid = 1 }
            END { if (invalid || NR == 0) exit 1 }
        '
        tar --no-same-owner -xf "$directory/prepared.tar"
        sh tools/checkout-bootstrap-cache.sh check
        ;;
    run)
        [[ $# == 2 ]]
        case "$2" in
            core|compiler)
                ZINCAR_CI_PREPARED_BUILD_ONLY=1 ZINCAR_CI_STRICT_PARTITION="$2" ./bin/zincar test -j 4
                ;;
            build)
                # Do NOT select prepared-only: the actual cold/empty checkout
                # and byte comparison assertions remain part of this lane.
                ./bin/zincar test -j 4 build native_driver
                ;;
            trust)
                # The cold gates reconstruct their own source toolchain and
                # compare it with the exact test pair used by all daily lanes.
                sh tools/native-trust-gates.sh linux-x86_64 "$PWD/.build/test/zincar1" "$PWD/.build/test/zincar-as"
                ;;
            *) exit 2 ;;
        esac
        ;;
    *) exit 2 ;;
esac
