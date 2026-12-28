@echo off
title WSN Monitor - Demo (auto)
cd /d "%~dp0"
echo Menjalankan WSN Monitor (port auto, browser terbuka otomatis)...
python -X utf8 wsn_web.py --port auto --baud 115200
pause
