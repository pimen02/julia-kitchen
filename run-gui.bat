@echo off
REM Julia Kitchen — jalankan GUI di Windows (klik dua kali).
REM Butuh Python 3.10+ terpasang dan ada di PATH.
set PYTHONPATH=%~dp0src
python -m julia_kitchen gui
pause
