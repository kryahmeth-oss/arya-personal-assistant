"""Çalışma modları, ağ modu ve bildirim seviyeleri.

Bildirim seviyeleri: bilgi < normal < onemli < kritik.
- 'Sessiz mod' ya da 'bugün yalnızca önemli konularda uyar' eşiği o gün için yükseltir.
- Odak oturumunda yalnızca önemli ve kritik konuşulur; toplantıda yalnızca kritik.
- Sessiz saatlerde (varsayılan 00:00-08:00, ayarlardan değişir) yalnızca kritik.
- Engellenen önemli bildirimler kaybolmaz; uygun olunca 'sen yokken' diye söylenir."""

import datetime as dt
import logging
import socket
import threading
import time

from .turkce import sade
from .yollar import durum_oku, durum_yaz

log = logging.getLogger("arya.modlar")

SEVIYE = {"bilgi": 0, "normal": 1, "onemli": 2, "kritik": 3}
SEVIYE_ADI = {"bilgi": "bilgilendirme", "normal": "normal", "onemli": "önemli", "kritik": "kritik"}
HASSAS = ("sifre", "parola", "password", "pin kodu", "iban", "hesap numara", "kart numara", "cvv", "tc kimlik",
          "kimlik numara", "gizli")


def hassas_mi(metin):
    """Seslendirme ve politika için tek ölçüt: guvenlik modülündeki tespit + eski sözcük listesi."""
    from .guvenlik import hassas_metin_mi
    s = sade(metin)
    return hassas_metin_mi(metin) or any(h in s for h in HASSAS)


class Modlar:
    def __init__(self, ayar):
        self.ayar = ayar
        self._kilit = threading.Lock()
        self.cevrimici = True
        self._son_ag_kontrol = 0.0
        self.ertelenen = []  # [(zaman, seviye, metin)]

    # ---------------- Kalıcı durum ----------------
    def _d(self):
        return durum_oku().get("modlar") or {}

    def _yaz(self, **kv):
        with self._kilit:
            d = self._d()
            d.update(kv)
            durum_yaz(modlar=d)

    def ozet(self):
        d = self._d()
        return {
            "alan": d.get("alan"),
            "ag": d.get("ag", "hibrit"),
            "esik": self.etkin_esik(),
            "esik_gun": d.get("esik") if d.get("esik_gun") == dt.date.today().isoformat() else None,
            "odak": self.odak(),
            "toplanti": d.get("toplanti"),
            "konusma": d.get("konusma", "normal"),
            "cevrimici": self.cevrimici,
            "sessiz_saat": self.sessiz_saatte(),
        }

    # ---------------- Alan (iş / kişisel) ----------------
    def alan(self):
        return self._d().get("alan")

    def alan_ayarla(self, alan):
        self._yaz(alan=alan)

    # ---------------- Ağ ----------------
    def yerel_mi(self):
        return self._d().get("ag", "hibrit") == "yerel"

    def ag_ayarla(self, mod):
        self._yaz(ag=mod)

    def internet_var(self, zorla=False):
        """Yerel moddaysa her zaman False. Hibrit modda son gerçek isteğin sonucunu döndürür (pasif);
        yalnızca zorla=True (ör. hibrit moda geçerken) kısa bir bağlantı denemesi yapar."""
        if self.yerel_mi():
            return False
        if zorla:
            self._son_ag_kontrol = time.time()
            try:
                with socket.create_connection(("1.1.1.1", 443), timeout=2):
                    self.cevrimici = True
            except OSError:
                try:
                    with socket.create_connection(("8.8.8.8", 53), timeout=2):
                        self.cevrimici = True
                except OSError:
                    self.cevrimici = False
        return self.cevrimici

    # ---------------- Konuşma modu ----------------
    def konusma(self):
        return self._d().get("konusma", "normal")

    def konusma_ayarla(self, mod):
        self._yaz(konusma=mod)

    # ---------------- Odak ----------------
    def odak(self):
        o = self._d().get("odak")
        if o and o.get("bitis", 0) > time.time():
            return o
        return None

    def odak_baslat(self, dakika, gorev=None):
        self._yaz(odak={"baslangic": time.time(), "bitis": time.time() + dakika * 60, "dakika": dakika,
                        "gorev": gorev})

    def odak_bitir(self):
        o = self._d().get("odak")
        self._yaz(odak=None)
        return o

    # ---------------- Toplantı ----------------
    def toplanti(self):
        return self._d().get("toplanti")

    def toplanti_ayarla(self, bilgi):
        self._yaz(toplanti=bilgi)

    # ---------------- Bildirim eşiği ----------------
    def esik_ayarla(self, esik, sure="gun"):
        if sure == "gun":
            self._yaz(esik=esik, esik_gun=dt.date.today().isoformat())
        else:
            self._yaz(esik=esik if esik != "bilgi" else None, esik_gun=None)

    def sessiz_saatte(self, simdi=None):
        simdi = simdi or dt.datetime.now()
        aralik = self.ayar.get("sessiz_saatler") or "00:00-08:00"
        try:
            b, e = aralik.split("-")
            bas = dt.time(*map(int, b.split(":")))
            bit = dt.time(*map(int, e.split(":")))
        except Exception:
            return False
        t = simdi.time()
        return (t >= bas or t < bit) if bas > bit else (bas <= t < bit)

    def etkin_esik(self, simdi=None):
        d = self._d()
        esik = 0
        if d.get("esik") and (d.get("esik_gun") in (None, dt.date.today().isoformat())):
            esik = max(esik, SEVIYE.get(d["esik"], 0))
        if self.odak():
            esik = max(esik, SEVIYE["onemli"])
        if d.get("toplanti"):
            esik = max(esik, SEVIYE["kritik"])
        if self.sessiz_saatte(simdi):
            esik = max(esik, SEVIYE["kritik"])
        return esik

    def izin(self, seviye, simdi=None):
        return SEVIYE.get(seviye, 1) >= self.etkin_esik(simdi)

    def ertele(self, seviye, metin):
        if SEVIYE.get(seviye, 1) >= SEVIYE["onemli"]:
            with self._kilit:
                self.ertelenen.append((time.time(), seviye, metin))

    def ertelenenleri_al(self):
        """Artık söylenebilecek ertelenmiş bildirimler (3 saatten eskiler atılır)."""
        with self._kilit:
            simdi = time.time()
            self.ertelenen = [e for e in self.ertelenen if simdi - e[0] < 3 * 3600]
            hazir = [e for e in self.ertelenen if self.izin(e[1])]
            self.ertelenen = [e for e in self.ertelenen if e not in hazir]
        return hazir


_tek = None


def modlar(ayar=None):
    global _tek
    if _tek is None:
        _tek = Modlar(ayar if ayar is not None else {})
    elif ayar is not None and ayar is not _tek.ayar and not _tek.ayar:
        _tek.ayar = ayar  # önce ayarsız oluşturulduysa gerçek ayarları bağla
    return _tek
