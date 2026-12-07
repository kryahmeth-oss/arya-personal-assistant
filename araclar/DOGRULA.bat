@echo off
rem Windows check: microphone, voice, models, panel. / Windows dogrulama modu.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --dogrula
pause
