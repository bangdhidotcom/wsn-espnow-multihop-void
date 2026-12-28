@echo off
title WSN Monitor - Replay (tanpa hardware)
cd /d "%~dp0"
echo Menjalankan WSN Monitor mode REPLAY (tanpa ESP32)...
python -X utf8 wsn_web.py --replay wsn_log_20261227_061953.csv
pause
