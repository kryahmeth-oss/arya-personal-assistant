$ErrorActionPreference = "Continue"
$Kok = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Kok
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Yaz($m, $renk = "Cyan") { Write-Host $m -ForegroundColor $renk }
function Dur($m) { Yaz $m Red; Read-Host "Press Enter to close / Kapatmak için Enter"; exit 1 }

Yaz ""
Yaz "   =====  ARYA COMMUNITY EDITION — SETUP / KURULUM  =====" Magenta
Yaz "   Installs ARYA into this folder. Takes 5-15 minutes depending on your connection."
Yaz "   ARYA bu klasöre kuruluyor. İnternet hızına göre 5-15 dakika sürebilir."
Yaz "   Nothing is uploaded anywhere; downloads come only from PyPI, alphacephei.com (Vosk) and Hugging Face (Whisper)."
Yaz ""

# ---------------------------------------------------------------- 1) Python
function Python-Bul {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in "3.12", "3.13", "3.11") {
            $yol = & py "-$v" -c "import sys;print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $yol) { return ($yol | Select-Object -First 1).Trim() }
        }
    }
    foreach ($k in "python", "python3") {
        $c = Get-Command $k -ErrorAction SilentlyContinue
        if ($c -and $c.Source -notlike "*WindowsApps*") {
            $s = & $c.Source -c "import sys;print('%d.%d' % sys.version_info[:2]);print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $s.Count -ge 2) {
                $ver = [version]$s[0]
                if ($ver -ge [version]"3.11" -and $ver -le [version]"3.13") { return $s[1].Trim() }
            }
        }
    }
    foreach ($v in "312", "313", "311") {
        $yerel = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
        if (Test-Path $yerel) { return $yerel }
    }
    return $null
}

Yaz "[1/5] Checking Python / Python kontrol ediliyor..."
$Py = Python-Bul
if (-not $Py) {
    Yaz "      Python not found, installing Python 3.12 (winget) / Python bulunamadı, kuruluyor..." Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
        $Py = Python-Bul
    }
    if (-not $Py) { Dur "Python could not be installed. Install Python 3.12 from https://www.python.org and run KURULUM.bat again. / Python kurulamadı; python.org'dan Python 3.12 kurup KURULUM.bat'ı tekrar çalıştır." }
}
Yaz "      Python: $Py" Green

# Visual C++ runtime (needed by speech recognition) / konuşma tanıma için gerekli
$vc = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" -ErrorAction SilentlyContinue
if (-not $vc -or $vc.Installed -ne 1) {
    Yaz "      Installing Microsoft Visual C++ runtime (may ask for admin permission) / Visual C++ bileşeni kuruluyor..." Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install -e --id Microsoft.VCRedist.2015+.x64 --silent --accept-package-agreements --accept-source-agreements
    }
}

# ---------------------------------------------------------------- 2) Virtual environment + packages
Yaz "[2/5] Creating ARYA's own Python environment (.venv) / Python ortamı hazırlanıyor..."
$VenvPy = Join-Path $Kok ".venv\Scripts\python.exe"
$VenvPyw = Join-Path $Kok ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $VenvPy)) {
    & $Py -m venv (Join-Path $Kok ".venv")
    if (-not (Test-Path $VenvPy)) { Dur "Could not create the virtual environment. / Sanal ortam oluşturulamadı." }
}
Yaz "[3/5] Installing packages from PyPI / Paketler indiriliyor..."
& $VenvPy -m pip install --upgrade pip --disable-pip-version-check -q
& $VenvPy -m pip install -r (Join-Path $Kok "requirements.txt") --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Dur "Packages could not be installed. Check your internet connection and run KURULUM.bat again. / Paketler kurulamadı." }
& $VenvPy -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) { Yaz "      Note: tkinter missing, ARYA will run without the on-screen orb. / tkinter yok, küre gösterilmeyecek." Yellow }

# ---------------------------------------------------------------- 3) Speech models
Yaz "[4/5] Downloading speech models (English + Turkish wake word, Whisper) / Ses modelleri indiriliyor..."
& $VenvPy (Join-Path $Kok "arya.py") --indir
if ($LASTEXITCODE -ne 0) { Dur "Speech models could not be downloaded. Run KURULUM.bat again. / Ses modelleri indirilemedi." }

# ---------------------------------------------------------------- 4) Shortcuts
Yaz "[5/5] Creating shortcuts / Kısayollar oluşturuluyor..."
function Kisayol($hedef) {
    $sh = New-Object -ComObject WScript.Shell
    $k = $sh.CreateShortcut($hedef)
    $k.TargetPath = $VenvPyw
    $k.Arguments = '"' + (Join-Path $Kok "arya.py") + '"'
    $k.WorkingDirectory = $Kok
    $k.IconLocation = (Join-Path $Kok "arya.ico")
    $k.Description = "ARYA Community Edition - personal assistant"
    $k.Save()
}
Kisayol (Join-Path ([Environment]::GetFolderPath("Desktop")) "ARYA Community.lnk")
Yaz "      Desktop shortcut 'ARYA Community' created. / Masaüstüne 'ARYA Community' kısayolu eklendi." Green

Yaz ""
$c = Read-Host "Start ARYA automatically when Windows starts? / Windows açılınca otomatik başlasın mı? (Y/N - E/H)"
if ($c -match '^[EeYy]') {
    Kisayol (Join-Path ([Environment]::GetFolderPath("Startup")) "ARYA Community.lnk")
    Yaz "      OK, ARYA will start with Windows. / Tamam, her açılışta başlayacak." Green
}

Yaz ""
$c = Read-Host "Test the microphone and wake word now (1 minute, recommended)? / Mikrofon testini şimdi yapalım mı? (Y/N - E/H)"
if ($c -match '^[EeYy]') {
    & $VenvPy (Join-Path $Kok "arya.py") --kalibre
}

Yaz ""
Yaz "   =====  Setup complete! / Kurulum tamam!  =====" Magenta
Yaz "   ARYA is starting. The first-run wizard opens in the panel (right-click the orb > Open panel)."
Yaz "   ARYA başlıyor. İlk kurulum sihirbazı panelde açılır (küreye sağ tık > Paneli aç)."
Yaz "   Say 'Hey ARYA' or click the orb. / 'Hey Arya' de ya da küreye tıkla."
Start-Process -FilePath $VenvPyw -ArgumentList ('"' + (Join-Path $Kok "arya.py") + '"') -WorkingDirectory $Kok
