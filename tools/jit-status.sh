#!/bin/sh
# Validate installed source-JIT manifests without invoking Python.
# Usage: sh tools/jit-status.sh ROOT CACHE TARGET
# On success prints installed tool paths (one per line) and exits 0.
# On failure prints the user-facing diagnostic to stderr and exits 1.
set -eu
export LC_ALL=C

[ "$#" -eq 3 ] || exit 2
root=$(CDPATH= cd -- "$1" 2>/dev/null && pwd -P) || {
    printf '%s\n' 'zincar: cannot hash the checkout sources (missing root)' >&2
    exit 1
}
cache=$2
target=$3
CR=$(printf '\r')

case "$target" in
    macos-aarch64)
        manifest_name=jit-tools.json
        tool_keys='jitc runner'
        tool_files='jitc.macos-aarch64 jit_runner.macos-aarch64'
        ;;
    macos-x86_64)
        manifest_name=jit-tools.macos-x86_64.json
        tool_keys='jitc assembler runner'
        tool_files='zincar1.macos zincar-as.macos jit_runner.macos-x86_64'
        ;;
    linux-x86_64|linux-aarch64)
        manifest_name=jit-linux-tools.json
        if [ "$target" = linux-aarch64 ]; then
            tool_files='zincar1 zincar-as mkexe'
        else
            tool_files='zincar1 zincar-as'
        fi
        ;;
    *)
        printf 'zincar: unsupported source-JIT target: %s\n' "$target" >&2
        exit 2
        ;;
esac

if command -v sha256sum >/dev/null 2>&1; then
    HASH=sha256sum
else
    HASH=shasum
fi

file_sha() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 "$1" | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum "$1" | cut -d ' ' -f 1 | tr -d '\r'
    fi
}

hash_stdin() {
    if [ "$HASH" = shasum ]; then
        shasum -a 256 | cut -d ' ' -f 1 | tr -d '\r'
    else
        sha256sum | cut -d ' ' -f 1 | tr -d '\r'
    fi
}

emit_le64() {
    el_value=$1
    el_index=0
    while [ "$el_index" -lt 8 ]; do
        el_byte=$((el_value % 256))
        el_oct=$(printf '%03o' "$el_byte")
        printf '%b' "\\$el_oct"
        el_value=$((el_value / 256))
        el_index=$((el_index + 1))
    done
}

list_top_zcr() {
    ltz_dir=$1
    for ltz_file in "$root/$ltz_dir"/*.zcr; do
        [ -f "$ltz_file" ] || continue
        printf '%s/%s\n' "$ltz_dir" "$(basename -- "$ltz_file")"
    done | LC_ALL=C sort
}

hash_list_data() {
    {
        while IFS= read -r hld_rel || [ -n "$hld_rel" ]; do
            [ -n "$hld_rel" ] || continue
            [ -f "$root/$hld_rel" ] || exit 1
            printf '%s\000' "$hld_rel"
            hld_size=$(wc -c < "$root/$hld_rel" | tr -d ' \r\n')
            emit_le64 "$hld_size"
            cat "$root/$hld_rel"
        done
    } | hash_stdin
}

hash_list_file_digests() {
    {
        while IFS= read -r hlfd_rel || [ -n "$hlfd_rel" ]; do
            [ -n "$hlfd_rel" ] || continue
            [ -f "$root/$hlfd_rel" ] || exit 1
            hlfd_sha=$(file_sha "$root/$hlfd_rel")
            printf '%s\000' "$hlfd_rel"
            hlfd_esc=$(printf '%s' "$hlfd_sha" | awk '{
                s = tolower($0)
                for (i = 1; i <= length(s); i += 2) {
                    hi = index("0123456789abcdef", substr(s, i, 1)) - 1
                    lo = index("0123456789abcdef", substr(s, i + 1, 1)) - 1
                    printf "\\%03o", hi * 16 + lo
                }
            }')
            printf '%b' "$hlfd_esc"
        done
    } | hash_stdin
}

fail_macos() {
    printf "zincar: installed JIT tools %s: %s; reinstall with 'sh tools/bootstrap.sh --install' from the source checkout\n" "$1" "$2" >&2
    exit 1
}

fail_linux() {
    if [ "$target" = linux-aarch64 ]; then
        printf "zincar: %s; provision with 'sh tools/install-linux-aarch64.sh --install-cross PACKAGE'\n" "$1" >&2
    else
        printf "zincar: %s; provision with 'sh tools/bootstrap.sh --install'\n" "$1" >&2
    fi
    exit 1
}

manifest="$cache/$manifest_name"
if [ ! -f "$manifest" ]; then
    case "$target" in
        macos-*) fail_macos are\ missing "missing .build/$manifest_name" ;;
        *) fail_linux 'installed JIT tools are missing' ;;
    esac
fi

case "$target" in
    linux-*)
        for tf in $tool_files; do
            [ -f "$cache/$tf" ] || fail_linux 'installed JIT tools are missing'
            [ -x "$cache/$tf" ] || fail_linux 'installed JIT tools are not executable'
        done
        ;;
    *)
        for tf in $tool_files; do
            if [ ! -f "$cache/$tf" ]; then
                fail_macos are\ missing "missing .build/$tf"
            fi
        done
        ;;
esac

compact=$(tr -d '\r\n' < "$manifest")
get_string() {
    printf '%s' "$compact" | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\\([^\"]*\\)\".*/\\1/p"
}
get_number() {
    printf '%s' "$compact" | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\\([0-9][0-9]*\\).*/\\1/p"
}

schema=$(get_number schema)
if [ -z "$schema" ]; then
    case "$target" in
        linux-*) fail_linux 'installed JIT tools have a version mismatch' ;;
    esac
    fail_macos are\ invalid "cannot read .build/$manifest_name (invalid JSON)"
fi
if [ "$schema" != 1 ]; then
    case "$target" in
        linux-*) fail_linux 'installed JIT tools have a version mismatch' ;;
    esac
    fail_macos 'have a version mismatch' 'unsupported manifest schema'
fi

m_target=$(get_string target)
if [ "$m_target" != "$target" ]; then
    case "$target" in
        linux-*) fail_linux 'installed JIT tools have a version mismatch' ;;
    esac
    fail_macos 'have a version mismatch' "target '$m_target' is not $target"
fi

case "$target" in
    linux-*)
        expected=$(
            {
                printf '%s\n' bin/zincar tools/jit-status.sh tools/write-linux-jit-manifest.sh tools/jit_linux_host.c lib/source.zcr lib/sha256.zcr
                list_top_zcr compiler
                list_top_zcr rt
                if [ "$target" = linux-aarch64 ]; then
                    printf '%s\n' tools/mkexe.zcr
                    if [ -f "$root/bootstrap.lock" ]; then
                        printf '%s\n' bootstrap.lock
                    else
                        printf '%s\n' tools/bootstrap.sh tools/bootstrap.ps1
                        (cd "$root" && find bootstrap/native -type f \( \
                            -name '*.zcr' -o -name '*.modules' -o -name '*.hex' -o -name '*.hex0' \
                            -o -name '*.hex1' -o -name '*.s' -o -name '*.as1' -o -name '*.sh' \
                            -o -name '*.ps1' -o -name '*.md' \) -print) | LC_ALL=C sort
                    fi
                    for llz in "$root"/lib/*.zcr; do
                        [ -f "$llz" ] || continue
                        llz_name=$(basename -- "$llz")
                        case "$llz_name" in source.zcr|sha256.zcr) continue ;; esac
                        printf 'lib/%s\n' "$llz_name"
                    done | LC_ALL=C sort
                fi
            } | hash_list_file_digests
        ) || fail_linux 'installed JIT tools are missing'
        ;;
    *)
        expected=$(
            {
                printf '%s\n' bin/zincar tools/jit-status.sh tools/write-macos-jit-manifest.sh tools/jit_runner.c lib/source.zcr lib/sha256.zcr
                list_top_zcr compiler
                list_top_zcr rt
                if [ "$target" = macos-x86_64 ]; then
                    printf '%s\n' tools/jit_macos_intel.c
                fi
            } | hash_list_data
        ) || fail_macos cannot\ be\ validated 'cannot hash the checkout sources'
        ;;
esac

m_version=$(get_string version)
if [ "$m_version" != "$expected" ]; then
    case "$target" in
        linux-*) fail_linux 'installed JIT tools have a version mismatch' ;;
    esac
    fail_macos 'have a version mismatch' 'checkout/launcher version differs from the installed tools'
fi

validate_macos_tool() {
    vmt_key=$1
    vmt_name=$2
    vmt_block=$(printf '%s\n' "$pretty" | sed -n "/\"$vmt_key\"[[:space:]]*:[[:space:]]*{/,/}/p")
    if [ -n "$vmt_block" ]; then
        vmt_file=$(printf '%s\n' "$vmt_block" | sed -n 's/.*"file"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | sed -n '1p')
        vmt_sha=$(printf '%s\n' "$vmt_block" | sed -n 's/.*"sha256"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | sed -n '1p')
        vmt_size=$(printf '%s\n' "$vmt_block" | sed -n 's/.*"size"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | sed -n '1p')
    else
        vmt_file=$vmt_name
        vmt_sha=
        vmt_size=
    fi
    if [ "$vmt_file" != "$vmt_name" ]; then
        fail_macos 'have a version mismatch' "manifest does not describe $vmt_name"
    fi
    [ -f "$cache/$vmt_name" ] || fail_macos are\ missing "missing .build/$vmt_name"
    [ -x "$cache/$vmt_name" ] || fail_macos are\ invalid "$vmt_name is not executable"
    vmt_actual_size=$(wc -c < "$cache/$vmt_name" | tr -d ' \r\n')
    vmt_actual_sha=$(file_sha "$cache/$vmt_name")
    if [ -z "$vmt_sha" ] || [ "$vmt_size" != "$vmt_actual_size" ] || [ "$vmt_sha" != "$vmt_actual_sha" ]; then
        fail_macos 'have a version mismatch' "$vmt_name does not match the install manifest"
    fi
}

case "$target" in
    linux-*)
        for lf in $tool_files; do
            [ -x "$cache/$lf" ] || fail_linux 'installed JIT tools are not executable'
            lf_sha=$(file_sha "$cache/$lf")
            lf_manifest_sha=$(printf '%s' "$compact" | sed -n "s/.*\"$lf\"[[:space:]]*:[[:space:]]*\"\\([0-9a-f][0-9a-f]*\\)\".*/\\1/p")
            if [ "$lf_manifest_sha" != "$lf_sha" ]; then
                fail_linux 'installed JIT tools have a version mismatch'
            fi
        done
        lh="$cache/jit_linux_host"
        [ -f "$lh" ] || fail_linux 'installed JIT tools are missing'
        [ -x "$lh" ] || fail_linux 'installed JIT tools are not executable'
        [ -f "$cache/jit_linux_host.sha256" ] || fail_linux 'installed JIT tools are missing'
        lh_sha=$(file_sha "$lh")
        lh_expected=$(tr -d ' \r\n' < "$cache/jit_linux_host.sha256")
        if [ "$lh_sha" != "$lh_expected" ]; then
            fail_linux 'installed JIT tools have a version mismatch'
        fi
        printf '%s\n' "$cache/zincar1" "$cache/zincar-as" "$lh"
        exit 0
        ;;
esac

pretty=$(cat "$manifest")
if ! printf '%s\n' "$pretty" | grep -q '"tools"'; then
    fail_macos are\ invalid 'manifest has no tools table'
fi

if [ "$target" = macos-aarch64 ]; then
    validate_macos_tool jitc jitc.macos-aarch64
    validate_macos_tool runner jit_runner.macos-aarch64
    printf '%s\n' "$cache/jitc.macos-aarch64" "$cache/jit_runner.macos-aarch64"
else
    validate_macos_tool jitc zincar1.macos
    validate_macos_tool assembler zincar-as.macos
    validate_macos_tool runner jit_runner.macos-x86_64
    printf '%s\n' "$cache/zincar1.macos" "$cache/zincar-as.macos" "$cache/jit_runner.macos-x86_64"
fi
exit 0
