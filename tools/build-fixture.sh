#!/bin/sh
# Run the CLI build suite in private source trees without Python.
#
# Usage: sh tools/build-fixture.sh EXECUTABLE TOOLS SCRATCH TARGET PATH EXTRA_ARG [prepared-only]
set -eu
export LC_ALL=C
[ "$#" -ge 6 ] && [ "$#" -le 7 ] || {
    printf '%s\n' 'invalid build fixture invocation' >&2
    exit 2
}
executable=$1
tools=$2
scratch=$3
target=$4
path=$5
extra_arg=$6
prepared_only=0
if [ "$#" -eq 7 ]; then
    [ "$7" = prepared-only ] || { printf '%s\n' 'invalid build fixture invocation' >&2; exit 2; }
    prepared_only=1
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"

stage_tree() {
    st_fixture=$1
    mkdir -p "$st_fixture"
    for st_name in bin bootstrap compiler examples lib rt tests tools; do
        [ -d "$root/$st_name" ] || continue
        if [ "$st_name" = bootstrap ]; then
            mkdir -p "$st_fixture/bootstrap"
            cp -R "$root/bootstrap/native" "$st_fixture/bootstrap/native"
        else
            cp -R "$root/$st_name" "$st_fixture/$st_name"
        fi
    done
    mkdir -p "$st_fixture/seed"
    cp "$root/seed/limits.zcr" "$st_fixture/seed/limits.zcr"
}

cache_valid() {
    cv_tree=$1
    (cd "$cv_tree" && /bin/sh tools/checkout-bootstrap-cache.sh check) >/dev/null 2>&1
}

copy_verified_cache() {
    cvc_tree=$1
    case "$target" in
        linux-x86_64) cvc_suffix= ;;
        macos-x86_64) cvc_suffix=.macos ;;
        macos-aarch64) cvc_suffix=.aarch64 ;;
        *) return 1 ;;
    esac
    mkdir -p "$cvc_tree/.build/test"
    for cvc_name in \
        "native-checkout.$target.sha256" "native-checkout.$target.sources" \
        "zincar1$cvc_suffix" "zincar1.base$cvc_suffix" "zincar-as$cvc_suffix" \
        test/zincar1 test/zincar-as test/zincar-be; do
        [ -f "$root/.build/$cvc_name" ] && [ ! -L "$root/.build/$cvc_name" ] || {
            printf 'prepared checkout input is not a regular file: %s\n' "$root/.build/$cvc_name" >&2
            return 1
        }
        cp -p "$root/.build/$cvc_name" "$cvc_tree/.build/$cvc_name"
    done
    for cvc_name in \
        "zincar1$cvc_suffix" "zincar1.base$cvc_suffix" "zincar-as$cvc_suffix" \
        test/zincar1 test/zincar-as test/zincar-be; do
        [ -f "$root/.build/$cvc_name.origin" ] && [ ! -L "$root/.build/$cvc_name.origin" ] || {
            printf 'prepared checkout input is not a regular file: %s\n' "$root/.build/$cvc_name.origin" >&2
            return 1
        }
        cp -p "$root/.build/$cvc_name.origin" "$cvc_tree/.build/$cvc_name.origin"
    done
    cache_valid "$cvc_tree" || {
        printf '%s\n' 'private prepared checkout does not match its source receipt' >&2
        return 1
    }
}

directory=$(mktemp -d "$scratch/build-tree.XXXXXX")
cleanup() { rm -rf -- "$directory"; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
directory=$(CDPATH= cd -- "$directory" && pwd -P)

if { [ "$target" = linux-x86_64 ] || [ "$target" = macos-x86_64 ] || [ "$target" = macos-aarch64 ]; } && cache_valid "$root"; then
    roles="cold-only warm-invalidate-only warm-cli-only"
    if [ "$prepared_only" = 1 ]; then roles="warm-invalidate-only warm-cli-only"; fi
    jobs=""
    for role in $roles; do
        fixture="$directory/$role-tree"
        private="$directory/$role-scratch"
        stage_tree "$fixture"
        if [ -e "$fixture/.build" ]; then
            printf '%s\n' 'independent build fixture was not initially clean' >&2
            exit 1
        fi
        mkdir -p "$private"
        case "$role" in
            warm-invalidate-only|warm-cli-only)
                copy_verified_cache "$fixture"
                ;;
        esac
        (cd "$fixture" && "$executable" "$tools" "$private" "$target" "$path" "$extra_arg" "$role") \
            >"$directory/$role.log" 2>&1 &
        jobs="$jobs $role:$!"
    done
    status=0
    for job in $jobs; do
        role=${job%%:*}
        pid=${job#*:}
        rc=0
        wait "$pid" || rc=$?
        printf '%s\n' "--- independent build lane $role (exit $rc) ---"
        cat "$directory/$role.log"
        if [ "$rc" != 0 ]; then status=$rc; fi
    done
    [ "$status" = 0 ] || exit "$status"
    if [ "$prepared_only" = 1 ]; then
        printf '%s\n' 'NOT RUN: four independent empty-checkout cold build assertions and cold/warm byte comparison; the protected main predecessor producer and full cold suite retain this proof'
        exit 0
    fi
    cmp -s "$directory/warm-invalidate-only-scratch/h1" "$directory/warm-cli-only-scratch/h1" || {
        printf '%s\n' 'independent warm build artifacts differ' >&2
        exit 1
    }
    cmp -s "$directory/cold-only-scratch/h1" "$directory/warm-invalidate-only-scratch/h1" || {
        printf '%s\n' 'cold and prepared native build output differ' >&2
        exit 1
    }
    printf '%s\n' 'PASS: independent cold and prepared build artifacts are byte-identical'
    exit 0
fi

if [ "$prepared_only" = 1 ]; then
    printf '%s\n' 'prepared-only build requires a verified native current checkout' >&2
    exit 1
fi
printf '%s\n' 'build fixture: no verified prepared pair, using full serial suite'
fixture="$directory/source"
stage_tree "$fixture"
(cd "$fixture" && "$executable" "$tools" "$scratch" "$target" "$path" "$extra_arg")
