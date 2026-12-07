@echo off
rem Safely restarts ARYA from this folder. / ARYAyi guvenle yeniden baslatir.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --yeniden-baslat
timeout /t 8 >nul
