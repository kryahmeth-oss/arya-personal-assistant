"""Proaktif uyarılar: teslim tarihi, geciken işler, toplantıya 15 dakika, odak süresinin bitmesi,
kilitli dosya değişikliği, otomatik hafıza yedeği ve ertelenen önemli bildirimlerin iletilmesi.

Her uyarının bir seviyesi var (bilgi < normal < önemli < kritik). Hangisinin ne zaman konuşulacağına
modlar karar verir; engellenen önemli uyarılar kaybolmaz, uygun olunca söylenir. Aynı uyarı tekrarlanmaz."""

import datetime as dt
import logging
import threading
import time

from .turkce import sade
from .yollar import durum_oku, durum_yaz

log = logging.getLogger("arya.proaktif")
TOPLANTI_KELIME = ("toplanti", "gorusme", "ziyaret", "randevu", "sunum", "meeting", "zoom", "teams")


class Proaktif:
    def __init__(self, yonetici):
        self.y = yonetici
        self.ayar = yonetici.ayar
        self.son_bildirimler = []   # panel için: [{zaman, seviye, metin, durum}]
        self._son_kilit = 0.0
        self._son_kutuphane = 0.0
        self._kilit = threading.Lock()
        self.musait = lambda: True  # arya.py bağlar: başında mısın, sessiz modda mıyım

    def baslat(self):
        threading.Thread(target=self._dongu, daemon=True, name="proaktif").start()

    def _dongu(self):
        time.sleep(60)
        while True:
            try:
                self.kontrol(dt.datetime.now())
            except Exception:
                log.exception("Proaktif kontrol")
            time.sleep(60)

    # ---------------- Yardımcılar ----------------
    def _yapildi(self, anahtar, deger=None):
        d = durum_oku().get("proaktif_son") or {}
        return d.get(anahtar) == (deger or dt.date.today().isoformat())

    def _isaretle(self, anahtar, deger=None):
        d = durum_oku().get("proaktif_son") or {}
        d[anahtar] = deger or dt.date.today().isoformat()
        # eski kayıtları temizle (30 günden eski)
        sinir = (dt.date.today() - dt.timedelta(days=30)).isoformat()
        d = {k: v for k, v in d.items() if not (isinstance(v, str) and len(v) == 10 and v < sinir)}
        durum_yaz(proaktif_son=d)

    def kaydet(self, seviye, metin, durum):
        with self._kilit:
            self.son_bildirimler.insert(0, {"zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                                            "seviye": seviye, "metin": metin, "durum": durum})
            del self.son_bildirimler[50:]

    def bildir(self, seviye, metin):
        self.y._bildir(metin, seviye)

    # ---------------- Ana kontrol ----------------
    def kontrol(self, simdi):
        m = self.y.modlar
        # 1) Odak süresi doldu mu?
        o = (durum_oku().get("modlar") or {}).get("odak")
        if o and o.get("bitis", 0) <= time.time():
            m.odak_bitir()
            dk = o.get("dakika") or 60
            ek = f" '{o['gorev']}' bittiyse 'bitirdim' de." if o.get("gorev") else ""
            self.bildir("onemli", f"Odak süren doldu, {dk} dakika çalıştın. Kısa bir mola iyi gelir.{ek}")

        # 2) Ertelenmiş önemli bildirimler artık söylenebilir mi?
        hazir = m.ertelenenleri_al() if self.musait() else []
        if hazir:
            metin = "Sen meşgulken: " + " ".join(e[2] for e in hazir[:3])
            self.bildir(max((e[1] for e in hazir), key=lambda s: {"onemli": 2, "kritik": 3}.get(s, 1)), metin)

        if not self.ayar.get("proaktif_uyarilar", True):
            return
        # 3) Toplantıya 15 dakika
        self._toplanti_oncesi(simdi)
        # 4) Teslim tarihleri ve gecikenler (iş saatlerinde, günde bir kez)
        if 9 <= simdi.hour < 19:
            self._teslimler(simdi)
        # 5) Kilitli dosyalar (10 dakikada bir)
        if time.time() - self._son_kilit > 600:
            self._son_kilit = time.time()
            try:
                for metin in self.y.kilitler.izle():
                    self.bildir("onemli", metin)
            except Exception:
                log.exception("Kilit izleme")
        # 6) Otomatik yedek
        self._otomatik_yedek()
        # 7) Kütüphane klasörleri (6 saatte bir)
        if time.time() - self._son_kutuphane > 6 * 3600:
            self._son_kutuphane = time.time()
            threading.Thread(target=self._kutuphane_tara, daemon=True).start()

    def _toplanti_oncesi(self, simdi):
        dk = int(self.ayar.get("toplanti_hatirlatma_dk") or 15)
        for h in durum_oku().get("hatirlatmalar") or []:
            mesaj = h.get("mesaj") or ""
            if not any(k in sade(mesaj) for k in TOPLANTI_KELIME):
                continue
            kalan = (h["bitis"] - time.time()) / 60
            anahtar = f"toplanti_{int(h['bitis'])}"
            if dk - 1.5 <= kalan <= dk + 0.5 and not self._yapildi(anahtar):
                self._isaretle(anahtar)
                self.bildir("onemli", f"{dk} dakika sonra: {mesaj}. Hazırlanmak istersen ilgili dosyayı açabilirim.")

    def _teslimler(self, simdi):
        bugun = simdi.date()
        gorevler = self.y.isler.acik_gorevler()
        gecikmis = [g for g in gorevler if g.get("son_tarih") and g["son_tarih"][:10] < bugun.isoformat()]
        bugunku = [g for g in gorevler if (g.get("son_tarih") or "")[:10] == bugun.isoformat()]
        yarin = [g for g in gorevler if (g.get("son_tarih") or "")[:10] == (bugun + dt.timedelta(days=1)).isoformat()]
        if gecikmis and simdi.hour >= 10 and not self._yapildi("gecikmis"):
            self._isaretle("gecikmis")
            ad = gecikmis[0]["baslik"]
            ek = f" ve {len(gecikmis) - 1} iş daha" if len(gecikmis) > 1 else ""
            self.bildir("onemli", f"{ad}{ek} için teslim tarihi geçti. Yeni bir tarih vermek ister misin?")
        if bugunku and simdi.hour >= 14 and not self._yapildi("bugun_teslim"):
            self._isaretle("bugun_teslim")
            self.bildir("onemli", "Bugün teslimi olan iş: " + "; ".join(g["baslik"] for g in bugunku[:3]) + ".")
        if yarin and simdi.hour >= 15 and not self._yapildi("yarin_teslim"):
            self._isaretle("yarin_teslim")
            self.bildir("normal", "Hatırlatma: yarın teslim edilecek iş var: " +
                        "; ".join(g["baslik"] for g in yarin[:3]) + ".")

    def _otomatik_yedek(self):
        gun = int(self.ayar.get("otomatik_yedek_gun") or 7)
        if gun <= 0:
            return
        son = self.y.v.meta("son_yedek")
        try:
            eski = (dt.datetime.now() - dt.datetime.fromisoformat(son)).days if son else 9999
        except ValueError:
            eski = 9999
        if eski < gun:
            return
        try:
            yol, dogru = self.y.v.yedekle(neden="otomatik")
            log.info("Otomatik yedek: %s (doğrulama: %s)", yol, dogru)
            self.y.v.olay("yedek", f"Otomatik yedek: {yol.name}" + ("" if dogru else " (doğrulanamadı)"))
            if not dogru:
                self.bildir("onemli", "Hafızanın otomatik yedeğini aldım ama doğrulayamadım. Panelden kontrol edebilirsin.")
        except Exception:
            log.exception("Otomatik yedek alınamadı")

    def _kutuphane_tara(self):
        try:
            self.y.dizin.hazir.wait(timeout=600)
            n = self.y.kutuphane.klasorleri_tara()
            if n:
                log.info("Kütüphaneye %d yeni belge alındı", n)
        except Exception:
            log.exception("Kütüphane taraması")
