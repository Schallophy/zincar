#!/bin/sh
# Source bootstrap and installation entry.
set -eu
export LC_ALL=C
# Do not let developer replay overrides change the source-only entry's
# verification or publication destinations.
unset ZINCAR_NATIVE_EXPORT ZINCAR_NATIVE_INPUT_MANIFEST ZINCAR_BOOTSTRAP_A64_OUTPUT ZINCAR_BOOTSTRAP_INTEL_OUTPUT ZINCAR_BOOTSTRAP_WIN_OUTPUT
help() {
    printf '%s\n' 'Usage: sh tools/bootstrap.sh [MODE] [--verbose]' \
        '  --install-to DIRECTORY      Build, verify and install standalone Zincar' \
        '  --install                   Install checkout-local development tools' \
        '  --cold                      Verify from hex and retain the verified local export' \
        '  --no-cache                  Do not retain a cold export' \
        '  --audit                     Replay two independent source roots' \
        '  --toolchain NEW_DIRECTORY   Rebuild and export verified compiler and assembler' \
        '  --local-toolchain DIRECTORY Reuse a matching local export or rebuild it' \
        '  --verify-sources MANIFEST    Check an exact source inventory' \
        '  --manifest-only             Print source inventory'
}
usage() {
    help >&2
    exit 2
}
mode=${1:---cold}
verbose=0
retain=1
case "$mode" in
    -h|--help) help; exit 0 ;;
    --install|--cold|--audit|--manifest-only) if [ "$#" -gt 0 ]; then shift; fi ;;
    --install-to) [ "$#" -ge 2 ] || usage; install_dir=$2; shift 2 ;;
    --verify-sources)
        [ "$#" -eq 2 ] || usage
        manifest="$(CDPATH= cd -- "$(dirname -- "$2")" && pwd -P)/$(basename -- "$2")"
        shift 2 ;;
    --toolchain|--local-toolchain)
        [ "$#" -ge 2 ] || usage
        dest="$(CDPATH= cd -- "$(dirname -- "$2")" && pwd -P)/$(basename -- "$2")"
        [ ! -e "$dest" ] && [ ! -L "$dest" ] || { echo 'Output already exists.' >&2; exit 2; }
        shift 2 ;;
    *) usage ;;
esac
for option do
    case "$option" in
        --verbose) verbose=1 ;;
        --no-cache) [ "$mode" = --cold ] || usage; retain=0 ;;
        *) usage ;;
    esac
done
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "$mode" = --install-to ]; then
    # The distribution installer owns prerequisite checks and publication.
    # Windows Git Bash uses this same entry before the POSIX host dispatch.
    if [ "$verbose" = 1 ]; then
        exec /bin/sh "$root/tools/package-native.sh" --verbose install --from-local "$install_dir"
    fi
    exec /bin/sh "$root/tools/package-native.sh" install --from-local "$install_dir"
fi
case "$(uname -s):$(uname -m)" in
    Linux:x86_64) audit_script=tests/replay.sh; target=linux-x86_64 ;;
    Darwin:arm64) audit_script=tests/replay_seed0_macos_arm64.sh; target=macos-aarch64 ;;
    Darwin:x86_64) audit_script=tests/replay_seed0_macos_x86_64.sh; target=macos-x86_64 ;;
    *) printf '%s\n' 'This host does not have a native source bootstrap.' >&2; exit 2 ;;
esac
if [ "$mode" = --install ]; then
    if [ "$verbose" = 1 ]; then
        exec /bin/sh "$root/tools/install-posix.sh" --verbose
    fi
    exec /bin/sh "$root/tools/install-posix.sh"
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
start=$(date +%s)
staged="$work/source"
inventory() (
    cd "$root"
    # A fixed set of source directories, not a recursive checkout copy.
    # Refuse redirected input directories and symlinks; no installed tools,
    # caches, historical production anchors or generated artifacts enter.
    for dir in compiler lib rt examples bootstrap bootstrap/native tools; do
        [ -d "$dir" ] && [ ! -L "$dir" ] || { echo "Expected a source directory: $dir" >&2; exit 1; }
    done
    find compiler lib rt examples bootstrap/native -type l -print > "$work/symlinks"
    if [ -s "$work/symlinks" ]; then
        echo 'Source trees must not contain symbolic links:' >&2
        cat "$work/symlinks" >&2
        exit 1
    fi
    find compiler lib rt examples -type f \( -name '*.zcr' -o -name '*.modules' \) -print > "$work/inputs"
    find bootstrap/native -type f \( -name '*.zcr' -o -name '*.modules' -o -name '*.hex' -o -name '*.hex0' -o -name '*.hex1' -o -name '*.s' -o -name '*.as1' -o -name '*.sh' -o -name '*.ps1' -o -name '*.md' \) -print >> "$work/inputs"
    # Record both orchestrators as source inputs on every native host.
    for file in tools/bootstrap.sh tools/bootstrap.ps1; do
        [ -f "$file" ] && [ ! -L "$file" ] || { echo "Invalid source: $file" >&2; exit 1; }
        printf '%s\n' "$file" >> "$work/inputs"
    done
    sort "$work/inputs" > "$work/sorted"
    uniq -d "$work/sorted" > "$work/duplicates"
    [ ! -s "$work/duplicates" ] || { echo 'Duplicate source inventory entries.' >&2; exit 1; }
)
inventory
# Both staging and hashing consume the same ordered list. Each file remains
# independently checked, including a NUL-free valid UTF-8 boundary.
while IFS= read -r file; do
    printf '%s\000' "$file"
done < "$work/sorted" > "$work/hash-inputs"
# Feed the exact sorted inventory to the host hasher in batches; xargs
# preserves argument boundaries and order, and propagates a failed batch.
# This does not change any source digest or the manifest format.
hash_inventory() (
    cd "$1"
    case "$target" in
        linux-*) xargs -0 sha256sum < "$work/hash-inputs" ;;
        *) xargs -0 shasum -a 256 < "$work/hash-inputs" ;;
    esac
)
if [ "$mode" = --manifest-only ]; then
    hash_inventory "$root"
    exit
fi
if [ "$mode" = --verify-sources ]; then
    [ -f "$manifest" ] && [ ! -L "$manifest" ] || exit 1
    # Compare the inventory as well as every digest. Additions and removals
    # must invalidate the cache, even when modification times are preserved.
    cut -c 67- "$manifest" > "$work/recorded"
    cmp -s "$work/sorted" "$work/recorded" || exit 1
    (
        cd "$root"
        case "$target" in
            linux-*) sha256sum -c --status --strict "$manifest" ;;
            *) shasum -a 256 -c --status --strict "$manifest" ;;
        esac
    )
    exit
fi
mkdir "$staged"
printf 'Zincar native bootstrap (%s)\n' "$target"
printf '%s\n' '  Checking and staging text sources...'
(
    cd "$root"
    # Bounded worker batches copy distinct regular source files in parallel.
    # The same per-file validity checks run before any staged module is read.
    # A failed worker propagates through xargs and stops before publication.
    xargs -0 -P 4 -n 32 sh -eu -c '
        staged=$1
        shift
        batch=$(mktemp "$staged/../.source-text.XXXXXXXX")
        cleanup() { rm -f -- "$batch"; }
        trap cleanup EXIT
        for file do
            [ -f "$file" ] && [ ! -L "$file" ] || { echo "Invalid source: $file" >&2; exit 1; }
            parent="$staged/${file%/*}"
            [ -d "$parent" ] || mkdir -p "$parent"
            cp "$file" "$staged/$file"
            cat "$staged/$file" >> "$batch"
            # An ASCII newline cannot complete a partial UTF-8 sequence.
            # It preserves each file boundary and adds no zero bytes.
            printf "\n" >> "$batch"
        done
        if ! iconv -f UTF-8 -t UTF-8 "$batch" >/dev/null 2>&1 ||
           ! tr -d "\000" < "$batch" | cmp -s - "$batch"; then
            # Preserve the original filename diagnostic on invalid text.
            for file do
                if ! iconv -f UTF-8 -t UTF-8 "$staged/$file" >/dev/null 2>&1 ||
                   ! tr -d "\000" < "$staged/$file" | cmp -s - "$staged/$file"; then
                    echo "Expected UTF-8 text: $file" >&2
                    exit 1
                fi
            done
            echo "Source text batch validation failed" >&2
            exit 1
        fi
    ' sh "$staged" < "$work/hash-inputs"
    # The native source bridge resolves manifest entries from its source
    # root. Ensure declared inputs are themselves in this isolated tree.
    while IFS= read -r file; do
        case "$file" in *.modules) ;; *) continue ;; esac
        while IFS= read -r line || [ -n "$line" ]; do
            module=$(printf '%s' "$line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
            [ -n "$module" ] || continue
            case "$module" in
                /*|..|../*|*/../*|*/..|*\\*|*:*) echo "Invalid module path in $file" >&2; exit 1 ;;
                *.zcr) ;;
                *) echo "Expected a source module in $file" >&2; exit 1 ;;
            esac
            [ -f "$staged/$module" ] || { echo "Module not in staged sources: $module" >&2; exit 1; }
        done < "$staged/$file"
    done < "$work/sorted"
)
printf '  Staged %s text inputs.\n' "$(wc -l < "$work/sorted" | tr -d ' ')"
hash_inventory "$staged" > "$work/SOURCE_SHA256SUMS"

# A local export is a convenience for installation, not an independent proof.
# Cold/audit/explicit fresh exports never consume it. Its identity includes
# the exact staged source manifest and the native host.
export_manifest="$work/SOURCE_SHA256SUMS"
cache_base="$root/.build/cold-export"
cold_cache="$cache_base/$target"
cache_parents() (
    for directory in "$root/.build" "$cache_base"; do
        [ ! -L "$directory" ] || exit 1
        if [ ! -d "$directory" ]; then
            [ "$1" = create ] && mkdir -m 700 "$directory" || exit 1
        fi
    done
)
# Compare the exact expected checksum rows, never follow paths from a cached
# checksum list. The copied source inventory must equal today's staged input.
valid_export() (
    directory=$1
    [ -d "$directory" ] && [ ! -L "$directory" ] || exit 1
    for name in zincar1 zincar-as SOURCE_SHA256SUMS SHA256SUMS; do
        [ -f "$directory/$name" ] && [ ! -L "$directory/$name" ] || exit 1
    done
    [ -x "$directory/zincar1" ] && [ -x "$directory/zincar-as" ] || exit 1
    cmp -s "$export_manifest" "$directory/SOURCE_SHA256SUMS" || exit 1
    cd "$directory"
    case "$target" in
        linux-*) rows=$(sha256sum zincar1 zincar-as SOURCE_SHA256SUMS) || exit 1 ;;
        *) rows=$(shasum -a 256 zincar1 zincar-as SOURCE_SHA256SUMS) || exit 1 ;;
    esac
    printf '%s\n' "$rows" | cmp -s - SHA256SUMS
)
copy_export() (
    source=$1
    output=$2
    [ -d "$source" ] && [ ! -L "$source" ] || exit 1
    mkdir -m 700 "$output" || exit 1
    success=0
    trap 'if [ "$success" = 0 ]; then
        rm -f "$output/SHA256SUMS" "$output/zincar1" "$output/zincar-as" "$output/SOURCE_SHA256SUMS"
        rmdir "$output" 2>/dev/null || :
    fi' EXIT
    for name in zincar1 zincar-as SOURCE_SHA256SUMS SHA256SUMS; do
        [ -f "$source/$name" ] && [ ! -L "$source/$name" ] || exit 1
        cp -p "$source/$name" "$output/$name" || exit 1
    done
    valid_export "$output" || exit 1
    success=1
)
retain_export() (
    cache_parents create || exit 1
    if valid_export "$cold_cache" && cmp -s "$1/SHA256SUMS" "$cold_cache/SHA256SUMS"; then exit 0; fi
    # Replace only the four files owned by the per-host cache entry. Unknown
    # directory contents are preserved; a cache failure cannot fail a cold run.
    if [ -d "$cold_cache" ] && [ ! -L "$cold_cache" ]; then
        for entry in "$cold_cache"/* "$cold_cache"/.[!.]* "$cold_cache"/..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            case "${entry##*/}" in zincar1|zincar-as|SOURCE_SHA256SUMS|SHA256SUMS) ;; *) exit 1 ;; esac
        done
        for name in zincar1 zincar-as SOURCE_SHA256SUMS SHA256SUMS; do
            [ ! -L "$cold_cache/$name" ] || exit 1
            [ ! -e "$cold_cache/$name" ] || [ -f "$cold_cache/$name" ] || exit 1
        done
        rm -f "$cold_cache/SHA256SUMS" "$cold_cache/zincar1" "$cold_cache/zincar-as" "$cold_cache/SOURCE_SHA256SUMS" || exit 1
        rmdir "$cold_cache" || exit 1
    fi
    copy_export "$1" "$cold_cache"
)
if [ "$mode" = --local-toolchain ]; then
    if cache_parents read && copy_export "$cold_cache" "$work/reused"; then
        copy_export "$work/reused" "$dest" || { echo 'Could not publish local export.' >&2; exit 1; }
        printf '%s\n' '  Reused matching verified local compiler and assembler export (not a fresh cold replay).'
        printf '  Finished in %ss.\n' "$(($(date +%s) - start))"
        exit 0
    fi
    printf '%s\n' '  No matching verified local export; building from hex.'
fi
if [ "$verbose" = 1 ]; then
    printf '%s\n' '  Staged source manifest fingerprint:'
    case "$target" in
        linux-*) sha256sum "$work/SOURCE_SHA256SUMS" | cut -d' ' -f1 ;;
        *) shasum -a 256 "$work/SOURCE_SHA256SUMS" | cut -d' ' -f1 ;;
    esac
fi
native="$staged/bootstrap/native"
# Stream milestones from the real replay while retaining the entire diagnostic
# log. The independent exit receipt preserves the replay status across the
# POSIX pipeline; the presentation filter cannot turn a failure into a pass.
run_logged() {
    (
        rc=0
        "$@" || rc=$?
        printf '%s\n' "$rc" > "$work/build.status"
    ) 2>&1 | tee "$work/build.log" | awk -v verbose="$verbose" '
        verbose == 1 || /^PASS:/ || /^PRODUCTION SOURCE BRIDGE PASS:/ ||
        /^  Native root and restricted seed verified/ ||
        /^  Direct source bridge passed/ || /^  Source rebuild passed:/ {
            print; fflush()
        }'
    [ "$(cat "$work/build.status")" = 0 ]
}
if [ "$mode" = --audit ]; then
    printf '%s\n' '  Replaying two independent cold roots...'
    if ! run_logged sh "$native/$audit_script"; then
        cat "$work/build.log" >&2
        echo '  Cold audit failed.' >&2
        exit 1
    fi
else
    printf '%s\n' '  Rebuilding and checking the native compiler and assembler from hex (no cached tools)...'
    if [ "$mode" = --cold ]; then dest="$work/verified"; fi
    if ! run_logged env ZINCAR_NATIVE_INPUT_MANIFEST="$work/SOURCE_SHA256SUMS" sh "$native/build-native.sh" "$dest"; then
        cat "$work/build.log" >&2
        echo '  Native bootstrap failed.' >&2
        exit 1
    fi
fi
if { [ "$mode" = --cold ] && [ "$retain" = 1 ]; } || [ "$mode" = --local-toolchain ]; then
    if retain_export "$dest"; then
        printf '%s\n' '  Retained verified local export for installation.'
    else
        printf '%s\n' '  Verified successfully; local export could not be retained.' >&2
    fi
fi
if [ "$mode" = --toolchain ] || [ "$mode" = --local-toolchain ]; then
    printf '%s\n' '  Verified compiler and assembler export.'
    if [ "$verbose" = 1 ]; then printf '  Output: %s\n' "$dest"; fi
else
    printf '%s\n' '  Compiler and assembler fixed points verified; no tools installed.'
fi
printf '  Finished in %ss.\n' "$(($(date +%s) - start))"
