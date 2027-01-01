#!/bin/sh
# Build Axurion with the local Bloodmem package.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
dest=${AX_DIR_CHECKOUT:-"$root/../ax"}
if [ ! -f "$dest/prepare-memory.sh" ]; then
    echo "Expected the ax checkout at $dest. Set AX_DIR_CHECKOUT to its location." >&2
    exit 1
fi
cd "$dest"
BLOODMEM_DIR="$root" ./prepare-memory.sh
"$root/scripts/blood" 0.0.23 pkg fetch
"$root/scripts/blood" 0.0.23 build pi.main -o ./ax
if [ "${1:-}" = demo ]; then node test/memory.mjs; fi
