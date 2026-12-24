#!/bin/sh
# Installed under the executable names expected by the T3 provider drivers.
exec /usr/bin/python3 -I -B "${0%/*}/../t3code.py" "${0##*/}" "$@"
