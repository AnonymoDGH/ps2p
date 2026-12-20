#!/usr/bin/env bash
set -e
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
: "${PS2DEV:=${HOME}/ps2dev}"
: "${PS2SDK:=${PS2DEV}/ps2sdk}"
export PS2DEV PS2SDK
export PATH="$PS2DEV/bin:$PS2SDK/bin:$PS2DEV/ee/bin:$PS2DEV/iop/bin:$PATH"
cd "$ROOT"
make "$@"
