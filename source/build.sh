#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
: "${PS2DEV:=${HOME}/ps2dev}"
: "${PS2SDK:=${PS2DEV}/ps2sdk}"
export PS2DEV PS2SDK
export PATH="$PS2DEV/bin:$PS2SDK/bin:$PS2DEV/ee/bin:$PS2DEV/iop/bin:$PATH"
cd "$ROOT"

missing=0
if [[ ! -s src/mc.s && ! -s src/mc.S && ! -s src/mc.o ]]; then
    printf '%s\n' 'Falta src/mc.s (o una variante compatible que genere src/mc.o).' \
        'El ZIP no incorpora esta pieza. Pide el commit o la fuente exacta del ELF.' >&2
    missing=1
fi
if [[ ! -f "$PS2SDK/samples/Makefile.pref" || ! -f "$PS2SDK/samples/Makefile.eeglobal" ]]; then
    printf 'No se encuentra un PS2SDK completo en %s. Revisa PS2SDK o PS2DEV.\n' "$PS2SDK" >&2
    missing=1
elif [[ ! -f "$PS2SDK/ports/include/mad.h" || ! -f "$PS2SDK/ports/lib/libmad.a" ]]; then
    printf '%s\n' 'Faltan los encabezados o la biblioteca libmad para PS2SDK.' >&2
    missing=1
fi
if ! command -v make >/dev/null; then
    printf '%s\n' 'No se encuentra make en PATH.' >&2
    missing=1
fi
if (( missing )); then
    exit 1
fi
if [[ "${1:-}" == --check ]]; then
    printf '%s\n' 'Archivos y dependencias básicos presentes; no se ha compilado nada.'
    exit 0
fi
exec make "$@"
