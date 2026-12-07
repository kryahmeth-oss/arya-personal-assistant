"""Arya'nın gün içinde kendiliğinden söyledikleri: su, yemek, molalar...
Başında değilsen, sessiz moddaysan ya da ses kapalıysa (toplantı) bekler; dönünce söyler."""

import ctypes
import datetime as dt
import json
import logging
import os
import random
import re
import threading
import time

from .yollar import GUNLUK_DOSYASI, durum_oku, durum_yaz

log = logging.getLogger("arya.aliskanlik")

GUN_KODLARI = {"pazartesi": {0}, "sali": {1}, "carsamba": {2}, "persembe": {3}, "cuma": {4},
               "cumartesi": {5}, "pazar": {6}, "hafta_ici": {0, 1, 2, 3, 4}, "hafta_sonu": {5, 6},
               "her_gun": set(range(7))}
BOSTA_ESIK = 600     # 10 dk boyunca klavye/fare kullanılmadıysa başında değilsin say
SERI_KOPMA = 300     # 5 dk ara verdiysen aralıksız çalışma sayacı sıfırlanır


def bosta_sn():
    """Klavye/fare en son ne zaman kullanıldı (saniye)."""
    if os.name != "nt":
        return 0.0

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return None
    return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


def gun_uygun(gunler, hafta_gunu):
    if isinstance(gunler, list):
        kume = set()
        for g in gunler:
            kume |= GUN_KODLARI.get(str(g), {g} if isinstance(g, int) else set())
        return hafta_gunu in kume
    return hafta_gunu in GUN_KODLARI.get(str(gunler or "her_gun"), set(range(7)))


def kisisellestir(metin, ad):
    ad = (ad or "").strip()
    if ad:
        return metin.replace("{ad}", ad)
    m = re.sub(r"\s*\{ad\}\s*,?", "", metin)
    m = re.sub(r"\s+([,.!?])", r"\1", m).strip(" ,")
    return m[:1].upper() + m[1:]


def _dil(sozluk, anahtar):
    """Etkin dildeki mesaj listesi: İngilizce modda '<anahtar>_en' (yoksa boş → o mesaj söylenmez)."""
    from .dil import ingilizce
    if not sozluk:
        return None
    return sozluk.get(anahtar + "_en") if ingilizce() else sozluk.get(anahtar)


def kalan_ifade(n):
    from .dil import ingilizce
    if ingilizce():
        return {1: "one day", 7: "one week", 14: "two weeks", 21: "three weeks", 28: "four weeks", 30: "one month",
                31: "one month", 60: "two months", 61: "two months"}.get(n, f"{n} days")
    return {1: "bir gün", 7: "bir hafta", 14: "iki hafta", 21: "üç hafta", 28: "dört hafta", 30: "bir ay",
            31: "bir ay", 60: "iki ay", 61: "iki ay"}.get(n, f"{n} gün")


def kalan_sonra(n):
    from .dil import ingilizce
    if ingilizce():
        return {0: "today", 1: "tomorrow", 2: "the day after tomorrow"}.get(n, f"in {kalan_ifade(n)}")
    return {1: "yarın", 2: "öbür gün"}.get(n, f"{kalan_ifade(n)} sonra")


def ozel_gun_adaylari(veri, bugun, son_kayit):
    """Bugün söylenmesi gereken özel gün hatırlatmaları: [(kalan_gün, anahtar, metin), ...] yakından uzağa."""
    from .brifing import gunleri_listele

    kurallar = (veri.get("ozel_gun_hatirlaticilari") or {}).get("kurallar") or []
    en_uzak = max([max(k.get("kala") or [0]) for k in kurallar] + [k.get("basla", 0) for k in kurallar] + [1])
    yaklasan = gunleri_listele(bugun, en_uzak)
    adaylar = []
    for i, k in enumerate(kurallar):
        gorulen = set()
        for t, ad in yaklasan:
            if k.get("adlar") and ad not in k["adlar"]:
                continue
            icerenler = [x.lower() for x in (k.get("iceren"), k.get("iceren_en")) if x]
            if icerenler and not any(x in ad.lower() for x in icerenler):
                continue
            if not k.get("adlar") and not k.get("iceren"):
                continue
            if ad in gorulen:
                continue
            gorulen.add(ad)
            n = (t - bugun).days
            if n == 0 and 0 not in (k.get("kala") or []):
                continue
            anahtar = f"{i}|{ad}|{t.isoformat()}"
            son = son_kayit.get(anahtar)
            if son == bugun.isoformat():
                continue
            if "kala" in k:
                if n not in k["kala"]:
                    continue
            else:
                if n > int(k.get("basla", 0)):
                    continue
                if son and (bugun - dt.date.fromisoformat(son)).days < int(k.get("aralik", 3)) \
                        and not (n == 1 and k.get("yarin_mesajlari")):
                    continue
            havuz = (_dil(k, "bugun_mesajlari") if n == 0 else None) or \
                (_dil(k, "yarin_mesajlari") if n == 1 else None) or _dil(k, "mesajlar") or []
            if not havuz:
                continue
            gun_adi = ad.replace(" birinci gün", "")
            metin = random.choice(havuz).replace("{gun}", gun_adi).replace("{kalan_sonra}", kalan_sonra(n)) \
                .replace("{kalan}", kalan_ifade(n))
            adaylar.append((n, anahtar, metin))
    adaylar.sort(key=lambda a: a[0])
    return adaylar


class Aliskanliklar:
    def __init__(self, ayar, gorev, ses_kontrol):
        self.ayar = ayar
        self.gorev = gorev
        self.ses = ses_kontrol
        self.rahatsiz_etme = lambda: False  # arya.py: sessiz mod açıksa True döner
        self.veri = self._yukle()
        self._seri_basi = None
        self._son_uzun = 0.0
        self._son_konusma = 0.0   # 02.12: herhangi bir kendiliğinden mesajın son söylendiği an
        self._son_esprili = None  # 02.12: son esprili hatırlatma (durum.json'dan yüklenir)

    @staticmethod
    def _yukle():
        try:
            return json.loads(GUNLUK_DOSYASI.read_text("utf-8"))
        except Exception:
            log.exception("gunluk.json okunamadı")
            return {}

    def baslat(self):
        threading.Thread(target=self._dongu, daemon=True, name="aliskanlik").start()

    def _dongu(self):
        time.sleep(20)
        while True:
            try:
                self._kontrol(dt.datetime.now())
            except Exception:
                log.exception("Alışkanlık kontrolü")
            time.sleep(20)

    # ---- Ne zaman konuşabilir? ----
    def acik_mi(self, bugun=None):
        if not self.ayar.get("aliskanliklar_acik", True):
            return False
        bugun = bugun or dt.date.today().isoformat()
        return durum_oku().get("aliskanlik_kapali_gun") != bugun

    def _musait(self, seviye="normal"):
        if self.rahatsiz_etme():
            return False
        try:  # odak / toplantı / sessiz saat / "bugün yalnızca önemli konularda uyar"
            from .modlar import modlar
            if not modlar(self.ayar).izin(seviye):
                return False
        except Exception:
            log.exception("Mod kontrolü")
        b = bosta_sn()
        if b is not None and b > BOSTA_ESIK:
            return False
        try:
            if self.ses.sessiz_mi():
                return False
        except Exception:
            pass
        return True

    def _soyle(self, anahtar, mesajlar):
        if not mesajlar:
            return
        d = durum_oku()
        sonlar = d.get("aliskanlik_son_mesaj") or {}
        adaylar = [m for m in mesajlar if m != sonlar.get(anahtar)] or mesajlar
        secilen = random.choice(adaylar)
        sonlar[anahtar] = secilen
        durum_yaz(aliskanlik_son_mesaj=sonlar)
        self.gorev.put(("aliskanlik", kisisellestir(secilen, self.ayar.get("hitap"))))
        self._son_konusma = time.time()
        log.info("Kendiliğinden: %s", anahtar)

    def _kontrol(self, simdi):
        bugun = simdi.date().isoformat()
        if not self.acik_mi(bugun):
            return
        yapilan = durum_oku().get("aliskanlik_son") or {}
        for k in self.veri.get("zamanli") or []:
            if not k.get("acik", True) or not gun_uygun(k.get("gunler"), simdi.weekday()):
                continue
            try:
                sa, dk = map(int, str(k["saat"]).split(":"))
            except Exception:
                continue
            hedef = simdi.replace(hour=sa, minute=dk, second=0, microsecond=0)
            if not (hedef <= simdi <= hedef + dt.timedelta(minutes=int(k.get("gecerlilik_dk", 60)))):
                continue
            if yapilan.get(k["ad"]) == bugun:
                continue
            if not self._musait():
                return  # biraz sonra tekrar dene
            yapilan[k["ad"]] = bugun
            durum_yaz(aliskanlik_son=yapilan)
            self._soyle(k["ad"], _dil(k, "mesajlar"))
            return  # aynı anda tek bir şey söyle
        if self._ozel_gunler(simdi):
            return
        if self._esprili(simdi):
            return
        self._uzun_calisma()

    # ---- 02.12: yarım saatte bir esprili hatırlatma ----
    def _esprili(self, simdi):
        e = self.veri.get("esprili_hatirlatmalar") or {}
        mesajlar = _dil(e, "mesajlar") or []
        if not e.get("acik", True) or not mesajlar:
            return False
        try:
            bas = simdi.replace(hour=int(e.get("baslangic", "08:30")[:2]), minute=int(e.get("baslangic", "08:30")[3:5]),
                                second=0, microsecond=0)
            bit = simdi.replace(hour=int(e.get("bitis", "22:00")[:2]), minute=int(e.get("bitis", "22:00")[3:5]),
                                second=0, microsecond=0)
        except Exception:
            return False
        if not (bas <= simdi <= bit):
            return False
        aralik = max(10, int(e.get("aralik_dk", 30))) * 60
        an = time.time()
        if self._son_esprili is None:  # açılışta: kayıt yoksa ilk mesaj bir aralık sonra gelsin
            self._son_esprili = float(durum_oku().get("esprili_son_zaman") or an)
        if an - self._son_esprili < aralik:
            return False
        if an - self._son_konusma < 600:  # başka bir hatırlatma az önce söylendiyse üst üste binmesin
            return False
        if not self._musait():
            return False
        d = durum_oku()
        son_liste = [m for m in (d.get("esprili_son_liste") or []) if m in mesajlar]
        adaylar = [m for m in mesajlar if m not in son_liste] or mesajlar
        secilen = random.choice(adaylar)
        son_liste = (son_liste + [secilen])[-min(15, max(1, len(mesajlar) // 2)):]
        self._son_esprili = an
        durum_yaz(esprili_son_zaman=an, esprili_son_liste=son_liste)
        self.gorev.put(("aliskanlik", kisisellestir(secilen, self.ayar.get("hitap"))))
        self._son_konusma = an
        log.info("Kendiliğinden: esprili hatırlatma")
        return True

    # ---- Özel günlere geri sayım ----
    def _ozel_gunler(self, simdi):
        og = self.veri.get("ozel_gun_hatirlaticilari") or {}
        if not og.get("kurallar"):
            return False
        try:
            bas = simdi.replace(hour=int(og.get("saat", "10:30")[:2]), minute=int(og.get("saat", "10:30")[3:5]),
                                second=0, microsecond=0)
            bit = simdi.replace(hour=int(og.get("bitis", "20:00")[:2]), minute=int(og.get("bitis", "20:00")[3:5]),
                                second=0, microsecond=0)
        except Exception:
            return False
        if not (bas <= simdi <= bit):
            return False
        d = durum_oku()
        teslim = d.get("ozel_gun_teslim") or {}
        if teslim.get("tarih") == simdi.date().isoformat() and time.time() - teslim.get("zaman", 0) < 3600:
            return False  # aynı gün iki özel gün mesajı arasında en az 1 saat
        adaylar = ozel_gun_adaylari(self.veri, simdi.date(), d.get("ozel_gun_son") or {})
        if not adaylar or not self._musait():
            return False
        n, anahtar, metin = adaylar[0]
        son = d.get("ozel_gun_son") or {}
        son[anahtar] = simdi.date().isoformat()
        durum_yaz(ozel_gun_son=son, ozel_gun_teslim={"tarih": simdi.date().isoformat(), "zaman": time.time()})
        self.gorev.put(("aliskanlik", kisisellestir(metin, self.ayar.get("hitap"))))
        self._son_konusma = time.time()
        log.info("Özel gün hatırlatması: %s", anahtar)
        return True

    def _uzun_calisma(self):
        u = self.veri.get("uzun_calisma") or {}
        if not u.get("acik", True):
            return
        b = bosta_sn()
        if b is None:
            return
        simdi = time.time()
        if b >= SERI_KOPMA:
            self._seri_basi = None
            return
        if self._seri_basi is None:
            self._seri_basi = simdi - b
            return
        sinir = int(u.get("dakika", 90)) * 60
        if simdi - self._seri_basi >= sinir and simdi - self._son_uzun >= sinir and self._musait():
            self._son_uzun = simdi
            self._seri_basi = simdi
            self._soyle("uzun_calisma", _dil(u, "mesajlar"))
