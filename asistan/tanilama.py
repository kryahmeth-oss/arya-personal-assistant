"""ARYA 5 — Komut Tanılama: "ARYA beni duymadı mı, yanlış yazıya mı çevirdi, yoksa doğru duyduğu hâlde komutu mu
anlamadı?" sorusunu cevaplamak için her komutun yolunu kaydeder.

Gizlilik:
  * Kayıtlar yalnızca BELLEKTEDİR (diske, günlüğe yazılmaz); ARYA kapanınca silinir. Ham ses hiç tutulmaz.
  * Konuşmanın METNİ yalnızca kullanıcı panelden tanılamayı BAŞLATTIĞINDA tutulur (en çok 15 dk, maskelenmiş);
    süre dolunca ya da "durdur" denince metinler silinir. Diğer zamanlarda yalnızca sayısal/teknik bilgi tutulur
    (katman, niyet adı, eksik bilgi var mı, süre).
"""
import collections
import threading
import time

TESHIS_ADI = {
    "duyulmadi": "Duyulmadı — uyandı ama konuşma algılanmadı",
    "yazi_supheli": "Yazıya çevirme şüpheli — ses net değildi",
    "anlasilmadi": "Duydu ama anlamadı — niyet çıkarılamadı",
    "eksik_bilgi": "Anladı, eksik bilgi sordu",
    "tamam": "Anladı ve yaptı",
    "hata": "Anladı ama işlem sırasında hata oldu",
}


class Tanilama:
    def __init__(self, azami=40):
        self._kayit = collections.deque(maxlen=azami)
        self._kilit = threading.Lock()
        self._bitis = 0.0
        self._simdiki = None

    # ---------------- açık/kapalı ----------------
    def baslat(self, dakika=15):
        self._bitis = time.time() + max(1, min(60, int(dakika))) * 60
        return self.durum()

    def durdur(self):
        self._bitis = 0.0
        with self._kilit:
            for k in self._kayit:  # metinler silinir; teknik bilgiler kalır
                k.pop("metin", None)
                k.pop("cevap", None)
        return self.durum()

    def temizle(self):
        with self._kilit:
            self._kayit.clear()
        return self.durum()

    def aktif(self):
        if self._bitis and time.time() > self._bitis:
            self.durdur()
        return self._bitis > time.time()

    def durum(self):
        return {"aktif": self.aktif(), "kalan_sn": max(0, int(self._bitis - time.time()))}

    # ---------------- kayıt ----------------
    def yeni(self, kanal, uyandirma=None):
        k = {"zaman": time.strftime("%H:%M:%S"), "kanal": kanal, "uyandirma": uyandirma, "katman": None,
             "niyet": None, "eksik": False, "teshis": None, "_bas": time.time()}
        with self._kilit:
            self._kayit.append(k)
            self._simdiki = k
        return k

    def _k(self):
        k = self._simdiki
        if k is None or time.time() - k["_bas"] > 120:
            k = self.yeni("yazi")
        return k

    def tanima(self, metin, sure=None, olcum=None):
        k = self._k()
        k["sozcuk"] = len((metin or "").split())
        k["tanima_sn"] = round(sure, 1) if sure is not None else None
        if olcum:
            k["guven"] = olcum.get("guven")
            k["konusma_yok"] = olcum.get("konusma_yok")
        if not metin:
            k["teshis"] = "duyulmadi"
        elif olcum and ((olcum.get("guven") is not None and olcum["guven"] < -1.0) or
                        (olcum.get("konusma_yok") or 0) > 0.6):
            k["teshis"] = "yazi_supheli"
        if metin and self.aktif():
            from .guvenlik import maskele
            k["metin"] = maskele(metin)[0][:160]

    def niyet(self, katman, niyet, eksik=False, **ek):
        k = self._k()
        k["katman"], k["niyet"] = katman, niyet
        k["eksik"] = bool(eksik)
        if ek.get("parametreler"):
            k["parametreler"] = ek["parametreler"][:8]
        if katman in ("anlasilmadi",) or niyet in ("bilinmiyor",):
            k["teshis"] = k.get("teshis") if k.get("teshis") == "yazi_supheli" else "anlasilmadi"
        elif katman == "hata":
            k["teshis"] = "hata"
        elif eksik:
            k["teshis"] = k.get("teshis") or "eksik_bilgi"
        elif katman in ("aciklama", "yz_onerisi"):
            k["teshis"] = "anlasilmadi"

    def sonuc(self, cevap, duzeltme=False):
        k = self._k()
        k["sure_sn"] = round(time.time() - k["_bas"], 1)
        if k.get("teshis") is None:
            k["teshis"] = "tamam" if cevap else "anlasilmadi"
        if cevap and self.aktif():
            from .guvenlik import maskele
            k["cevap"] = maskele(cevap)[0][:160]

    def duzeltildi(self):
        """Kullanıcı bir önceki işlemi düzeltti: önceki kayıt işaretlenir (ARYA yanlış anlamış olabilir)."""
        with self._kilit:
            if len(self._kayit) >= 2:
                self._kayit[-2]["duzeltildi"] = True

    def liste(self):
        acik = self.aktif()
        with self._kilit:
            kayitlar = [{a: b for a, b in k.items() if not a.startswith("_") and (acik or a not in ("metin", "cevap"))}
                        for k in reversed(self._kayit)]
        ozet = collections.Counter(k.get("teshis") or "?" for k in kayitlar)
        return {"durum": self.durum(), "kayitlar": kayitlar, "ozet": dict(ozet), "teshis_adi": TESHIS_ADI}
