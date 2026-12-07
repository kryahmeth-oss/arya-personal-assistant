"""Windows ses seviyesi (pycaw) ve medya kontrolü (Windows medya oturumu / medya tuşları)."""

import asyncio
import ctypes
import os
import logging
import queue
import threading

log = logging.getLogger("arya.sistem")


class _ComIsci:
    """Windows ses/medya (COM) işlemleri kendi iş parçacığında, tek tip (MTA) kipte çalışır.
    Mikrofon kütüphanesi ana iş parçacığını başka kipte başlattığı için bu ayrım gerekli."""

    def __init__(self):
        self.q = queue.Queue()
        threading.Thread(target=self._dongu, daemon=True, name="com").start()

    def _dongu(self):
        try:
            import comtypes  # noqa: F401  (sys.coinit_flags=0 → bu iş parçacığı MTA)
        except Exception:
            log.exception("COM başlatılamadı")
        while True:
            fn, s = self.q.get()
            try:
                s["deger"] = fn()
            except Exception as e:
                s["hata"] = e
            s["olay"].set()

    def calistir(self, fn, zaman_asimi=8.0):
        s = {"olay": threading.Event()}
        self.q.put((fn, s))
        if not s["olay"].wait(zaman_asimi):
            raise TimeoutError("COM işlemi zaman aşımına uğradı")
        if "hata" in s:
            raise s["hata"]
        return s.get("deger")


_isci = None
_isci_kilit = threading.Lock()


def com(fn):
    global _isci
    with _isci_kilit:
        if _isci is None:
            _isci = _ComIsci()
    return _isci.calistir(fn)

VK_SES_KAPAT = 0xAD
VK_SES_AZALT = 0xAE
VK_SES_ARTTIR = 0xAF
VK_SONRAKI = 0xB0
VK_ONCEKI = 0xB1
VK_OYNAT_DURAKLAT = 0xB3


def tus_bas(vk, kez=1):
    try:
        u = ctypes.windll.user32
        for _ in range(kez):
            u.keybd_event(vk, 0, 1, 0)
            u.keybd_event(vk, 0, 1 | 2, 0)
    except Exception:
        log.exception("Tuş gönderilemedi")


class SesKontrol:
    def __init__(self):
        self._eski = None
        com(lambda: None)  # COM iş parçacığını hemen başlat

    @staticmethod
    def _hacim():
        from pycaw.pycaw import AudioUtilities

        cihaz = AudioUtilities.GetSpeakers()
        hacim = getattr(cihaz, "EndpointVolume", None)
        if hacim is None:  # eski pycaw sürümleri
            from ctypes import POINTER, cast

            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume

            arayuz = cihaz.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            hacim = cast(arayuz, POINTER(IAudioEndpointVolume))
        return hacim

    def seviye(self):
        try:
            return com(lambda: int(round(self._hacim().GetMasterVolumeLevelScalar() * 100)))
        except Exception:
            log.exception("Ses seviyesi okunamadı")
            return None

    def ayarla(self, yuzde):
        yuzde = max(0, min(100, int(yuzde)))
        def _f():
            h = self._hacim()
            h.SetMasterVolumeLevelScalar(yuzde / 100.0, None)
            if yuzde > 0:
                h.SetMute(0, None)
        try:
            com(_f)
            return yuzde
        except Exception:
            log.exception("Ses ayarlanamadı")
            return None

    def degistir(self, fark):
        s = self.seviye()
        if s is None:
            tus_bas(VK_SES_ARTTIR if fark > 0 else VK_SES_AZALT, max(1, abs(fark) // 2))
            return None
        return self.ayarla(s + fark)

    def sessiz(self, ac=True):
        try:
            com(lambda: self._hacim().SetMute(1 if ac else 0, None))
            return True
        except Exception:
            tus_bas(VK_SES_KAPAT)
            return False

    def sessiz_mi(self):
        try:
            return bool(com(lambda: self._hacim().GetMute()))
        except Exception:
            return False

    # Arya dinlerken müziği kısar, sonra eski haline getirir
    def kis_baslat(self):
        s = self.seviye()
        self._eski = s
        if s is not None and s > 20:
            self.ayarla(max(8, int(s * 0.3)))

    def kis_bitir(self):
        if self._eski is not None:
            s, self._eski = self._eski, None
            self.ayarla(s)


class Medya:
    """Tarayıcıdaki YouTube dahil, Windows'ta çalan medyayı kontrol eder."""

    def _calistir(self, fn):
        try:
            return com(lambda: asyncio.run(fn()))
        except Exception as e:
            log.warning("Medya oturumu kullanılamadı: %s", e)
            return "HATA"

    @staticmethod
    async def _oturum():
        from winrt.windows.media.control import \
            GlobalSystemMediaTransportControlsSessionManager as Yonetici

        y = await Yonetici.request_async()
        return y.get_current_session()

    def durum(self):
        async def _f():
            o = await self._oturum()
            if o is None:
                return None
            s = int(o.get_playback_info().playback_status)
            return {4: "caliyor", 5: "duraklatildi"}.get(s, "diger")
        r = self._calistir(_f)
        return None if r == "HATA" else r

    def _eylem(self, ad, yedek_tus):
        async def _f():
            o = await self._oturum()
            if o is None:
                return False
            return bool(await getattr(o, ad)())
        r = self._calistir(_f)
        if r == "HATA":
            tus_bas(yedek_tus)
            return True
        return r

    def duraklat(self):
        return self._eylem("try_pause_async", VK_OYNAT_DURAKLAT)

    def devam(self):
        return self._eylem("try_play_async", VK_OYNAT_DURAKLAT)

    def sonraki(self):
        return self._eylem("try_skip_next_async", VK_SONRAKI)

    def onceki(self):
        return self._eylem("try_skip_previous_async", VK_ONCEKI)

    def ne_caliyor(self):
        async def _f():
            o = await self._oturum()
            if o is None:
                return None
            b = await o.try_get_media_properties_async()
            if b is None:
                return None
            return (b.title or "").strip(), (b.artist or "").strip()
        r = self._calistir(_f)
        return None if r == "HATA" else r


# ---------------- Pano ve yapıştırma (dikte için) ----------------

def _pano_api():
    from ctypes import wintypes

    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.GetClipboardData.restype = wintypes.HANDLE
    return k32, u32


def _pano_ac(u32):
    import time
    for _ in range(20):
        if u32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def panodan_oku():
    k32, u32 = _pano_api()
    if not _pano_ac(u32):
        return None
    try:
        h = u32.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return None
        p = k32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else None
        finally:
            k32.GlobalUnlock(h)
    finally:
        u32.CloseClipboard()


def panoya_yaz(metin):
    k32, u32 = _pano_api()
    veri = metin.encode("utf-16-le") + b"\x00\x00"
    if not _pano_ac(u32):
        raise RuntimeError("Pano açılamadı")
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0042, len(veri))  # GMEM_MOVEABLE | GMEM_ZEROINIT
        p = k32.GlobalLock(h)
        ctypes.memmove(p, veri, len(veri))
        k32.GlobalUnlock(h)
        u32.SetClipboardData(13, h)
    finally:
        u32.CloseClipboard()


def yapistir(metin):
    """Metni o an açık olan pencereye yapıştırır; panodaki eski metni geri koyar."""
    import time
    try:
        eski = panodan_oku()
    except Exception:
        eski = None
    panoya_yaz(metin)
    time.sleep(0.08)
    u = ctypes.windll.user32
    u.keybd_event(0x11, 0, 0, 0)   # Ctrl bas
    u.keybd_event(0x56, 0, 0, 0)   # V bas
    u.keybd_event(0x56, 0, 2, 0)   # V bırak
    u.keybd_event(0x11, 0, 2, 0)   # Ctrl bırak
    time.sleep(0.8)
    if eski is not None:
        try:
            panoya_yaz(eski)
        except Exception:
            pass


def kaydedilmemis_pencereler():
    """Başlığında kaydedilmemiş işaret (*, ●) olan pencereler — yalnızca gün sonu raporunda, istek üzerine bakılır.
    Pencerelerin içeriği okunmaz; yalnızca başlıklar. Tahminidir: her program bu işareti kullanmaz."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    sonuc = []
    GERI = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def gez(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, b, n + 1)
                t = b.value
                if t.startswith(("*", "●")) or " *" in t[:120] or "● " in t[:3]:
                    sonuc.append(t.lstrip("*● ").split(" - ")[0][:60])
        return True
    u.EnumWindows(GERI(gez), 0)
    return sorted(set(sonuc))
