"""Saat, tarih, zamanlayıcı ve hatırlatmalar. Hatırlatmalar diske yazılır;
bilgisayar kapanıp açılsa da kaybolmaz."""

import datetime as dt
import re
import threading
import time

from .turkce import AYLAR, GUNLER, buyuk_bas, tarih_soyle
from .yollar import durum_oku, durum_yaz


def saat_cumlesi(simdi=None):
    s = simdi or dt.datetime.now()
    if s.minute == 0:
        return f"Saat tam {s.hour}."
    return f"Saat {s.hour} {s.minute:02d}."


def tarih_cumlesi(simdi=None):
    s = simdi or dt.datetime.now()
    return f"Bugün {tarih_soyle(s.date())}."


def sure_soyle(saniye):
    saniye = int(round(saniye))
    sa, kalan = divmod(saniye, 3600)
    dk, sn = divmod(kalan, 60)
    parca = []
    if sa:
        parca.append(f"{sa} saat")
    if dk:
        parca.append(f"{dk} dakika")
    if sn and not sa:
        parca.append(f"{sn} saniye")
    return " ".join(parca) or "birkaç saniye"


# Sayının okunuşuna göre bulunma eki: 3'te, 9'da, 12'de, 15:30'da
_BIRLER_EK = {0: "da", 1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de", 9: "da"}
_ONLAR_EK = {1: "da", 2: "de", 3: "da", 4: "ta", 5: "de"}


def _sayi_eki(n):
    if n % 10:
        return _BIRLER_EK[n % 10]
    return _ONLAR_EK.get((n // 10) % 10, "da") if n else "da"


def saat_ekli(t):
    if t.minute == 0:
        return f"{t.hour}'{_sayi_eki(t.hour)}"
    return f"{t.hour}:{t.minute:02d}'{_sayi_eki(t.minute)}"


def _varsayilan_saat(sa, nitelik):
    if nitelik == "sabah":
        return sa % 24
    if nitelik == "aksam":
        return sa + 12 if sa < 12 else sa
    return sa + 12 if 1 <= sa <= 6 else sa  # mesai: "3'te" = 15:00


def saat_coz(sa, dk, nitelik, tarih=None, simdi=None):
    """Söylenen saat ve günü gelecekteki bir zamana çevirir."""
    simdi = simdi or dt.datetime.now()
    if isinstance(tarih, int):  # eski biçim: gün farkı
        tarih = {"gun": tarih} if tarih else {}
    tarih = tarih or {}

    def gunde(g, h):
        return (simdi + dt.timedelta(days=g)).replace(hour=h % 24, minute=dk, second=0, microsecond=0)

    hedef_gun = None
    if "ay" in tarih:
        ay = tarih["ay"] or simdi.month
        yil = simdi.year
        try:
            d = dt.date(yil, ay, tarih["gun_no"])
            if d < simdi.date():
                d = dt.date(yil + 1, ay, tarih["gun_no"]) if tarih["ay"] else \
                    dt.date(yil + (ay == 12), ay % 12 + 1, tarih["gun_no"])
            hedef_gun = d
        except ValueError:
            hedef_gun = None
    elif "hafta_gunu" in tarih:
        if tarih.get("haftaya"):
            fark = (7 - simdi.weekday()) + tarih["hafta_gunu"]
        else:
            fark = (tarih["hafta_gunu"] - simdi.weekday()) % 7
        hedef_gun = simdi.date() + dt.timedelta(days=fark)
    elif tarih.get("gun"):
        hedef_gun = simdi.date() + dt.timedelta(days=tarih["gun"])

    if hedef_gun is not None or "gun" in tarih:
        hedef_gun = hedef_gun or simdi.date()
        t = dt.datetime.combine(hedef_gun, dt.time(_varsayilan_saat(sa, nitelik) % 24, dk))
        if t > simdi:
            return t
        if "ay" in tarih:
            return t  # açık tarih geçmişte: kendiliğinden kaydırma yok; çağıran sorar (belirsizlikte işlem yapılmaz)
        if "hafta_gunu" in tarih:
            return t + dt.timedelta(days=7)  # "pazartesi 11'de" (bugün pazartesi, 11 geçti) -> gelecek pazartesi 11.00
        if nitelik is None and t.hour < 12 and t + dt.timedelta(hours=12) > simdi:
            return t + dt.timedelta(hours=12)  # "bugün saat 8'de" (sabah geçti) -> akşam 20.00
        return t + dt.timedelta(days=1)

    # Gün söylenmedi
    if nitelik or sa == 0 or sa >= 12 or sa <= 6:
        h = _varsayilan_saat(sa, nitelik)
        return gunde(0, h) if gunde(0, h) > simdi else gunde(1, h)
    # 7-11: önce sabah; akşam saatlerindeysek akşam
    if gunde(0, sa) > simdi:
        return gunde(0, sa)
    if simdi.hour >= 17 and gunde(0, sa + 12) > simdi:
        return gunde(0, sa + 12)
    return gunde(1, sa)


def zaman_soyle(t, simdi=None):
    simdi = simdi or dt.datetime.now()
    fark = (t.date() - simdi.date()).days
    if fark == 0:
        gun = ""
    elif fark == 1:
        gun = "yarın "
    elif fark < 7:
        gun = f"{GUNLER[t.weekday()].lower()} "
    else:
        gun = f"{t.day} {AYLAR[t.month - 1]} {GUNLER[t.weekday()]} "
    return f"{gun}saat {saat_ekli(t)}"


def _belirtme_hali_mi(m):
    """'aramayı', 'çayı', 'toplantıyı' gibi bitiyorsa 'Sana ... hatırlatıyorum' cümlesi doğal olur."""
    son = (m or "").split()[-1:] or [""]
    s = son[0].lower()
    return len(s) > 3 and s[-1] in "ıiuü" and s[-2] not in "ıiuüaeoö'"


# ---------------------------------------------------------------- Hatırlatma teyidi ve düzenleme
def konu_bicimi(mesaj):
    """Teyit cümlesi için konu: 'Turan Bey'i aramayı' -> 'Turan Bey'i arama', 'kargoyu' -> 'kargo'."""
    if not mesaj:
        return ""
    kelimeler = mesaj.strip().rstrip(".").split()
    son = kelimeler[-1]
    for ek, yerine in (("mayı", "ma"), ("meyi", "me"), ("mayi", "ma")):
        if son.lower().endswith(ek) and len(son) > len(ek) + 1:
            kelimeler[-1] = son[:-len(ek)] + yerine
            return " ".join(kelimeler)
    # İyelik + belirtme: 'yenilemesini' -> 'yenilemesi', 'toplantısını' -> 'toplantısı'
    for ek in ("sını", "sini", "sunu", "sünü"):
        if son.lower().endswith(ek) and len(son) > len(ek) + 2:
            kelimeler[-1] = son[:-2]
            return " ".join(kelimeler)
    for ek in ("yı", "yi", "yu", "yü"):
        if son.lower().endswith(ek) and len(son) > 4 and son[-3].lower() in "aeıioöuü":
            kelimeler[-1] = son[:-2]
            return " ".join(kelimeler)
    # Yumuşamış ünsüz + belirtme eki: 'ilacı' -> 'ilaç', 'kitabı' -> 'kitap', 'kaşığı' -> 'kaşık'
    if len(son) > 4 and "'" not in son and son[-1].lower() in "ıiuü" and son[-2] in "cbğ" \
            and son[-3].lower() in "aeıioöuü":
        kelimeler[-1] = son[:-2] + {"c": "ç", "b": "p", "ğ": "k"}[son[-2]]
    return " ".join(kelimeler)


def teyit_metni(h, fiil="oluşturdum"):
    """Kayıtla birebir aynı bilgiden teyit cümlesi: '23 Kasım Pazartesi, saat 11.00 için … hatırlatmasını oluşturdum.'"""
    t = dt.datetime.fromtimestamp(h["bitis"])
    bugun = dt.date.today()
    ek = " (bugün)" if t.date() == bugun else " (yarın)" if t.date() == bugun + dt.timedelta(days=1) else ""
    tarih = f"{t.day} {AYLAR[t.month - 1]} {GUNLER[t.weekday()]}{ek}"
    if t.year != bugun.year:
        tarih = f"{t.day} {AYLAR[t.month - 1]} {t.year} {GUNLER[t.weekday()]}"
    konu = konu_bicimi(h.get("mesaj"))
    if konu and fiil == "oluşturdum" and re.search(r"(ğini|ğını|ğunu|ğünü|dığını|diğini|duğunu|düğünü|tığını|tiğini)$",
                                                     konu):
        # ARYA 5.3: yan cümle konusu ("su içmen gerektiğini", "kargonun geleceğini") → doğal cümle
        return f"Tamam, {tarih} saat {_saat_ekli(t)} sana {konu} hatırlatacağım."
    nesne = f"{konu} hatırlatmasını" if konu else "hatırlatmayı"
    return f"{tarih}, saat {t.hour:02d}.{t.minute:02d} için {nesne} {fiil}."


def _saat_ekli(t):
    """'11.00'de', '10.20'de', '07.45'te' (bulunma eki okunuşa göre)."""
    birler = {0: "da", 1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de", 9: "da"}
    onlar = {1: "da", 2: "de", 3: "da", 4: "ta", 5: "de"}
    n = t.minute if t.minute else t.hour
    ek = birler[n % 10] if n % 10 else (onlar.get((n // 10) % 10, "da") if n else "da")
    return f"{t.hour:02d}.{t.minute:02d}'{ek}"


def tarih_hesapla(tarih, saat, dakika, simdi=None):
    """Düzenleme için: tarih sözlüğü ({gun}|{hafta_gunu, haftaya}|{ay, gun_no}) + korunacak saat -> datetime.
    Saat geçmişte kalırsa bir sonraki uygun gün seçilir."""
    simdi = simdi or dt.datetime.now()
    bugun = simdi.date()
    if "gun" in tarih:
        gun = bugun + dt.timedelta(days=int(tarih["gun"]))
    elif "hafta_gunu" in tarih:
        fark = (int(tarih["hafta_gunu"]) - bugun.weekday()) % 7
        if tarih.get("haftaya"):
            fark = fark or 7
            if fark < 7 and (bugun + dt.timedelta(days=fark)).isocalendar()[1] == bugun.isocalendar()[1]:
                fark += 7
        gun = bugun + dt.timedelta(days=fark)
        if fark == 0 and dt.datetime.combine(gun, dt.time(saat, dakika)) <= simdi:
            gun += dt.timedelta(days=7)
    elif "gun_no" in tarih:
        ay = int(tarih.get("ay") or bugun.month)
        gun = dt.date(bugun.year, ay, int(tarih["gun_no"]))
        if dt.datetime.combine(gun, dt.time(saat, dakika)) <= simdi:
            gun = dt.date(bugun.year + 1, ay, int(tarih["gun_no"])) if tarih.get("ay") else \
                (gun.replace(day=1) + dt.timedelta(days=32)).replace(day=int(tarih["gun_no"]))
    else:
        gun = bugun
    return dt.datetime.combine(gun, dt.time(saat, dakika))


def bildirim_metni(h):
    m = h.get("mesaj")
    soz = (h.get("soz") or "").strip()
    if soz:  # ARYA 5.4.2: kullanıcının "şöyle söyle" dediği söz aynen söylenir
        return soz if soz[-1] in ".!?" else soz + "."
    if m == "Alarm":  # ARYA 5.1: uyandırma alarmı
        t = dt.datetime.fromtimestamp(h["bitis"]) if h.get("bitis") else dt.datetime.now()
        return f"Alarm! Saat {t.hour:02d}.{t.minute:02d}."
    if h.get("tur") == "duz" and m:
        return buyuk_bas(m) + "."
    if m:
        return f"Sana {m} hatırlatıyorum." if _belirtme_hali_mi(m) else f"Hatırlatma: {m}."
    return "Alarm!" if h.get("tur") == "saat" else "Süre doldu!"


AKTIF = ("bekliyor", "ertelendi")
DURUM_ADI = {"bekliyor": "bekliyor", "ertelendi": "ertelendi", "tetiklendi": "zamanı geldi", "tamamlandi": "tamamlandı",
             "iptal": "iptal edildi"}


class Zamanlayicilar:
    """Hatırlatma ve zamanlayıcı deposu (ARYA 5): ARYA'nın veritabanında, durumlarıyla tutulur.

    Durumlar: bekliyor → (zamanı gelince) tetiklendi → tamamlandi | ertelendi (yeniden bekler) ; iptal.
    * Bir kayıt yalnızca bir kez tetiklenir: durum değişikliği veritabanında koşullu güncellemeyle yapılır.
    * Tekrarlayan hatırlatma tetiklenince bir sonraki zamana kurulur (aynı kayıt).
    * Bilgisayar kapalıyken kaçırılanlar açılışta 'kacirilanlar' listesinde bildirilir (bir kez).
    * Uyumluluk: etkin kayıtların kopyası durum.json'a da yazılır (panel, brifing ve raporlar okur)."""

    def __init__(self, bitince, veri_=None):
        """bitince(metin) süre dolunca çağrılır."""
        self._bitince = bitince
        self._kilit = threading.RLock()
        self._v = veri_
        self.son_tetiklenen = None   # {"kimlik", "mesaj", "zaman", "tekrar"} — "hallettim" / "ertele" için
        self.kacirilanlar = []
        try:
            self._tasi_eski_kayitlar()
            self._kacirilanlari_bul()
        except Exception:
            import logging
            logging.getLogger("arya.zaman").exception("Hatırlatma deposu hazırlanamadı")
        self._kaydet()
        threading.Thread(target=self._dongu, daemon=True, name="zaman").start()

    # ---------------- depo ----------------
    @property
    def v(self):
        if self._v is None:
            from .veri import veri
            self._v = veri()
        return self._v

    def _tasi_eski_kayitlar(self):
        """ARYA 4 ve öncesi: hatırlatmalar durum.json'daydı. Bir kez veritabanına taşınır (veri silinmez)."""
        if self.v.meta("hatirlatma_tasima"):
            return
        import uuid
        eski = durum_oku().get("hatirlatmalar") or []
        for h in eski:
            if not h.get("bitis"):
                continue
            kimlik = h.get("kimlik") or uuid.uuid4().hex[:10]
            if self.v.sorgu("SELECT 1 FROM hatirlatmalar WHERE kimlik=?", (kimlik,)):
                continue
            self.v.calistir("INSERT INTO hatirlatmalar (kimlik, tur, mesaj, bitis, durum, olusturma, guncelleme, "
                            "kaynak, ilk_bitis) VALUES (?,?,?,?,?,?,?,?,?)",
                            (kimlik, h.get("tur") or "saat", h.get("mesaj"), h["bitis"], "bekliyor",
                             h.get("eklenme") or time.time(), h.get("guncelleme") or time.time(), "arya4", h["bitis"]))
        self.v.meta_yaz("hatirlatma_tasima", f"{len(eski)} kayıt {time.strftime('%Y-%m-%d %H:%M')}")

    def _kacirilanlari_bul(self):
        simdi = time.time()
        with self._kilit:
            for h in self.v.sorgu("SELECT * FROM hatirlatmalar WHERE durum IN ('bekliyor','ertelendi') AND bitis<=?",
                                  (simdi,)):
                h = self._sozluk(h)
                if h.get("tekrar"):
                    self._sonrakine_kur(h, simdi)
                else:
                    self.v.calistir("UPDATE hatirlatmalar SET durum='tetiklendi', tetiklenme=?, guncelleme=? "
                                    "WHERE id=? AND durum IN ('bekliyor','ertelendi')", (simdi, simdi, h["id"]))
                if h.get("mesaj") and simdi - h["bitis"] < 7 * 86400 and h.get("tur") != "sure":
                    self.kacirilanlar.append(h)

    @staticmethod
    def _sozluk(r):
        h = dict(r)
        if h.get("tekrar"):
            try:
                import json
                h["tekrar"] = json.loads(h["tekrar"])
            except Exception:
                h["tekrar"] = None
        h["eklenme"] = h.get("olusturma")
        return h

    def aktifler(self):
        return [self._sozluk(r) for r in self.v.sorgu(
            "SELECT * FROM hatirlatmalar WHERE durum IN ('bekliyor','ertelendi') ORDER BY bitis")]

    @property
    def _liste(self):  # eski kod uyumluluğu (salt okunur)
        return self.aktifler()

    def listele(self, bas=None, bit=None, durumlar=AKTIF, sinir=50):
        kosul, par = [f"durum IN ({','.join('?' * len(durumlar))})"], list(durumlar)
        if bas is not None:
            kosul.append("bitis>=?")
            par.append(bas)
        if bit is not None:
            kosul.append("bitis<?")
            par.append(bit)
        return [self._sozluk(r) for r in self.v.sorgu(
            f"SELECT * FROM hatirlatmalar WHERE {' AND '.join(kosul)} ORDER BY bitis LIMIT ?", tuple(par) + (sinir,))]

    def _kaydet(self):
        try:
            durum_yaz(hatirlatmalar=[{"kimlik": h["kimlik"], "bitis": h["bitis"], "mesaj": h.get("mesaj"),
                                      "tur": h.get("tur"), "eklenme": h.get("olusturma"), "guncelleme": h.get("guncelleme"),
                                      "tekrar": h.get("tekrar")} for h in self.aktifler()])
        except Exception:
            pass

    def _dongu(self):
        while True:
            time.sleep(1)
            try:
                self.tik(time.time())
            except Exception:
                import logging
                logging.getLogger("arya.zaman").exception("Hatırlatma döngüsü")

    def tik(self, simdi):
        """Süresi dolanları bildirir. Her kayıt yalnızca bir kez tetiklenir. Testler belirli zamanla çağırabilir."""
        dolan = []
        with self._kilit:
            for r in self.v.sorgu("SELECT * FROM hatirlatmalar WHERE durum IN ('bekliyor','ertelendi') AND bitis<=? "
                                  "ORDER BY bitis", (simdi,)):
                h = self._sozluk(r)
                if h.get("tekrar"):
                    if self._sonrakine_kur(h, simdi):
                        dolan.append(h)
                    continue
                with self.v._kilit:
                    c = self.v.db.execute("UPDATE hatirlatmalar SET durum='tetiklendi', tetiklenme=?, guncelleme=? "
                                          "WHERE id=? AND durum IN ('bekliyor','ertelendi')", (simdi, simdi, h["id"]))
                    self.v.db.commit()
                if c.rowcount == 1:
                    dolan.append(h)
            if dolan:
                self._kaydet()
        for h in dolan:
            if h.get("mesaj") and h.get("tur") != "duz":
                self.son_tetiklenen = {"kimlik": h["kimlik"], "mesaj": h.get("mesaj"), "zaman": simdi,
                                       "tekrar": h.get("tekrar")}
            self._bitince(bildirim_metni(h))
        return len(dolan)

    def _sonrakine_kur(self, h, simdi):
        from .zaman_ifade import sonraki_tekrar
        t0 = dt.datetime.fromtimestamp(h.get("ilk_bitis") or h["bitis"])
        sonraki = sonraki_tekrar(h["tekrar"], (t0.hour, t0.minute), dt.datetime.fromtimestamp(simdi) +
                                 dt.timedelta(seconds=1))
        with self.v._kilit:
            c = self.v.db.execute("UPDATE hatirlatmalar SET bitis=?, durum='bekliyor', tetiklenme=?, guncelleme=? "
                                  "WHERE id=? AND bitis=?", (sonraki.timestamp() if sonraki else h["bitis"] + 86400 * 366,
                                                             simdi, simdi, h["id"], h["bitis"]))
            self.v.db.commit()
        return c.rowcount == 1

    def _ekle(self, bitis, mesaj, tur, tekrar=None, kaynak=None, proje_id=None, soz=None):
        import json
        import uuid
        kimlik = uuid.uuid4().hex[:10]
        simdi = time.time()
        with self._kilit:
            self.v.calistir("INSERT INTO hatirlatmalar (kimlik, tur, mesaj, bitis, durum, tekrar, olusturma, guncelleme, "
                            "kaynak, proje_id, ilk_bitis, soz) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (kimlik, tur, mesaj, bitis, "bekliyor", json.dumps(tekrar) if tekrar else None, simdi, simdi,
                             kaynak, proje_id, bitis, soz or None))
            self._kaydet()
        return self.bul(kimlik)

    # ---- Saatli hatırlatma: tekrar denetimi, son kayıt, düzenleme ----
    def ayni_var(self, bitis, mesaj):
        from .turkce import sade
        for h in self.aktifler():
            if h.get("tur") == "saat" and abs(h["bitis"] - bitis) < 60 and sade(h.get("mesaj") or "") == sade(mesaj or ""):
                return h
        return None

    def hatirlatma_ekle(self, zaman, mesaj=None, tekrar=None, kaynak=None, proje_id=None, soz=None):
        """(kayıt, yeni_mi). Aynı saat ve konuda etkin kayıt varsa yenisini eklemez.
        Dönen kayıt veritabanından OKUNMUŞ hâlidir (yazıldığı doğrulanır); yazılamadıysa RuntimeError."""
        bitis = zaman.timestamp()
        h = self.ayni_var(bitis, mesaj)
        if h:
            if soz and (h.get("soz") or "") != soz:  # aynı hatırlatma, yeni söz: sözü güncelle
                h = self.guncelle(h["kimlik"], soz=soz) or h
            return h, False
        kayit = self._ekle(bitis, mesaj, "saat", tekrar=tekrar, kaynak=kaynak, proje_id=proje_id, soz=soz)
        if not kayit or abs(kayit["bitis"] - bitis) > 1 or (kayit.get("mesaj") or "") != (mesaj or ""):
            raise RuntimeError("Hatırlatma veritabanına yazılamadı")
        return kayit, True

    def son_saatli(self):
        r = self.v.sorgu("SELECT * FROM hatirlatmalar WHERE tur='saat' AND durum IN ('bekliyor','ertelendi') "
                         "ORDER BY olusturma DESC LIMIT 1")
        return self._sozluk(r[0]) if r else None

    def bul(self, kimlik):
        r = self.v.sorgu("SELECT * FROM hatirlatmalar WHERE kimlik=?", (kimlik,)) if kimlik else []
        return self._sozluk(r[0]) if r else None

    def guncelle(self, kimlik, bitis=None, mesaj=None, tekrar=None, soz=None):
        """Hatırlatmayı silmeden düzenler (aynı kimlik). Güncel kaydı döndürür (veritabanından okunmuş)."""
        import json
        alan, par = ["guncelleme=?"], [time.time()]
        if bitis is not None:
            alan += ["bitis=?", "ilk_bitis=?", "durum=CASE WHEN durum IN ('tetiklendi') THEN 'bekliyor' ELSE durum END"]
            par += [bitis, bitis]
        if mesaj is not None:
            alan.append("mesaj=?")
            par.append(mesaj)
        if soz is not None:
            alan.append("soz=?")
            par.append(soz or None)
        if tekrar is not None:
            alan.append("tekrar=?")
            par.append(json.dumps(tekrar) if tekrar else None)
        with self._kilit:
            self.v.calistir(f"UPDATE hatirlatmalar SET {', '.join(alan)} WHERE kimlik=? AND durum NOT IN "
                            f"('tamamlandi','iptal')", tuple(par) + (kimlik,))
            self._kaydet()
        return self.bul(kimlik)

    def durum_degistir(self, kimlik, durum):
        simdi = time.time()
        ek = ", tamamlanma=?" if durum == "tamamlandi" else ""
        par = (durum, simdi) + ((simdi,) if ek else ()) + (kimlik,)
        with self._kilit:
            self.v.calistir(f"UPDATE hatirlatmalar SET durum=?, guncelleme=?{ek} WHERE kimlik=?", par)
            self._kaydet()
        return self.bul(kimlik)

    def tamamla(self, kimlik):
        h = self.bul(kimlik)
        if h and h.get("tekrar"):  # tekrarlayan: bu seferlik tamam; sonraki zaman kurulu kalır
            return h
        return self.durum_degistir(kimlik, "tamamlandi")

    def iptal_et(self, kimlik):
        return self.durum_degistir(kimlik, "iptal")

    def ertele(self, kimlik, yeni_zaman):
        """Ertele: tekrarlamayan kayıt aynı kimlikle yeni zamana kurulur ('ertelendi'). Tekrarlayan kaydın düzeni
        bozulmaz; bu seferlik ayrı bir hatırlatma açılır."""
        h = self.bul(kimlik)
        if not h:
            return None
        if h.get("tekrar"):
            k = self._ekle(yeni_zaman.timestamp(), h.get("mesaj"), "saat", kaynak="erteleme", proje_id=h.get("proje_id"))
            self.v.calistir("UPDATE hatirlatmalar SET durum='ertelendi', ertele_sayisi=1 WHERE kimlik=?", (k["kimlik"],))
            return self.bul(k["kimlik"])
        with self._kilit:
            self.v.calistir("UPDATE hatirlatmalar SET bitis=?, durum='ertelendi', ertele_sayisi=COALESCE(ertele_sayisi,0)+1, "
                            "guncelleme=? WHERE kimlik=? AND durum NOT IN ('iptal')",
                            (yeni_zaman.timestamp(), time.time(), kimlik))
            self._kaydet()
        return self.bul(kimlik)

    def test_temizle(self):
        with self._kilit:
            self.v.calistir("DELETE FROM hatirlatmalar")
            self.son_tetiklenen = None
            self._kaydet()

    def kur(self, saniye, mesaj=None, duz=False):
        """duz=True: mesaj olduğu gibi söylenir (rutinler için)."""
        self._ekle(time.time() + saniye, mesaj, "duz" if duz else "sure")
        if mesaj and not duz:
            return f"Tamam, {sure_soyle(saniye)} sonra hatırlatacağım."
        return f"{buyuk_bas(sure_soyle(saniye))} için zamanlayıcı kuruldu."

    def saate_kur(self, zaman, mesaj=None):
        self._ekle(zaman.timestamp(), mesaj, "saat")
        ne_zaman = zaman_soyle(zaman)
        if mesaj:
            return (f"Tamam, {ne_zaman} {mesaj} hatırlatacağım." if _belirtme_hali_mi(mesaj)
                    else f"Tamam, {ne_zaman} hatırlatacağım: {mesaj}.")
        return f"Tamam, {ne_zaman} alarm kuruldu."

    def iptal(self):
        """Yalnız ZAMANLAYICILARI (süreli) iptal eder. Saatli hatırlatmalar onaysız toplu silinmez (ARYA 5)."""
        aktif = [h for h in self.aktifler() if h.get("tur") in ("sure", "duz")]
        for h in aktif:
            self.durum_degistir(h["kimlik"], "iptal")
        if not aktif:
            n = len([h for h in self.aktifler() if h.get("tur") == "saat"])
            return ("Kurulu bir zamanlayıcı yok." + (f" {n} saatli hatırlatman duruyor; tek tek iptal etmek için "
                                                     "'son hatırlatmayı sil' diyebilirsin." if n else ""))
        return "Zamanlayıcıyı iptal ettim." if len(aktif) == 1 else f"{len(aktif)} zamanlayıcıyı iptal ettim."

    def iptal_son(self):
        aktif = self.aktifler()
        if not aktif:
            return "Kurulu bir hatırlatma yok."
        son = max(aktif, key=lambda h: h.get("olusturma") or 0)
        self.durum_degistir(son["kimlik"], "iptal")
        if son.get("tur") == "saat":
            ne = zaman_soyle(dt.datetime.fromtimestamp(son["bitis"]))
        else:
            ne = f"{sure_soyle(max(0, son['bitis'] - time.time()))} sonraki"
        return f"İptal ettim: {ne} {son.get('mesaj') or 'hatırlatma'}." if son.get("mesaj") else f"İptal ettim: {ne} hatırlatma."

    def kalan(self):
        liste = self.aktifler()
        if not liste:
            return "Kurulu bir hatırlatma ya da zamanlayıcı yok."
        simdi = time.time()
        parca = []
        for h in liste[:3]:
            if h.get("tur") == "saat":
                ne = zaman_soyle(dt.datetime.fromtimestamp(h["bitis"]))
            else:
                ne = f"{sure_soyle(max(0, h['bitis'] - simdi))} sonra"
            parca.append(f"{ne} {h['mesaj']}" if h.get("mesaj") else ne)
        bas = "Bir hatırlatman var: " if len(liste) == 1 else f"{len(liste)} hatırlatman var: "
        return bas + "; ".join(parca) + "."


_bildirim_metni_tr = bildirim_metni


def bildirim_metni(h):  # noqa: F811 — İngilizce modda hatırlatma/alarm cümlesi İngilizce söylenir
    metin = _bildirim_metni_tr(h)
    try:
        from .dil import ingilizce
        if ingilizce():
            from .ingilizce import yanit_cevir
            return yanit_cevir(metin)
    except Exception:  # noqa: BLE001
        pass
    return metin
