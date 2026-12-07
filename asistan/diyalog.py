"""ARYA 5 — diyalog yöneticisi: bekleyen işlem, eksik bilgi tamamlama, düzeltme, kısa süreli bağlam.

İşlem hattı:  metin → temizle/normalleştir → (1) bekleyen işleme cevap mı? → (2) az önce tetiklenen hatırlatma için
"hallettim"/"ertele" mi? → (3) az önceki işlemin düzeltmesi mi? → (4) hatırlatma ailesi (oluştur/sorgula/olumsuz/sil)
→ (5) bağlam göndermesi ("onu aç", "öbürünü", "bu dosyada ne eksik") → yoksa None (eski komut motoru çalışır).

Kısa süreli bağlam yalnızca bellektedir (kalıcı kişisel hafızaya yazılmaz). Sesli ve yazılı kanallar aynı diyalog
durumunu paylaşır; ancak silme gibi onay gerektiren işlemlerin onayı yalnız başlatıldığı kanaldan kabul edilir
(eski güvenlik kuralı korunur).
"""
import datetime as dt
import logging
import re
import time

from .anlama import (aile_mi, cozumle_cok, duzeltme_coz, duzeltme_gibi_mi, gonderme_coz, hatirlatma_coz,
                     konu_belirsiz_mi, soz_duzenleme_mi, temizle, vazgec_mi, zamir_mi, TAMAM_SOZ, UYANDIRMA, DOLGU)
from .zaman import konu_bicimi
from .zaman_ifade import DILIM_ADI, cozumle, norm, sozcukler, tekrar_metni, zaman_metni

log = logging.getLogger("arya.diyalog")

CEVAP_DOLGU = {"saat", "olsun", "yok", "hayir", "tamam", "evet", "o", "zaman", "de", "da", "ama", "bence", "olur", "bari",
               "en", "iyisi", "gunu", "gun", "icin", "diyelim", "koy", "kur", "yap", "ayarla", "hatirlat", "hatirlatsana"}
BEKLEME_SN = 180          # bekleyen işlem bu süre içinde cevaplanmazsa düşer
DUZELTME_SN = 600         # "yok, 11 olsun" bu süre içinde son işleme uygulanır
BAGLAM_SN = 900           # "onu aç" gibi göndermeler için bağlamın tazelik sınırı
TETIK_SN = 7200           # "hallettim" / "ertele" tetiklenen hatırlatmaya bu süre içinde bağlanır

SORU_KONU = ["Tabii, neyi hatırlatayım?", "Olur. Neyi hatırlatayım?", "Tabii. Ne için hatırlatma kuralım?"]
SORU_SAAT = ["Saat kaçta hatırlatayım?", "Ne zaman hatırlatayım?"]


def _yanit(metin, **kw):
    from .yonetici import Yanit
    kw.setdefault("kategori", "hatirlatma")
    return Yanit(metin, **kw)


_BIRLER_EK = {0: "da", 1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de", 9: "da"}
_ONLAR_EK = {1: "da", 2: "de", 3: "da", 4: "ta", 5: "de"}


def norm_metin(metin):
    return " ".join(norm(w) for w in sozcukler(metin or "") if norm(w) not in (",", "."))


def _ek(n):
    if n % 10:
        return _BIRLER_EK[n % 10]
    return _ONLAR_EK.get((n // 10) % 10, "da") if n else "da"


def saat_ekli(t):
    """'10'da', '15.30'da', '9'da', '14'te', '17'de'."""
    if t.minute == 0:
        return f"{t.hour}'{_ek(t.hour)}"
    return f"{t.hour}.{t.minute:02d}'{_ek(t.minute)}"


def gun_metni(t, simdi=None):
    simdi = simdi or dt.datetime.now()
    s = zaman_metni(t, simdi, saat_ile=False)
    return s


def belirtme_hali_mi(konu):
    """Son sözcük belirtme hâlinde mi ('aramayı', 'raporu', 'toplantısını', "Bey'i")? İyelik ('projesi') değil."""
    son = (konu or "").split()[-1:] or [""]
    s = son[0].lower().replace("’", "'")
    if len(s) <= 2 or s[-1] not in "ıiuü":
        return False
    if "'" in s[-3:]:
        return True
    if s[-2] == "s" and s[-3:-2] in tuple("aeıioöuü"):  # 'projesi', 'kasası' — iyelik eki
        return False
    return s[-2] in "ynş" or s[-2] not in "aeıioöuü"


def hatirlatma_cumlesi(t, konu, tekrar=None, uyar=False, simdi=None):
    """Kaydedilen hatırlatmanın doğal teyidi (kayıttan okunmuş zaman ve konu ile)."""
    zaman = f"saat {saat_ekli(t)}"
    yalin = f"saat {t.hour}" + (f".{t.minute:02d}" if t.minute else "")
    if tekrar:
        gun = tekrar_metni(tekrar)
        son = f" İlki {gun_metni(t, simdi)}."
    else:
        gun = gun_metni(t, simdi)
        son = ""
    if not konu:
        return f"Kaydettim: {gun} {zaman} seni uyaracağım.{son}"
    if belirtme_hali_mi(konu):
        return f"Kaydettim: {gun} {zaman} {konu} hatırlatacağım.{son}"
    return f"Kaydettim: {gun} {yalin} için hatırlatma kurdum: {konu}.{son}"


def _sec(liste, i=0):
    return liste[i % len(liste)]


def _buyuk(s):
    if not s:
        return s
    ilk = {"i": "İ", "ı": "I"}.get(s[0], s[0].upper())  # Türkçe büyük harf
    return ilk + s[1:]


class Diyalog:
    def __init__(self, yonetici):
        self.y = yonetici
        self.bekleyen = None       # eksik bilgi bekleyen işlem (yalnız bellekte)
        self.son = None            # son yapılan işlem: {"tur", "kimlik", "zaman", "konu"}
        self._soru_sayaci = 0
        self.baglam_zamani = {}    # isler.baglam anahtarlarının son değişme zamanı
        self._baglam_onceki = {}
        self.son_izler = []        # tanılama için son kararlar (yalnız bellekte)

    def sifirla(self):
        self.bekleyen = None
        self.son = None
        self.baglam_zamani.clear()
        self._baglam_onceki.clear()

    # ---------------------------------------------------------------- bağlam tazeliği
    def baglami_izle(self):
        """isler.baglam'daki değişiklikleri zaman damgasıyla izler (her komuttan sonra çağrılır)."""
        b = getattr(getattr(self.y, "isler", None), "baglam", None) or {}
        for k in ("dosya", "proje_id", "arama", "kayit", "gorev"):
            v = b.get(k)
            anahtar = id(v) if isinstance(v, list) else v
            if v and self._baglam_onceki.get(k) != anahtar:
                self.baglam_zamani[k] = time.time()
            self._baglam_onceki[k] = anahtar

    def _taze(self, k, sinir=BAGLAM_SN):
        return time.time() - self.baglam_zamani.get(k, 0) <= sinir

    def _mesai(self):
        m = (self.y.ayar or {}).get("mesai_bitis")
        if isinstance(m, (list, tuple)) and len(m) == 2:
            return tuple(m)
        return None

    def _iz(self, karar, **ek):
        self.son_izler.append(dict(zaman=time.strftime("%H:%M:%S"), karar=karar, **ek))

    # ---------------------------------------------------------------- ana giriş
    def isle(self, metin, kanal="ses"):
        del self.son_izler[:-20]  # yalnız son izler (bellekte, içerik yok)
        self.iz_sayisi = len(self.son_izler)
        m = temizle(metin)
        if not m:
            return None
        self._son_metin = m
        self.son_karar = None
        if self.bekleyen and time.time() - self.bekleyen["zaman"] > BEKLEME_SN:
            self.bekleyen = None
        # 1) Bekleyen işlem
        if self.bekleyen:
            if vazgec_mi(m):
                b, self.bekleyen = self.bekleyen, None
                self._iz("bekleyen_vazgec")
                return _yanit("Tamam, vazgeçtim. Hatırlatma kurmadım.")
            r = self._bekleyene_cevap(m, kanal)
            if r is not None:
                return r
        # 2) Az önce tetiklenen hatırlatma: "hallettim", "yarım saat ertele"
        r = self._tetiklenen(m)
        if r is not None:
            return r
        # 3) Az önceki işlemin düzeltmesi / geri alınması
        if self.son and self.son.get("tur") == "hatirlatma":
            gecen = time.time() - self.son["zaman"]
            if vazgec_mi(m) and gecen <= 180:
                return self._son_iptal()
            if gecen <= DUZELTME_SN and duzeltme_gibi_mi(m) and not self._yeni_hatirlatma_gibi(m):
                r = self._son_duzelt(m)
                if r is not None:
                    return r
        # 3b) ARYA 5.4.2: "Ama bunu şöyle söyle: …" — son hatırlatmanın zamanı gelince söyleyeceği söz
        r = self._soz_duzenle(m)
        if r is not None:
            return r
        # 4) Hatırlatma ailesi
        isler = cozumle_cok(m, mesai_bitis=self._mesai())
        if not isler and self._ogrenilmis_mi(m):
            r = hatirlatma_coz(m, mesai_bitis=self._mesai(), kesin_aile=True)
            isler = [r] if r else []
        if isler:
            return self._hatirlatma_isleri(isler, kanal, m)
        # 5) Bağlam göndermeleri
        g = gonderme_coz(m)
        if g:
            r = self._gonderme(g, m)
            if r is not None:
                return r
        return None

    def _yeni_hatirlatma_gibi(self, m):
        T = [norm(s) for s in sozcukler(m)]
        return any(t.startswith("hatirlat") for t in T) and len(T) > 4 and not T[0] in ("yok", "hayir")

    # ---------------------------------------------------------------- hatırlatma işleri
    def _hatirlatma_isleri(self, isler, kanal, metin):
        cevaplar = []
        for r in isler:
            islem = r["islem"]
            if islem == "sorgu":
                cevaplar.append(self._sorgu(r["zaman"]))
            elif islem == "olumsuz":
                self.bekleyen = None
                cevaplar.append(self._olumsuz(r["zaman"]))
            elif islem == "iptal":
                return self._iptal_iste(r, metin)
            elif islem == "ertele":
                y = self._ertele(r["zaman"], hedef=None)
                if y is not None:
                    return y
                cevaplar.append("Ertelenecek bir hatırlatma göremedim. Hangi hatırlatmayı erteleyeyim?")
            elif islem == "duzelt":
                y = self._son_duzelt(r["metin"], son_kayit=True)
                cevaplar.append(y.metin if y else "Düzeltilecek bir hatırlatma bulamadım.")
            else:  # olustur
                if self.bekleyen:
                    # ikinci bir eksik iş: sıraya koy, önce birincisi tamamlansın
                    kuyruk = self.bekleyen.setdefault("kuyruk", [])
                    kuyruk.append(r)
                    continue
                cevaplar.append(self._olustur_ya_da_sor(r, kanal))
        metin_ = " ".join(c for c in cevaplar if c).strip()
        if not metin_:
            return None
        return _yanit(metin_, takip=bool(self.bekleyen) or "?" in metin_)

    def _konu_hazirla(self, r):
        konu = (r.get("konu") or "").strip()
        proje_id = None
        if konu and zamir_mi(konu) or (not konu and re.search(r"\b(bunu|şunu|sunu|onu|bununla|onunla)\b",
                                                                 r.get("metin") or "", re.I)):
            bk = self._baglam_konusu()
            if bk:
                konu, proje_id = bk
            else:
                konu = ""
        if konu and re.search(r"(?i)^(bununla|onunla|bunun|onun)\s+ilgili\b", konu):
            bk = self._baglam_konusu()
            konu, proje_id = bk if bk else ("", None)
        return konu, proje_id

    def _baglam_konusu(self):
        """'bunu/bununla ilgili' için konu: taze proje ya da dosya bağlamı."""
        b = self.y.isler.baglam
        adaylar = []
        if b.get("proje_id") and self._taze("proje_id"):
            p = self.y.v.getir("projeler", b["proje_id"])
            if p:
                adaylar.append((self.baglam_zamani.get("proje_id", 0), (f"{p['ad']} projesi", p["id"])))
        if b.get("dosya") and self._taze("dosya"):
            from pathlib import Path
            adaylar.append((self.baglam_zamani.get("dosya", 0), (f"{Path(b['dosya']).stem} dosyası", b.get("proje_id"))))
        if self.son and self.son.get("konu") and time.time() - self.son["zaman"] <= BAGLAM_SN:
            adaylar.append((self.son["zaman"], (self.son["konu"], self.son.get("proje_id"))))
        if not adaylar:
            return None
        return max(adaylar, key=lambda a: a[0])[1]

    def _olustur_ya_da_sor(self, r, kanal):
        zs = r["zaman"]
        konu, proje_id = self._konu_hazirla(r)
        belirsiz_kisi = bool(re.search(r"(?i)\b(birini|birine|birisini|birisine|bir yere)\b", konu or ""))
        b = {"tur": "hatirlatma", "konu": konu if konu and not konu_belirsiz_mi(konu) and not belirsiz_kisi else "",
             "tarih": zs.tarih, "saat": zs.saat if zs.saat_acik else None, "dilim": zs.dilim, "tekrar": zs.tekrar,
             "goreli_sn": zs.goreli_sn, "zaman": time.time(), "kanal": kanal, "uyar": r.get("uyar"),
             "proje_id": proje_id, "mesai": zs.mesai_bitimi, "ipucu": konu if belirsiz_kisi else "",
             "soz": r.get("soz")}
        # Konu gerekmeyen tek durum: "yarım saat sonra beni uyar" / "saat 3'te alarm"
        konu_gerekli = not (r.get("uyar") and (zs.goreli_sn or zs.saat))
        if zs.hatalar:
            self.bekleyen = dict(b, bekledigi="saat", saat=None,
                                 haftaya=any(k == "gun_belirsiz" for k, _ in zs.hatalar))  # "gelecek hafta" → sonra söylenen gün o haftada
            return self._hata_sorusu(zs, b["konu"])
        if konu_gerekli and not b["konu"]:
            self.bekleyen = dict(b, bekledigi="konu")
            if belirsiz_kisi:
                if re.search(r"(?i)\bara", konu or ""):
                    return "Kimi arayacaksın? Saatini de söylersen hemen kurarım."
                return "Kimi ya da neyi hatırlatayım? Saatini de söylersen hemen kurarım."
            if b["tarih"]:
                return f"Tabii, {zaman_metni(dt.datetime.combine(b['tarih'], dt.time(9)), saat_ile=False)} için neyi hatırlatayım?"
            self._soru_sayaci += 1
            return _sec(SORU_KONU, self._soru_sayaci)
        if zs.zaman:
            return self._kaydet(b["konu"], zs.zaman, zs.tekrar, kanal, proje_id, goreli_sn=zs.goreli_sn,
                                uyar=bool(r.get("uyar")), soz=b.get("soz"))
        # Zaman eksik
        self.bekleyen = dict(b, bekledigi="mesai_bitis" if zs.eksik == "mesai_bitis" else "saat")
        k = konu_bicimi(b["konu"]) if b["konu"] else ""
        if zs.eksik == "mesai_bitis":
            return "Mesain kaçta bitiyor? Bir kez söylersen bundan sonra hep onu kullanırım."
        if (zs.eksik or "").startswith("sure_"):  # ARYA 5.2: "saat sonra" dendi ama sayı yok
            return f"Kaç {zs.eksik[5:]} sonra hatırlatayım?"
        ne = f"{b['konu']} " if b["konu"] and belirtme_hali_mi(b["konu"]) and len(b["konu"].split()) <= 5 else ""
        if zs.dilim and not zs.saat:
            if ne:
                return f"{_buyuk(ne)}{DILIM_ADI.get(zs.dilim, zs.dilim)} saat kaçta hatırlatayım?"
            return f"{_buyuk(DILIM_ADI.get(zs.dilim, zs.dilim))} saat kaçta hatırlatayım?"
        if zs.tarih or zs.gun_adi is not None:
            return f"{_buyuk(ne)}saat kaçta hatırlatayım?" if ne else "Saat kaçta hatırlatayım?"
        return f"{_buyuk(ne)}ne zaman hatırlatayım?" if ne else "Ne zaman hatırlatayım?"

    def _hata_sorusu(self, zs, konu):
        kod, aciklama = zs.hatalar[0]
        if kod == "dilim_celiskisi":
            return f"{_buyuk(aciklama)}. Saati tam olarak söyler misin?"
        if kod == "gun_uyusmazligi":
            return f"{_buyuk(aciklama)}. Hangisi doğru, tarihi mi günü mü?"
        if kod == "gecmis_tarih":
            return (f"{_buyuk(aciklama.replace(' geçti', ''))} geçmişte kalıyor, hatırlatma kurmadım. Gelecek yıl mı "
                    "demek istedin, yoksa başka bir gün mü?")
        if kod == "gecmis_saat":
            return (f"{_buyuk(aciklama.replace(' geçti', ''))} geçmişte kalıyor, hatırlatma kurmadım. Yarın mı olsun, "
                    "yoksa başka bir saat mi?")
        if kod == "gun_belirsiz":
            return "Haftanın hangi günü olsun?"
        return f"{_buyuk(aciklama)}. Tekrar söyler misin?"

    def _kaydet(self, konu, zaman, tekrar, kanal, proje_id=None, goreli_sn=None, uyar=False, soz=None):
        if zaman <= dt.datetime.now():
            self.bekleyen = {"tur": "hatirlatma", "konu": konu, "tarih": None, "saat": None, "dilim": None,
                             "tekrar": tekrar, "goreli_sn": None, "zaman": time.time(), "kanal": kanal,
                             "bekledigi": "saat", "proje_id": proje_id}
            return f"{zaman_metni(zaman)} geçmişte kalıyor. Başka bir saat söyler misin?"
        duzeltilen = self._yanlis_duzeltmesi(konu, tekrar)
        if duzeltilen:
            # ARYA 5.3: "Yanlış not aldın. Yarın 11'de kargonun geleceğini hatırlat." → az önceki aynı konulu
            # hatırlatma düzeltilir; ikinci bir hatırlatma eklenmez
            try:
                dogru = self.y.zaman.guncelle(duzeltilen, bitis=zaman.timestamp())
            except Exception:
                log.exception("Hatırlatma düzeltilemedi")
                dogru = None
            if dogru and abs(dogru["bitis"] - zaman.timestamp()) <= 1:
                self.son["zaman"] = time.time()
                self._iz("hatirlatma_duzeltildi", kimlik=duzeltilen)
                t = dt.datetime.fromtimestamp(dogru["bitis"])
                return f"Düzelttim: artık {gun_metni(t)} saat {t.hour:02d}.{t.minute:02d}; eski saati iptal ettim."
        try:
            kayit, yeni = self.y.zaman.hatirlatma_ekle(zaman, konu or None, tekrar=tekrar, kaynak=kanal, proje_id=proje_id,
                                                       soz=soz or None)
        except Exception:
            log.exception("Hatırlatma kaydedilemedi")
            return "Hatırlatmayı kaydedemedim; bir sorun oldu. Ayrıntıyı kayıt dosyasına yazdım, tekrar dener misin?"
        # Gerçek kayıt doğrulaması: veritabanından okunan kayıt söylenenle aynı mı?
        dogru = self.y.zaman.bul(kayit["kimlik"])
        if not dogru or abs(dogru["bitis"] - zaman.timestamp()) > 1:
            return "Hatırlatmayı yazdım ama geri okuyamadım; kurulduğundan emin değilim. Panelden kontrol eder misin?"
        self.son = {"tur": "hatirlatma", "kimlik": kayit["kimlik"], "zaman": time.time(), "konu": konu,
                    "proje_id": proje_id}
        soz_ek = f' Zamanı gelince şöyle diyeceğim: "{dogru["soz"]}"' if dogru.get("soz") else ""
        self.y.son_hatirlatma = kayit["kimlik"]
        self._iz("hatirlatma_kaydedildi", kimlik=kayit["kimlik"])
        from .zaman import teyit_metni
        if not yeni:
            if (dogru.get("mesaj") or "") == "Alarm":
                t = dt.datetime.fromtimestamp(dogru["bitis"])
                return f"{_buyuk(gun_metni(t))} saat {t.hour:02d}.{t.minute:02d} için alarmın zaten kurulu."
            return "Bu hatırlatma zaten kayıtlı: " + teyit_metni(dogru, "oluşturmuştun") + soz_ek
        uyari = self._akilli_uyari(dogru)
        return self._teyit(dogru, goreli_sn, uyar) + soz_ek + (" " + uyari if uyari else "")

    def _soz_duzenle(self, m):
        """ARYA 5.4.2: zaman içermeyen 'Ama bunu şöyle söyle: X' / 'Bunu X diye hatırlat' / 'Hatırlatırken X de':
        az önce kurulan (10 dk) ya da 'son hatırlatma' denen hatırlatmanın sözü güncellenir."""
        soz = soz_duzenleme_mi(m)
        if not soz:
            return None
        hedef = None
        if self.son and self.son.get("tur") == "hatirlatma" and time.time() - self.son["zaman"] <= DUZELTME_SN:
            hedef = self.son.get("kimlik")
        elif re.search(r"(?i)\bson\s+hat[ıi]rlatma", m):
            h = self.y.zaman.son_saatli()
            hedef = h["kimlik"] if h else None
        if not hedef:
            return None
        try:
            h = self.y.zaman.guncelle(hedef, soz=soz)
        except Exception:
            log.exception("Hatırlatma sözü güncellenemedi")
            return _yanit("Hatırlatmanın sözünü kaydedemedim; bir sorun oldu.")
        if not h or (h.get("soz") or "") != soz:
            return _yanit("Bu hatırlatmayı bulamadım ya da artık etkin değil; sözü kaydetmedim.")
        self.son["zaman"] = time.time()
        self._iz("hatirlatma_soz", kimlik=hedef)
        t = dt.datetime.fromtimestamp(h["bitis"])
        return _yanit(f'Tamam, {gun_metni(t)} saat {t.hour:02d}.{t.minute:02d} hatırlatmasında şöyle diyeceğim: "{soz}"')

    def _yanlis_duzeltmesi(self, konu, tekrar):
        """Cümlede 'yanlış/yanlışlıkla' geçiyor ve 5 dk içinde kurulan son hatırlatmanın konusu aynıysa onun kimliği."""
        m = norm_metin(getattr(self, "_son_metin", "") or "")
        if tekrar or not re.search(r"\byanlis", m):
            return None
        son = self.son or {}
        if son.get("tur") != "hatirlatma" or time.time() - son.get("zaman", 0) > 300:
            return None
        a = {w[:5] for w in norm_metin(konu or "").split() if len(w) >= 4}
        b = {w[:5] for w in norm_metin(son.get("konu") or "").split() if len(w) >= 4}
        if a and b and len(a & b) >= max(1, min(len(a), len(b)) // 2):
            return son.get("kimlik")
        return None

    def _akilli_uyari(self, h):
        """Kayıttan sonra kısa, işe yarar uyarı: aynı saatlerde başka hatırlatma, sessiz saat. Yoksa boş."""
        notlar = []
        try:
            yakin = [x for x in self.y.zaman.aktifler() if x["kimlik"] != h["kimlik"] and x.get("tur") == "saat"
                     and abs(x["bitis"] - h["bitis"]) <= 15 * 60]
            if yakin:
                k = yakin[0].get("mesaj") or "başka bir hatırlatma"
                t = dt.datetime.fromtimestamp(yakin[0]["bitis"])
                notlar.append(f"Bu arada saat {t.hour:02d}.{t.minute:02d} için de hatırlatman var: {k}.")
            t = dt.datetime.fromtimestamp(h["bitis"])
            if not h.get("tekrar") and h.get("tur") == "saat" and (h.get("mesaj") or "") != "Alarm" and \
                    self.y.modlar.sessiz_saatte(t):
                notlar.append("Bu saat sessiz saatlerine denk geliyor; kendi kurduğun hatırlatma olduğu için yine söyleyeceğim.")
        except Exception:
            log.debug("Akıllı uyarı hesaplanamadı", exc_info=True)
        return " ".join(notlar)

    def _teyit(self, dogru, goreli_sn, uyar):
        from .zaman import sure_soyle, teyit_metni
        if (dogru.get("mesaj") or "") == "Alarm":  # ARYA 5.1: "Sabah 7'ye alarm kur"
            t = dt.datetime.fromtimestamp(dogru["bitis"])
            if dogru.get("tekrar"):
                return f"Tamam, {tekrar_metni(dogru['tekrar'])} saat {t.hour:02d}.{t.minute:02d} için alarm kurdum."
            if goreli_sn:
                return f"Tamam, {sure_soyle(goreli_sn)} sonrasına alarm kurdum."
            return f"Tamam, {gun_metni(t)} saat {t.hour:02d}.{t.minute:02d} için alarm kurdum."
        if dogru.get("tekrar"):
            t = dt.datetime.fromtimestamp(dogru["bitis"])
            k = konu_bicimi(dogru.get("mesaj")) if dogru.get("mesaj") else ""
            return (f"{_buyuk(tekrar_metni(dogru['tekrar']))} saat {t.hour:02d}.{t.minute:02d} için "
                    f"{k + ' hatırlatmasını' if k else 'hatırlatmayı'} oluşturdum. İlki {gun_metni(t)}.")
        if goreli_sn:
            m = dogru.get("mesaj")
            ne = f"{m} " if m and belirtme_hali_mi(m) else ""
            return (f"Tamam, {sure_soyle(goreli_sn)} sonra {ne}hatırlatacağım." if m or not uyar
                    else f"Tamam, {sure_soyle(goreli_sn)} sonra seni uyaracağım.")
        return teyit_metni(dogru)

    # ---------------------------------------------------------------- bekleyen işleme cevap
    def _bekleyene_cevap(self, m, kanal):
        b = self.bekleyen
        bekledigi = b.get("bekledigi")
        T = [norm(s) for s in sozcukler(m) if norm(s) not in (",", ".")]
        S = " ".join(T)
        # Başka bir komut mu? (cevap gibi durmuyorsa ve eski motor tanıyorsa bekleyen işlem bırakılır)
        if self._baska_komut(m, b):
            self.bekleyen = None
            self._iz("bekleyen_birakildi")
            return None
        if b.get("tur") == "ertele":
            zs = self.ertele_zamani(m, self._mesai())
            if not (zs.goreli_sn or zs.zaman or zs.tarih):
                b["soru"] = b.get("soru", 0) + 1
                if b["soru"] >= 2:
                    self.bekleyen = None
                    return _yanit("Süreyi anlayamadım; hatırlatmayı ertelemedim. 'Yarım saat ertele' diyebilirsin.")
                return _yanit("Ne kadar erteleyeyim? Örneğin 'yarım saat' ya da 'yarın sabah 9'.", takip=True)
            self.bekleyen = None
            h = self.y.zaman.bul(b["kimlik"]) or {}
            return self._ertele(zs, hedef={"kimlik": b["kimlik"], "mesaj": h.get("mesaj")})
        if bekledigi == "mesai_bitis":
            d = duzeltme_coz(m)
            saat = d and (d.get("saat") or (d["zaman"].saat if d["zaman"].saat_acik else None))
            if not saat:
                return _yanit("Mesai bitişini saat olarak söyler misin? Örneğin 'altıda' ya da '18.00'.", takip=True)
            sa, dk = saat
            sa = sa + 12 if 1 <= sa <= 9 else sa
            try:
                from .yollar import ayarlari_kaydet
                self.y.ayar["mesai_bitis"] = [sa, dk]
                ayarlari_kaydet(self.y.ayar)
            except Exception:
                log.warning("Mesai bitişi ayarlara yazılamadı")
            from .zaman_ifade import sonraki_tekrar
            tarih = b.get("tarih")
            if b.get("tekrar"):
                zaman = sonraki_tekrar(b["tekrar"], (sa, dk), dt.datetime.now())
            else:
                zaman = dt.datetime.combine(tarih or dt.date.today(), dt.time(sa, dk))
            self.bekleyen = None
            return _yanit(f"Mesai bitişini {sa:02d}.{dk:02d} olarak not ettim. " +
                          self._kaydet(b.get("konu"), zaman, b.get("tekrar"), kanal, b.get("proje_id"),
                                       soz=b.get("soz")), takip=True)
        if bekledigi == "konu":
            r = hatirlatma_coz(m, mesai_bitis=self._mesai(), tarih_varsayilan=b.get("tarih"), kesin_aile=True)
            konu = (r or {}).get("konu", "").strip()
            if konu and zamir_mi(konu):
                bk = self._baglam_konusu()
                konu = bk[0] if bk else ""
            if not konu or konu_belirsiz_mi(konu):
                if r and not r["zaman"].bos_mu():
                    self._birlestir(b, r["zaman"])
                b["soru"] = b.get("soru", 0) + 1
                if b["soru"] >= 3:
                    self.bekleyen = None
                    return _yanit("Neyi hatırlatacağımı anlayamadım; hatırlatma kurmadım. Tek cümleyle de "
                                  "söyleyebilirsin: 'Yarın saat 10'da Mehmet Bey'i aramayı hatırlat.'")
                return _yanit("Neyi hatırlatayım? Örneğin 'Mehmet Bey'i aramayı'.", takip=True)
            b["konu"] = konu
            if r:
                self._birlestir(b, r["zaman"])
            return self._tamamla_ya_da_sor(kanal)
        # saat / tarih bekleniyor
        on_ek = f"{DILIM_ADI.get(b['dilim'], '')} " if b.get("dilim") and not re.search(
            r"\b(sabah|ogle|ogleden|aksam|gece|ikindi)\w*", S) else ""
        zs = cozumle(on_ek + m, mesai_bitis=self._mesai(), tarih_varsayilan=b.get("tarih"))
        if zs.bos_mu() and not zs.hatalar:
            # yalın sayı: "10", "10 olsun"
            d = duzeltme_coz(m, varsayilan_tarih=b.get("tarih"))
            if d and d.get("saat"):
                zs = cozumle(f"{on_ek}saat {d['saat'][0]}.{d['saat'][1]:02d}", mesai_bitis=self._mesai(),
                             tarih_varsayilan=b.get("tarih"))
        if b.get("tekrar") or b.get("tarih"):
            # Tarihi/tekrarı zaten belli bir işe verilen saat cevabı: "bugün geçti" uyarısı geçersiz (o gün ya da sonraki tekrar)
            zs.hatalar = [h for h in zs.hatalar if h[0] != "gecmis_saat" or zs.tarih_turu]
        if (zs.eksik or "").startswith("sure_"):  # ARYA 5.2: "Saat sonra." (sayı duyulmadı) → komut sayılmaz, sorulur
            b["soru"] = b.get("soru", 0) + 1
            return _yanit(f"Kaç {zs.eksik[5:]} sonra hatırlatayım?", takip=True)
        if zs.bos_mu() and not zs.hatalar:
            if re.search(r"\b(farketmez|fark etmez|sen sec|sen karar ver|onemli degil|nasil istersen)\b", S):
                return _yanit("Saat uydurmak istemiyorum; sabah 9.00 olsun mu, yoksa başka bir saat mi?", takip=True)
            # Cevap konu içeriyorsa (ör. düzeltme): konu güncellenir
            r = hatirlatma_coz(m, kesin_aile=True)
            if r and r.get("konu") and not konu_belirsiz_mi(r["konu"]) and len(r["konu"].split()) >= 2 and \
                    duzeltme_gibi_mi(m):
                b["konu"] = r["konu"]
                return self._tamamla_ya_da_sor(kanal)
            b["soru"] = b.get("soru", 0) + 1
            if b["soru"] >= 3:
                self.bekleyen = None
                return _yanit("Saati anlayamadım; hatırlatmayı kurmadım. Tek cümleyle de söyleyebilirsin: "
                              "'Yarın saat 10'da hatırlat.'")
            return _yanit("Saati anlayamadım. Örneğin 'saat 10'da' ya da 'yarın öğleden sonra 3'te' diyebilirsin.",
                          takip=True)
        self._birlestir(b, zs)
        return self._tamamla_ya_da_sor(kanal, zs)

    def _baska_komut(self, m, b):
        """Bekleyen soruya cevap değil de yeni bir komut mu? Cevap sayılması için ilgili bilgiyi taşımalı:
        saat beklenirken zaman ifadesi; konu beklenirken komut motorunun başka bir iş olarak tanımadığı bir ifade."""
        T = [norm(s) for s in sozcukler(m) if norm(s) not in (",", ".")]
        if not T:
            return False
        S = " ".join(T)
        if b.get("tur") == "ertele":
            yeni = hatirlatma_coz(m)
            return bool(yeni and yeni.get("islem") == "olustur" and (yeni.get("konu") or "").strip())
        if b.get("bekledigi") in ("saat", "mesai_bitis", "zaman", "tarih"):
            # Kendi konusu olan yeni bir hatırlatma/etkinlik cümlesi ("Pazartesi 11'de toplantım var") cevap değildir
            try:
                yeni = hatirlatma_coz(m)
            except Exception:
                yeni = None
            yk = (yeni or {}).get("konu", "").strip() if yeni and yeni.get("islem") == "olustur" else ""
            if yk and not duzeltme_gibi_mi(m) and len(T) >= 3 and not zamir_mi(yk) and not konu_belirsiz_mi(yk):
                eski = {norm(x)[:5] for x in sozcukler(b.get("konu") or "")}
                if not any(norm(x)[:5] in eski for x in sozcukler(yk)):
                    return True  # kendi (farklı) konusu olan yeni bir hatırlatma
            zs = cozumle(m, tarih_varsayilan=b.get("tarih"))
            if not zs.bos_mu():
                # Zaman sözcüğü içeren ama başka bir iş anlatan cümle ("Bugün beni yalnızca önemli konularda uyar")
                ham = [norm(x) for x in sozcukler(m)]
                artan = [t for i, t in enumerate(ham) if i not in zs.kullanilan and t not in (",", ".")
                         and t not in UYANDIRMA | DOLGU and t not in CEVAP_DOLGU]
                if len(artan) >= 2:
                    try:
                        from .niyet import coz
                        n = coz(m, self.y.ayar.get("uyandirma_kelimeleri") or [])
                    except Exception:
                        n = None
                    if n is not None and n.tur not in ("bilinmiyor", "zamanlayici_saatli", "hatirlatma_saatli", "yz_sor",
                                                       "sohbet", "hafiza_kaydet", "zamanlayici_kur", "tarih", "saat"):
                        return True
            if not zs.bos_mu() or zs.hatalar or (zs.eksik or "").startswith("sure_") or re.fullmatch(r"(yok |hayir |tamam )?(saat )?\d{1,2}([.:]\d{2})?\w*( olsun)?",
                                                             S):
                return False
            if re.search(r"\b(farketmez|fark etmez|sen sec|sen karar ver|onemli degil|nasil istersen|evet|olur|tamam)\b", S):
                return False
            if duzeltme_gibi_mi(m) and len(T) <= 6:
                return False
            return True  # zaman bilgisi yok: yeni bir komut
        if b.get("bekledigi") == "konu":
            if re.search(r"(acag|eceg)(im|iz)$|(mam|mem)$|(mayi|meyi|mayı|meyi)$", T[-1]):
                return False
            try:
                from .niyet import coz
                n = coz(m, self.y.ayar.get("uyandirma_kelimeleri") or [])
            except Exception:
                return False
            if n is None:
                return False
            return n.tur not in ("bilinmiyor", "zamanlayici_saatli", "hatirlatma_saatli", "yz_sor", "sohbet",
                                 "hafiza_kaydet", "uyu")
        return False

    def _birlestir(self, b, zs):
        if zs.goreli_sn is not None:
            b["goreli_sn"] = zs.goreli_sn
            b["tarih"], b["saat"] = None, None
        if zs.tarih:
            b["tarih"] = zs.tarih
            if b.get("haftaya") and getattr(zs, "tarih_turu", None) == "gun_adi":
                bugun = dt.date.today()
                hafta_basi = bugun - dt.timedelta(days=bugun.weekday()) + dt.timedelta(days=7)
                while b["tarih"] < hafta_basi:
                    b["tarih"] += dt.timedelta(days=7)
        if zs.saat and zs.saat_acik:
            b["saat"] = zs.saat
        if zs.dilim:
            b["dilim"] = zs.dilim
        if zs.tekrar:
            b["tekrar"] = zs.tekrar
        b["hatalar"] = zs.hatalar
        b["cozum"] = zs

    def _tamamla_ya_da_sor(self, kanal, zs=None):
        b = self.bekleyen
        zs = zs or b.get("cozum")
        if zs is not None and zs.hatalar:
            return _yanit(self._hata_sorusu(zs, b.get("konu")), takip=True)
        zaman = None
        if b.get("goreli_sn"):
            zaman = dt.datetime.now().replace(second=0, microsecond=0) + dt.timedelta(seconds=b["goreli_sn"])
        elif b.get("saat") is not None:
            if b.get("tekrar"):
                from .zaman_ifade import sonraki_tekrar
                zaman = sonraki_tekrar(b["tekrar"], b["saat"], dt.datetime.now(), ilk_tarih=b.get("tarih"))
            else:
                tarih = b.get("tarih")
                aday = dt.datetime.combine(tarih or dt.date.today(), dt.time(*b["saat"]))
                if aday <= dt.datetime.now():
                    if tarih is None:
                        b["saat"] = None
                        return _yanit(f"Bugün saat {aday:%H.%M} geçti. Yarın mı olsun, yoksa başka bir saat mi?",
                                      takip=True)
                    b["saat"] = None
                    return _yanit(f"{zaman_metni(aday)} geçmişte kalıyor. Başka bir saat söyler misin?", takip=True)
                zaman = aday
        if not b.get("konu") and not b.get("uyar"):
            b["bekledigi"] = "konu"
            return _yanit("Neyi hatırlatayım?", takip=True)
        if zaman is None:
            b["bekledigi"] = "saat"
            if b.get("dilim"):
                return _yanit(f"{_buyuk(DILIM_ADI.get(b['dilim'], ''))} saat kaçta hatırlatayım?", takip=True)
            return _yanit("Saat kaçta hatırlatayım?", takip=True)
        self.bekleyen = None
        cevap = self._kaydet(b.get("konu"), zaman, b.get("tekrar"), kanal, b.get("proje_id"), goreli_sn=b.get("goreli_sn"),
                             uyar=bool(b.get("uyar")), soz=b.get("soz"))
        kuyruk = b.get("kuyruk") or []
        if kuyruk:
            sonraki = kuyruk.pop(0)
            ek = self._olustur_ya_da_sor(sonraki, kanal)
            if self.bekleyen and kuyruk:
                self.bekleyen.setdefault("kuyruk", []).extend(kuyruk)
            cevap = f"{cevap} {ek}"
        return _yanit(cevap, takip=True)

    # ---------------------------------------------------------------- sorgu / olumsuz / iptal
    def _sorgu(self, zs):
        self._iz("hatirlatma_sorgu")
        z = self.y.zaman
        if zs.tarih:
            bas = dt.datetime.combine(zs.tarih, dt.time()).timestamp()
            liste = [h for h in z.listele(bas, bas + 86400) if h.get("tur") == "saat"]
            gun = zaman_metni(dt.datetime.combine(zs.tarih, dt.time(9)), saat_ile=False)
            if not liste:
                return f"{_buyuk(gun)} için kayıtlı hatırlatman yok."
            parca = [f"{dt.datetime.fromtimestamp(h['bitis']):%H.%M} {konu_bicimi(h.get('mesaj')) or 'hatırlatma'}"
                     for h in liste[:5]]
            return f"{_buyuk(gun)} için {len(liste)} hatırlatman var: " + "; ".join(parca) + "."
        liste = [h for h in z.aktifler() if h.get("tur") == "saat"]
        if not liste:
            return "Kayıtlı bekleyen hatırlatman yok."
        parca = [f"{zaman_metni(dt.datetime.fromtimestamp(h['bitis']))} {konu_bicimi(h.get('mesaj')) or 'hatırlatma'}"
                 for h in liste[:4]]
        return f"{len(liste)} bekleyen hatırlatman var: " + "; ".join(parca) + ("…" if len(liste) > 4 else ".")

    def _olumsuz(self, zs):
        self._iz("hatirlatma_olumsuz")
        if zs.tarih:
            bas = dt.datetime.combine(zs.tarih, dt.time()).timestamp()
            n = len([h for h in self.y.zaman.listele(bas, bas + 86400) if h.get("tur") == "saat"])
            if n:
                return (f"Tamam, yeni hatırlatma kurmadım. O gün için kayıtlı {n} hatırlatman var; silmemi istersen "
                        "hangisini söyle.")
        return "Tamam, hatırlatma kurmadım."

    def _iptal_iste(self, r, metin):
        """Silme her zaman onay ister ('evet, sil'); kayıt silinmez, 'iptal' durumuna alınır (geri getirilebilir)."""
        z = self.y.zaman
        aktif = [h for h in z.aktifler() if h.get("tur") == "saat"]
        if not aktif:
            return _yanit("Bekleyen bir hatırlatman yok.")
        S = " ".join(norm(s) for s in sozcukler(metin))
        hedef = None
        if re.search(r"\b(son|sonuncu|en son|az onceki|biraz onceki)\b", S):
            hedef = max(aktif, key=lambda h: h.get("olusturma") or 0)
        else:
            zs = r["zaman"]
            adaylar = aktif
            if zs.tarih:
                bas = dt.datetime.combine(zs.tarih, dt.time()).timestamp()
                adaylar = [h for h in aktif if bas <= h["bitis"] < bas + 86400]
            kelimeler = [w for w in (norm(s) for s in sozcukler(metin)) if len(w) > 3 and not w.startswith(
                ("hatirlat", "sil", "iptal", "kaldir")) and w not in ("yarin", "bugun", "lutfen", "arya")]
            if kelimeler:
                eslesen = [h for h in adaylar if any(k[:5] in norm(h.get("mesaj") or "").replace(" ", "") or
                                                     k[:5] in " ".join(norm(x) for x in (h.get("mesaj") or "").split())
                                                     for k in kelimeler)]
                adaylar = eslesen or adaylar
            if len(adaylar) == 1:
                hedef = adaylar[0]
            elif len(adaylar) > 1:
                parca = [f"{zaman_metni(dt.datetime.fromtimestamp(h['bitis']))} {konu_bicimi(h.get('mesaj')) or ''}"
                         for h in adaylar[:3]]
                return _yanit("Hangisini sileyim? " + "; ".join(parca) + ". Konusunu ya da saatini söyle.", takip=True)
        if not hedef:
            return _yanit("Hangi hatırlatmayı sileyim? Konusunu ya da saatini söyler misin?", takip=True)
        kimlik = hedef["kimlik"]
        ozet = f"{zaman_metni(dt.datetime.fromtimestamp(hedef['bitis']))} {konu_bicimi(hedef.get('mesaj')) or 'hatırlatma'}"

        def evet():
            h = self.y.zaman.iptal_et(kimlik)
            if h and h.get("durum") == "iptal":
                self.son = None
                return f"İptal ettim: {ozet}."
            return "İptal edemedim; hatırlatma değişmemiş olabilir."
        return self.y._sor_onay(f"Şu hatırlatmayı sileyim mi: {ozet}? Onaylıyorsan 'evet, sil' de.", evet,
                                hayir_metin="Peki, silmedim.", eylem="sil", hedef=("hatirlatma", kimlik),
                                kategori="hatirlatma")

    # ---------------------------------------------------------------- tetiklenen: hallettim / ertele
    def _tetiklenen(self, m):
        st = self.y.zaman.son_tetiklenen
        T = [norm(s) for s in sozcukler(m) if norm(s) not in (",", ".")]
        if not T:
            return None
        S = " ".join(T)
        tamam = (set(T) & TAMAM_SOZ) and len(T) <= 5 and not any(t.startswith("hatirlat") for t in T)
        soru = "?" in m or any(t in ("mi", "mu", "mı", "mü", "midir", "mudur") or re.fullmatch(r"m[iıuü](s[iı]n|y[iı]m)?", t)
                               for t in T)
        if tamam and soru:
            return None  # "Toplantı bitti mi?" bir sorudur, işi kapatma değil
        if tamam and st:
            # Başka bir şeyden söz ediyorsa ("Toplantı bitti") tetiklenen hatırlatmayı kapatma
            icerik = [t for t in T if t not in TAMAM_SOZ and t not in UYANDIRMA | DOLGU
                      and t not in ("tamam", "ben", "onu", "bunu", "artik", "simdi", "zaten", "evet", "is", "isi", "o", "de", "da")]
            hedef = set(norm(x)[:5] for x in sozcukler(st.get("mesaj") or ""))
            if icerik and not any(t[:5] in hedef for t in icerik):
                return None
        ertele = any(t.startswith("ertele") for t in T) or re.search(r"\b(sonra|yarin)\s+tekrar\s+(hatirlat|soyle|uyar)", S) \
            or re.search(r"\btekrar\s+(hatirlat|soyle|uyar)\w*", S)
        if not (tamam or ertele):
            return None
        if not st or time.time() - st["zaman"] > TETIK_SN:
            if tamam:
                return None  # açık bir hatırlatma yok: başka bir işi yanlışlıkla kapatmamak için karışmıyoruz
            return None
        h = self.y.zaman.bul(st["kimlik"])
        if not h:
            return None
        if tamam:
            if h.get("durum") in ("tamamlandi", "iptal"):
                return _yanit("O hatırlatma zaten kapandı.")
            self.y.zaman.tamamla(st["kimlik"])
            self.y.zaman.son_tetiklenen = None
            self._iz("hatirlatma_tamamlandi", kimlik=st["kimlik"])
            k = konu_bicimi(st.get("mesaj"))
            return _yanit(f"Harika, {k + ' ' if k else ''}tamamlandı olarak işaretledim." if not st.get("tekrar") else
                          f"Harika. Bu seferlik tamam; tekrarlayan hatırlatma bir sonraki zamanında yine gelecek.")
        return self._ertele(self.ertele_zamani(m, self._mesai()), hedef=st)

    @staticmethod
    def ertele_zamani(m, mesai_bitis=None):
        """Erteleme cümlesinin zamanı. 'Yarım saat ertele', '15 dakika' gibi 'sonra'sız süreler de göreli sayılır."""
        zs = cozumle(m, mesai_bitis=mesai_bitis)
        if zs.goreli_sn or zs.zaman or zs.tarih:
            return zs
        sade = re.sub(r"(?i)\b(ertele\w*|tekrar|yeniden|hatırlat\w*|hatirlat\w*|söyle\w*|soyle\w*|uyar\w*|daha|bir daha)\b",
                      " ", m)
        zs2 = cozumle(sade.strip(" ,.") + " sonra", mesai_bitis=mesai_bitis)
        return zs2 if zs2.goreli_sn else zs

    def _ertele(self, zs, hedef=None):
        st = hedef or self.y.zaman.son_tetiklenen
        if st is None and self.son and self.son.get("tur") == "hatirlatma":
            st = {"kimlik": self.son["kimlik"], "mesaj": self.son.get("konu")}
        if st is None:
            return None
        h = self.y.zaman.bul(st["kimlik"])
        if not h:
            return None
        simdi = dt.datetime.now().replace(second=0, microsecond=0)
        if zs.goreli_sn:
            yeni = simdi + dt.timedelta(seconds=zs.goreli_sn)
        elif zs.zaman:
            yeni = zs.zaman
        elif zs.tarih:  # "yarın tekrar söyle": aynı saatte
            t0 = dt.datetime.fromtimestamp(h.get("ilk_bitis") or h["bitis"])
            yeni = dt.datetime.combine(zs.tarih, dt.time(t0.hour, t0.minute))
        else:
            self.bekleyen = {"tur": "ertele", "kimlik": st["kimlik"], "zaman": time.time(), "bekledigi": "saat"}
            return _yanit("Ne kadar erteleyeyim? Örneğin 'yarım saat' ya da 'yarın sabah 9'.", takip=True)
        if yeni <= dt.datetime.now():
            return _yanit("O zaman geçmişte kalıyor. Ne kadar erteleyeyim?", takip=True)
        h2 = self.y.zaman.ertele(st["kimlik"], yeni)
        if not h2:
            return _yanit("Erteleyemedim; hatırlatma bulunamadı.")
        self.y.zaman.son_tetiklenen = None
        self.son = {"tur": "hatirlatma", "kimlik": h2["kimlik"], "zaman": time.time(), "konu": h2.get("mesaj")}
        self._iz("hatirlatma_ertelendi", kimlik=h2["kimlik"])
        t = dt.datetime.fromtimestamp(h2["bitis"])
        return _yanit("Ertelendi. " + _buyuk(hatirlatma_cumlesi(t, h2.get("mesaj") or "").replace("Kaydettim: ", "")
                                             .replace("hatırlatacağım", "tekrar hatırlatacağım")
                                             .replace("seni uyaracağım", "seni tekrar uyaracağım")))

    # ---------------------------------------------------------------- son işlemin düzeltmesi
    def _son_duzelt(self, m, son_kayit=False):
        kimlik = (self.son or {}).get("kimlik")
        h = self.y.zaman.bul(kimlik) if kimlik else None
        if h is None and son_kayit:
            h = self.y.zaman.son_saatli()
        if not h or h.get("durum") in ("tamamlandi", "iptal"):
            return None
        eski = dt.datetime.fromtimestamp(h["bitis"])
        d = duzeltme_coz(m, varsayilan_tarih=eski.date())
        if d is None:
            return None
        yeni_mesaj = None
        if d.get("konu_degis"):
            eski_k, yeni_k = d["konu_degis"]
            mesaj = h.get("mesaj") or ""
            ek = re.escape(eski_k.split()[0])
            if re.search(ek, mesaj, flags=re.I):
                yeni_mesaj = re.sub(rf"(?i){re.escape(eski_k)}(\s+Bey|\s+Hanım)?", yeni_k, mesaj, count=1)
                if yeni_mesaj == mesaj:
                    yeni_mesaj = re.sub(rf"(?i){ek}\S*(\s+(Bey|Hanım)\S*)?", yeni_k + ("'i" if "'i" in mesaj else ""),
                                        mesaj, count=1)
            else:
                return _yanit(f"Son hatırlatmanın konusu '{konu_bicimi(mesaj)}'. '{eski_k}' geçmiyor; yeni konuyu "
                              "tam olarak söyler misin?", takip=True)
        yeni = None
        zs = d["zaman"]
        if d.get("goreli_sn"):
            yeni = dt.datetime.now().replace(second=0, microsecond=0) + dt.timedelta(seconds=d["goreli_sn"])
        elif d.get("saat") or d.get("tarih"):
            sa, dk = d.get("saat") or (eski.hour, eski.minute)
            gun = d.get("tarih") or eski.date()
            if d.get("tarih") and not d.get("saat"):
                gun = d["tarih"]
            yeni = dt.datetime.combine(gun, dt.time(sa, dk))
            if (yeni <= dt.datetime.now() and getattr(zs, "tarih_turu", None) == "gun_adi" and not getattr(zs, "saat_acik", False)
                    and gun == dt.date.today()):
                # 6.2: pazartesi günü "pazartesi olsun" + korunan saat geçmişse bir sonraki pazartesi (eskiden reddediliyordu;
                # yalnız pazartesileri saat 14'ten sonra ortaya çıkan, tarihe bağlı hata)
                yeni += dt.timedelta(days=7)
            if yeni <= dt.datetime.now():
                return _yanit(f"{zaman_metni(yeni)} geçmişte kalıyor; hatırlatmaya dokunmadım. Başka bir zaman söyler misin?",
                              takip=True)
        if zs.hatalar and not yeni and not yeni_mesaj:
            return _yanit(self._hata_sorusu(zs, h.get("mesaj")), takip=True)
        if yeni is None and yeni_mesaj is None:
            return None
        h2 = self.y.zaman.guncelle(h["kimlik"], bitis=yeni.timestamp() if yeni else None, mesaj=yeni_mesaj)
        if not h2:
            return _yanit("Düzeltemedim; hatırlatma artık kayıtlı değil.")
        self.son = {"tur": "hatirlatma", "kimlik": h2["kimlik"], "zaman": time.time(), "konu": h2.get("mesaj")}
        self._iz("hatirlatma_duzeltildi", kimlik=h2["kimlik"])
        t = dt.datetime.fromtimestamp(h2["bitis"])
        return _yanit("Düzelttim. " + hatirlatma_cumlesi(t, h2.get("mesaj") or "", tekrar=h2.get("tekrar"))
                      .replace("Kaydettim: ", "Artık "), takip=True)

    def _son_iptal(self):
        kimlik = self.son["kimlik"]
        h = self.y.zaman.iptal_et(kimlik)
        self.son = None
        if h and h.get("durum") == "iptal":
            k = konu_bicimi(h.get("mesaj"))
            return _yanit(f"Tamam, az önce kurduğum {k + ' ' if k else ''}hatırlatmasını iptal ettim.")
        return _yanit("İptal edemedim.")

    # ---------------------------------------------------------------- bağlam göndermeleri
    def _gonderme(self, g, m):
        from pathlib import Path
        b = self.y.isler.baglam
        tur = g["tur"]
        self._iz("baglam_" + tur)
        if tur == "dosya_ac":
            sira = g.get("sira")
            liste = b.get("arama") or []
            if sira and liste and self._taze("arama"):
                if sira > len(liste):
                    return _yanit(f"Son aramada {len(liste)} dosya vardı.", kategori="dosya")
                yol = liste[sira - 1]["yol"]
            elif sira is None and b.get("dosya") and self._taze("dosya"):
                yol = b["dosya"]
            elif sira is None and liste and self._taze("arama"):
                yol = liste[0]["yol"]
            else:
                return _yanit("Hangi dosyayı kastettiğini bilmiyorum; son konuştuğumuz bir dosya yok. Adını söyler misin?",
                              kategori="dosya")
            self.y.acici._ac_kaydet(yol)
            b["dosya"] = yol
            self.baglami_izle()
            try:
                self.y._dosya_olayi(yol)
            except Exception:
                pass
            self._iz("baglam_dosya_ac", sira=sira)
            return _yanit(f"{Path(yol).name} açılıyor.", kategori="dosya")
        if tur == "dosya_secenekleri":
            liste = b.get("arama") or []
            if not liste or not self._taze("arama"):
                return _yanit("Hangi dosyayı kastettiğini söyler misin?", kategori="dosya")
            parca = [f"{i + 1}) {Path(r['yol']).name}" for i, r in enumerate(liste[:4])]
            return _yanit("Son aramadakiler: " + "; ".join(parca) + ". Hangisini açayım? 'İkinciyi aç' diyebilirsin.",
                          kategori="dosya", takip=True)
        if tur == "dosya_incele":
            if not (b.get("dosya") and self._taze("dosya")):
                return None
            yol = b["dosya"]
            if Path(yol).suffix.lower() in (".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"):
                try:
                    if re.search(r"(?i)denetle|yayın|yayin", m):
                        d = self.y.denetle_yol(yol)
                        return _yanit(d["ozet"] if isinstance(d, dict) and d.get("ozet") else str(d), kategori="dosya")
                    if hasattr(self.y, "dosyayi_incele"):
                        return self.y.dosyayi_incele(yol, m, {"ad": Path(yol).name, "uygulama": "", "yol": yol})
                except Exception:
                    log.exception("Bağlam dosyası incelenemedi")
                    return _yanit("Dosyayı incelerken bir sorun çıktı.", kategori="dosya")
            return _yanit(f"{Path(yol).name} türündeki dosyaların içini inceleyemiyorum.", kategori="dosya")
        if tur == "proje_notu":
            yol = b.get("dosya") if self._taze("dosya") else None
            pid = b.get("proje_id") if self._taze("proje_id") else None
            if not yol and not pid:
                return _yanit("Hangi dosya ya da proje için not alayım?", kategori="proje", takip=True)
            if pid is None and yol:
                try:
                    p, es = self.y.isler.proje_eslestir(str(Path(yol).with_suffix("")).replace("\\", " ").replace("/", " "))
                    pid = p["id"] if p and len(es) <= 1 else None
                except Exception:
                    pid = None
            ad = Path(yol).name if yol else ""
            icerik = f"Dosya: {ad} ({yol})" if yol else "Proje notu"
            try:
                kid = self.y.v.ekle("kayitlar", kategori="not", baslik=f"Proje notu: {ad}" if ad else "Proje notu",
                                    icerik=icerik, proje_id=pid, dogrulama="kullanici", kaynak="diyalog")
            except Exception:
                log.exception("Proje notu yazılamadı")
                return _yanit("Notu kaydedemedim.", kategori="proje")
            if yol and pid:
                self.y.v.calistir("INSERT OR IGNORE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                                  (pid, str(yol), "kullanici", time.strftime("%Y-%m-%d %H:%M:%S")))
            p = self.y.v.getir("projeler", pid) if pid else None
            self.y.isler.baglam["kayit"] = ("kayitlar", kid)
            return _yanit(f"{ad or 'Not'} {('“' + p['ad'] + '” projesinin notlarına') if p else 'notlarına'} eklendi.",
                          kategori="proje")
        if tur == "son_rapor_ac":
            pid = b.get("proje_id") if self._taze("proje_id") else None
            if not pid:
                return None
            p = self.y.v.getir("projeler", pid) or {}
            yol = None
            try:
                dosyalar = self.y.proje_dosyalari(p) if hasattr(self.y, "proje_dosyalari") else []
                raporlar = [d for d in dosyalar if re.search(r"(?i)rapor|report", d["ad"])]
                if raporlar:
                    yol = max(raporlar, key=lambda d: d.get("mtime") or 0)["yol"]
            except Exception:
                yol = None
            if not yol:
                return _yanit(f"{p.get('ad', 'Bu proje')} için rapor dosyası bulamadım.", kategori="proje")
            self.y.acici._ac_kaydet(yol)
            b["dosya"] = yol
            self.baglami_izle()
            return _yanit(f"{Path(yol).name} açılıyor.", kategori="proje")
        return None

    # ---------------------------------------------------------------- öğrenilmiş kalıplar
    def _ogrenilmis_mi(self, m):
        try:
            k = kalip(m)
            return bool(k) and bool(self.y.v.sorgu("SELECT 1 FROM komut_ogrenme WHERE kalip=? AND niyet='hatirlatma'", (k,)))
        except Exception:
            return False

    def ogren(self, m, niyet="hatirlatma"):
        """Yalnızca kullanıcının ONAYLADIĞI açıklamadan sonra çağrılır: cümlenin kalıbı (zaman ve konu atılmış) saklanır."""
        k = kalip(m)
        if not k or len(k) < 3:
            return
        try:
            simdi = time.strftime("%Y-%m-%d %H:%M:%S")
            if self.y.v.sorgu("SELECT 1 FROM komut_ogrenme WHERE kalip=?", (k,)):
                self.y.v.calistir("UPDATE komut_ogrenme SET sayi=sayi+1, son_kullanim=? WHERE kalip=?", (simdi, k))
            else:
                self.y.v.calistir("INSERT INTO komut_ogrenme (kalip, niyet, sayi, olusturma, son_kullanim) VALUES (?,?,?,?,?)",
                                  (k, niyet, 1, simdi, simdi))
        except Exception:
            log.warning("Komut kalıbı kaydedilemedi")


def kalip(metin):
    """Cümlenin kişisel içerikten arındırılmış kalıbı: zaman ifadeleri, sayılar ve büyük harfle başlayan adlar atılır.
    Örn. 'Arya, şunu bir aklında tut' -> 'sunu bir aklinda tut'."""
    m = temizle(metin)
    zs = cozumle(m)
    B = sozcukler(m)
    kalan = []
    for i, h in enumerate(B):
        if i in zs.kullanilan:
            continue
        t = norm(h)
        if not t or t in (",", ".") or any(c.isdigit() for c in t):
            continue
        if h[:1].isupper() and i > 0:
            continue
        kalan.append(t)
    return " ".join(kalan[:6])
