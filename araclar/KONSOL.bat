@echo off
rem Starts ARYA with a console window (for troubleshooting). / Konsol penceresiyle baslatir.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py
pause
