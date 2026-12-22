#!/bin/sh
set -eu
exec sh "$(dirname -- "$0")/replay_seed0_darwin.sh" x86_64 "$@"
