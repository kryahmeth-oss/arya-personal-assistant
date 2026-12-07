@echo off
rem ARYA Community Edition - start / baslat
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo ARYA is not installed yet. Run KURULUM.bat first.
  echo ARYA henuz kurulmamis. Once KURULUM.bat dosyasini calistir.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0arya.py"
