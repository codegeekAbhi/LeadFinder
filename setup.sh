#!/bin/sh
set -eu
PLUGIN_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DATA_DIR="${LEADFINDER_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/leadfinder}"
python3 -c 'import sys; assert sys.version_info >= (3, 9), "Python 3.9 or newer is required"'
mkdir -p "$DATA_DIR"
python3 -m venv "$DATA_DIR/runtime"
"$DATA_DIR/runtime/bin/python" -m pip install --disable-pip-version-check -r "$PLUGIN_DIR/engine/requirements.txt"
printf '%s\n' "LeadFinder setup complete." "Runtime and personal database location: $DATA_DIR"
