#!/bin/sh
# Julia Kitchen — jalankan GUI di Linux.
# Butuh Python 3.10+ dan tkinter (biasanya sudah termasuk).
# Kalau error "no display", jalankan dari sesi grafis (bukan SSH tanpa X).
export PYTHONPATH="$(dirname "$0")/src"
exec python3 -m julia_kitchen gui "$@"
