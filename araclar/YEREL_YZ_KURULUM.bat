@echo off
rem OPTIONAL: local AI (llama.cpp + a small open model, downloaded from official sources). Large download.
rem ISTEGE BAGLI: yerel yapay zeka (llama.cpp + kucuk acik model, resmi kaynaklardan indirilir). Buyuk indirme.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --arya3-adim yz
pause
