#!/bin/sh
set -eu
cd "$(dirname "$0")"
DATA_DIR="${LEADFINDER_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/leadfinder}"
if [ ! -x "$DATA_DIR/runtime/bin/python" ]; then
  printf '%s\n' "Run sh setup.sh in this folder first."
  exit 1
fi
export LEADFINDER_DB="${LEADFINDER_DB:-$DATA_DIR/leadfinder.db}"
exec "$DATA_DIR/runtime/bin/python" -m streamlit run engine/app.py --server.address 127.0.0.1 --server.port "${LEADFINDER_PORT:-8502}" --server.headless true --browser.gatherUsageStats false
