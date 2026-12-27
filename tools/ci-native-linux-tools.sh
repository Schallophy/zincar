#!/usr/bin/env bash
set -euo pipefail
missing=()
for tool in clang file as ld readelf objdump; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [[ ${#missing[@]} -gt 0 ]]; then
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends clang binutils file
fi
