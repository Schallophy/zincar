#!/usr/bin/env bash
# Shared extra regression schedule for the native POSIX CI hosts.
set -euo pipefail
target=${1:?expected native target}
shift
case "$target" in
    linux-x86_64) specific=(linux-generic-functions linux-generic-enums linux-ast-chunks linux-generic-enum-templates
                             linux-native-safety cabi-declaration-errors cabi-ffi-errors
                             linux-values linux-storage linux-elf-compat linux-intel-macho linux-zjq
                             linux-contracts linux-codegen linux-cross
                             cabi-common cabi-native-plain cabi-native-opt cabi-llvm-plain cabi-llvm-opt
                             cabi-hosted cabi-float) ;;
    # Balance independent groups without increasing the shared worker budget.
    macos-aarch64) specific=(mac-driver mac-abi-emit mac-native mac-storage
                             mac-intel mac-darwin-abi mac-cross) ;;
    macos-x86_64) specific=(intel-parity mac-darwin-abi) ;;
    *) echo "Unsupported POSIX CI target: $target" >&2; exit 2 ;;
esac
export CI_TARGET="$target"
common=(float-f64 float-f32-format float-f32-traps float-f64-diagnostics float-f32-diagnostics float-f32 float-ir llvm)
tasks=("${common[@]}" "${specific[@]}")
script="$(cd -- "$(dirname -- "$0")" && pwd -P)/$(basename -- "$0")"

select_tasks() {
    local lane=$1
    [[ "$lane" != all ]] || return 0
    [[ "$target" == linux-x86_64 ]] || return 2
    # Balance measured group costs across independently verified runners.
    # Check the entire partition on each invocation, including group additions.
    local a=(linux-generic-functions linux-values float-f64 linux-codegen
             float-f32-diagnostics linux-generic-enums cabi-common)
    local b=(linux-native-safety llvm cabi-native-plain cabi-declaration-errors
             float-f32 float-f64-diagnostics)
    local c=(linux-elf-compat cabi-llvm-plain linux-ast-chunks cabi-llvm-opt linux-zjq)
    local d=(cabi-hosted linux-contracts float-f32-format cabi-float cabi-ffi-errors linux-intel-macho)
    local e=(linux-storage linux-cross float-ir float-f32-traps linux-generic-enum-templates cabi-native-opt)
    if [[ "$(printf '%s\n' "${tasks[@]}" | LC_ALL=C sort)" != \
          "$(printf '%s\n' "${a[@]}" "${b[@]}" "${c[@]}" "${d[@]}" "${e[@]}" | LC_ALL=C sort)" ]]; then
        echo 'Incomplete or duplicated Linux extra lane inventory' >&2
        return 2
    fi
    case "$lane" in
        extra-a) tasks=("${a[@]}") ;;
        extra-b) tasks=("${b[@]}") ;;
        extra-c) tasks=("${c[@]}") ;;
        extra-d) tasks=("${d[@]}") ;;
        extra-e) tasks=("${e[@]}") ;;
        *) echo "Unknown extra lane: $lane" >&2; return 2 ;;
    esac
}

run_task() {
    case "$1" in
        float-*)
            if [[ "$CI_TARGET" == linux-x86_64 ]]; then
                ZINCAR_TEST_INSTALLED_SEMANTICS=1 python3 -I -B tests/f64_language.py "${1#float-}"
            else
                python3 -I -B tests/f64_language.py "${1#float-}"
            fi
            ;;
        cabi-native-*|cabi-llvm-*|cabi-float|cabi-declaration-errors|cabi-ffi-errors)
            ZINCAR_TEST_INSTALLED_SEMANTICS=1 python3 -I -B tests/c_abi_linux.py --group "${1#cabi-}"
            ;;
        cabi-*) python3 -I -B tests/c_abi_linux.py --group "${1#cabi-}" ;;
        llvm)
            uname -m
            python3 --version
            clang --version | head -1
            python3 -I -B tests/time_llvm.py
            python3 -I -B tests/llvm_rotate.py
            sh tools/check-llvm-scalar-ssa.sh .build/test/zincar1 "$CI_TARGET"
            sh tools/check-llvm-address.sh .build/test/zincar1 "$CI_TARGET"
            sh tools/check-llvm-narrow-width.sh .build/test/zincar1 "$CI_TARGET"
            ;;
        linux-generic-functions)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -I -B tests/generic_functions.py
            ;;
        linux-generic-enums)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -B tests/generic_enums.py
            ;;
        linux-ast-chunks)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -B tests/ast_chunks.py
            ;;
        linux-generic-enum-templates)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -B tests/generic_enum_templates.py
            ;;
        linux-values)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -B tests/option_result.py
            python3 -B tests/value_semantics.py
            python3 -B tests/value_region.py
            python3 -B tests/record_local.py
            python3 -B tests/defer.py
            python3 -B tests/propagation.py
            ;;
        linux-contracts)
            python3 -I -B tests/sha256_vectors.py
            python3 -I -B tests/jsonl_stats.py --llvm-only
            python3 -I -B tests/startup_args.py --llvm-only
            python3 -I -B tests/hosted_startup.py .build/test/zincar1
            python3 -I -B tests/symbol_names.py
            ;;
        linux-native-safety)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -I -B tests/source_path_identity.py .build/test/zincar1 linux-x86_64
            python3 -I -B tests/array_ownership.py .build/test/zincar1 .build/test/zincar-as linux-x86_64
            python3 -I -B tests/safe_buffer.py
            python3 -I -B tests/borrow.py
            ;;
        linux-storage)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -I -B tests/owned_bytes.py
            python3 -I -B tests/scoped_bytes.py
            python3 -I -B tests/json_writer.py
            ;;
        linux-elf-compat)
            python3 -I -B tests/elf_asm_compat.py --self-build .build/test/zincar1 .build/test/zincar-as
            ;;
        linux-intel-macho)
            python3 -I -B tests/macho_intel_gate.py .build/test/zincar1 .build/test/zincar-as --cross-assembly-only --cross-clang clang
            ;;
        linux-zjq)
            python3 tests/zjq_smoke.py
            ;;
        linux-codegen)
            python3 -I -B tests/c_abi_strings.py
            python3 -I -B tests/f64_sse2.py
            python3 -I -B tests/f64_ir.py
            ;;
        linux-cross)
            driver="$work/zincar-shared-elf-driver"
            ./bin/zincar build tools/mkexe.zcr --raw -o "$driver"
            python3 -I -B tests/linux_elf_driver.py "$driver" .build/test/zincar1 .build/test/zincar-as
            python3 -I -B tests/macho_intel_cross_build.py build .build/intel-cross-aot
            ;;
        mac-native)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -I -B tests/source_path_identity.py .build/test/zincar1 macos-aarch64
            python3 -I -B tests/array_ownership.py .build/test/zincar1 .build/test/zincar-as macos-aarch64
            python3 -I -B tests/safe_buffer.py
            python3 -I -B tests/borrow.py
            ;;
        mac-storage)
            export ZINCAR_TEST_INSTALLED_SEMANTICS=1
            python3 -I -B tests/owned_bytes.py
            python3 -I -B tests/scoped_bytes.py
            python3 -I -B tests/json_writer.py
            python3 -I -B tests/macho_asm_compat.py .build/test/zincar1 .build/test/zincar-as --self-build
            ;;
        mac-driver)
            python3 -I -B tests/linux_elf_driver.py --external-only .build/mkexe.macos-aarch64 .build/test/zincar1 .build/test/zincar-as
            ;;
        mac-intel)
            if arch -x86_64 /usr/bin/true 2>/dev/null; then
                python3 -I -B tests/macho_intel_gate.py .build/test/zincar1 .build/test/zincar-as --rosetta-smoke
                python3 -I -B tests/startup_args.py --intel-rosetta
            else
                echo "::notice::Rosetta unavailable; no Intel Mach-O or startup Args execution performed"
            fi
            ;;
        mac-abi-emit)
            python3 -I -B tests/c_abi_linux.py --emit-only
            python3 -I -B tests/startup_args.py --llvm-only
            python3 tests/zjq_smoke.py
            ;;
        mac-darwin-abi)
            python3 -B tests/c_abi_macos.py
            python3 -B tests/c_abi_strings.py
            ;;
        mac-cross)
            python3 -I -B tests/hosted_startup.py .build/test/zincar1
            python3 -I -B tests/macho_intel_cross_build.py build .build/intel-cross-aot
            if arch -x86_64 /usr/bin/true 2>/dev/null; then
                python3 -I -B tests/macho_intel_cross_build.py verify .build/intel-cross-aot --rosetta-smoke
            else
                echo "::notice::Rosetta unavailable; validated Intel Mach-O format only"
            fi
            ;;
        intel-parity)
            python3 -I -B tests/macho_intel_gate.py .build/test/zincar1 .build/test/zincar-as --seed-parity
            ;;
        *) echo "Unknown extra task: $1" >&2; exit 2 ;;
    esac
}

if [[ "${1:-}" == --list ]]; then
    [[ $# -le 2 ]]
    select_tasks "${2:-all}"
    printf '%s\n' "${tasks[@]}"
    exit
fi
if [[ "${1:-}" == --worker ]]; then
    [[ $# == 3 ]]
    work=$2
    task=$3
    found=0
    for name in "${tasks[@]}"; do [[ "$name" != "$task" ]] || found=1; done
    [[ $found == 1 && -d "$work" ]]
    start=$SECONDS
    # Execute in a separate shell so a failed command cannot be hidden by
    # Bash's conditional-function errexit semantics.
    set +e
    ( set -e; run_task "$task" ) > "$work/$task.log" 2>&1
    status=$?
    set -e
    printf '%s %s\n' "$status" "$((SECONDS - start))" > "$work/$task.status"
    exit "$((status != 0))"
fi

workers=${1:-4}
lane=${2:-all}
[[ $# -le 2 && "$workers" =~ ^[1-9][0-9]*$ ]] || exit 2
select_tasks "$lane"
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/zincar-extra-XXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
# The full strict suite has already prepared the shared native toolchain.
# Start the longest measured Linux lanes first. Keep the declared report
# order and include each remaining task exactly once. Other hosts retain
# their platform-specific ordering and every worker reports its real status.
dispatch=("${specific[@]}" "${common[@]}")
if [[ "$lane" != all ]]; then
    dispatch=("${tasks[@]}")
elif [[ "$target" == linux-x86_64 ]]; then
    priority=(cabi-hosted linux-generic-functions llvm float-f64 linux-native-safety linux-elf-compat
              linux-storage linux-cross linux-values linux-intel-macho linux-generic-enum-templates)
    dispatch=("${priority[@]}")
    for name in "${specific[@]}" "${common[@]}"; do
        found=0
        for first in "${priority[@]}"; do [[ "$name" != "$first" ]] || found=1; done
        if [[ $found == 0 ]]; then dispatch+=("$name"); fi
    done
fi
fail=0
printf '%s\n' "${dispatch[@]}" |
    xargs -n 1 -P "$workers" bash "$script" "$target" --worker "$work" || fail=1
for task in "${tasks[@]}"; do
    if [[ -f "$work/$task.status" ]]; then
        read -r status elapsed < "$work/$task.status"
        echo "--- Extra $target $task (exit $status, ${elapsed}s) ---"
        [[ "$status" == 0 ]] || fail=1
    else
        echo "--- Extra $target $task did not complete ---" >&2
        fail=1
    fi
    if [[ -f "$work/$task.log" ]]; then cat "$work/$task.log"; fi
done
exit "$fail"
