@echo off
rem Try ARYA without a microphone: type commands in the console. / Mikrofonsuz deneme.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --yazi
pause
