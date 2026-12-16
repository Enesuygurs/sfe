@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=..\.venv\Scripts\python.exe
if not exist "%PY%" set PY=python
echo Gerekli paket kontrol ediliyor (psutil)...
"%PY%" -m pip install -q psutil
"%PY%" windows_olcum.py
echo.
echo Olcum bitti. Bu pencereyi kapatabilirsiniz.
pause
