"""Bilgisayar ve çalışma keşfi (ARYA 3).

Kullanıcının yazılı izniyle (ARYA 3 talimatı) şunları yerel olarak inceler; sonuçlar ARYA'nın kendi
veritabanında ve `veri\\sistem_bilgisi.json`, `veri\\kesif.json` dosyalarında kalır, hiçbir yere gönderilmez:
- Donanım, Windows, diskler, Python sürümleri, ses aygıtları, Türkçe ses desteği, yapay zekâ araçları
- Kurulu programlar (yalnızca ad/sürüm; kayıt defterinden okunur, hiçbir şey değiştirilmez)
- Çalışma klasörlerinin envanteri (dosya içeriği burada okunmaz; içerik dizini ayrı ve yavaş çalışır)
- Proje grupları ve ARYA'daki projelerle olası eşleşmeler (onaylanana kadar "ARYA'nın önerisi")
- Yazılım geliştirme projeleri (Geliştirme Defteri) ve kreatif dosyalar (Kreatif Stüdyo)
Hariç: parola kasaları, anahtar/sertifika dosyaları, sistem ve uygulama veri klasörleri, bulutta duran
dosyaların içeriği (yalnızca ad/tarih okunur; dosya indirilmez)."""

import datetime as dt
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from .turkce import sade
from .veri import VERI_KLASORU, simdi
from .yollar import KAYITLAR, KOK, atomik_yaz

log = logging.getLogger("arya.kesif")
PENCERESIZ = 0x08000000 if os.name == "nt" else 0
SISTEM_DOSYASI = VERI_KLASORU / "sistem_bilgisi.json"
KESIF_DOSYASI = VERI_KLASORU / "kesif.json"

TUR = {
    "belge": {".docx", ".doc", ".odt", ".rtf", ".txt", ".md"}, "pdf": {".pdf"},
    "tablo": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"}, "sunum": {".pptx", ".ppt", ".key", ".odp"},
    "gorsel": {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff", ".heic", ".svg", ".bmp"},
    "video": {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv", ".webm"},
    "tasarim": {".psd", ".ai", ".indd", ".idml", ".aep", ".prproj", ".xd", ".fig", ".cdr", ".eps", ".blend", ".skp"},
    "kod": {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".ps1", ".bat", ".cmd", ".json", ".vue"},
    "arsiv": {".zip", ".rar", ".7z", ".tar", ".gz"}, "ses": {".mp3", ".wav", ".m4a", ".aac", ".flac"},
}
UZANTI_TURU = {u: t for t, uz in TUR.items() for u in uz}
ATLA = {"node_modules", "__pycache__", ".git", ".venv", "venv", "env", "site-packages", "appdata", "$recycle.bin",
        "system volume information", "windows", "program files", "program files (x86)", "programdata",
        ".cache", "cache", "dist", "build", "out", ".next", ".idea", ".vs", "packages", "vendor", "modeller"}
PROJE_IPUCLARI = ("katalog", "film", "tds", "sponsor", "ajanda", "2027", "fuar", "sunum", "web", "site", "stok",
                  "portal", "kooperatif", "ambalaj", "arya", "bahce", "ev")  # COMMUNITY: kişisel proje/marka adları kaldırıldı
YAZILIM_SINIFI = [
    ("Adobe", ("photoshop", "illustrator", "indesign", "premiere", "after effects", "acrobat", "creative cloud",
               "lightroom", "media encoder", "audition", "adobe express")),
    ("Microsoft Office", ("microsoft 365", "office", "word", "excel", "powerpoint", "onenote", "microsoft teams")),
    ("E-posta", ("outlook", "thunderbird", "mailbird")),
    ("Video", ("clipchamp", "capcut", "davinci", "vegas", "filmora", "handbrake", "obs studio", "shotcut", "vlc",
               "kdenlive", "camtasia")),
    ("Görsel / tasarım", ("canva", "figma", "gimp", "inkscape", "blender", "affinity", "coreldraw", "sketchup",
                          "paint.net", "krita")),
    ("Tarayıcı", ("google chrome", "microsoft edge", "firefox", "yandex", "opera", "brave", "vivaldi")),
    ("Geliştirme", ("visual studio code", "git", "python", "node.js", "claude", "codex", "chatgpt", "cursor",
                    "windows terminal", "powershell 7", "github desktop", "docker", "android studio", "postman",
                    "electron", "notepad++", "sublime", "jetbrains")),
    ("Yapay zekâ", ("ollama", "lm studio", "gpt4all", "jan")),
    ("İletişim", ("whatsapp", "telegram", "zoom", "slack", "skype", "discord", "teams")),
]


# ---------------------------------------------------------------- yardımcılar
def _ps(komut, zaman=40):
    if os.name != "nt":
        return None
    try:
        c = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + komut],
                           capture_output=True, timeout=zaman, creationflags=PENCERESIZ)
        return c.stdout.decode("utf-8-sig", "ignore").strip()
    except Exception:
        return None


def _ps_json(komut, zaman=40):
    cikti = _ps(komut + " | ConvertTo-Json -Compress -Depth 3", zaman)
    if not cikti:
        return []
    try:
        v = json.loads(cikti)
        return v if isinstance(v, list) else [v]
    except ValueError:
        return []


def _gb(b):
    return round((b or 0) / 1024 ** 3, 1)


def haric_mi(ad):
    from .dizin import HARIC_AD, HARIC_UZANTI
    s = sade(ad)
    return os.path.splitext(ad)[1].lower() in HARIC_UZANTI or any(h in s for h in HARIC_AD)


# ---------------------------------------------------------------- 1) donanım ve sistem
def _aygit_adi(ad):
    """Bluetooth sürücü dizgilerini okunur ada çevirir: '...%1 Hands-Free%0\n;(QCY T13 Pro))' → 'QCY T13 Pro (Bluetooth)'."""
    ad = " ".join(str(ad or "").split())
    if "%1" in ad or "@System32" in ad:
        m = re.findall(r";\(([^()]+)\)", ad)
        tur = "kulaklık" if "Kulakl" in ad else "Bluetooth"
        return f"{m[-1].strip()} ({tur})" if m else ""
    return ad.replace(" ()", "").strip()


def donanim():
    b = {"zaman": simdi(), "isletim_sistemi": platform.platform(), "python_arya": sys.version.split()[0],
         "islemci_cekirdek": os.cpu_count()}
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                b["islemci"] = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
                urun = str(winreg.QueryValueEx(k, "ProductName")[0])
                derleme = str(winreg.QueryValueEx(k, "CurrentBuild")[0])
                # Windows 11 kayıt defterinde hâlâ "Windows 10" yazar; derleme 22000+ ise Windows 11'dir.
                if derleme.isdigit() and int(derleme) >= 22000:
                    urun = urun.replace("Windows 10", "Windows 11")
                b["windows"] = f"{urun} {winreg.QueryValueEx(k, 'DisplayVersion')[0]}"
                b["windows_derleme"] = derleme
        except Exception:
            pass
        try:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            b["ram_gb"], b["bos_ram_gb"] = _gb(m.ullTotalPhys), _gb(m.ullAvailPhys)
        except Exception:
            pass
        b["ekran_karti"] = [{"ad": g.get("Name"), "bellek_gb": _gb(g.get("AdapterRAM"))}
                            for g in _ps_json("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM")]
        b["diskler"] = []
        try:
            import ctypes
            maske = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                if maske >> i & 1:
                    harf = f"{chr(65 + i)}:\\"
                    tur = ctypes.windll.kernel32.GetDriveTypeW(harf)
                    if tur in (2, 3):  # çıkarılabilir / sabit
                        try:
                            u = shutil.disk_usage(harf)
                            b["diskler"].append({"surucu": harf[:2], "tur": "çıkarılabilir" if tur == 2 else "sabit",
                                                 "boyut_gb": _gb(u.total), "bos_gb": _gb(u.free)})
                        except OSError:
                            pass
        except Exception:
            pass
        py = _ps("py -0p", 20)
        b["python_surumleri"] = [s.strip() for s in (py or "").splitlines() if s.strip()][:10]
    else:
        u = shutil.disk_usage("/")
        b["diskler"] = [{"surucu": "/", "tur": "sabit", "boyut_gb": _gb(u.total), "bos_gb": _gb(u.free)}]
    # Ses
    try:
        import sounddevice as sd
        cihaz = sd.query_devices()
        b["mikrofonlar"] = sorted({_aygit_adi(d["name"]) for d in cihaz if d.get("max_input_channels", 0) > 0} - {""})[:8]
        b["hoparlorler"] = sorted({d["name"] for d in cihaz if d.get("max_output_channels", 0) > 0})[:8]
    except Exception:
        b["mikrofonlar"], b["hoparlorler"] = [], []
    b["sesler"] = sesler()
    b["yz_araclari"] = yz_araclari()
    b["oneri"] = performans_onerisi(b)
    return b


def sesler():
    """SAPI (klasik) ve OneCore (modern) Windows sesleri; Türkçe olanlar işaretlenir."""
    sonuc = {"sapi": [], "onecore": [], "turkce": []}
    if os.name != "nt":
        return sonuc
    try:
        import winreg
        for anahtar, tur in ((r"SOFTWARE\Microsoft\Speech\Voices\Tokens", "sapi"),
                             (r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens", "onecore")):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, anahtar) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        alt = winreg.EnumKey(k, i)
                        try:
                            with winreg.OpenKey(k, alt + r"\Attributes") as a:
                                ad = winreg.QueryValueEx(a, "Name")[0]
                                dil = winreg.QueryValueEx(a, "Language")[0]
                        except OSError:
                            ad, dil = alt, ""
                        sonuc[tur].append(ad)
                        if str(dil).lower() in ("41f", "041f") or "turk" in ad.lower() or "tolga" in ad.lower():
                            sonuc["turkce"].append(f"{ad} ({tur})")
            except OSError:
                pass
    except Exception:
        pass
    from .yerel_ses import PIPER_EXE, YAZGI_PY
    if PIPER_EXE.exists():
        sonuc["turkce"].append("Piper (ARYA yerel Türkçe ses)")
    if YAZGI_PY.exists():
        sonuc["turkce"].append("yazgı-tts kadın sesi (ARYA yerel)")
    return sonuc


def yz_araclari():
    ev = Path.home()
    yerel = Path(os.environ.get("LOCALAPPDATA", ev / "AppData" / "Local"))
    sonuc = {}
    adaylar = {"Ollama": [yerel / "Programs" / "Ollama" / "ollama.exe", shutil.which("ollama")],
               "LM Studio": [yerel / "Programs" / "LM Studio" / "LM Studio.exe", ev / ".lmstudio"],
               "GPT4All": [yerel / "Programs" / "gpt4all"],
               "ARYA yerel model (llama.cpp)": [KOK / "yz" / "llama"]}
    for ad, yollar in adaylar.items():
        if any(y and Path(y).exists() for y in yollar):
            sonuc[ad] = "kurulu"
    modeller = []
    for kok in (ev / ".ollama" / "models" / "manifests", ev / ".lmstudio" / "models", ev / ".cache" / "lm-studio",
                KOK / "yz" / "modeller"):
        if kok.exists():
            for p in list(kok.rglob("*"))[:400]:
                if p.is_file() and (p.suffix == ".gguf" or "manifests" in str(p)):
                    modeller.append(p.name if p.suffix == ".gguf" else "/".join(p.parts[-2:]))
    sonuc["modeller"] = modeller[:20]
    sonuc["whisper"] = sorted(p.name for p in (KOK / "modeller").glob("whisper-*")) if (KOK / "modeller").exists() else []
    return sonuc


def performans_onerisi(b):
    ram = b.get("ram_gb") or 0
    gpu = " ".join(g.get("ad") or "" for g in b.get("ekran_karti") or []).lower()
    ayri_gpu = any(k in gpu for k in ("nvidia", "geforce", "rtx", "radeon rx", "arc a"))
    if ram >= 15 and ayri_gpu:
        return {"seviye": "guclu", "model": "4B–8B model rahat çalışır", "baglam": 8192}
    if ram >= 15:
        return {"seviye": "orta", "model": "4B model (yavaş ama kullanılabilir)", "baglam": 6144}
    if ram >= 7:
        return {"seviye": "hafif", "model": "2B civarı küçük model; yalnızca gerektiğinde açılmalı", "baglam": 4096}
    return {"seviye": "yetersiz", "model": "yerel dil modeli önerilmez", "baglam": 2048}


# ---------------------------------------------------------------- 2) programlar
def programlar():
    bulunan = {}
    if os.name == "nt":
        try:
            import winreg
            kokler = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
            for hk, yol in kokler:
                try:
                    with winreg.OpenKey(hk, yol) as k:
                        for i in range(winreg.QueryInfoKey(k)[0]):
                            try:
                                with winreg.OpenKey(k, winreg.EnumKey(k, i)) as a:
                                    ad = winreg.QueryValueEx(a, "DisplayName")[0]
                                    try:
                                        surum = winreg.QueryValueEx(a, "DisplayVersion")[0]
                                    except OSError:
                                        surum = ""
                                    if ad and "update" not in ad.lower()[:12]:
                                        bulunan[ad.strip()] = str(surum)
                            except OSError:
                                continue
                except OSError:
                    continue
        except Exception:
            pass
        for a in _ps_json("Get-StartApps | Select-Object Name", 60):
            if a.get("Name"):
                bulunan.setdefault(a["Name"].strip(), "")
    siniflar = defaultdict(list)
    for ad, surum in sorted(bulunan.items()):
        s = ad.lower()
        for sinif, anahtarlar in YAZILIM_SINIFI:
            if any(re.search(rf"(^|[^a-z]){re.escape(k)}([^a-z]|$)", s) for k in anahtarlar):
                siniflar[sinif].append(ad + (f" {surum}" if surum else ""))
                break
    return {"toplam": len(bulunan), "siniflar": {k: sorted(set(v))[:25] for k, v in siniflar.items()}}


# ---------------------------------------------------------------- 3) klasör envanteri
def kokler():
    ev = Path.home()
    sonuc = []
    for ad, yol in (("Masaüstü", ev / "Desktop"), ("Belgeler", ev / "Documents"), ("İndirilenler", ev / "Downloads"),
                    ("OneDrive", ev / "OneDrive"), ("Projects", ev / "Projects"), ("Tools", ev / "Tools")):
        if yol.exists():
            sonuc.append((ad, yol))
    if os.name == "nt":
        for harf in "DE":
            p = Path(f"{harf}:\\")
            try:
                if p.exists():
                    sonuc.append((f"{harf}: sürücüsü", p))
            except OSError:
                pass
    return sonuc


def klasor_ozeti(klasor, sure_siniri, azami_dosya=25000):
    """Bir klasörün özetini çıkarır (içerik okumadan)."""
    o = {"yol": str(klasor), "ad": klasor.name, "dosya": 0, "boyut": 0, "son": 0.0, "turler": Counter(),
         "gelistirme": [], "son_dosyalar": [], "eksik": False}
    yigin = [(klasor, 0)]
    son_dosyalar = []
    while yigin:
        if time.time() > sure_siniri or o["dosya"] >= azami_dosya:
            o["eksik"] = True
            break
        d, derin = yigin.pop()
        try:
            with os.scandir(d) as it:
                girdiler = list(it)
        except OSError:
            continue
        adlar = {e.name.lower() for e in girdiler}
        if derin <= 3 and ({"package.json", ".git", "requirements.txt", "pyproject.toml", "firebase.json"} & adlar or
                           ("index.html" in adlar and derin <= 2)):
            o["gelistirme"].append(d.path if hasattr(d, "path") else str(d))
        for e in girdiler:
            ad = e.name
            if ad.startswith(("~$", ".")) or haric_mi(ad):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if ad.lower() not in ATLA and derin < 7:
                        yigin.append((Path(e.path), derin + 1))
                    continue
                st = e.stat(follow_symlinks=False)  # bulut dosyasını indirmez (yalnızca öznitelik)
            except OSError:
                continue
            o["dosya"] += 1
            o["boyut"] += st.st_size
            o["son"] = max(o["son"], st.st_mtime)
            tur = UZANTI_TURU.get(os.path.splitext(ad)[1].lower(), "diger")
            o["turler"][tur] += 1
            if tur != "diger" and tur != "kod":
                son_dosyalar.append((st.st_mtime, e.path))
    son_dosyalar.sort(reverse=True)
    o["son_dosyalar"] = [y for _, y in son_dosyalar[:6]]
    o["turler"] = dict(o["turler"])
    return o


def grup_anahtari(ad):
    """Aynı projenin sürümlerini birleştirmek için ad kökü: 'Ornek-TDS-Electron-1.0.1-FIX' -> 'ornek tds electron'."""
    s = sade(Path(ad).stem)
    s = re.sub(r"\b(v|rev|r|sprint|hotfix|surum|versiyon|fix|fixed|final|son|yeni|eski|kopya|copy|yedek|backup|"
               r"tam|demo|test|deneme|live|asama)\b", " ", s)
    s = re.sub(r"\b(v|r|rev)\d+\b", " ", s)
    s = re.sub(r"\b\d+([ .]\d+)*\b", " ", s)
    s = re.sub(r"\b(\w) (\w{2,})\b", r"\1\2", s)  # "x ray" -> "xray"
    s = re.sub(r"\b[a-z]\b", " ", s)
    return " ".join(s.split())[:60]


def envanter(sure_sn=240):
    bitis = time.time() + sure_sn
    sonuc = {"kokler": [], "klasorler": []}
    for etiket, kok in kokler():
        k = {"ad": etiket, "yol": str(kok), "alt_klasor": 0, "gevsek_dosya": 0}
        try:
            girdiler = list(os.scandir(kok))
        except OSError:
            continue
        for e in girdiler:
            if e.name.startswith((".", "$", "~$")) or e.name.lower() in ATLA or haric_mi(e.name):
                continue
            try:
                klasor_mu = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if klasor_mu:
                k["alt_klasor"] += 1
                kalan = max(5, (bitis - time.time()) / max(1, len(girdiler)))
                o = klasor_ozeti(Path(e.path), min(bitis, time.time() + kalan))
                o["kok"] = etiket
                sonuc["klasorler"].append(o)
            else:
                k["gevsek_dosya"] += 1
        sonuc["kokler"].append(k)
        if time.time() > bitis:
            sonuc["zaman_asimi"] = True
            break
    return sonuc


# ---------------------------------------------------------------- 4) projeler
GENEL_ANAHTAR = {"uretim", "tesis", "tesisleri", "film", "filmi", "tanitim", "site", "sitesi", "katalog", "web", "sunum",
                 "haber", "sosyal", "medya", "etkinlik", "urun", "teknik", "kurumsal", "icerik", "plan", "kisisel"}


def projeleri_iliskilendir(v, env):
    """Klasörleri ARYA projeleriyle eşleştirir; aynı kökten gelen sürümleri bir grupta toplar.
    Eşleşmeler 'kesif' kaynaklı ve onaysızdır (ARYA'nın önerisi)."""
    gruplar = defaultdict(list)
    for o in env["klasorler"]:
        gruplar[grup_anahtari(o["ad"]) or sade(o["ad"])].append(o)
    projeler = v.sorgu("SELECT id, ad, anahtar_kelimeler FROM projeler WHERE silindi=0")
    eslesen, yeni_adaylar = 0, []
    genel = {"proje", "projesi", "projeleri", "ve", "icin", "isi", "the", "ile", "web", "yeni"}

    def benzer(a, b):
        return a == b or (len(a) >= 4 and len(b) >= 4 and a[:5] == b[:5])

    def proje_kelimeleri(p):
        ad = sade(p["ad"])
        ad = re.sub(r"\b(\w) (\w{2,})\b", r"\1\2", ad)
        pk = {k for k in ad.split() if len(k) > 1}
        try:
            kw = json.loads(p["anahtar_kelimeler"] or "[]")
            ana = kw.get("ana", []) if isinstance(kw, dict) else kw
        except ValueError:
            ana = []
        return pk - genel, {tuple(re.sub(r"\b(\w) (\w{2,})\b", r"\1\2", sade(k)).split())
                            for k in ana if isinstance(k, str)}

    pkler = [(p, *proje_kelimeleri(p)) for p in projeler]
    for anahtar, uyeler in gruplar.items():
        kel = {k for k in anahtar.split() if len(k) > 1} - genel
        en_iyi, puan = None, 0.0
        for p, pk, ana in pkler:
            if not pk or not kel:
                continue
            ortak = {k for k in pk if any(benzer(k, x) for x in kel)}
            skor = len(ortak) / len(pk)
            ayirt = [a for a in ana if a and not set(a) <= GENEL_ANAHTAR | genel and len("".join(a)) >= 4]
            if any(all(any(benzer(w, x) for x in kel) for w in a) for a in ayirt):
                skor = max(skor, 0.6)
            if skor > puan:
                en_iyi, puan = p, skor
        son = max(u["son"] for u in uyeler)
        dosya = sum(u["dosya"] for u in uyeler)
        if en_iyi and puan >= 0.5:
            for u in uyeler:
                v.calistir("INSERT INTO proje_baglantilari (proje_id, grup, yol, tur, guven, kaynak, onay, son_degisim, "
                           "dosya_sayisi, ozet, eklenme) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(proje_id, yol) DO "
                           "UPDATE SET guven=excluded.guven, son_degisim=excluded.son_degisim, "
                           "dosya_sayisi=excluded.dosya_sayisi, ozet=excluded.ozet",
                           (en_iyi["id"], anahtar, u["yol"], "klasor", round(puan, 2), "kesif", 0, u["son"], u["dosya"],
                            json.dumps(u["turler"], ensure_ascii=False), simdi()))
            eslesen += 1
        elif any(ip in anahtar for ip in PROJE_IPUCLARI) or dosya >= 15:
            yeni_adaylar.append({"grup": anahtar, "klasorler": [u["yol"] for u in uyeler], "dosya": dosya,
                                 "son": son, "turler": dict(sum((Counter(u["turler"]) for u in uyeler), Counter()))})
    yeni_adaylar.sort(key=lambda a: a["son"], reverse=True)
    return {"grup_sayisi": len(gruplar), "eslesen_grup": eslesen, "yeni_adaylar": yeni_adaylar[:40]}


def teknoloji(yol):
    p = Path(yol)
    t = []
    try:
        adlar = {x.name.lower() for x in p.iterdir()}
    except OSError:
        return ""
    if "package.json" in adlar:
        try:
            pj = json.loads((p / "package.json").read_text(encoding="utf-8", errors="ignore"))
            bag = {**pj.get("dependencies", {}), **pj.get("devDependencies", {})}
            t.append("Electron" if "electron" in bag else "Node.js")
            if "react" in bag:
                t.append("React")
            if "vite" in bag:
                t.append("Vite")
        except Exception:
            t.append("Node.js")
    if "requirements.txt" in adlar or "pyproject.toml" in adlar or any(a.endswith(".py") for a in adlar):
        t.append("Python")
    if "firebase.json" in adlar:
        t.append("Firebase")
    if "index.html" in adlar or (p / "public" / "index.html").exists():
        t.append("HTML/JS")
    if any(a.endswith(".ps1") for a in adlar):
        t.append("PowerShell")
    return ", ".join(dict.fromkeys(t))


def gelistirme_defteri(v, env):
    adaylar = {}
    for o in env["klasorler"]:
        for y in o.get("gelistirme") or []:
            adaylar.setdefault(y, o)
    ark = Path(KOK)
    adaylar.setdefault(str(ark), {"son": time.time()})
    kayit = 0
    for yol, o in list(adaylar.items())[:80]:
        p = Path(yol)
        try:
            dosyalar = [x for x in p.iterdir() if x.is_file()]
        except OSError:
            continue
        mdler = sorted([x for x in dosyalar if x.suffix.lower() == ".md"], key=lambda x: x.stat().st_mtime,
                       reverse=True)
        son_rapor = ozet = None
        if mdler:
            son_rapor = mdler[0].name
            try:
                ilk = [s.strip("# ").strip() for s in mdler[0].read_text(encoding="utf-8", errors="ignore")
                       .splitlines()[:40] if s.strip()]
                ozet = " | ".join(ilk[:4])[:400]
            except OSError:
                pass
        git_son = None
        head = p / ".git" / "logs" / "HEAD"
        if head.exists():
            try:
                satir = head.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[-1]
                zaman = int(satir.split(">")[1].split()[0])
                git_son = f"{dt.datetime.fromtimestamp(zaman):%d.%m.%Y %H:%M} — {satir.split(chr(9))[-1][:120]}"
            except Exception:
                pass
        surum = None
        if (p / "package.json").exists():
            try:
                surum = json.loads((p / "package.json").read_text(encoding="utf-8", errors="ignore")).get("version")
            except Exception:
                pass
        m = re.search(r"v?(\d+(?:\.\d+){1,2})", p.name)
        surum = surum or (m.group(1) if m else None)
        testler = sorted([x.name for x in dosyalar if re.search(r"test|dogrulama|rapor", x.name, re.I)
                          and x.suffix.lower() in (".md", ".txt", ".html")])[-3:]
        yedekler = sorted([x.name for x in dosyalar if x.suffix.lower() in (".zip", ".7z", ".bak")])[-3:]
        son_dosyalar = sorted(((x.stat().st_mtime, x.name) for x in dosyalar), reverse=True)[:6]
        son = max([t for t, _ in son_dosyalar] or [o.get("son") or 0])
        ad = "ARYA" if p == ark else p.name
        v.calistir("INSERT INTO gelistirme (ad, yol, teknoloji, surum, son_degisim, git_son, son_rapor, son_rapor_ozet, "
                   "test_raporu, yedekler, son_dosyalar, guncelleme) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                   "ON CONFLICT(yol) DO UPDATE SET teknoloji=excluded.teknoloji, surum=excluded.surum, "
                   "son_degisim=excluded.son_degisim, git_son=excluded.git_son, son_rapor=excluded.son_rapor, "
                   "son_rapor_ozet=excluded.son_rapor_ozet, test_raporu=excluded.test_raporu, "
                   "yedekler=excluded.yedekler, son_dosyalar=excluded.son_dosyalar, guncelleme=excluded.guncelleme",
                   (ad, str(p), teknoloji(p), surum, son, git_son, son_rapor, ozet, json.dumps(testler, ensure_ascii=False),
                    json.dumps(yedekler, ensure_ascii=False), json.dumps([n for _, n in son_dosyalar], ensure_ascii=False),
                    simdi()))
        kayit += 1
    return kayit


# ---------------------------------------------------------------- 5) kreatif dosyalar
ORAN_KALIP = re.compile(r"(?<!\d)(4\s?[x:_]\s?5|16\s?[x:_]\s?9|9\s?[x:_]\s?16|1\s?[x:_]\s?1)(?!\d)|dikey|yatay|kare|"
                        r"vertical|horizontal|square|reels?|story", re.I)
DIL_KALIP = re.compile(r"(?<![a-z])(tr|en|eng|fr|it|ru|ar|de|es|el|turkce|ingilizce|fransizca|italyanca|rusca|arapca)"
                       r"(?![a-z])", re.I)
DIL_AD = {"tr": "Türkçe", "turkce": "Türkçe", "en": "İngilizce", "eng": "İngilizce", "ingilizce": "İngilizce",
          "fr": "Fransızca", "fransizca": "Fransızca", "it": "İtalyanca", "italyanca": "İtalyanca", "ru": "Rusça",
          "rusca": "Rusça", "ar": "Arapça", "arapca": "Arapça", "de": "Almanca", "es": "İspanyolca", "el": "Yunanca"}


def mp4_sure(yol):
    """MP4/MOV süresini 'mvhd' kutusundan okur (yalnızca kutu başlıkları; tüm dosya okunmaz)."""
    import struct
    try:
        with open(yol, "rb") as f:
            boyut = os.fstat(f.fileno()).st_size

            def kutular(bas, son):
                konum = bas
                while konum + 8 <= son:
                    f.seek(konum)
                    b = f.read(8)
                    if len(b) < 8:
                        return
                    uzun, tur = struct.unpack(">I4s", b)
                    baslik = 8
                    if uzun == 1:
                        uzun = struct.unpack(">Q", f.read(8))[0]
                        baslik = 16
                    elif uzun == 0:
                        uzun = son - konum
                    if uzun < baslik:
                        return
                    yield tur, konum + baslik, konum + uzun
                    konum += uzun
            for tur, ic, son in kutular(0, boyut):
                if tur == b"moov":
                    for t2, ic2, _ in kutular(ic, son):
                        if t2 == b"mvhd":
                            f.seek(ic2)
                            v = f.read(1)[0]
                            f.read(3)
                            if v == 1:
                                f.read(16)
                                olcek, sure = struct.unpack(">IQ", f.read(12))
                            else:
                                f.read(8)
                                olcek, sure = struct.unpack(">II", f.read(8))
                            return round(sure / olcek, 1) if olcek else None
    except Exception:
        return None
    return None


def mp4_boyut(yol):
    """Videonun görüntü boyutu (genişlik, yükseklik): görüntü izinin 'tkhd' kutusundan; tüm dosya okunmaz."""
    import struct
    try:
        with open(yol, "rb") as f:
            boyut = os.fstat(f.fileno()).st_size

            def kutular(bas, son):
                konum = bas
                while konum + 8 <= son:
                    f.seek(konum)
                    b = f.read(8)
                    if len(b) < 8:
                        return
                    uzun, tur = struct.unpack(">I4s", b)
                    baslik = 8
                    if uzun == 1:
                        uzun = struct.unpack(">Q", f.read(8))[0]
                        baslik = 16
                    elif uzun == 0:
                        uzun = son - konum
                    if uzun < baslik:
                        return
                    yield tur, konum + baslik, konum + uzun
                    konum += uzun
            for tur, ic, son in kutular(0, boyut):
                if tur != b"moov":
                    continue
                for t2, ic2, son2 in kutular(ic, son):
                    if t2 != b"trak":
                        continue
                    for t3, ic3, son3 in kutular(ic2, son2):
                        if t3 == b"tkhd" and son3 - ic3 >= 84:
                            f.seek(son3 - 8)
                            g, y = struct.unpack(">II", f.read(8))
                            g, y = g >> 16, y >> 16
                            if g and y:
                                return g, y
    except Exception:
        return None
    return None


def oran_adi(g, y):
    """1080x1350 → '4:5', 1920x1080 → '16:9', 1080x1920 → '9:16', 1080x1080 → '1:1'."""
    if not (g and y):
        return None
    r = g / y
    for ad, deger in (("16:9", 16 / 9), ("9:16", 9 / 16), ("4:5", 4 / 5), ("1:1", 1.0), ("4:3", 4 / 3), ("21:9", 21 / 9)):
        if abs(r - deger) / deger < 0.03:
            return ad
    return f"{g}x{y}"


def kreatif_tara(v, env, azami=400):
    """Video ve tasarım dosyalarını gruplayıp oran/dil/sürüm ipuçlarını dosya adından çıkarır."""
    sayi = 0
    for o in env["klasorler"]:
        if not (o["turler"].get("video") or o["turler"].get("tasarim")):
            continue
        for kok, _, dosyalar in os.walk(o["yol"]):
            if any(a in Path(kok).parts for a in ("node_modules", ".git")):
                continue
            for ad in dosyalar:
                uz = os.path.splitext(ad)[1].lower()
                tur = UZANTI_TURU.get(uz)
                if tur not in ("video", "tasarim") or haric_mi(ad):
                    continue
                yol = os.path.join(kok, ad)
                try:
                    st = os.stat(yol)
                except OSError:
                    continue
                s = sade(ad)
                m = ORAN_KALIP.search(ad)
                oran = re.sub(r"[\s_x]", ":", m.group(0)).replace("::", ":") if m and m.group(1) else \
                    {"dikey": "9:16", "vertical": "9:16", "reel": "9:16", "reels": "9:16", "story": "9:16",
                     "yatay": "16:9", "horizontal": "16:9", "kare": "1:1", "square": "1:1"}.get(
                        (m.group(0).lower() if m else ""), None)
                diller = sorted({DIL_AD[d.lower()] for d in DIL_KALIP.findall(s)})
                sm = re.search(r"(?<![a-z])(v|rev|r)\s?(\d+)", s)
                sure = mp4_sure(yol) if uz in (".mp4", ".mov", ".m4v") else None
                if not oran and uz in (".mp4", ".mov", ".m4v"):  # adında yoksa gerçek görüntü boyutundan
                    oran = oran_adi(*(mp4_boyut(yol) or (None, None)))
                v.calistir("INSERT INTO kreatif (grup, yol, ad, tur, oran, dil, sure_sn, surum, son_degisim, guncelleme) "
                           "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(yol) DO UPDATE SET oran=excluded.oran, "
                           "dil=excluded.dil, sure_sn=excluded.sure_sn, son_degisim=excluded.son_degisim, "
                           "guncelleme=excluded.guncelleme",
                           (grup_anahtari(o["ad"]) or o["ad"], yol, ad, tur, oran, ", ".join(diller) or None, sure,
                            sm.group(0) if sm else None, st.st_mtime, simdi()))
                sayi += 1
                if sayi >= azami:
                    return sayi
    return sayi


# ---------------------------------------------------------------- 6) profil
# COMMUNITY AKTARIM NOTU: kişisel ARYA'da burada kullanıcının iş, marka, ilgi alanı ve kişisel bilgileri vardı;
# tamamen kaldırıldı. Community'de profil ilk açılışta BOŞ olmalı; kullanıcı kendisi eklemeli.
KULLANICI_PROFILI = []


def profil_tohumla(v):
    """Kullanıcının ARYA 3 talimatında yazdığı bilgiler: 'kullanici' (doğrulanmış) seviyesinde, bir kez."""
    eklenen = 0
    for kategori, baslik, icerik in KULLANICI_PROFILI:
        if v.sorgu("SELECT 1 FROM kayitlar WHERE baslik=? AND kaynak LIKE 'ARYA 3 talimatı%' AND silindi=0", (baslik,)):
            continue
        v.ekle("kayitlar", kategori=kategori, baslik=baslik, icerik=icerik, dogrulama="kullanici", oncelik=1,
               alan="kisisel" if kategori == "kisisel" else "is",
               kaynak=f"ARYA 3 talimatı ({dt.date.today():%d.%m.%Y})")
        eklenen += 1
    return eklenen


def profil_cikarimlari(v, env, prog):
    """Keşiften çıkarılan çalışma bilgileri: 'tahmin' (ARYA'nın çıkarımı) seviyesinde, her keşifte yenilenir."""
    v.calistir("UPDATE kayitlar SET silindi=1 WHERE kaynak LIKE 'Bilgisayar keşfi%' AND dogrulama='tahmin'")
    turler = Counter()
    son30 = time.time() - 30 * 86400
    aktif = []
    for o in env["klasorler"]:
        turler.update(o["turler"])
        if o["son"] >= son30:
            aktif.append(o["ad"])
    cumleler = []
    if turler:
        en = ", ".join(f"{t} ({n})" for t, n in turler.most_common(5))
        cumleler.append(("Dosya türleri", f"Çalışma klasörlerinde en çok bulunan dosya türleri: {en}."))
    if aktif:
        cumleler.append(("Son 30 günde aktif klasörler", ", ".join(sorted(aktif)[:15]) + "."))
    for sinif in ("Adobe", "Microsoft Office", "Video", "Görsel / tasarım", "Geliştirme"):
        if prog["siniflar"].get(sinif):
            cumleler.append((f"Kullanılan araçlar: {sinif}", ", ".join(prog["siniflar"][sinif][:8]) + "."))
    kaynak = f"Bilgisayar keşfi ({dt.date.today():%d.%m.%Y})"
    for baslik, icerik in cumleler:
        v.ekle("kayitlar", kategori="profil", baslik=baslik, icerik=icerik, dogrulama="tahmin", oncelik=3,
               alan="is", kaynak=kaynak)
    return len(cumleler)


# ---------------------------------------------------------------- 7) dizin izinleri
def dizin_klasorlerini_ayarla(ayar):
    """Kullanıcının ARYA 3 talimatıyla izin verdiği çalışma klasörleri dosya dizinine eklenir.
    İndirilenler ve harici sürücüler yalnızca 'dosya adı' modunda (rastgele/hassas belgeler olabilir)."""
    mevcut = {str(Path(k["yol"]).expanduser()).lower() for k in (ayar.get("dizin_klasorleri") or [])
              if isinstance(k, dict)}
    yeni = list(ayar.get("dizin_klasorleri") or [])
    for etiket, yol in kokler():
        if str(yol).lower() in mevcut or etiket == "Tools":
            continue
        mod = "ad" if (etiket == "İndirilenler" or etiket.endswith("sürücüsü")) else "icerik"
        yeni.append({"yol": str(yol), "alan": "belirsiz", "mod": mod, "kaynak": "ARYA 3 talimatı"})
    ayar["dizin_klasorleri"] = yeni
    return yeni


# ---------------------------------------------------------------- hepsi
def calistir(v, ayar, sure_sn=240, yaz=print):
    bas = time.time()
    yaz("· Donanım ve sistem…")
    don = donanim()
    yaz("· Kurulu programlar…")
    prog = programlar()
    don["programlar"] = prog
    atomik_yaz(SISTEM_DOSYASI, json.dumps(don, ensure_ascii=False, indent=1))
    yaz("· Çalışma klasörleri (envanter)…")
    env = envanter(sure_sn)
    yaz("· Projeler ilişkilendiriliyor…")
    proj = projeleri_iliskilendir(v, env)
    yaz("· Geliştirme Defteri…")
    gel = gelistirme_defteri(v, env)
    yaz("· Kreatif dosyalar…")
    kre = kreatif_tara(v, env)
    yaz("· Kullanıcı profili…")
    tohum = profil_tohumla(v)
    cik = profil_cikarimlari(v, env, prog)
    ozet = {"zaman": simdi(), "sure_sn": round(time.time() - bas), "kokler": env["kokler"],
            "klasor_sayisi": len(env["klasorler"]), "dosya_sayisi": sum(o["dosya"] for o in env["klasorler"]),
            "zaman_asimi": bool(env.get("zaman_asimi")) or any(o["eksik"] for o in env["klasorler"]),
            "projeler": proj, "gelistirme": gel, "kreatif": kre, "profil_eklenen": tohum, "profil_cikarim": cik,
            "klasorler": [{k: o[k] for k in ("kok", "ad", "yol", "dosya", "son", "turler", "eksik")}
                          for o in sorted(env["klasorler"], key=lambda x: x["son"], reverse=True)]}
    atomik_yaz(KESIF_DOSYASI, json.dumps(ozet, ensure_ascii=False, indent=1))
    v.olay("kesif", f"Bilgisayar keşfi: {ozet['klasor_sayisi']} klasör, {ozet['dosya_sayisi']} dosya", kaynak="sistem")
    rapor_yaz(don, ozet)
    yaz(f"· Bitti ({ozet['sure_sn']} sn).")
    return don, ozet


def rapor_yaz(don, ozet):
    KAYITLAR.mkdir(parents=True, exist_ok=True)
    s = [f"# ARYA bilgisayar keşfi — {dt.datetime.now():%d.%m.%Y %H:%M}", "",
         "Bu rapor yalnızca bu bilgisayarda tutulur.", "", "## Donanım",
         f"- {don.get('windows') or don.get('isletim_sistemi')} · {don.get('islemci')} · {don.get('ram_gb')} GB RAM "
         f"(boş {don.get('bos_ram_gb')} GB)",
         "- Ekran kartı: " + ", ".join(f"{g['ad']}" for g in don.get("ekran_karti") or []),
         "- Diskler: " + ", ".join(f"{d['surucu']} {d['bos_gb']}/{d['boyut_gb']} GB boş" for d in don.get("diskler") or []),
         "- Python: " + "; ".join(don.get("python_surumleri") or [don.get("python_arya")]),
         "- Mikrofon: " + (", ".join(don.get("mikrofonlar") or []) or "bulunamadı"),
         "- Türkçe ses: " + (", ".join(don["sesler"]["turkce"]) or "yok"),
         "- Yapay zekâ araçları: " + (", ".join(k for k in don["yz_araclari"] if k not in ("modeller", "whisper")) or "yok"),
         f"- Öneri: {don['oneri']['model']}", "", "## Programlar (sınıflandırılmış)"]
    for sinif, liste in don["programlar"]["siniflar"].items():
        s.append(f"- **{sinif}:** " + ", ".join(liste[:12]))
    s += ["", "## Çalışma klasörleri"]
    for k in ozet["kokler"]:
        s.append(f"- {k['ad']}: {k['alt_klasor']} klasör, {k['gevsek_dosya']} tek dosya")
    s += ["", f"Toplam {ozet['klasor_sayisi']} klasör, {ozet['dosya_sayisi']} dosya incelendi"
          + (" (süre sınırı nedeniyle bazı klasörler kısmen)." if ozet["zaman_asimi"] else "."), "",
          "## Proje grupları",
          f"- {ozet['projeler']['grup_sayisi']} klasör grubu; {ozet['projeler']['eslesen_grup']} grup ARYA projeleriyle "
          "eşleşti (onayını bekleyen öneri olarak).", "- Yeni proje adayları:"]
    for a in ozet["projeler"]["yeni_adaylar"][:25]:
        s.append(f"  - {a['grup']} — {a['dosya']} dosya, son değişiklik "
                 f"{dt.datetime.fromtimestamp(a['son']):%d.%m.%Y}" if a["son"] else f"  - {a['grup']}")
    s += ["", f"Geliştirme Defteri: {ozet['gelistirme']} proje · Kreatif Stüdyo: {ozet['kreatif']} dosya"]
    (KAYITLAR / f"kesif_raporu_{dt.datetime.now():%Y-%m-%d_%H-%M}.md").write_text("\n".join(s), encoding="utf-8")


def sistem_bilgisi():
    try:
        return json.loads(SISTEM_DOSYASI.read_text(encoding="utf-8"))
    except Exception:
        return None


def kesif_ozeti():
    try:
        return json.loads(KESIF_DOSYASI.read_text(encoding="utf-8"))
    except Exception:
        return None
