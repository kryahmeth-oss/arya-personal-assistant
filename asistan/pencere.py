"""ARYA 5.2: açık pencereleri bulma ve NORMAL yoldan kapatma.

- Programlar zorla sonlandırılmaz (süreç öldürülmez). Pencereye "kapat" iletisi (WM_CLOSE) gönderilir; kaydedilmemiş
  işi olan program (Excel, Word…) kaydetmeyi kendisi sorar. Bu, kullanıcının pencerenin X düğmesine basmasıyla aynıdır.
- Pencere başlıkları yalnızca eşleştirme için o an okunur; hiçbir yere yazılmaz, günlüğe geçmez.
- Masaüstü, görev çubuğu ve ARYA'nın kendi süreci asla kapatılmaz.
- Video sekmesi: yalnız başlığında 'YouTube' geçen tarayıcı penceresi öne gelir ve öndeki pencerenin hâlâ o olduğu
  doğrulandıktan sonra Ctrl+W (yalnız o sekme) gönderilir. Doğrulanamazsa hiçbir tuş gönderilmez.
"""

import difflib
import logging
import os
import time

from .turkce import sade

log = logging.getLogger("arya.pencere")

WM_CLOSE = 0x0010
KABUK_SINIFLARI = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                   "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland"}
TARAYICILAR = {"msedge.exe": "Microsoft Edge", "chrome.exe": "Google Chrome", "firefox.exe": "Firefox",
               "opera.exe": "Opera", "brave.exe": "Brave", "vivaldi.exe": "Vivaldi"}
# Söylenen ad → süreç adları (küçük harf). Bilinmeyen adlar pencere başlığı ve süreç adıyla benzerlikten bulunur.
PROGRAM_ADLARI = {
    "tarayici": set(TARAYICILAR), "internet": set(TARAYICILAR), "browser": set(TARAYICILAR),
    "chrome": {"chrome.exe"}, "krom": {"chrome.exe"}, "google": {"chrome.exe"},
    "edge": {"msedge.exe"}, "ec": {"msedge.exe"}, "firefox": {"firefox.exe"}, "opera": {"opera.exe"},
    "brave": {"brave.exe"},
    "excel": {"excel.exe"}, "word": {"winword.exe"}, "vord": {"winword.exe"}, "powerpoint": {"powerpnt.exe"},
    "outlook": {"outlook.exe", "olk.exe"}, "teams": {"ms-teams.exe", "teams.exe"}, "spotify": {"spotify.exe"},
    "whatsapp": {"whatsapp.exe", "whatsapp.root.exe"}, "zoom": {"zoom.exe"}, "discord": {"discord.exe"},
    "telegram": {"telegram.exe"}, "vlc": {"vlc.exe"}, "photoshop": {"photoshop.exe"},
    "illustrator": {"illustrator.exe"}, "acrobat": {"acrobat.exe", "acrord32.exe"}, "pdf": {"acrobat.exe", "acrord32.exe"},
    "not": {"notepad.exe"}, "notepad": {"notepad.exe"}, "defteri": {"notepad.exe"},
    "hesap": {"calculatorapp.exe", "calc.exe"}, "makinesi": {"calculatorapp.exe", "calc.exe"},
    "gezgini": {"explorer.exe"}, "klasor": {"explorer.exe"}, "klasoru": {"explorer.exe"},
    "klasorleri": {"explorer.exe"}, "explorer": {"explorer.exe"},
    "paint": {"mspaint.exe"}, "steam": {"steam.exe"},
}
PENCERE_SOZ = ("pencere", "pencereyi", "penceresini", "pencereleri", "penceresi", "ekrani", "ekrandaki")


def windows_mu():
    return os.name == "nt"


_U32 = None


def _u32():
    """Ayrı bir user32 nesnesi: tür bildirimleri ARYA'nın diğer modüllerindeki user32 çağrılarını etkilemesin."""
    global _U32
    if _U32 is None:
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        H = wintypes.HWND
        for ad, arg, don in (("GetForegroundWindow", [], H), ("GetAncestor", [H, wintypes.UINT], H),
                             ("GetWindow", [H, wintypes.UINT], H), ("IsWindowVisible", [H], wintypes.BOOL),
                             ("IsIconic", [H], wintypes.BOOL), ("ShowWindow", [H, ctypes.c_int], wintypes.BOOL),
                             ("SetForegroundWindow", [H], wintypes.BOOL),
                             ("GetWindowTextLengthW", [H], ctypes.c_int),
                             ("GetWindowTextW", [H, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                             ("GetClassNameW", [H, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                             ("GetWindowThreadProcessId", [H, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
                             ("PostMessageW", [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
                             ("keybd_event", [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_void_p], None),
                             ("SetWindowPos", [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                               wintypes.UINT], wintypes.BOOL),
                             ("MonitorFromWindow", [H, wintypes.DWORD], wintypes.HMONITOR),
                             ("GetMonitorInfoW", [wintypes.HMONITOR, ctypes.c_void_p], wintypes.BOOL)):
            f = getattr(u, ad)
            f.argtypes, f.restype = arg, don
        _U32 = u
    return _U32


def pencereler():
    """Görünür, sahipsiz üst düzey pencereler (Z sırasıyla, en öndeki ilk): [{hwnd, baslik, pid, surec, sinif}]"""
    if not windows_mu():
        return []
    import ctypes
    from ctypes import wintypes

    u = _u32()
    kendi = os.getpid()
    sonuc = []
    GERI = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def gez(hwnd, _):
        try:
            if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4):  # GW_OWNER: sahipli (iletişim) pencereler atlanır
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if not n:
                return True
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, b, n + 1)
            sb = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(hwnd, sb, 256)
            if sb.value in KABUK_SINIFLARI:
                return True
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == kendi:
                return True
            sonuc.append({"hwnd": hwnd, "baslik": b.value, "pid": pid.value, "sinif": sb.value, "surec": ""})
        except Exception:
            pass
        return True

    u.EnumWindows(GERI(gez), 0)
    try:
        import psutil
        for p in sonuc:
            try:
                p["surec"] = psutil.Process(p["pid"]).name().lower()
            except Exception:
                p["surec"] = ""
    except Exception:
        pass
    # Dosya Gezgini'nde yalnız klasör pencereleri (masaüstü kabuğu değil)
    return [p for p in sonuc if p["surec"] != "explorer.exe" or p["sinif"] == "CabinetWClass"]


def _hedef_surecler(tokenler):
    """Söylenen sözcüklerden süreç adı kümesi; bulunamazsa None."""
    bulunan = set()
    for t in tokenler:
        for ad, surecler in PROGRAM_ADLARI.items():
            if t == ad or (len(ad) >= 4 and t.startswith(ad)) or (len(t) >= 5 and difflib.SequenceMatcher(
                    None, t, ad).ratio() >= 0.85):
                bulunan |= surecler
    if {"not", "defteri"} & set(tokenler) and not ({"notepad.exe"} <= bulunan):
        bulunan |= {"notepad.exe"}
    return bulunan or None


def pencere_istegi_mi(tokenler):
    return any(t.startswith(PENCERE_SOZ) or (len(t) >= 7 and max(
        difflib.SequenceMatcher(None, t, p).ratio() for p in PENCERE_SOZ) >= 0.78) for t in tokenler)


def kapatilacaklari_bul(tokenler, liste=None):
    """(ad, [pencereler]) ya da (None, []) döner. liste: test için hazır pencere listesi."""
    liste = pencereler() if liste is None else liste
    tokenler = [sade(t) for t in tokenler if t]
    if not liste:
        return None, []
    if not tokenler or pencere_istegi_mi(tokenler):
        on = on_plandaki(liste)
        return (on["baslik"].split(" - ")[-1][:40], [on]) if on else (None, [])
    surecler = _hedef_surecler(tokenler)
    if surecler:
        aday = [p for p in liste if p["surec"] in surecler]
        if not aday:
            return None, []
        # En öndeki eşleşen programın bütün pencereleri (iki tarayıcı açıksa yalnız öndeki)
        secili = aday[0]["surec"]
        if secili == "explorer.exe" and not ({"klasorleri", "pencereleri"} & set(tokenler)):
            return "Klasör penceresi", [aday[0]]  # "klasörü kapat": yalnız öndeki klasör penceresi
        return _okunur_ad(secili, aday[0]["baslik"]), [p for p in aday if p["surec"] == secili]
    # Bilinmeyen ad: süreç adı ya da pencere başlığında geçiyor mu
    aranan = " ".join(tokenler)
    en_iyi, puan = None, 0.0
    for p in liste:
        st = p["surec"].rsplit(".", 1)[0]
        ad_s = sade(p["baslik"])
        s = max(difflib.SequenceMatcher(None, aranan, st).ratio(),
                1.0 if all(t in ad_s for t in tokenler if len(t) >= 3) and any(len(t) >= 3 for t in tokenler) else 0.0)
        if s > puan:
            en_iyi, puan = p, s
    if en_iyi and puan >= 0.8:
        return _okunur_ad(en_iyi["surec"], en_iyi["baslik"]), [p for p in liste if p["surec"] == en_iyi["surec"]]
    return None, []


def _okunur_ad(surec, baslik):
    if surec in TARAYICILAR:
        return TARAYICILAR[surec]
    adlar = {"excel.exe": "Excel", "winword.exe": "Word", "powerpnt.exe": "PowerPoint", "outlook.exe": "Outlook",
             "notepad.exe": "Not Defteri", "explorer.exe": "Klasör penceresi", "calculatorapp.exe": "Hesap Makinesi",
             "spotify.exe": "Spotify", "ms-teams.exe": "Teams", "whatsapp.exe": "WhatsApp"}
    return adlar.get(surec) or (baslik.split(" - ")[-1].strip()[:40] if baslik else surec.rsplit(".", 1)[0])


def on_plandaki(liste=None):
    if not windows_mu():
        return (liste or [None])[0]
    try:
        u = _u32()
        h = u.GetForegroundWindow()
        k = u.GetAncestor(h, 3)  # GA_ROOTOWNER
        for p in (liste if liste is not None else pencereler()):
            if p["hwnd"] in (h, k):
                return p
    except Exception:
        pass
    return None


def kapat(liste):
    """Normal kapatma iletisi gönderir. Döner: gönderilen pencere sayısı."""
    if not windows_mu():
        return 0
    u = _u32()
    n = 0
    for p in liste:
        if p.get("sinif") in KABUK_SINIFLARI or p.get("pid") == os.getpid():
            continue
        try:
            if u.PostMessageW(p["hwnd"], WM_CLOSE, 0, 0):
                n += 1
        except Exception:
            log.warning("Pencereye kapatma iletisi gönderilemedi")
    return n


def video_sekmesini_kapat():
    """Başlığında YouTube geçen tarayıcı penceresinin ETKİN sekmesini kapatır. Döner: True/False."""
    if not windows_mu():
        return False
    try:
        u = _u32()
        aday = [p for p in pencereler() if p["surec"] in TARAYICILAR and "youtube" in p["baslik"].lower()]
        if not aday:
            return False
        h = aday[0]["hwnd"]
        if u.IsIconic(h):
            u.ShowWindow(h, 9)  # SW_RESTORE
        u.keybd_event(0x12, 0, 0, 0)  # Alt (Windows'un öne getirme kısıtı için)
        u.keybd_event(0x12, 0, 2, 0)
        u.SetForegroundWindow(h)
        time.sleep(0.25)
        on = u.GetAncestor(u.GetForegroundWindow(), 3)
        if on != h:
            return False
        import ctypes
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        if "youtube" not in b.value.lower():
            return False
        u.keybd_event(0x11, 0, 0, 0)   # Ctrl
        u.keybd_event(0x57, 0, 0, 0)   # W
        u.keybd_event(0x57, 0, 2, 0)
        u.keybd_event(0x11, 0, 2, 0)
        return True
    except Exception:
        log.warning("Video sekmesi kapatılamadı")
        return False


# ============================================================================ ARYA 5.3: pencere düzeni
SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9
_SON_KUCULTULEN = []


def hedef_pencere(liste=None):
    """Öndeki pencere; ARYA'nın kendisi öndeyse (panel) ondan sonraki ilk pencere."""
    liste = pencereler() if liste is None else liste
    return on_plandaki(liste) or (liste[0] if liste else None)


def boyut(eylem, liste=None):
    """'kucult' / 'buyut' / 'normal'. Döner: işlem yapılan pencerenin okunur adı ya da None."""
    p = hedef_pencere(liste)
    if not p or not windows_mu():
        return _okunur_ad(p["surec"], p["baslik"]) if p else None
    u = _u32()
    u.ShowWindow(p["hwnd"], {"kucult": SW_MINIMIZE, "buyut": SW_MAXIMIZE, "normal": SW_RESTORE}[eylem])
    return _okunur_ad(p["surec"], p["baslik"])


def hepsini_kucult(liste=None):
    """Masaüstünü gösterir: açık pencereleri simge durumuna küçültür, geri getirmek için hatırlar. Döner: sayı."""
    liste = pencereler() if liste is None else liste
    global _SON_KUCULTULEN
    _SON_KUCULTULEN = []
    if not windows_mu():
        return len(liste)
    u = _u32()
    for p in liste:
        try:
            if not u.IsIconic(p["hwnd"]):
                u.ShowWindow(p["hwnd"], SW_MINIMIZE)
                _SON_KUCULTULEN.append(p["hwnd"])
        except Exception:
            pass
    return len(_SON_KUCULTULEN)


def geri_getir():
    global _SON_KUCULTULEN
    n = 0
    if windows_mu():
        u = _u32()
        for h in reversed(_SON_KUCULTULEN):
            try:
                u.ShowWindow(h, SW_RESTORE)
                n += 1
            except Exception:
                pass
    else:
        n = len(_SON_KUCULTULEN)
    _SON_KUCULTULEN = []
    return n


def _calisma_alani(hwnd):
    """Pencerenin bulunduğu ekranın görev çubuğu hariç alanı: (sol, üst, genişlik, yükseklik)."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    u = _u32()
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))  # MONITOR_DEFAULTTONEAREST
    r = mi.rcWork
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _yerlestir(hwnd, sol, ust, gen, yuk):
    u = _u32()
    u.ShowWindow(hwnd, SW_RESTORE)
    u.SetWindowPos(hwnd, None, sol, ust, gen, yuk, 0x0004 | 0x0040)  # SWP_NOZORDER | SWP_SHOWWINDOW


def yarim(taraf, liste=None):
    """Öndeki pencereyi ekranın sol/sağ yarısına alır. Döner: okunur ad ya da None."""
    p = hedef_pencere(liste)
    if not p:
        return None
    if windows_mu():
        x, y, w, h = _calisma_alani(p["hwnd"])
        _yerlestir(p["hwnd"], x if taraf == "sol" else x + w // 2, y, w // 2, h)
    return _okunur_ad(p["surec"], p["baslik"])


def yan_yana(liste=None):
    """En öndeki iki (küçültülmemiş) pencereyi yan yana dizer. Döner: [ad1, ad2] ya da []."""
    liste = pencereler() if liste is None else liste
    if windows_mu():
        u = _u32()
        liste = [p for p in liste if not u.IsIconic(p["hwnd"])]
    if len(liste) < 2:
        return []
    a, b = liste[0], liste[1]
    on = on_plandaki(liste)
    if on and on is not a:
        a, b = on, a
    if windows_mu():
        x, y, w, h = _calisma_alani(a["hwnd"])
        _yerlestir(a["hwnd"], x, y, w // 2, h)
        _yerlestir(b["hwnd"], x + w // 2, y, w - w // 2, h)
    return [_okunur_ad(a["surec"], a["baslik"]), _okunur_ad(b["surec"], b["baslik"])]


# ============================================================================ ARYA 5.4: pencereyi adıyla yönetme
def bul(tokenler, liste=None):
    """Adı söylenen programın en öndeki penceresi ('Claude', 'Chrome', 'Excel', 'not defteri'). Yoksa None."""
    liste = pencereler() if liste is None else liste
    tokenler = [t for t in tokenler if t and not t.startswith(PENCERE_SOZ)]
    if not tokenler:
        return None
    _, aday = kapatilacaklari_bul(tokenler, liste)
    return aday[0] if aday else None


def one_getir(p):
    """Küçültülmüşse açar ve öne getirir. Döner: okunur ad ya da None."""
    if not p:
        return None
    if windows_mu():
        try:
            u = _u32()
            if u.IsIconic(p["hwnd"]):
                u.ShowWindow(p["hwnd"], SW_RESTORE)
            u.keybd_event(0x12, 0, 0, 0)  # Alt (Windows'un öne getirme kısıtı)
            u.keybd_event(0x12, 0, 2, 0)
            u.SetForegroundWindow(p["hwnd"])
        except Exception:
            log.warning("Pencere öne getirilemedi")
    return _okunur_ad(p["surec"], p["baslik"])


def boyut_adli(p, eylem):
    if not p:
        return None
    if windows_mu():
        _u32().ShowWindow(p["hwnd"], {"kucult": SW_MINIMIZE, "buyut": SW_MAXIMIZE, "normal": SW_RESTORE}[eylem])
    return _okunur_ad(p["surec"], p["baslik"])


def yarim_adli(p, taraf):
    if not p:
        return None
    if windows_mu():
        x, y, w, h = _calisma_alani(p["hwnd"])
        _yerlestir(p["hwnd"], x if taraf == "sol" else x + w // 2, y, w // 2, h)
    return _okunur_ad(p["surec"], p["baslik"])


def yan_yana_adli(a, b):
    if not a or not b or a["hwnd"] == b["hwnd"]:
        return []
    if windows_mu():
        x, y, w, h = _calisma_alani(a["hwnd"])
        _yerlestir(a["hwnd"], x, y, w // 2, h)
        _yerlestir(b["hwnd"], x + w // 2, y, w - w // 2, h)
    return [_okunur_ad(a["surec"], a["baslik"]), _okunur_ad(b["surec"], b["baslik"])]
