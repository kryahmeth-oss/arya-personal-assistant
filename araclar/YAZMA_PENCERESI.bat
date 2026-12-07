@echo off
rem Opens the ARYA typing window (same as Ctrl+Alt+A). / Yazma penceresini acar.
cd /d "%~dp0.."
start "" ".venv\Scripts\pythonw.exe" arya.py --hizli
