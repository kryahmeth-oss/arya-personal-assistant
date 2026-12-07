@echo off
rem ARYA Community Edition - close / kapat
rem Closes only the ARYA running from THIS folder (and its own helper processes). No files are deleted.
rem Yalnizca BU klasorden calisan ARYAyi (ve kendi yardimci sureclerini) kapatir. Dosya silinmez.
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo ARYA is not installed. / ARYA kurulu degil.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" arya.py --kapat
echo.
timeout /t 5 >nul
