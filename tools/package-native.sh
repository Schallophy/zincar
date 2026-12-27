#!/bin/sh
# Package and verify the standalone native Zincar driver.
#
#   sh tools/package-native.sh build [--from-source | --from-local] [OUT_DIR]
#   sh tools/package-native.sh verify PACKAGE_DIR
#   sh tools/package-native.sh install PACKAGE_DIR BIN_DIRECTORY
#   sh tools/package-native.sh install --from-source BIN_DIRECTORY
#
# `build` emits the host C-ABI driver object from the live compiler, links it
# with the platform C host through Clang (build-time only), and writes a
# deterministic directory package:
#
#   OUT_DIR/zincar-native-<version>-<target>/
#     bin/zincar[.exe]
#     LICENSE
#     native-manifest.json
#     SHA256SUMS
#
# The manifest records the target, source commit, compiler anchor, build
# toolchain line and the SHA-256/size of each payload file. Supplied tools are
# fingerprinted rather than attributed to historical source. `verify` checks the
# checksums and manifest. --from-source builds a fresh native toolchain and
# records its source and actual tool fingerprints instead of a legacy anchor.
# --from-local uses a matching verified local export (or rebuilds), and records
# that distinct provenance. It is not an independent fresh cold replay.
# verify then (on the matching host) copies only the executable
# into a clean bin directory and runs embedded-stdlib build/check/run smoke
# tests with no checkout, Python or Clang on PATH.
set -eu

usage() {
    echo 'Usage: sh tools/package-native.sh [--verbose] build [--from-source | --from-local] [OUT_DIR]' >&2
    echo '       sh tools/package-native.sh verify PACKAGE_DIR' >&2
    echo '       sh tools/package-native.sh install PACKAGE_DIR BIN_DIRECTORY' >&2
    echo '       sh tools/package-native.sh install (--from-source | --from-local) BIN_DIRECTORY' >&2
    exit 2
}

fail() {
    echo "package-native: $*" >&2
    exit 1
}

verbose=0
brief=0
case "${1-}" in
    --verbose) verbose=1; shift ;;
    --brief) brief=1; shift ;; # Internal ephemeral package presentation.
esac
case "${1-}" in
    build|verify|install) ;;
    -h|--help|'') usage ;;
    *) usage ;;
esac
mode=$1
shift
from_source=0
source_flag=--from-source
source_kind=native-source
case "$mode" in
    build)
        case "${1:-}" in
            --from-source) from_source=1; shift ;;
            --from-local) from_source=1; source_flag=--from-local; source_kind=local-source-export; shift ;;
        esac
        if [ "$#" -gt 1 ]; then usage; fi
        out_dir=${1:-dist}
        ;;
    verify)
        if [ "$#" -ne 1 ]; then usage; fi
        package_arg=$1
        ;;
    install)
        if [ "$#" -ne 2 ]; then usage; fi
        case "$1" in
            --from-source) from_source=1 ;;
            --from-local) from_source=1; source_flag=--from-local; source_kind=local-source-export ;;
            *) package_arg=$1 ;;
        esac
        install_arg=$2
        ;;
esac

root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
cd "$root"
package_self() {
    if [ "$verbose" = 1 ]; then sh tools/package-native.sh --verbose "$@"
    else sh tools/package-native.sh --brief "$@"
    fi
}
if [ "$mode" = install ] && [ "$from_source" -eq 1 ]; then
    start=$(date +%s)
    [ -d "$install_arg" ] && [ ! -L "$install_arg" ] || fail 'installation directory must already exist and must not be a symbolic link'
    install_dir=$(CDPATH= cd -- "$install_arg" && pwd -P)
    scratch=$(mktemp -d "${TMPDIR:-/tmp}/zincar-source-install.XXXXXX")
    trap 'rm -rf -- "$scratch"' EXIT
    trap 'exit 1' HUP INT TERM
    echo "Installing standalone Zincar from current sources..."
    package_self build "$source_flag" "$scratch/dist"
    set -- "$scratch"/dist/zincar-native-*
    [ "$#" -eq 1 ] && [ -d "$1" ] && [ ! -L "$1" ] || fail 'expected one newly built package'
    package_self install "$1" "$install_dir"
    printf 'Installation completed in %ss.\n' "$(($(date +%s) - start))"
    exit 0
fi
if [ "$mode" = build ] && [ ! -f compiler/main_core.zcr ]; then
    fail 'run from a Zincar source checkout root'
fi

host_target() {
    system=$(uname -s)
    machine=$(uname -m)
    case "$system" in
        Linux)
            if [ "$machine" = x86_64 ]; then echo linux-x86_64; else echo "unsupported:$system/$machine"; fi
            ;;
        Darwin)
            if [ "$machine" = arm64 ]; then echo macos-aarch64; else echo "unsupported:$system/$machine"; fi
            ;;
        MINGW*|MSYS*|CYGWIN*)
            if [ "$machine" = x86_64 ]; then echo windows-x86_64; else echo "unsupported:$system/$machine"; fi
            ;;
        *)
            echo "unsupported:$system/$machine"
            ;;
    esac
}

win_folder() {
    # Resolve standard Windows known folders without relying on Git Bash's
    # incomplete ProgramFiles environment import.
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -u -F "$1" 2>/dev/null || true
        return 0
    fi
    case "$1" in
        28) printf '%s\n' "${LOCALAPPDATA:-}" ;;
        38) printf '%s\n' "${ProgramFiles:-}" ;;
        42) printenv 'ProgramFiles(x86)' 2>/dev/null || true ;;
    esac
}

package_win_path() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -m "$1"
    else
        printf '%s\n' "$1"
    fi
}

windows_search_dirs() {
    for wbase in "$(win_folder 38)" "$(win_folder 42)" "$(win_folder 28)/Programs"; do
        [ -n "$wbase" ] || continue
        for wsub in LLVM/bin PowerShell/7 PowerShell/7-preview; do
            [ -d "$wbase/$wsub" ] && printf '%s\n' "$wbase/$wsub"
        done
    done
    for wroot in \
        /c/msys64 /c/msys32 /c/tools/msys64 /c/tools/msys32 \
        "${MSYS2_ROOT:-}" "$HOME/scoop/apps/msys2/current"; do
        [ -n "$wroot" ] && [ -d "$wroot" ] || continue
        for wsub in usr/bin clang64/bin ucrt64/bin mingw64/bin mingw32/bin; do
            [ -d "$wroot/$wsub" ] && printf '%s\n' "$wroot/$wsub"
        done
    done
}

find_windows_tool() {
    fwt_name=$1
    fwt_found=$(command -v "$fwt_name" 2>/dev/null || true)
    if [ -n "$fwt_found" ]; then
        printf '%s\n' "$fwt_found"
        return 0
    fi
    fwt_dirs=$(windows_search_dirs)
    old_ifs=$IFS
    IFS='
'
    for fwt_dir in $fwt_dirs; do
        if [ -x "$fwt_dir/$fwt_name" ]; then
            printf '%s\n' "$fwt_dir/$fwt_name"
            IFS=$old_ifs
            return 0
        fi
    done
    IFS=$old_ifs
    return 1
}

select_package_pwsh() {
    package_pwsh=${PWSH:-}
    if [ -n "$package_pwsh" ]; then
        if command -v cygpath >/dev/null 2>&1; then
            pwsh_converted=$(cygpath -u "$package_pwsh" 2>/dev/null || true)
            if [ -n "$pwsh_converted" ]; then package_pwsh=$pwsh_converted; fi
        fi
        if [ ! -x "$package_pwsh" ]; then
            pwsh_resolved=$(command -v "$package_pwsh" 2>/dev/null || true)
            if [ -n "$pwsh_resolved" ]; then package_pwsh=$pwsh_resolved; fi
        fi
        [ -x "$package_pwsh" ] || fail "PowerShell 7 executable not found: $PWSH"
        return 0
    fi
    package_pwsh=$(command -v pwsh 2>/dev/null || true)
    if [ -z "$package_pwsh" ]; then
        for pcand in \
            "$HOME/tools/pwsh/pwsh.exe" "$HOME/scoop/shims/pwsh.exe" \
            "$(win_folder 38)/PowerShell/7/pwsh.exe" \
            "$(win_folder 42)/PowerShell/7/pwsh.exe" \
            "$(win_folder 28)/Microsoft/WindowsApps/pwsh.exe" \
            "$(win_folder 28)/Programs/PowerShell/7/pwsh.exe"; do
            if [ -n "$pcand" ] && [ -x "$pcand" ]; then
                package_pwsh=$pcand
                break
            fi
        done
    fi
    [ -n "$package_pwsh" ] ||
        fail 'PowerShell 7 (pwsh) is required; install it or add pwsh.exe to PATH (Windows PowerShell 5.1 is not supported)'
}

select_package_lld() {
    lld_link=${LLD_LINK:-}
    if [ -n "$lld_link" ]; then
        if command -v cygpath >/dev/null 2>&1; then lld_link=$(cygpath -u "$lld_link"); fi
        if [ ! -x "$lld_link" ]; then
            lld_resolved=$(command -v "$lld_link" 2>/dev/null || true)
            if [ -n "$lld_resolved" ]; then lld_link=$lld_resolved; fi
        fi
        [ -x "$lld_link" ] || fail "lld-link executable not found: $lld_link"
        return 0
    fi
    clang_parent=$(dirname "$clang")
    if [ -x "$clang_parent/lld-link.exe" ]; then
        lld_link="$clang_parent/lld-link.exe"
        return 0
    fi
    lld_link=$(find_windows_tool lld-link.exe 2>/dev/null || true)
    [ -n "$lld_link" ] ||
        fail 'lld-link.exe is required; install LLVM/lld beside Clang or add it to PATH'
}

package_join_win_dirs() {
    package_joined=
    for package_dir do
        [ -d "$package_dir" ] || continue
        package_win=$(package_win_path "$package_dir")
        if [ -z "$package_joined" ]; then
            package_joined=$package_win
        else
            package_joined="$package_joined;$package_win"
        fi
    done
    printf '%s\n' "$package_joined"
}

consider_package_msvc() {
    cpmsvc=$1
    [ -d "$cpmsvc/include" ] && [ -d "$cpmsvc/lib/x64" ] || return 0
    cpkey=$(basename "$cpmsvc" | awk -F. '{printf "%06d%06d%06d", $1+0, $2+0, $3+0}')
    if [ -z "$package_msvc_key" ] ||
       awk -v a="$cpkey" -v b="$package_msvc_key" 'BEGIN { exit !(a > b) }'; then
        package_msvc_key=$cpkey
        package_msvc=$cpmsvc
    fi
}

select_package_windows_environment() {
    package_include_dirs=
    package_lib_dirs=
    if [ -n "${INCLUDE:-}" ] && [ -n "${LIB:-}" ]; then
        package_include_dirs=$(printf '%s' "$INCLUDE" | tr ';' '\n' | sed '/^$/d')
        package_lib_dirs=$(printf '%s' "$LIB" | tr ';' '\n' | sed '/^$/d')
        return 0
    fi
    package_msvc=
    package_msvc_key=
    package_sdk_inc=
    package_sdk_lib=
    package_sdk_key=
    for vbase in "$(win_folder 38)" "$(win_folder 42)"; do
        [ -n "$vbase" ] && [ -d "$vbase/Microsoft Visual Studio" ] || continue
        for vyear in "$vbase/Microsoft Visual Studio"/*; do
            [ -d "$vyear" ] || continue
            for vedit in "$vyear"/*; do
                [ -d "$vedit/VC/Tools/MSVC" ] || continue
                for vmsvc in "$vedit/VC/Tools/MSVC"/*; do
                    consider_package_msvc "$vmsvc"
                done
            done
        done
    done
    for vcbase in "${VSINSTALLDIR:-}" "${VCINSTALLDIR:-}" "${VCToolsInstallDir:-}"; do
        [ -n "$vcbase" ] || continue
        if command -v cygpath >/dev/null 2>&1; then
            vcbase=$(cygpath -u "$vcbase" 2>/dev/null || true)
        fi
        [ -n "$vcbase" ] && [ -d "$vcbase" ] || continue
        consider_package_msvc "$vcbase"
        for vcroot in "$vcbase/VC/Tools/MSVC" "$vcbase/Tools/MSVC" "$vcbase"; do
            [ -d "$vcroot" ] || continue
            for vmsvc in "$vcroot"/*; do
                consider_package_msvc "$vmsvc"
            done
        done
    done
    for skroot in \
        "${WindowsSdkDir:-}" "${UniversalCRTSdkDir:-}" \
        "$(win_folder 38)/Windows Kits/10" "$(win_folder 42)/Windows Kits/10"; do
        [ -n "$skroot" ] || continue
        if command -v cygpath >/dev/null 2>&1; then
            skroot=$(cygpath -u "$skroot" 2>/dev/null || true)
        fi
        [ -n "$skroot" ] && [ -d "$skroot/Include" ] && [ -d "$skroot/Lib" ] || continue
        for skinc in "$skroot/Include"/*; do
            [ -d "$skinc/ucrt" ] && [ -d "$skinc/um" ] && [ -d "$skinc/shared" ] || continue
            skver=$(basename "$skinc")
            sklib="$skroot/Lib/$skver"
            [ -d "$sklib/ucrt/x64" ] && [ -d "$sklib/um/x64" ] || continue
            skkey=$(printf '%s' "$skver" | awk -F. '{printf "%06d%06d%06d%06d", $1+0, $2+0, $3+0, $4+0}')
            if [ -z "$package_sdk_key" ] ||
               awk -v a="$skkey" -v b="$package_sdk_key" 'BEGIN { exit !(a > b) }'; then
                package_sdk_key=$skkey
                package_sdk_inc=$skinc
                package_sdk_lib=$sklib
            fi
        done
    done
    if [ -z "${INCLUDE:-}" ]; then
        INCLUDE=$(package_join_win_dirs \
            "$package_msvc/include" \
            "$package_sdk_inc/ucrt" \
            "$package_sdk_inc/um" \
            "$package_sdk_inc/shared")
        export INCLUDE
    fi
    if [ -z "${LIB:-}" ]; then
        LIB=$(package_join_win_dirs \
            "$package_msvc/lib/x64" \
            "$package_sdk_lib/ucrt/x64" \
            "$package_sdk_lib/um/x64")
        export LIB
    fi
    [ -n "${INCLUDE:-}" ] && [ -n "${LIB:-}" ] ||
        fail 'Windows SDK and MSVC libraries are required (INCLUDE/LIB); install Visual Studio Build Tools with the C++ workload or run from a Developer Command Prompt'
    package_include_dirs=$(printf '%s' "$INCLUDE" | tr ';' '\n' | sed '/^$/d')
    package_lib_dirs=$(printf '%s' "$LIB" | tr ';' '\n' | sed '/^$/d')
}

package_windows_clang() {
    # Compile with explicit system include paths. MSYS2's Cygwin-linked Clang
    # does not consistently inherit INCLUDE from Git Bash, while Windows-native
    # or cmd-launched tools do.
    pwc_source=$1
    pwc_output=$2
    shift 2
    case "$pwc_source" in
        *.c)
            pwc_ifs=$IFS
            IFS='
'
            for pwc_dir in $package_include_dirs; do
                set -- "$@" -isystem "$(package_win_path "$pwc_dir")"
            done
            IFS=$pwc_ifs
            ;;
    esac
    if ! "$clang" --target=x86_64-pc-windows-msvc "$@" -c "$pwc_source" -o "$pwc_output"; then
        fail "Windows compilation failed with Clang ($clang) on $pwc_source; check the Windows SDK include paths"
    fi
}

package_windows_link() {
    pwl_output=$1
    shift
    pwl_ifs=$IFS
    IFS='
'
    for pwl_dir in $package_lib_dirs; do
        set -- "$@" "/libpath:$(package_win_path "$pwl_dir")"
    done
    IFS=$pwl_ifs
    if ! MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' \
        "$lld_link" /entry:wmainCRTStartup /subsystem:console /Brepro \
        /defaultlib:libcmt /defaultlib:oldnames "/out:$pwl_output" "$@"; then
        fail "Windows link failed with lld-link ($lld_link); check the MSVC/Windows SDK library paths in LIB"
    fi
}

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}' | tr -d '\r'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}' | tr -d '\r'
    else
        fail 'need sha256sum or shasum'
    fi
}

pair_fingerprint() {
    if command -v sha256sum >/dev/null 2>&1; then
        printf '%s\n%s\n' "$1" "$2" | sha256sum | awk '{print $1}' | tr -d '\r'
    elif command -v shasum >/dev/null 2>&1; then
        printf '%s\n%s\n' "$1" "$2" | shasum -a 256 | awk '{print $1}' | tr -d '\r'
    else
        fail 'need sha256sum or shasum'
    fi
}

sha256_check_dir() {
    dir=$1
    if command -v sha256sum >/dev/null 2>&1; then
        (cd "$dir" && sha256sum -c SHA256SUMS >/dev/null)
    elif command -v shasum >/dev/null 2>&1; then
        (cd "$dir" && shasum -a 256 -c SHA256SUMS >/dev/null)
    else
        fail 'need sha256sum or shasum'
    fi
}

manifest_field() {
    sed -n "s/^  \"$2\": \"\\(.*\\)\",\$/\\1/p" "$1" | head -n 1
}

escape_json() {
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

target=$(host_target)

repo_commit() {
    if command -v git >/dev/null 2>&1; then
        c=$(git rev-parse HEAD 2>/dev/null | tr -d '\r' || true)
        if [ -n "$c" ] && [ "${#c}" = 40 ]; then
            printf '%s\n' "$c"
            return 0
        fi
    fi
    echo unknown
}

version_label() {
    if [ -n "${ZINCAR_NATIVE_VERSION:-}" ]; then
        version=$ZINCAR_NATIVE_VERSION
    else
        version=$anchor
        if [ "$from_source" -eq 1 ]; then
            version="native-source-$(printf '%s' "$source_digest" | cut -c1-16)"
        else
            version="supplied-pair-$(printf '%s' "$pair_digest" | cut -c1-16)"
        fi
        if [ "$commit" != unknown ]; then
            short=$(printf '%s' "$commit" | cut -c1-12)
            version="$version-g$short"
        fi
    fi
    case "$version" in
        *[!A-Za-z0-9._+-]*) fail "invalid version label: $version" ;;
    esac
}

select_package_clang() {
    clang=${CLANG:-}
    lld_link=
    if [ -z "$clang" ]; then
        if [ "$target" = windows-x86_64 ]; then
            clang=$(command -v clang.exe 2>/dev/null || true)
            if [ -z "$clang" ]; then
                for ccand in \
                    "$(win_folder 38)/LLVM/bin/clang.exe" \
                    "$(win_folder 42)/LLVM/bin/clang.exe" \
                    "$(win_folder 28)/Programs/LLVM/bin/clang.exe" \
                    "$(win_folder 38)/Git/usr/bin/clang.exe"; do
                    if [ -n "$ccand" ] && [ -x "$ccand" ]; then
                        clang=$ccand
                        break
                    fi
                done
            fi
            if [ -z "$clang" ]; then
                clang=$(find_windows_tool clang.exe 2>/dev/null || true)
            fi
        else
            clang=$(command -v clang 2>/dev/null || command -v cc 2>/dev/null || true)
        fi
    fi
    [ -n "$clang" ] || fail 'Clang is required at driver-build time'
    if [ "$target" = windows-x86_64 ] && command -v cygpath >/dev/null 2>&1; then
        clang=$(cygpath -u "$clang")
    fi
    if [ ! -x "$clang" ]; then
        clang_resolved=$(command -v "$clang" 2>/dev/null || true)
        if [ -n "$clang_resolved" ]; then clang=$clang_resolved; fi
    fi
    [ -x "$clang" ] || fail "Clang executable not found: $clang"
    toolchain=$("$clang" --version | head -n 1 | tr -d '\r')
    [ -n "$toolchain" ] || toolchain=unknown
    if [ "$from_source" -eq 1 ]; then
        # The packaged C-ABI host has a Clang acceptance contract. Do not
        # silently build with an unverified GCC driver in native-source mode.
        case "$toolchain" in
            *[Cc][Ll][Aa][Nn][Gg]*) ;;
            *) fail "native source packaging requires Clang; found $toolchain" ;;
        esac
    fi
    if [ "$target" = windows-x86_64 ]; then
        select_package_lld
        select_package_windows_environment
    fi
}

if [ "$mode" = build ]; then
    case "$target" in
        linux-x86_64|macos-aarch64|windows-x86_64) ;;
        unsupported:Darwin/x86_64)
            fail 'native single-binary packaging for macos-x86_64 needs a hosted x86-64 Mach-O C ABI; see docs/native-distribution-plan.md'
            ;;
        unsupported:Linux/aarch64)
            fail 'native single-binary packaging for linux-aarch64 needs hosted ELF AArch64 C ABI and native source tools; see docs/native-distribution-plan.md'
            ;;
        unsupported:*)
            fail "no standalone native driver target for this host ($target); see docs/native-distribution-plan.md"
            ;;
    esac
    # Select the installed tool pair. ZINCAR_TOOLS_DIR, ZINCAR_C1 and ZINCAR_AS
    # are explicit overrides used by CI scratch roots.
    suffix=
    if [ "$target" = windows-x86_64 ]; then suffix=.exe; fi
    source_work=
    source_digest=
    source_c1=
    source_as=
    tools_dir=${ZINCAR_TOOLS_DIR:-.build}
    c1=${ZINCAR_C1:-}
    asm=${ZINCAR_AS:-}
    if [ "$from_source" -eq 1 ]; then
        if [ -n "${ZINCAR_TOOLS_DIR:-}${ZINCAR_C1:-}${ZINCAR_AS:-}" ]; then
            fail "$source_flag cannot be combined with installed tool overrides"
        fi
        select_package_clang
        source_work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-native-package-source.XXXXXX")
        trap 'rm -rf -- "$source_work"' EXIT
        trap 'exit 1' HUP INT TERM
        tools_dir="$source_work/verified"
        posix_export=--toolchain
        windows_export=-Toolchain
        if [ "$source_flag" = --from-local ]; then
            posix_export=--local-toolchain
            windows_export=-LocalToolchain
        fi
        if [ "$target" = windows-x86_64 ]; then
            select_package_pwsh
            if [ "$verbose" = 1 ]; then
                "$package_pwsh" -NoProfile -File "$(cygpath -m "$root/tools/bootstrap.ps1")" "$windows_export" "$(cygpath -m "$tools_dir")" -VerboseOutput
            else
                "$package_pwsh" -NoProfile -File "$(cygpath -m "$root/tools/bootstrap.ps1")" "$windows_export" "$(cygpath -m "$tools_dir")"
            fi
        else
            if [ "$verbose" = 1 ]; then sh tools/bootstrap.sh "$posix_export" "$tools_dir" --verbose
            else sh tools/bootstrap.sh "$posix_export" "$tools_dir"
            fi
        fi
        # Only the three known files belong in the export checksum manifest.
        expected=$(printf '%s\n' "zincar1$suffix" "zincar-as$suffix" SOURCE_SHA256SUMS | LC_ALL=C sort)
        names=$(awk 'NF != 2 || length($1)!=64 || $1 ~ /[^0-9a-f]/ { exit 1 } { print $2 }' "$tools_dir/SHA256SUMS") || fail 'invalid source export checksum rows'
        actual=$(printf '%s\n' "$names" | LC_ALL=C sort)
        [ "$actual" = "$expected" ] || fail 'invalid source export checksum inventory'
        sha256_check_dir "$tools_dir" || fail 'native source export checksum mismatch'
        c1="$tools_dir/zincar1$suffix"
        asm="$tools_dir/zincar-as$suffix"
        source_digest=$(sha256_file "$tools_dir/SOURCE_SHA256SUMS")
        source_c1=$(sha256_file "$c1")
        source_as=$(sha256_file "$asm")
    fi
    if [ -z "$c1" ] || [ -z "$asm" ]; then
        if [ "$target" = windows-x86_64 ] && [ -f "$tools_dir/windows-x86_64/current" ]; then
            tag=$(tr -d '\r\n' < "$tools_dir/windows-x86_64/current")
            if [ -n "$c1" ]; then :; else c1="$tools_dir/windows-x86_64/$tag/zincar1.exe"; fi
            if [ -n "$asm" ]; then :; else asm="$tools_dir/windows-x86_64/$tag/zincar-as.exe"; fi
        else
            if [ -z "$c1" ]; then
                if [ -x "$tools_dir/zincar1$suffix" ]; then c1="$tools_dir/zincar1$suffix"
                elif [ -x "$tools_dir/test/zincar1$suffix" ]; then c1="$tools_dir/test/zincar1$suffix"; fi
            fi
            if [ -z "$asm" ]; then
                if [ -x "$tools_dir/zincar-as$suffix" ]; then asm="$tools_dir/zincar-as$suffix"
                elif [ -x "$tools_dir/test/zincar-as$suffix" ]; then asm="$tools_dir/test/zincar-as$suffix"; fi
            fi
        fi
    fi
    if [ -z "$c1" ] || [ ! -x "$c1" ]; then
        fail "compiler tool not found; run tools/bootstrap.sh --install (POSIX) or tools/bootstrap.ps1 -Install (Windows), or set ZINCAR_C1"
    fi
    if [ -z "$asm" ] || [ ! -x "$asm" ]; then
        fail "assembler tool not found; run tools/bootstrap.sh --install (POSIX) or tools/bootstrap.ps1 -Install (Windows), or set ZINCAR_AS"
    fi

    if [ "$from_source" -eq 0 ]; then select_package_clang; fi
    if [ "$target" = windows-x86_64 ] && command -v cygpath >/dev/null 2>&1; then
        c1=$(cygpath -u "$c1")
        asm=$(cygpath -u "$asm")
    fi

    if [ "$from_source" -eq 1 ]; then
        anchor="native-source-$source_digest"
    else
        # The supplied or installed pair is not evidence of a fresh cold build.
        # Record the exact private copies used for packaging, without consulting
        # a historical anchor lock or relying on mutable checkout-cache files.
        source_work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-package-pair.XXXXXX")
        trap 'rm -rf -- "$source_work"' EXIT
        trap 'exit 1' HUP INT TERM
        cp "$c1" "$source_work/zincar1$suffix"
        cp "$asm" "$source_work/zincar-as$suffix"
        chmod 755 "$source_work/zincar1$suffix" "$source_work/zincar-as$suffix"
        c1="$source_work/zincar1$suffix"
        asm="$source_work/zincar-as$suffix"
        source_c1=$(sha256_file "$c1")
        source_as=$(sha256_file "$asm")
        pair_digest=$(pair_fingerprint "$source_c1" "$source_as")
        anchor="supplied-pair-$pair_digest"
    fi
    commit=$(repo_commit)
    version_label

    case "$target" in
        linux-x86_64)
            entry=tools/native_driver_cabi.zcr
            core=tools/native_driver_core.zcr
            host=tools/native_driver_host.c
            emit=--emit=elf-asm
            extra=
            exe_name=zincar
            ;;
        macos-aarch64)
            entry=tools/native_driver_cabi.zcr
            core=tools/native_driver_core.zcr
            host=tools/native_driver_host.c
            emit=--emit=asm
            extra=
            exe_name=zincar
            ;;
        windows-x86_64)
            entry=tools/native_driver_windows_cabi.zcr
            core=tools/native_driver_windows_core.zcr
            host=tools/native_driver_host_windows.c
            emit=--emit=coff-asm
            extra="--c-host-runtime --module-source=tools/windows_io_policy.zcr --module-source=tools/windows_file_ops.zcr --module-source=tools/windows_host_clock.zcr --module-source=tools/windows_host_io.zcr"
            exe_name=zincar.exe
            ;;
    esac

    mkdir -p "$out_dir"
    pkg="$out_dir/zincar-native-$version-$target"
    stage=$(mktemp -d "$out_dir/.zincar-native.XXXXXX")
    cleanup() {
        rm -rf -- "$stage"
        if [ -n "$source_work" ]; then rm -rf -- "$source_work"; fi
    }
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM
    mkdir -p "$stage/bin" "$stage/work"
    driver_s="$stage/work/driver.s"

    if [ "$target" = windows-x86_64 ] && command -v cygpath >/dev/null 2>&1; then
        cwd_arg=$(cygpath -m "$root")
    else
        cwd_arg="$root"
    fi
    echo "  Building standalone CLI ($target)..."
    "$c1" "$entry" "--target=$target" "$emit" --c-abi $extra \
        "--source-cwd=$cwd_arg" \
        "--module-source=$core" \
        --module-source=tools/native_cli_policy.zcr \
        --module-source=compiler/stack_model.zcr \
        --module-source=compiler/stack.zcr \
        --module-source=compiler/as_arm64.zcr \
        --module-source=compiler/as_span.zcr \
        --module-source=compiler/as_symbol_sizes.zcr \
        --module-source=compiler/as_branch.zcr \
        > "$driver_s"

    out_exe="$stage/bin/$exe_name"
    case "$target" in
        linux-x86_64)
            "$clang" -O2 "-DND_BUILD_VERSION=\"$version\"" -c "$host" -o "$stage/work/host.o"
            "$clang" -c "$driver_s" -o "$stage/work/driver.o"
            "$clang" -static -Wl,-z,noexecstack -Wl,--build-id=none \
                "$stage/work/host.o" "$stage/work/driver.o" -o "$out_exe"
            ;;
        macos-aarch64)
            "$clang" -O2 "-DND_BUILD_VERSION=\"$version\"" -c "$host" -o "$stage/work/host.o"
            "$clang" -c "$driver_s" -o "$stage/work/driver.o"
            "$clang" "$stage/work/host.o" "$stage/work/driver.o" -o "$out_exe"
            ;;
        windows-x86_64)
            win_host=$(package_win_path "$root/$host")
            win_driver=$(package_win_path "$driver_s")
            win_host_obj=$(package_win_path "$stage/work/host.obj")
            win_driver_obj=$(package_win_path "$stage/work/driver.obj")
            win_out=$(package_win_path "$out_exe")
            if command -v cygpath >/dev/null 2>&1; then
                TMP=$(cygpath -w "$stage/work")
                TEMP=$TMP
                TMPDIR=$(cygpath -u "$stage/work")
                export TMP TEMP TMPDIR
            fi
            package_windows_clang "$win_host" "$win_host_obj" -O2 "-DND_BUILD_VERSION=\"$version\""
            package_windows_clang "$win_driver" "$win_driver_obj"
            package_windows_link "$win_out" "$win_host_obj" "$win_driver_obj"
            ;;
    esac
    chmod 755 "$out_exe"
    rm -rf "$stage/work"
    cp LICENSE "$stage/LICENSE"
    if [ "$from_source" -eq 1 ]; then cp "$tools_dir/SOURCE_SHA256SUMS" "$stage/BOOTSTRAP_SOURCE_SHA256SUMS"; fi

    manifest="$stage/native-manifest.json"
    exe_rel="bin/$exe_name"
    exe_sha=$(sha256_file "$stage/$exe_rel")
    exe_size=$(wc -c < "$stage/$exe_rel" | tr -d ' \r\n')
    lic_sha=$(sha256_file "$stage/LICENSE")
    lic_size=$(wc -c < "$stage/LICENSE" | tr -d ' \r\n')
    {
        printf '{\n'
        printf '  "schema": 1,\n'
        printf '  "name": "zincar-native",\n'
        printf '  "version": "%s",\n' "$(escape_json "$version")"
        printf '  "target": "%s",\n' "$(escape_json "$target")"
        printf '  "commit": "%s",\n' "$(escape_json "$commit")"
        printf '  "compiler_anchor": "%s",\n' "$(escape_json "$anchor")"
        if [ "$from_source" -eq 1 ]; then
            printf '  "bootstrap_kind": "%s",\n' "$source_kind"
            printf '  "bootstrap_source_sha256": "%s",\n' "$source_digest"
        else
            printf '  "bootstrap_kind": "supplied-pair",\n'
        fi
        printf '  "bootstrap_compiler_sha256": "%s",\n' "$source_c1"
        printf '  "bootstrap_assembler_sha256": "%s",\n' "$source_as"
        printf '  "toolchain": "%s",\n' "$(escape_json "$toolchain")"
        printf '  "executable": "%s",\n' "$exe_rel"
        printf '  "files": [\n'
        if [ "$from_source" -eq 1 ]; then
            source_size=$(wc -c < "$stage/BOOTSTRAP_SOURCE_SHA256SUMS" | tr -d ' \r\n')
            printf '    {"path": "BOOTSTRAP_SOURCE_SHA256SUMS", "sha256": "%s", "size": %s},\n' "$source_digest" "$source_size"
        fi
        printf '    {"path": "LICENSE", "sha256": "%s", "size": %s},\n' "$lic_sha" "$lic_size"
        printf '    {"path": "%s", "sha256": "%s", "size": %s}\n' "$exe_rel" "$exe_sha" "$exe_size"
        printf '  ]\n'
        printf '}\n'
    } > "$manifest"
    manifest_sha=$(sha256_file "$manifest")
    manifest_size=$(wc -c < "$manifest" | tr -d ' \r\n')
    {
        printf '%s  %s\n' "$lic_sha" LICENSE
        printf '%s  %s\n' "$exe_sha" "$exe_rel"
        printf '%s  %s\n' "$manifest_sha" native-manifest.json
        if [ "$from_source" -eq 1 ]; then printf '%s  %s\n' "$source_digest" BOOTSTRAP_SOURCE_SHA256SUMS; fi
    } > "$stage/SHA256SUMS"

    rm -rf "$pkg"
    mv "$stage" "$pkg"
    if [ -n "$source_work" ]; then rm -rf -- "$source_work"; fi
    trap - EXIT HUP INT TERM
    echo "  Standalone CLI built."
    if [ "$brief" = 0 ]; then
        echo "Packaged $pkg"
        echo "  version=$version target=$target commit=$commit anchor=$anchor"
        echo "  toolchain=$toolchain"
        echo "  sha256=$exe_sha ($exe_rel)"
    else
        echo "  Temporary source package ready ($target)."
    fi
    exit 0
fi

# ---------------------------------------------------------------- verify
pkg=$package_arg
if [ ! -d "$pkg" ]; then fail "package directory not found: $pkg"; fi
pkg=$(CDPATH= cd -- "$pkg" && pwd -P)
[ -f "$pkg/native-manifest.json" ] || fail 'missing native-manifest.json'
[ -f "$pkg/SHA256SUMS" ] || fail 'missing SHA256SUMS'
sha256_check_dir "$pkg" || fail 'SHA256SUMS verification failed'
manifest="$pkg/native-manifest.json"
m_target=$(manifest_field "$manifest" target)
m_version=$(manifest_field "$manifest" version)
m_commit=$(manifest_field "$manifest" commit)
m_anchor=$(manifest_field "$manifest" compiler_anchor)
m_kind=$(manifest_field "$manifest" bootstrap_kind)
valid_digest() {
    case "$1" in *[!0-9a-f]*) fail 'invalid bootstrap fingerprint' ;; esac
    [ "${#1}" -eq 64 ] || fail 'invalid bootstrap fingerprint'
}
if [ "$m_kind" = native-source ] || [ "$m_kind" = local-source-export ] || [ "$m_kind" = supplied-pair ]; then
    source_c1=$(manifest_field "$manifest" bootstrap_compiler_sha256)
    source_as=$(manifest_field "$manifest" bootstrap_assembler_sha256)
    valid_digest "$source_c1"
    valid_digest "$source_as"
fi
if [ "$m_kind" = native-source ] || [ "$m_kind" = local-source-export ]; then
    source_digest=$(manifest_field "$manifest" bootstrap_source_sha256)
    valid_digest "$source_digest"
    [ "$m_anchor" = "native-source-$source_digest" ] || fail 'inconsistent native source provenance'
    [ -f "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" ] || fail 'missing bootstrap source manifest'
    [ "$(sha256_file "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS")" = "$source_digest" ] || fail 'bootstrap source manifest fingerprint mismatch'
elif [ "$m_kind" = supplied-pair ]; then
    [ "$m_anchor" = "supplied-pair-$(pair_fingerprint "$source_c1" "$source_as")" ] || fail 'inconsistent supplied pair provenance'
    [ -z "$(manifest_field "$manifest" bootstrap_source_sha256)" ] &&
        [ ! -e "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" ] &&
        [ ! -L "$pkg/BOOTSTRAP_SOURCE_SHA256SUMS" ] || fail 'supplied pair must not claim native source provenance'
elif [ -n "$m_kind" ]; then
    fail 'unknown bootstrap provenance kind'
fi
m_exec=$(manifest_field "$manifest" executable)
[ -n "$m_target" ] && [ -n "$m_version" ] && [ -n "$m_commit" ] || fail 'manifest is missing required fields'
[ -n "$m_exec" ] || fail 'manifest has no executable'
[ -f "$pkg/$m_exec" ] || fail "manifest executable is missing: $m_exec"
if [ "$m_target" = linux-x86_64 ] || [ "$m_target" = macos-aarch64 ]; then
    [ "$m_exec" = bin/zincar ] || fail "unexpected executable layout: $m_exec"
elif [ "$m_target" = windows-x86_64 ]; then
    [ "$m_exec" = bin/zincar.exe ] || fail "unexpected executable layout: $m_exec"
else
    fail "unknown target in manifest: $m_target"
fi
expected_sha=$(awk -v f="$m_exec" '$2 == f { print $1 }' "$pkg/SHA256SUMS")
actual_sha=$(sha256_file "$pkg/$m_exec")
[ -n "$expected_sha" ] && [ "$expected_sha" = "$actual_sha" ] || fail 'manifest executable hash mismatch'
echo "  Package checksums and provenance verified ($m_target)."
if [ "$brief" = 0 ]; then
    echo "Verified package: $pkg"
    echo "  version=$m_version target=$m_target commit=$m_commit anchor=$m_anchor"
    echo "  sha256=$actual_sha ($m_exec)"
fi
if [ "$m_target" != "$target" ]; then
    [ "$mode" != install ] || fail "package target $m_target does not match host $target"
    echo "Checksum verification only: package target $m_target does not match host $target"
    exit 0
fi

installed=
install_stage=
if [ "$mode" = install ]; then
    [ -d "$install_arg" ] && [ ! -L "$install_arg" ] || fail 'installation directory must already exist and must not be a symbolic link'
    install_dir=$(CDPATH= cd -- "$install_arg" && pwd -P)
    installed="$install_dir/${m_exec##*/}"
    if [ -e "$installed" ] || [ -L "$installed" ]; then
        [ -f "$installed" ] && [ ! -L "$installed" ] && [ -x "$installed" ] &&
            [ "$(sha256_file "$installed")" = "$actual_sha" ] ||
            fail "installation would replace a different file: $installed"
    fi
fi

echo "  Testing standalone CLI outside the checkout..."
work=$(mktemp -d "${TMPDIR:-/tmp}/zincar-native-verify.XXXXXX")
cleanup_verify() {
    rm -rf -- "$work"
    if [ -n "$install_stage" ]; then rm -f -- "$install_stage"; fi
}
trap cleanup_verify EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$work/bin" "$work/work" "$work/tmp"
exe_name=${m_exec##*/}
clean_exe="$work/bin/$exe_name"
cp "$pkg/$m_exec" "$clean_exe"
chmod 755 "$clean_exe"
count=$(ls -A "$work/bin" | wc -l | tr -d ' \r\n')
[ "$count" = 1 ] || fail 'clean bin directory has unexpected files'

cat > "$work/work/trivial.zcr" <<'EOF'
fn main() i64 { return 42; }
EOF
cat > "$work/work/stdapp.zcr" <<'EOF'
use std.io
fn main() i64 {
    if (io::println("native package") != 0) { return 1; }
    return 42;
}
EOF
cat > "$work/work/args.zcr" <<'EOF'
use std.io
use std.args
fn main() i64 {
    var i = 1;
    while (i < args::count()) {
        if (io::write_line(io::STDOUT, args::get(i)) < 0) { return 2; }
        i = i + 1;
    }
    return 42;
}
EOF
cat > "$work/work/bad.zcr" <<'EOF'
fn main() i64 { return missing; }
EOF

clean_run() {
    # Invoke from the isolated work directory with only the copied binary on
    # PATH (plus the Windows system root for the OS loader/temp policy).
    if [ "$m_target" = windows-x86_64 ]; then
        ( cd "$work/work" && env -i PATH="$work/bin" PATHEXT='.COM;.EXE;.BAT;.CMD' TMPDIR="$work/tmp" TMP="$work/tmp" TEMP="$work/tmp" SYSTEMROOT="${SYSTEMROOT:-}" WINDIR="${WINDIR:-}" "$@" )
    else
        ( cd "$work/work" && env -i PATH="$work/bin" TMPDIR="$work/tmp" TMP="$work/tmp" TEMP="$work/tmp" "$@" )
    fi
}

run_driver() {
    if [ "$m_target" = windows-x86_64 ]; then
        clean_run "$work/bin/$exe_name" "$@"
    else
        clean_run zincar "$@"
    fi
}

run_driver --help > "$work/out" || fail 'clean help failed'
grep -F 'zincar fmt ' "$work/out" >/dev/null || fail 'clean help did not list fmt'
grep -F 'zincar --version' "$work/out" >/dev/null || fail 'clean help did not list version'
grep -F 'zincar build FILE' "$work/out" >/dev/null || fail 'clean help did not list build'
grep -F 'zincar check FILE' "$work/out" >/dev/null || fail 'clean help did not list check'
grep -F 'zincar run FILE' "$work/out" >/dev/null || fail 'clean help did not list run'
if [ "$m_target" = windows-x86_64 ]; then
    if grep -F 'zincar emit-c-abi FILE' "$work/out" >/dev/null; then fail 'clean Windows help advertised unsupported emit-c-abi'; fi
else
    grep -F 'zincar emit-c-abi FILE' "$work/out" >/dev/null || fail 'clean POSIX help did not list emit-c-abi'
fi
for version_flag in --version -V; do
    run_driver "$version_flag" > "$work/out" 2> "$work/err" || fail 'clean version failed'
    [ "$(cat "$work/out")" = "zincar $m_version ($m_target)" ] &&
        [ ! -s "$work/err" ] || fail 'clean version did not match the package manifest'
done
printf 'fn f(){return 1;}\n' > "$work/work/format me.zcr"
status=0
run_driver fmt --check 'format me.zcr' > "$work/out" 2> "$work/err" || status=$?
if [ "$status" = 1 ] && [ "$(cat "$work/out")" = 'format me.zcr' ] &&
    [ ! -s "$work/err" ]; then
    :
else
    echo "clean fmt --check status=$status out=[$(cat "$work/out")] err=[$(cat "$work/err")]" >&2
    fail 'clean fmt --check did not report an unformatted file'
fi
status=0
run_driver fmt --diff 'format me.zcr' > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 1 ] && grep -F -- '+    return 1;' "$work/out" >/dev/null &&
    [ ! -s "$work/err" ] || fail 'clean fmt --diff did not preview changes'
run_driver fmt --write 'format me.zcr' || fail 'clean fmt --write failed'
printf 'fn f() {\n    return 1;\n}\n' > "$work/expected"
cmp -s "$work/expected" "$work/work/format me.zcr" || fail 'clean fmt output mismatch'
run_driver fmt --check 'format me.zcr' || fail 'clean fmt --check rejected formatted output'

if [ "$m_target" = windows-x86_64 ]; then
    cp "$work/work/trivial.zcr" "$work/source-before"
    status=0
    run_driver build trivial.zcr -o './trivial.zcr' > "$work/out" 2> "$work/err" || status=$?
    [ "$status" = 2 ] && grep -F 'points at the source file itself' "$work/err" >/dev/null &&
        cmp -s "$work/source-before" "$work/work/trivial.zcr" || fail 'source output guard did not preserve the input'
    # Cross the former 512-option/576-forwarded-argument limits through the
    # actual Windows CLI, with short paths below the OS command limit.
    (
        set --
        i=0
        : > "$work/work/many-modules.zcr"
        while [ "$i" -lt 601 ]; do
            printf 'module many%s\npub fn value() i64 { return %s; }\n' "$i" "$i" > "$work/work/m$i.zcr"
            printf 'use many%s\n' "$i" >> "$work/work/many-modules.zcr"
            if [ "$((i % 2))" = 0 ]; then
                set -- "$@" "--module-source=m$i.zcr"
            else
                set -- "$@" --module-source "m$i.zcr"
            fi
            i=$((i + 1))
        done
        printf 'fn main() i64 { return many600::value(); }\n' >> "$work/work/many-modules.zcr"
        run_driver check many-modules.zcr "$@" > "$work/out" 2> "$work/err" || fail '601 module options rejected'
        [ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'large module check produced output'
    ) || fail 'Windows module argument growth check failed'
fi

status=0
run_driver check trivial.zcr > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 0 ] || fail 'clean check failed'
[ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'clean check produced output'

status=0
run_driver check absent-source.zcr > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 1 ] && [ ! -s "$work/out" ] &&
    grep -F "cannot read file" "$work/err" >/dev/null || fail "missing source diagnostic mismatch"

run_driver check trivial.zcr --opt --safe > "$work/out" 2> "$work/err" || fail 'clean exact-option check failed'
[ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'clean exact-option check produced output'
status=0
run_driver check trivial.zcr --safe --raw > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 2 ] && grep -F 'mutually exclusive' "$work/err" >/dev/null || fail 'clean contradictory safety options were not rejected'
status=0
run_driver check trivial.zcr --rawx > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 2 ] && grep -F 'usage:' "$work/err" >/dev/null || fail 'clean unknown option was not rejected'

for missing in --module-source= --stdlib-root= --stack=; do
    status=0
    run_driver check trivial.zcr "$missing" > "$work/out" 2> "$work/err" || status=$?
    [ "$status" = 2 ] && grep -F 'usage:' "$work/err" >/dev/null || fail "empty option value was not rejected: $missing"
done

# Default naming: POSIX uses the basename; Windows retains the supplied path
# and appends .exe. Verify the actual public CLI, not only the lexical policy.
mkdir "$work/work/nested"
cp "$work/work/trivial.zcr" "$work/work/nested/default-name.zcr"
run_driver build nested/default-name.zcr > "$work/out" 2> "$work/err" || fail 'default-output build failed'
[ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'default-output build produced output'
default_name=default-name
if [ "$m_target" = windows-x86_64 ]; then default_name=nested/default-name.exe; fi
[ -f "$work/work/$default_name" ] || fail 'default-output build used an unexpected name'
status=0
clean_run "$work/work/$default_name" > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 42 ] && [ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'default-output executable mismatch'

status=0
built_name=stdapp
if [ "$m_target" = windows-x86_64 ]; then built_name=stdapp.exe; fi
run_driver build stdapp.zcr -o "$built_name" > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 0 ] || fail 'clean build failed'
[ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'clean build produced output'
built="$work/work/$built_name"
[ -f "$built" ] || fail 'clean build did not create the requested output'
status=0
clean_run "$built" > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 42 ] || fail 'built program returned the wrong exit code'
[ "$(cat "$work/out")" = 'native package' ] || fail 'built program stdout mismatch'
[ ! -s "$work/err" ] || fail 'built program wrote stderr'

status=0
run_driver run trivial.zcr > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 42 ] || fail 'clean run returned the wrong exit code'
[ ! -s "$work/out" ] && [ ! -s "$work/err" ] || fail 'clean run produced output'

status=0
run_driver run args.zcr -- 'with space' '' tail > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 42 ] || fail 'clean run argv returned the wrong exit code'
expected=$(printf 'with space\n\ntail')
[ "$(cat "$work/out")" = "$expected" ] || fail 'clean run argv stdout mismatch'
[ ! -s "$work/err" ] || fail 'clean run argv wrote stderr'

status=0
run_driver check bad.zcr > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 1 ] || fail 'invalid check returned the wrong exit code'
grep -q 'undefined variable missing' "$work/err" || fail 'invalid check diagnostic mismatch'

before_dir=$(ls -A "$work/work" | sort)
before_tmp=$(ls -A "$work/tmp" | sort)
before_bin=$(ls -A "$work/bin" | sort)
status=0
run_driver run trivial.zcr > "$work/out" 2> "$work/err" || status=$?
[ "$status" = 42 ] || fail 'repeat clean run failed'
[ "$before_dir" = "$(ls -A "$work/work" | sort)" ] || fail 'run created files in the working directory'
[ "$before_tmp" = "$(ls -A "$work/tmp" | sort)" ] || fail 'run created files in the temporary directory'
[ "$before_bin" = "$(ls -A "$work/bin" | sort)" ] || fail 'run modified the clean bin directory'
echo 'Clean-environment verification passed (check/build/run, embedded stdlib, argv, diagnostics, no runtime files).'
if [ "$mode" = install ]; then
    # Publish only the exact executable that passed the isolated tests.
    # Refuse to replace unknown files, including links, on an install.
    if [ -e "$installed" ] || [ -L "$installed" ]; then
        [ -f "$installed" ] && [ ! -L "$installed" ] && [ -x "$installed" ] &&
            [ "$(sha256_file "$installed")" = "$actual_sha" ] ||
            fail "installation would replace a different file: $installed"
    else
        install_stage=$(mktemp "$install_dir/.zincar-install.XXXXXX")
        cp "$clean_exe" "$install_stage"
        chmod 755 "$install_stage"
        [ "$(sha256_file "$install_stage")" = "$actual_sha" ] ||
            fail 'installed executable fingerprint mismatch'
        # Link a complete same-volume temporary file without overwriting.
        # A system without this filesystem operation fails closed.
        if [ "$(uname -s)" = Darwin ]; then
            /bin/link "$install_stage" "$installed" || fail 'could not publish installed executable'
        else
            ln -T "$install_stage" "$installed" || fail 'could not publish installed executable'
        fi
        [ -f "$installed" ] && [ ! -L "$installed" ] &&
            [ "$(sha256_file "$installed")" = "$actual_sha" ] ||
            fail 'could not verify installed executable'
        rm -f -- "$install_stage"
        install_stage=
    fi
    echo "Installed verified binary: $installed"
    echo 'No PATH or system configuration was changed.'
fi
cleanup_verify
trap - EXIT HUP INT TERM
exit 0
