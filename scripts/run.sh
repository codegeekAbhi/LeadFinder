#!/bin/sh
set -eu
PLUGIN_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
DATA_DIR="${LEADFINDER_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/leadfinder}"
if [ ! -x "$DATA_DIR/runtime/bin/python" ]; then
  printf '%s\n' "Run setup.sh in the LeadFinder plugin folder before connecting its tools." >&2
  exit 1
fi
export LEADFINDER_DB="${LEADFINDER_DB:-$DATA_DIR/leadfinder.db}"
exec "$DATA_DIR/runtime/bin/python" -B "$PLUGIN_DIR/scripts/server.py"
