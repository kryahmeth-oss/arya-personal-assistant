@echo off
rem ARYA Community Edition - remove shortcuts / kisayollari kaldir
rem Removes only the shortcuts and the ProgramData helper copy. Your data in this folder is NOT deleted.
rem Yalnizca kisayollari ve ProgramData yardimci kopyasini kaldirir. Bu klasordeki verilerin SILINMEZ.
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" arya.py --kapat
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=[Environment]::GetFolderPath('Startup'); Remove-Item (Join-Path $d 'ARYA Community.lnk') -ErrorAction SilentlyContinue; Remove-Item (Join-Path $s 'ARYA Community.lnk') -ErrorAction SilentlyContinue; Remove-Item (Join-Path $env:PROGRAMDATA 'AryaCommunity') -Recurse -Force -ErrorAction SilentlyContinue"
echo.
echo Shortcuts removed. To remove ARYA completely, delete this folder yourself.
echo The veri folder holds your notes, tasks and reminders - back it up first if you need them.
echo Kisayollar kaldirildi. ARYA tamamen kaldirmak icin bu klasoru kendin silebilirsin.
echo veri klasorunde notlarin, gorevlerin ve hatirlatmalarin var - gerekiyorsa once yedekle.
echo.
pause
