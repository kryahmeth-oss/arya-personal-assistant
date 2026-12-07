"""ARYA 5.3 — müzik hafızası, son kullanılanlar, bilgisayar gücü (uyku / yeniden başlatma / kapatma).

Gizlilik:
- Müzik hafızası yalnızca ARYA'nın kendi açtığı parçaların BAŞLIKLARINI bu bilgisayarda (durum.json) tutar; YouTube
  hesabına/geçmişine bağlanmaz, dışarı gönderilmez. "Müzik geçmişimi sil" ile (onayla) silinir.
- Son kullanılanlar Windows'un kendi "Son kullanılanlar" listesinden yalnızca istendiğinde okunur; hiçbir yere yazılmaz.
- Güç komutları sabit Windows komutlarıdır (kullanıcı onayından sonra); yapay zekâ metni komut olarak çalıştırılmaz.
"""
import collections
import datetime as dt
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from .turkce import sade
from .yollar import durum_oku, durum_yaz

log = logging.getLogger("arya.ozellik53")
PENCERESIZ = 0x08000000


# ============================================================================ müzik hafızası
class MuzikHafizasi:
    ANAHTAR = "muzik_hafizasi"
    AZAMI = 500

    def __init__(self, oku=durum_oku, yaz=durum_yaz):
        self._oku, self._yaz = oku, yaz
        self._kilit = threading.Lock()

    def _al(self):
        d = dict(self._oku().get(self.ANAHTAR) or {})
        d.setdefault("gecmis", [])
        d.setdefault("favoriler", [])
        return d

    def _koy(self, d):
        self._yaz(**{self.ANAHTAR: d})

    @staticmethod
    def _anahtar(baslik):
        return re.sub(r"[^a-z0-9]+", " ", sade(baslik or "")).strip()

    def kaydet(self, baslik, video_id=None, zaman=None):
        if not baslik:
            return
        with self._kilit:
            d = self._al()
            d["gecmis"].append({"b": baslik, "v": video_id, "z": zaman or time.time()})
            d["gecmis"] = d["gecmis"][-self.AZAMI:]
            self._koy(d)

    def ice_aktar(self, satirlar):
        """Bir kezlik: yazışma geçmişindeki ARYA cevaplarından ('… geliyor.') eski çalınanlar. Döner: eklenen sayı."""
        with self._kilit:
            d = self._al()
            if d.get("ice_aktarildi"):
                return 0
            eski = []
            for x in satirlar:
                m = re.match(r"^(?:Bilgisayarında bulamadım, YouTube'da açıyorum\. )?(.{2,80}?) geliyor\.$",
                             (x.get("metin") or "").strip())
                if m and x.get("rol") != "kullanici":
                    try:
                        z = dt.datetime.fromisoformat(str(x.get("zaman"))[:19]).timestamp()
                    except ValueError:
                        z = time.time()
                    eski.append({"b": m.group(1), "v": None, "z": z})
            d["gecmis"] = (eski + d["gecmis"])[-self.AZAMI:]
            d["ice_aktarildi"] = True
            self._koy(d)
            return len(eski)

    def eski_kayitlari_ekle(self, kayitlar, bayrak="ice_aktarildi_62"):
        """6.2: bir kezlik onarım — sohbet geçmişi silinmişse eski çalmalar ARYA'nın yerel konuşma inceleme raporlarından
        alınır (yalnız başlık ve zaman). Aynı çalma iki kez eklenmez. Döner: eklenen sayı."""
        with self._kilit:
            d = self._al()
            if d.get(bayrak):
                return 0
            var = {(self._anahtar(x["b"]), int(x.get("z") or 0) // 60) for x in d["gecmis"]}
            yeni = []
            for x in kayitlar:
                k = (self._anahtar(x["b"]), int(x["z"]) // 60)
                if k[0] and k not in var:
                    var.add(k)
                    yeni.append({"b": x["b"], "v": None, "z": x["z"]})
            d["gecmis"] = sorted(yeni + d["gecmis"], key=lambda x: x.get("z") or 0)[-self.AZAMI:]
            d[bayrak] = True
            self._koy(d)
            return len(yeni)

    def sayi(self):
        return len(self._al()["gecmis"])

    def en_cok(self, n=3):
        d = self._al()
        sayac = collections.Counter()
        ad = {}
        for x in d["gecmis"]:
            k = self._anahtar(x["b"])
            if k:
                sayac[k] += 1
                ad.setdefault(k, x)
                if x.get("v"):
                    ad[k] = x
        return [(ad[k]["b"], c, ad[k].get("v")) for k, c in sayac.most_common(n)]

    def son(self):
        d = self._al()
        return d["gecmis"][-1] if d["gecmis"] else None

    def favoriler(self):
        return list(self._al()["favoriler"])

    def favori_ekle(self, baslik, video_id=None):
        with self._kilit:
            d = self._al()
            k = self._anahtar(baslik)
            if any(self._anahtar(f["b"]) == k for f in d["favoriler"]):
                return False
            d["favoriler"].append({"b": baslik, "v": video_id, "z": time.time()})
            self._koy(d)
            return True

    def favori_cikar(self, baslik):
        with self._kilit:
            d = self._al()
            k = self._anahtar(baslik)
            once = len(d["favoriler"])
            d["favoriler"] = [f for f in d["favoriler"] if self._anahtar(f["b"]) != k]
            self._koy(d)
            return once != len(d["favoriler"])

    def gecmisi_sil(self):
        with self._kilit:
            d = self._al()
            n = len(d["gecmis"])
            d["gecmis"] = []
            self._koy(d)
            return n


# ============================================================================ son kullanılanlar
DOSYA_UZANTI = re.compile(r"\.[A-Za-z0-9]{1,5}$")
CALISAN_UZANTI = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".scr", ".com", ".pif", ".hta",
                  ".wsf", ".reg", ".lnk", ".jar", ".appx", ".msix"}
YARIM_UZANTI = {".crdownload", ".part", ".tmp", ".partial", ".download", ".opdownload"}


def son_kullanilanlar(tur=None, n=5, klasor=None):
    """Windows 'Son kullanılanlar' listesi (yeniden eskiye): [(ad, lnk_yolu, 'klasor'|'dosya')].
    tur: 'klasor' / 'dosya' / None. Ad, kısayolun adıdır (hedefin adı); yalnız istendiğinde okunur."""
    kok = Path(klasor) if klasor else Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    try:
        ogeler = sorted((p for p in kok.glob("*.lnk")), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    sonuc = []
    for p in ogeler:
        ad = p.stem
        if ad.lower() in {"desktop", "masaüstü", "masaustu", "this pc", "bu bilgisayar", "downloads", "indirilenler"}:
            continue
        t = "dosya" if DOSYA_UZANTI.search(ad) else "klasor"
        if tur and t != tur:
            continue
        sonuc.append((ad, str(p), t))
        if len(sonuc) >= n:
            break
    return sonuc


def son_indirilen(yerler):
    """İndirilenler klasörlerindeki en yeni TAMAMLANMIŞ dosya: (yol, ad) ya da None."""
    en = None
    for y in yerler:
        try:
            for e in os.scandir(y):
                if not e.is_file(follow_symlinks=False) or e.name.lower() == "desktop.ini" or e.name.startswith("~$"):
                    continue
                if Path(e.name).suffix.lower() in YARIM_UZANTI:
                    continue
                mt = e.stat().st_mtime
                if en is None or mt > en[0]:
                    en = (mt, e.path, e.name)
        except OSError:
            continue
    return (en[1], en[2]) if en else None


def calistirilabilir_mi(ad):
    return Path(ad).suffix.lower() in CALISAN_UZANTI


# ============================================================================ bilgisayar gücü
def _komut(arg):
    if os.name != "nt":
        return False
    try:
        subprocess.run(arg, creationflags=PENCERESIZ, timeout=10, check=False)
        return True
    except Exception:
        log.warning("Güç komutu çalıştırılamadı")
        return False


def yeniden_baslat(sn=60):
    return _komut(["shutdown", "/r", "/t", str(sn), "/c",
                   f"ARYA: bilgisayar {sn} saniye içinde yeniden başlatılacak. İptal için 'Arya, iptal et' de."])


def kapat(sn=60):
    return _komut(["shutdown", "/s", "/t", str(sn), "/c",
                   f"ARYA: bilgisayar {sn} saniye içinde kapanacak. İptal için 'Arya, iptal et' de."])


def iptal():
    return _komut(["shutdown", "/a"])


def uyku(gecikme=4.0):
    """ARYA cevabını söyledikten sonra uyku moduna alır (gecikmeli)."""
    if os.name != "nt":
        return False

    def is_():
        try:
            import ctypes
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
        except Exception:
            log.warning("Uyku moduna geçilemedi")
    threading.Timer(gecikme, is_).start()
    return True


# ============================================================================ ARYA 5.4: sistem
def _ps(komut, zaman_asimi=8):
    """Sabit bir PowerShell komutu çalıştırır (yalnız ARYA'nın kendi yazdığı, sayı parametreli komutlar)."""
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", komut], capture_output=True,
                           timeout=zaman_asimi, creationflags=PENCERESIZ)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except Exception:
        log.warning("PowerShell komutu çalışmadı")
        return None


def parlaklik_oku():
    """Dahili ekranın parlaklığı (yüzde) ya da None (harici monitör / masaüstü bilgisayar)."""
    c = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | "
            "Select-Object -First 1).CurrentBrightness")
    try:
        return int((c or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def parlaklik_ayarla(yuzde):
    yuzde = max(0, min(100, int(yuzde)))
    c = _ps(f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
            f"Select-Object -First 1) | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments "
            f"@{{Timeout=1; Brightness={yuzde}}} | Out-Null; 'tamam'")
    return yuzde if c and "tamam" in c else None


def mikrofon_sessiz(sessiz=True):
    """Varsayılan mikrofonu Windows'ta sessize alır / açar. Döner: True/False."""
    if os.name != "nt":
        return False
    try:
        from .sistem import com

        def _f():
            from pycaw.pycaw import AudioUtilities
            cihaz = AudioUtilities.GetMicrophone()
            hacim = getattr(cihaz, "EndpointVolume", None)
            if hacim is None:
                from ctypes import POINTER, cast
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import IAudioEndpointVolume
                hacim = cast(cihaz.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
            hacim.SetMute(1 if sessiz else 0, None)
            return True
        return bool(com(_f))
    except Exception:
        log.warning("Mikrofon durumu değiştirilemedi")
        return False


def pil_durumu():
    """{'yuzde', 'sarjda', 'kalan_dk'} ya da None (pil yok)."""
    try:
        import psutil
        p = psutil.sensors_battery()
    except Exception:
        return None
    if p is None:
        return None
    kalan = None
    if p.secsleft not in (None, -1, -2) and p.secsleft >= 0 and p.secsleft < 48 * 3600:
        kalan = int(p.secsleft // 60)
    return {"yuzde": int(round(p.percent)), "sarjda": bool(p.power_plugged), "kalan_dk": kalan}


def wifi_durumu():
    """Bağlı Wi-Fi ağının adı ve sinyal yüzdesi (yalnız bu bilgisayardaki 'netsh' çıktısı; ağa istek yok)."""
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, timeout=6,
                           creationflags=PENCERESIZ)
    except Exception:
        return None
    for kod in ("utf-8", "cp857", "cp1254"):
        try:
            metin = r.stdout.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    return wifi_ayristir(metin)


def wifi_ayristir(metin):
    """'netsh wlan show interfaces' çıktısından (Türkçe ya da İngilizce Windows) ağ adı ve sinyal."""
    ad, sinyal = None, None
    for satir in (metin or "").splitlines():
        if ":" not in satir:
            continue
        anahtar, deger = [x.strip() for x in satir.split(":", 1)]
        if anahtar.upper() == "SSID" and deger:
            ad = deger
        elif re.match(r"^\d{1,3}\s*%$", deger) and sinyal is None:
            sinyal = int(deger.rstrip("% "))
    return {"ad": ad, "sinyal": sinyal} if ad else None


def pano_oku():
    """Panodaki DÜZ metin (yoksa None). İçerik hiçbir yere yazılmaz."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
    u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not u.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
        return None
    for _ in range(5):
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        h = u.GetClipboardData(13)
        if not h:
            return None
        p = k.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def hassas_gibi(metin):
    """Şifre/anahtar/kart/IBAN gibi duran içerik: sesli okunmaz."""
    from .guvenlik import finansal_kimlik_mi
    try:
        from .modlar import hassas_mi
        if hassas_mi(metin):
            return True
    except Exception:
        pass
    if finansal_kimlik_mi(metin):
        return True
    s = metin.strip()
    if re.search(r"(?i)\b(sifre|şifre|parola|password|passwd|api[_ -]?key|token|secret|gizli anahtar)\b", s):
        return True
    # Tek parça, boşluksuz, harf+rakam(+işaret) karışımı 8–80 karakter: şifre ya da anahtar olabilir
    if " " not in s and 8 <= len(s) <= 80 and re.search(r"[A-Za-z]", s) and re.search(r"\d", s) and \
            not re.match(r"^https?://", s):
        return True
    return False


DILLER = {"ingilizce": ("en", "İngilizce"), "almanca": ("de", "Almanca"), "fransizca": ("fr", "Fransızca"),
          "ispanyolca": ("es", "İspanyolca"), "italyanca": ("it", "İtalyanca"), "rusca": ("ru", "Rusça"),
          "arapca": ("ar", "Arapça"), "yunanca": ("el", "Yunanca"), "bulgarca": ("bg", "Bulgarca"),
          "cince": ("zh-CN", "Çince"), "japonca": ("ja", "Japonca"), "korece": ("ko", "Korece"),
          "portekizce": ("pt", "Portekizce"), "hollandaca": ("nl", "Hollandaca"), "farsca": ("fa", "Farsça"),
          "turkce": ("tr", "Türkçe"), "lehce": ("pl", "Lehçe"), "romence": ("ro", "Romence"),
          "ukraynaca": ("uk", "Ukraynaca"), "azerbaycanca": ("az", "Azerbaycanca")}


def ceviri_adresi(metin, dil):
    import urllib.parse
    hedef = DILLER.get(dil, ("en", ""))[0]
    kaynak = "auto"
    return ("https://translate.google.com/?" + urllib.parse.urlencode(
        {"sl": kaynak, "tl": hedef, "text": metin, "op": "translate"}))
