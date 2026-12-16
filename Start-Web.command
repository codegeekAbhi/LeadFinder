#!/bin/sh
set -eu
APP_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DATA_DIR="${LEADFINDER_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/leadfinder}"
if [ ! -x "$DATA_DIR/runtime/bin/python" ]; then
  sh "$APP_DIR/setup.sh"
fi
exec "$DATA_DIR/runtime/bin/python" -B "$APP_DIR/local_web.py" "$@"
