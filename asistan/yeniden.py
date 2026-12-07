"""ARYA'yı güvenle yeniden başlatma.

1) İçeriden (küre menüsü ya da panel): ARYA düzgün kapanır, yeni kopya eskisinin kilidini bırakmasını
   bekleyerek açılır (--yeniden).
2) Dışarıdan (araclar\\YENIDEN_BASLAT.bat — ARYA donduysa ya da menüye ulaşılamıyorsa): önce nazikçe
   kapatma iletisi gönderilir; 20 sn içinde kapanmazsa zorla kapatılır. ARYA'nın kendi yardımcı
   süreçleri (Arya klasöründeki llama-server, piper, yazgı sunucusu) artakalırsa kapatılır.
   Arya klasörü dışındaki hiçbir programa dokunulmaz; dosya silinmez."""
import os
import subprocess
import sys
import time
from pathlib import Path

from .yollar import KOK

BAGIMSIZ = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
ARYA_PY = KOK / "arya.py"


def pythonw():
    p = Path(sys.executable)
    w = p.with_name("pythonw.exe")
    return str(w if w.exists() else p)


def yeni_kopya_baslat(bekle=True):
    """Yeni ARYA'yı bağımsız süreç olarak açar (eski kapanırken onunla birlikte kapanmaz)."""
    komut = [pythonw(), str(ARYA_PY)] + (["--yeniden"] if bekle else [])
    return subprocess.Popen(komut, cwd=str(KOK), creationflags=BAGIMSIZ, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _altinda(yol, kok):
    try:
        return os.path.normcase(os.path.abspath(yol)).startswith(os.path.normcase(os.path.abspath(kok)) + os.path.sep)
    except Exception:
        return False


def arya_surecleri(psutil, kendi=None):
    """Normal modda çalışan ARYA (arya.py, ek seçeneksiz ya da --yeniden) süreçleri."""
    kendi = kendi or {os.getpid(), os.getppid()}
    bulunan = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if p.info["pid"] in kendi:
                continue
            ad = (p.info["name"] or "").lower()
            cmd = p.info["cmdline"] or []
            if not ad.startswith("python") or not any(c.lower().replace("\\", "/").endswith("arya.py") for c in cmd):
                continue
            hedef = os.path.normcase(str(Path(KOK) / "arya.py"))
            try:  # yalnız BU klasördeki ARYA (aynı bilgisayardaki başka bir ARYA kurulumuna dokunulmaz)
                cwd = p.cwd()
            except Exception:
                cwd = str(KOK)
            if not any(os.path.normcase(os.path.abspath(os.path.join(cwd, c))) == hedef for c in cmd if c.lower().endswith("arya.py")):
                continue
            secenek = [c for c in cmd if c.startswith("--")]
            if all(c == "--yeniden" for c in secenek):
                bulunan.append(p)
        except Exception:
            continue
    return bulunan


def artik_yardimcilar(psutil, kok=KOK):
    """ARYA'nın kendi başlattığı ve ARYA kapandıktan sonra açık kalmış yardımcı süreçler."""
    yazgi = str(Path(kok) / "yz" / "ses" / "yazgi_sunucu.py").lower()
    bulunan = []
    for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            ad = (p.info["name"] or "").lower()
            exe = p.info["exe"] or ""
            cmd = " ".join(p.info["cmdline"] or []).lower()
            if ad in ("llama-server.exe", "piper.exe", "llama-server", "piper") and _altinda(exe, kok):
                bulunan.append(p)
            elif ad.startswith("python") and yazgi in cmd:
                bulunan.append(p)
        except Exception:
            continue
    return bulunan


def disaridan_kapat(yaz=print):
    """Yalnız BU klasördeki ARYA'yı ve onun yardımcı süreçlerini kapatır. Başka programlara dokunmaz."""
    import psutil

    eski = arya_surecleri(psutil)
    if eski:
        yaz(f"Çalışan ARYA bulundu ({len(eski)} süreç). Düzgün kapanması isteniyor…")
        for p in eski:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(p.pid)], capture_output=True)  # /F yok: kapatma iletisi
            else:
                p.terminate()
        _, kalan = psutil.wait_procs(eski, timeout=20)
        if kalan:
            yaz("20 saniyede kapanmadı; zorla kapatılıyor.")
            for p in kalan:
                try:
                    p.kill()
                except Exception:
                    pass
            psutil.wait_procs(kalan, timeout=10)
        else:
            yaz("ARYA düzgün kapandı.")
    else:
        yaz("Çalışan ARYA bulunamadı.")
    time.sleep(1.0)
    artik = artik_yardimcilar(psutil)
    if artik:
        yaz(f"Açık kalmış {len(artik)} yardımcı süreç kapatılıyor: " + ", ".join(sorted({p.info['name'] for p in artik})))
        for p in artik:
            try:
                p.kill()
            except Exception:
                pass
        psutil.wait_procs(artik, timeout=10)
    return 0


def disaridan_yeniden_baslat(yaz=print):
    import psutil

    disaridan_kapat(yaz)
    yaz("ARYA yeniden açılıyor…")
    yeni_kopya_baslat(bekle=True)
    for _ in range(30):
        time.sleep(1)
        if arya_surecleri(psutil):
            yaz("ARYA açıldı. Küre birkaç saniye içinde görünür.")
            return 0
    yaz("ARYA açılmadı görünüyor. kayitlar\\arya.log dosyasına bakılabilir.")
    return 1


# ---------------------------------------------------------------- "ARYA'ya yaz" başlatıcısı
HIZLI_OLAY = "Local\\AryaCommunityHizliPencere"


def hizli_dinleyici_baslat(ac, durdu):
    """Çalışan ARYA'da: araclar\\YAZMA_PENCERESI.bat çift tıklanınca yazma penceresini açar.
    İki süreç arasında yalnızca 'pencereyi aç' sinyali geçer; hiçbir veri/komut taşınmaz."""
    if os.name != "nt":
        return None
    import ctypes
    import threading

    k = ctypes.windll.kernel32
    k.CreateEventW.restype = ctypes.c_void_p
    h = k.CreateEventW(None, False, False, HIZLI_OLAY)  # otomatik sıfırlanan olay
    if not h:
        return None

    def bekle():
        while not durdu.is_set():
            if k.WaitForSingleObject(ctypes.c_void_p(h), 1000) == 0:
                try:
                    ac()
                except Exception:
                    pass
    t = threading.Thread(target=bekle, daemon=True, name="hizli-pencere")
    t.start()
    return t


def hizli_pencere_iste():
    """araclar\\YAZMA_PENCERESI.bat: çalışan ARYA'ya yazma penceresini açtırır; ARYA çalışmıyorsa başlatır."""
    if os.name != "nt":
        return 1
    import ctypes

    k = ctypes.windll.kernel32
    k.OpenEventW.restype = ctypes.c_void_p
    h = k.OpenEventW(0x0002, False, HIZLI_OLAY)  # EVENT_MODIFY_STATE
    if not h:
        yeni_kopya_baslat(bekle=False)
        return 0
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ARYA penceresi öne gelebilsin
    except Exception:
        pass
    k.SetEvent(ctypes.c_void_p(h))
    k.CloseHandle(ctypes.c_void_p(h))
    return 0
