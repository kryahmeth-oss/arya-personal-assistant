"""Genel klavye kısayolu: Ctrl+Alt+A ile ARYA'nın hızlı yazışma penceresi açılır.

Windows'un RegisterHotKey işlevi kullanılır (tuş kaydı tutulmaz; yalnızca bu tuş birleşimi Windows'tan bildirilir).
Kısayol başka bir programca kullanılıyorsa sıradaki seçenek denenir."""

import logging
import os
import threading

log = logging.getLogger("arya.kisayol")
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
SECENEKLER = [("Ctrl+Alt+A", MOD_CONTROL | MOD_ALT, 0x41), ("Ctrl+Alt+Space", MOD_CONTROL | MOD_ALT, 0x20),
              ("Ctrl+Shift+Space", MOD_CONTROL | MOD_SHIFT, 0x20), ("Ctrl+Alt+Q", MOD_CONTROL | MOD_ALT, 0x51)]


class Kisayol:
    def __init__(self, tetikle, tercih=None):
        self.tetikle = tetikle
        self.tercih = tercih
        self.aktif = None
        self.hazir = threading.Event()

    def baslat(self):
        if os.name != "nt":
            self.hazir.set()
            return
        threading.Thread(target=self._dongu, daemon=True, name="kisayol").start()
        self.hazir.wait(3)

    def _dongu(self):
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL
        secenekler = sorted(SECENEKLER, key=lambda s: s[0] != self.tercih) if self.tercih else SECENEKLER
        for i, (ad, mod, tus) in enumerate(secenekler, start=1):
            if u.RegisterHotKey(None, 0xA700 + i, mod | MOD_NOREPEAT, tus):
                self.aktif = ad
                log.info("Kısayol etkin: %s", ad)
                break
        else:
            log.warning("Hiçbir kısayol kaydedilemedi (başka programlar kullanıyor)")
        self.hazir.set()
        if not self.aktif:
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                try:
                    self.tetikle()
                except Exception:
                    log.exception("Kısayol işlenemedi")
