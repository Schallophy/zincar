#!/bin/sh
# Python-free checkout installation for Linux x86-64 and macOS.
#
#   sh tools/install-posix.sh
#
# Normally invoked through tools/bootstrap.sh --install. Builds the verified
# native toolchain, development/JIT tools, manifests and standalone native
# driver under .build/. This script uses only POSIX shell and host build tools.
set -eu
export LC_ALL=C
umask 022

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"

usage() {
    printf '%s\n' 'Usage: sh tools/install-posix.sh [--verbose]' >&2
    exit 2
}

verbose=0
for argument do
    case "$argument" in
        --install) ;;
        --verbose) verbose=1 ;;
        *) usage ;;
    esac
done

case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        target=linux-x86_64
        suffix=
        hash_kind=sha256sum
        ;;
    Darwin:arm64)
        target=macos-aarch64
        suffix=.aarch64
        hash_kind=shasum
        ;;
    Darwin:x86_64)
        target=macos-x86_64
        suffix=.macos
        hash_kind=shasum
        ;;
    *)
        printf '%s\n' 'This host does not have a POSIX checkout installer.' >&2
        exit 2
        ;;
esac

case "$target" in
    linux-x86_64)
        c1="$root/.build/zincar1"
        asm="$root/.build/zincar-as"
        base="$root/.build/zincar1.base"
        ;;
    macos-x86_64)
        c1="$root/.build/zincar1.macos"
        asm="$root/.build/zincar-as.macos"
        base="$root/.build/zincar1.base.macos"
        ;;
    macos-aarch64)
        c1="$root/.build/zincar1.aarch64"
        asm="$root/.build/zincar-as.aarch64"
        base="$root/.build/zincar1.base.aarch64"
        ;;
esac
cache="$root/.build"

work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-install.XXXXXXXX")
work=$(CDPATH= cd -- "$work" && pwd -P)
lock_dir=
imj_tmp=
ind_tmp=
cleanup() {
    if [ -n "$lock_dir" ]; then
        rmdir "$lock_dir" 2>/dev/null || :
        lock_dir=
    fi
    if [ -n "$imj_tmp" ]; then rm -rf -- "$imj_tmp"; imj_tmp=; fi
    if [ -n "$ind_tmp" ]; then rm -rf -- "$ind_tmp"; ind_tmp=; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

file_sha() {
    case "$hash_kind" in
        sha256sum) sha256sum "$1" | cut -d ' ' -f 1 | tr -d '\r' ;;
        shasum) shasum -a 256 "$1" | cut -d ' ' -f 1 | tr -d '\r' ;;
    esac
}
CR=$(printf '\r')

hash_stdin() {
    case "$hash_kind" in
        sha256sum) sha256sum | cut -d ' ' -f 1 | tr -d '\r' ;;
        shasum) shasum -a 256 | cut -d ' ' -f 1 | tr -d '\r' ;;
    esac
}

# Emit the raw bytes of a file's SHA-256 digest.
file_hash_bytes() {
    hb_esc=$(file_sha "$1" | awk '{
        s = tolower($0)
        for (i = 1; i <= length(s); i += 2) {
            hi = index("0123456789abcdef", substr(s, i, 1)) - 1
            lo = index("0123456789abcdef", substr(s, i + 1, 1)) - 1
            printf "\\"
            printf "%03o", hi * 16 + lo
        }
    }')
    printf '%b' "$hb_esc"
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

# Hash a newline-delimited list of relative paths. The digest covers
# path + NUL + 64-bit little-endian length + file bytes (native driver and
# JavaScript/macOS JIT source versions).
hash_list_data() {
    hld_list=$1
    {
        while IFS= read -r hld_rel || [ -n "$hld_rel" ]; do
            [ -n "$hld_rel" ] || continue
            printf '%s\000' "$hld_rel"
            hld_size=$(wc -c < "$root/$hld_rel" | tr -d ' \r\n')
            emit_le64 "$hld_size"
            cat "$root/$hld_rel"
        done < "$hld_list"
    } | hash_stdin
}

# Hash a newline-delimited list of relative paths. The digest covers
# path + NUL + the raw 32-byte SHA-256 digest of each file (Linux JIT source).
hash_list_file_digests() {
    hlfd_list=$1
    {
        while IFS= read -r hlfd_rel || [ -n "$hlfd_rel" ]; do
            [ -n "$hlfd_rel" ] || continue
            printf '%s\000' "$hlfd_rel"
            file_hash_bytes "$root/$hlfd_rel"
        done < "$hlfd_list"
    } | hash_stdin
}

list_top_zcr() {
    ltz_dir=$1
    for ltz_file in "$ltz_dir"/*.zcr; do
        [ -f "$ltz_file" ] || continue
        printf '%s\n' "$ltz_file"
    done | LC_ALL=C sort
}

limit_product() {
    lp_name=$1
    awk -v name="$lp_name" '
        $1 == "const" && $2 == name {
            sub(/;.*/, "", $0)
            sub(/^[^=]*=/, "", $0)
            count = split($0, parts, /[* ]+/)
            product = 1
            found = 0
            for (i = 1; i <= count; i++) {
                if (parts[i] ~ /^[0-9]+$/) {
                    product *= parts[i]
                    found = 1
                }
            }
            if (found) {
                print product
                exit
            }
        }
    ' "$root/compiler/limits.zcr"
}

ast_bytes=$(limit_product AST_BYTES)
ast_record=$(limit_product AST_NODE_BYTES)
stack_frame=$(limit_product STACK_FRAME)
[ -n "$ast_bytes" ] && [ -n "$ast_record" ] && [ -n "$stack_frame" ] || {
    printf '%s\n' 'zincar: missing compiler stack policy in compiler/limits.zcr' >&2
    exit 1
}
[ "$ast_record" -gt 0 ] || exit 1
live_mib=$((ast_bytes / ast_record * stack_frame / 1048576))
LIVE_STACK="--stack=${live_mib}MiB"
COMPILER_STACK="--stack=compiler"

validate_module_rel() {
    [ -f "$root/$1" ] || return 1
    case "$1" in
        compiler/*.zcr) ;;
        *) return 1 ;;
    esac
    vmr_name=${1#compiler/}
    vmr_name=${vmr_name%.zcr}
    [ -n "$vmr_name" ] || return 1
    case "$vmr_name" in
        *[!a-z0-9_]*) return 1 ;;
    esac
    return 0
}

hash_module_marker() {
    hmm_kind=$1
    hmm_invalid=0
    {
        while IFS= read -r hmm_module || [ -n "$hmm_module" ]; do
            hmm_module=${hmm_module%"$CR"}
            [ -n "$hmm_module" ] || continue
            if ! validate_module_rel "$hmm_module"; then
                printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$hmm_kind" >&2
                exit 1
            fi
            printf '%s\000' "$hmm_module"
        done < "$root/compiler/$hmm_kind.modules"
    } | hash_stdin
}

compile_source_to_cas() {
    csc_compiler=$1
    csc_source=$2
    csc_kind=$3
    csc_stack=$4
    csc_opt=$5
    csc_output=$6
    set -- "$csc_compiler" "$csc_source"
    if [ -n "$csc_opt" ]; then set -- "$@" "$csc_opt"; fi
    set -- "$@" "--target=$target"
    if [ -n "$csc_stack" ]; then set -- "$@" "$csc_stack"; fi
    while IFS= read -r csc_module || [ -n "$csc_module" ]; do
        csc_module=${csc_module%"$CR"}
        [ -n "$csc_module" ] || continue
        if ! validate_module_rel "$csc_module"; then
            printf 'zincar: invalid live compiler module list: compiler/%s.modules\n' "$csc_kind" >&2
            return 1
        fi
        set -- "$@" "--module-source=$root/$csc_module"
    done < "$root/compiler/$csc_kind.modules"
    "$@" > "$csc_output"
}

assemble_cas() {
    ac_assembler=$1
    ac_cas=$2
    ac_output=$3
    ac_tmp="${ac_output}.install.$$"
    rm -f -- "$ac_tmp"
    if ! "$ac_assembler" /dev/fd/0 "--target=$target" < "$ac_cas" > "$ac_tmp"; then
        rm -f -- "$ac_tmp"
        return 1
    fi
    chmod 755 "$ac_tmp"
    mv -f -- "$ac_tmp" "$ac_output"
}

write_origin_plain() {
    printf '%s\n' "$2" > "$1.origin"
}

write_origin_live() {
    wol_product=$1
    wol_label=$2
    wol_kind=$3
    wol_marker=$(hash_module_marker "$wol_kind")
    printf '%s\nmodules:%s\n' "$wol_label" "$wol_marker" > "$wol_product.origin"
}

with_host_path() {
    env PATH=/bin:/usr/bin "$@"
}

mkdir -p "$cache/test"

# Obtain the verified native source export, then reconstruct the development
# tools exactly as the historical installer did: fixed-point test tools,
# release assembler, base compiler and optimized compiler.
if [ "$verbose" = 1 ]; then
    with_host_path /bin/sh "$root/tools/bootstrap.sh" --local-toolchain "$work/verified" --verbose >&2
else
    with_host_path /bin/sh "$root/tools/bootstrap.sh" --local-toolchain "$work/verified" >&2
fi
pair_c1="$work/verified/zincar1"
pair_asm="$work/verified/zincar-as"
[ -x "$pair_c1" ] && [ -x "$pair_asm" ] || {
    printf '%s\n' 'zincar: native source export is incomplete' >&2
    exit 1
}
label="native-source:$(file_sha "$work/verified/SOURCE_SHA256SUMS")"

compile_source_to_cas "$pair_c1" "$root/compiler/as.zcr" as "$LIVE_STACK" "" "$work/test-as.cas"
assemble_cas "$pair_asm" "$work/test-as.cas" "$cache/test/zincar-as"
write_origin_live "$cache/test/zincar-as" "$label" as

compile_source_to_cas "$pair_c1" "$root/compiler/main.zcr" main "$LIVE_STACK" "" "$work/main.cas"
assemble_cas "$cache/test/zincar-as" "$work/main.cas" "$cache/test/zincar1"
write_origin_live "$cache/test/zincar1" "$label" main

compile_source_to_cas "$pair_c1" "$root/compiler/asmprint.zcr" main "$LIVE_STACK" "" "$work/asmprint.cas"
assemble_cas "$cache/test/zincar-as" "$work/asmprint.cas" "$cache/test/zincar-be"
write_origin_live "$cache/test/zincar-be" "$label" main

cmp -s "$cache/test/zincar1" "$pair_c1" || {
    printf '%s\n' 'zincar: native test tool fixed point differs: zincar1' >&2
    exit 1
}
cmp -s "$cache/test/zincar-as" "$pair_asm" || {
    printf '%s\n' 'zincar: native test tool fixed point differs: zincar-as' >&2
    exit 1
}

compile_source_to_cas "$pair_c1" "$root/compiler/as.zcr" as "$LIVE_STACK" "--opt" "$work/release-as.cas"
assemble_cas "$pair_asm" "$work/release-as.cas" "$asm"
write_origin_plain "$asm" "$label"

assemble_cas "$asm" "$work/main.cas" "$base"
write_origin_live "$base" "$label" main
cmp -s "$base" "$pair_c1" || {
    printf '%s\n' 'zincar: native base compiler fixed point differs' >&2
    exit 1
}

compile_source_to_cas "$base" "$root/compiler/main.zcr" main "$COMPILER_STACK" "--opt" "$work/opt-main.cas"
assemble_cas "$asm" "$work/opt-main.cas" "$c1"
write_origin_live "$c1" "opt:$label" main

with_host_path /bin/sh "$root/tools/checkout-bootstrap-cache.sh" record \
    "$work/verified/SOURCE_SHA256SUMS"

printf 'Installed to %s / %s\n' "$c1" "$asm"

write_jit_linux_manifest() {
    /bin/sh "$root/tools/write-linux-jit-manifest.sh" "$root" "$cache" "$target"
}

write_macos_jit_manifest() {
    /bin/sh "$root/tools/write-macos-jit-manifest.sh" "$root" "$target"
}

select_macos_jit_clang() {
    smjc=${CLANG:-}
    if [ -n "$smjc" ]; then
        printf '%s\n' "$smjc"
        return 0
    fi
    smjc=$(command -v clang 2>/dev/null || command -v cc 2>/dev/null || true)
    [ -n "$smjc" ] || return 1
    printf '%s\n' "$smjc"
}

install_macos_jit_tools() {
    imj_clang=$(select_macos_jit_clang) || {
        printf '%s\n' 'zincar: macOS JIT installation requires clang to build its runner' >&2
        exit 1
    }
    imj_tmp="$cache/.jit-install-$$"
    mkdir -p "$imj_tmp"
    if [ "$target" = macos-x86_64 ]; then
        if ! "$imj_clang" -arch x86_64 -O2 -Wall -Wextra -Werror \
            -o "$imj_tmp/jit_runner.macos-x86_64" "$root/tools/jit_macos_intel.c"; then
            rm -rf "$imj_tmp"
            printf '%s\n' 'zincar: failed to compile tools/jit_macos_intel.c' >&2
            exit 1
        fi
        chmod 755 "$imj_tmp/jit_runner.macos-x86_64"
        mv -f "$imj_tmp/jit_runner.macos-x86_64" "$cache/jit_runner.macos-x86_64"
        write_macos_jit_manifest
        rm -rf "$imj_tmp"
        printf 'Installed Intel JIT runner: %s\n' "$cache/jit_runner.macos-x86_64"
        return 0
    fi
    set -- "$c1" "compiler/jitc.zcr" "--target=macos-aarch64" "--opt" "$COMPILER_STACK"
    while IFS= read -r imj_module || [ -n "$imj_module" ]; do
        imj_module=${imj_module%"$CR"}
        [ -n "$imj_module" ] || continue
        if ! validate_module_rel "$imj_module"; then
            rm -rf "$imj_tmp"
            printf '%s\n' 'zincar: invalid live compiler module list: compiler/jitc.modules' >&2
            exit 1
        fi
        set -- "$@" "--module-source=$imj_module"
    done < "$root/compiler/jitc.modules"
    if ! "$@" > "$imj_tmp/jitc.cas"; then
        rm -rf "$imj_tmp"
        printf '%s\n' 'zincar: failed to compile compiler/jitc.zcr with installed compiler' >&2
        exit 1
    fi
    if ! "$asm" "$imj_tmp/jitc.cas" "--target=macos-aarch64" > "$imj_tmp/jitc.macos-aarch64"; then
        rm -rf "$imj_tmp"
        printf '%s\n' 'zincar: failed to assemble installed JIT compiler' >&2
        exit 1
    fi
    if ! "$imj_clang" -O2 -Wall -Wextra -Werror \
        -o "$imj_tmp/jit_runner.macos-aarch64" "$root/tools/jit_runner.c"; then
        rm -rf "$imj_tmp"
        printf '%s\n' 'zincar: failed to compile tools/jit_runner.c for installed JIT runner' >&2
        exit 1
    fi
    chmod 755 "$imj_tmp/jitc.macos-aarch64" "$imj_tmp/jit_runner.macos-aarch64"
    mv -f "$imj_tmp/jitc.macos-aarch64" "$cache/jitc.macos-aarch64"
    mv -f "$imj_tmp/jit_runner.macos-aarch64" "$cache/jit_runner.macos-aarch64"
    write_macos_jit_manifest
    rm -rf "$imj_tmp"
    printf 'Installed JIT tools: %s / %s\n' "$cache/jitc.macos-aarch64" "$cache/jit_runner.macos-aarch64"
}

write_native_driver_manifest() {
    wndm_paths="$work/native-source-paths"
    {
        printf '%s\n' \
            bin/zincar \
            tools/tool-policy.sh \
            tools/native_driver_host.c \
            tools/native_driver_cabi.zcr \
            tools/native_driver_core.zcr \
            tools/native_cli_policy.zcr \
            tools/fmt_cli.zcr \
            tools/fmt_cli_core.zcr \
            tools/fmt_io_posix.zcr \
            tools/fmt_io_windows.zcr \
            tools/fmt_core.zcr
        find compiler rt lib -type f \( -name '*.zcr' -o -name '*.modules' \) -print
    } | LC_ALL=C sort -u > "$wndm_paths"
    wndm_version=$(hash_list_data "$wndm_paths")
    wndm_sha=$(file_sha "$cache/zincar-native")
    wndm_size=$(wc -c < "$cache/zincar-native" | tr -d ' \r\n')
    wndm_tmp="$cache/.native-driver.$$"
    {
        printf '{\n  "schema": 1,\n  "target": "%s",\n  "tool": {\n' "$target"
        printf '    "file": "zincar-native",\n    "sha256": "%s",\n    "size": %s\n' "$wndm_sha" "$wndm_size"
        printf '  },\n  "version": "%s"\n}\n' "$wndm_version"
    } > "$wndm_tmp"
    chmod 644 "$wndm_tmp"
    mv -f "$wndm_tmp" "$cache/native-driver.json"
}

install_native_driver() {
    native_driver_built=0
    ind_clang=${CLANG:-}
    if [ -z "$ind_clang" ]; then
        ind_clang=$(command -v clang 2>/dev/null || true)
    fi
    if [ -z "$ind_clang" ]; then
        printf '%s\n' 'Standalone native driver skipped: clang not found in PATH'
        return 0
    fi
    case "$target" in
        linux-x86_64) ind_emit=--emit=elf-asm ;;
        macos-x86_64) ind_emit=--emit=macho-intel-asm ;;
        *) ind_emit=--emit=asm ;;
    esac
    ind_tmp="$cache/.native-install-$$"
    mkdir -p "$ind_tmp"
    ind_asm="$ind_tmp/native-driver.s"
    ind_bin="$ind_tmp/zincar-native"
    set -- "$c1" "tools/native_driver_cabi.zcr" "--target=$target" "$ind_emit" --c-abi \
        "--source-cwd=$root" "--stdlib-root=$root/lib" \
        --module-source=tools/native_driver_core.zcr \
        --module-source=tools/native_cli_policy.zcr \
        --module-source=compiler/stack_model.zcr \
        --module-source=compiler/stack.zcr \
        --module-source=compiler/as_arm64.zcr \
        --module-source=compiler/as_span.zcr \
        --module-source=compiler/as_symbol_sizes.zcr \
        --module-source=compiler/as_branch.zcr
    if ! "$@" > "$ind_asm" 2> "$ind_tmp/emit.err"; then
        cat "$ind_tmp/emit.err" >&2
        ind_last=$(tail -n 1 "$ind_tmp/emit.err" 2>/dev/null || true)
        rm -rf "$ind_tmp"
        printf 'zincar: standalone native driver C-ABI emission failed: %s\n' \
            "${ind_last:-unknown error}" >&2
        exit 1
    fi
    set -- "$ind_clang" -O2
    if [ "$target" = linux-x86_64 ]; then
        set -- "$@" -static -Wl,-z,noexecstack
    fi
    set -- "$@" "$root/tools/native_driver_host.c" "$ind_asm" -o "$ind_bin"
    if ! "$@" > /dev/null 2> "$ind_tmp/link.err"; then
        cat "$ind_tmp/link.err" >&2
        ind_last=$(tail -n 1 "$ind_tmp/link.err" 2>/dev/null || true)
        rm -rf "$ind_tmp"
        printf 'zincar: standalone native driver link failed: %s\n' \
            "${ind_last:-unknown error}" >&2
        exit 1
    fi
    chmod 755 "$ind_bin"
    lock_dir="$cache/.native-install.lock.d"
    ind_attempt=0
    while ! mkdir "$lock_dir" 2>/dev/null; do
        ind_attempt=$((ind_attempt + 1))
        if [ "$ind_attempt" -ge 600 ]; then
            rm -rf "$ind_tmp"
            lock_dir=
            printf '%s\n' 'zincar: timed out waiting for native driver publication lock' >&2
            exit 1
        fi
        sleep 0.05 2>/dev/null || sleep 1
    done
    if ! mv -f "$ind_bin" "$cache/zincar-native"; then
        rmdir "$lock_dir" 2>/dev/null || :
        lock_dir=
        rm -rf "$ind_tmp"
        exit 1
    fi
    write_native_driver_manifest
    rmdir "$lock_dir" 2>/dev/null || :
    lock_dir=
    rm -rf "$ind_tmp"
    native_driver_built=1
    return 0
}

case "$target" in
    linux-x86_64)
        write_jit_linux_manifest
        /bin/sh "$root/tools/install-jit-host.sh" "$root"
        ;;
    *)
        install_macos_jit_tools
        ;;
esac

install_native_driver
if [ "$native_driver_built" = 1 ]; then
    printf 'Installed standalone native driver: %s\n' "$cache/zincar-native"
fi
