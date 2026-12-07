"""Arya'nın hafızası: 'şunu unutma' notları ve kişilerin doğum günleri.
Her şey bu bilgisayarda, hafiza.json ve ozel_gunler.json dosyalarında durur; hiçbir yere gönderilmez."""

import datetime as dt
import json
import logging
import re
import threading
import time

from .turkce import AYLAR, bulunma_eki, buyuk_bas, gun_farki_soyle, sade
from .yollar import HAFIZA_DOSYASI, OZEL_GUNLER_DOSYASI, atomik_yaz

log = logging.getLogger("arya.hafiza")
_kilit = threading.Lock()

DURAK = {"ne", "nerede", "nereye", "nerde", "neydi", "nerdeydi", "neredeydi", "mi", "mu", "misin", "musun",
         "ben", "benim", "bu", "su", "o", "ve", "ile", "da", "de", "ki", "bir", "hatirliyor", "hatirlar",
         "hatirlasana", "demistim", "soylemistim", "kimdi", "nasildi", "kacti", "ne zaman", "zaman", "acaba",
         "peki", "bana", "soyle", "soyler", "hani", "sana", "olan", "icin", "kac", "neyi", "kime", "nereden"}

# 1. tekil iyelik -> 2. tekil (annemin -> annenin) yakınlık sözcükleri
YAKINLAR = ("anne", "baba", "babaanne", "anneanne", "es", "kardes", "ogl", "kiz", "abla", "abi", "agabey",
            "teyze", "dayi", "hala", "amca", "sevgili", "kari", "koca", "arkadas", "patron", "mudur", "kuzen",
            "yegen", "dede", "nine", "kayinvalide", "kayinpeder", "enistes", "eniste", "yenge", "nisanli",
            "ortag", "ortak", "mesai")


def _kok_eslesir(q, n):
    if q == n:
        return True
    if min(len(q), len(n)) < 4:
        return False
    ortak = 0
    for a, b in zip(q, n):
        if a != b:
            break
        ortak += 1
    return ortak >= max(4, min(len(q), len(n)) - 2)


def _gecmis_fiil(t):
    return len(t) > 4 and t.endswith(("dim", "dum", "tim", "tum", "mistim", "mustum", "dik", "tik"))


def anahtar_kelimeler(metin, soru=False):
    ks = [t for t in sade(metin).split() if t not in DURAK and len(t) > 1]
    if soru:
        ks = [t for t in ks if not _gecmis_fiil(t)]
    return ks


def sizin_icin(kelime):
    """'annemin' -> 'annenin', 'babamın' -> 'babanın' (Arya'nın ağzından)."""
    s = sade(kelime)
    if "'" not in kelime and any(s.startswith(y) for y in YAKINLAR) and re.search(r"m[ıiuü]n$", kelime):
        return re.sub(r"m([ıiuü]n)$", r"n\1", kelime)
    return kelime


def ne_zaman_once(ts, simdi=None):
    simdi = simdi or time.time()
    fark = max(0, simdi - ts)
    if fark < 120:
        return "Az önce"
    if fark < 3600:
        return f"{int(fark // 60)} dakika önce"
    if fark < 86400:
        return f"{int(fark // 3600)} saat önce"
    gun = (dt.date.fromtimestamp(simdi) - dt.date.fromtimestamp(ts)).days
    if gun == 1:
        return "Dün"
    if gun < 7:
        return f"{gun} gün önce"
    t = dt.date.fromtimestamp(ts)
    return bulunma_eki(f"{t.day} {AYLAR[t.month - 1]}")


class Hafiza:
    def __init__(self):
        self.veri = self._yukle()

    @staticmethod
    def _yukle():
        try:
            return json.loads(HAFIZA_DOSYASI.read_text("utf-8"))
        except Exception:
            return {"notlar": []}

    def _kaydet(self):
        with _kilit:
            atomik_yaz(HAFIZA_DOSYASI, json.dumps(self.veri, ensure_ascii=False, indent=2))

    # ---------------- Notlar ----------------
    def not_al(self, metin):
        metin = metin.strip().rstrip(".")
        self.veri.setdefault("notlar", []).append({"metin": metin, "zaman": time.time()})
        self._kaydet()
        return random_tamam()

    def ara(self, soru, esik=0.5):
        """En iyi eşleşen notu döner: (puan, not) ya da None."""
        q = anahtar_kelimeler(soru, soru=True)
        if not q:
            return None
        en_iyi = None
        for n in self.veri.get("notlar", []):
            nk = anahtar_kelimeler(n["metin"])
            eslesen = [t for t in q if any(_kok_eslesir(t, k) for k in nk)]
            if not eslesen or not any(len(t) >= 4 for t in eslesen):
                continue
            puan = len(eslesen) / len(q)
            if puan >= esik and (en_iyi is None or (puan, n["zaman"]) > (en_iyi[0], en_iyi[1]["zaman"])):
                en_iyi = (puan, n)
        return en_iyi

    def cevapla(self, soru):
        bulunan = self.ara(soru)
        if not bulunan:
            return None
        n = bulunan[1]
        return f"{ne_zaman_once(n['zaman'])} şunu söylemiştin: {n['metin']}."

    def listele(self, adet=5):
        notlar = self.veri.get("notlar", [])
        if not notlar:
            return "Henüz aklımda tuttuğum bir not yok. 'Şunu unutma' diye başlayarak söyleyebilirsin."
        son = notlar[-adet:][::-1]
        parca = [f"{ne_zaman_once(n['zaman'])}: {n['metin']}" for n in son]
        bas = f"Aklımda {len(notlar)} not var. Son {len(son)} tanesi. " if len(notlar) > len(son) else ""
        return bas + ". ".join(parca) + "."

    def son_notu_sil(self):
        notlar = self.veri.get("notlar", [])
        if not notlar:
            return "Silinecek bir not yok."
        n = notlar.pop()
        self._kaydet()
        return f"Sildim: {n['metin']}."

    # ---------------- Doğum günleri ----------------
    @staticmethod
    def _ozel_oku():
        return json.loads(OZEL_GUNLER_DOSYASI.read_text("utf-8"))

    @staticmethod
    def _ozel_yaz(veri):
        with _kilit:
            atomik_yaz(OZEL_GUNLER_DOSYASI, json.dumps(veri, ensure_ascii=False, indent=2) + "\n")

    def tarih_kaydet(self, ad, ay, gun):
        veri = self._ozel_oku()
        kisisel = [k for k in veri.get("kisisel", []) if sade(k.get("ad", "")) != sade(ad)]
        kisisel.append({"tarih": f"{ay:02d}-{gun:02d}", "ad": ad})
        veri["kisisel"] = kisisel
        self._ozel_yaz(veri)
        tarih = f"{gun} {AYLAR[ay - 1]}"
        return (f"Tamam, {ad} {bulunma_eki(tarih)}. Bir hafta önce ve bir gün önce hatırlatacağım, "
                f"o gün de söyleyeceğim.")

    def tarih_bul(self, kisi):
        tum = sade(kisi).split()
        q = [t for t in tum if not t.startswith(("dogum", "gun", "yildonum"))
             and t not in {"ne", "zaman", "sil", "kaldir", "kac", "hangi", "benim", "kacinda", "mi", "tarihi"}]
        kayitlar = self._ozel_oku().get("kisisel", [])
        if not q:
            if "gunum" in tum:
                return next((k for k in kayitlar if k.get("ad") == "senin doğum günün"), None)
            return None
        for k in kayitlar:
            ak = sade(k.get("ad", "")).split()
            if all(any(_kok_eslesir(t, a) or a.startswith(t[:4]) for a in ak) for t in q):
                return k
        return None

    def tarih_sor(self, kisi, bugun=None):
        bugun = bugun or dt.date.today()
        k = self.tarih_bul(kisi)
        if not k:
            return None
        ay, gun = map(int, k["tarih"][-5:].split("-"))
        t = dt.date(bugun.year, ay, gun)
        if t < bugun:
            t = dt.date(bugun.year + 1, ay, gun)
        fark = (t - bugun).days
        zaman = gun_farki_soyle(fark)
        return f"{buyuk_bas(k['ad'])} {bulunma_eki(f'{gun} {AYLAR[ay - 1]}')}, yani {zaman}."

    def tarih_sil(self, kisi):
        k = self.tarih_bul(kisi)
        if not k:
            return None
        veri = self._ozel_oku()
        veri["kisisel"] = [x for x in veri.get("kisisel", []) if x != k]
        self._ozel_yaz(veri)
        return f"{buyuk_bas(k['ad'])} kaydını sildim."

    def yaklasan_dogum_gunleri(self, bugun=None, adet=3):
        bugun = bugun or dt.date.today()
        liste = []
        for k in self._ozel_oku().get("kisisel", []):
            if "doğum günü" not in k.get("ad", "") and "yıldönümü" not in k.get("ad", ""):
                continue
            try:
                ay, gun = map(int, k["tarih"][-5:].split("-"))
                t = dt.date(bugun.year, ay, gun)
                if t < bugun:
                    t = dt.date(bugun.year + 1, ay, gun)
                liste.append(((t - bugun).days, k["ad"], t))
            except Exception:
                continue
        if not liste:
            return "Kayıtlı bir doğum günü yok. 'Ahmet'in doğum günü 12 Mart' diyerek ekleyebilirsin."
        liste.sort()
        return "Yaklaşanlar: " + "; ".join(
            f"{a}, {t.day} {AYLAR[t.month - 1]} ({gun_farki_soyle(n)})" for n, a, t in liste[:adet]) + "."


def random_tamam():
    import random
    return random.choice(["Tamam, aklımda.", "Not ettim.", "Tamam, unutmam.", "Aklımın bir köşesine yazdım."])
