@echo off
rem Microphone selection and wake-word test. / Mikrofon secimi ve uyandirma testi.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --kalibre
pause
