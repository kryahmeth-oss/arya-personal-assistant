@echo off
rem OPTIONAL: offline Turkish FEMALE voice (yazgi-tts, downloaded from Hugging Face into yz\ses). Large download (PyTorch CPU).
rem Check the yazgi-tts model license yourself before use. A male voice is never selected automatically.
rem ISTEGE BAGLI: internetsiz Turkce KADIN sesi (yazgi-tts). Buyuk indirme. Model lisansini kullanmadan once kendin kontrol et.
chcp 65001 >nul
cd /d "%~dp0.."
".venv\Scripts\python.exe" arya.py --arya3-adim ses
pause
