"""ARYA 2 komutlarının işleyicileri (Yonetici bu sınıfı miras alır).
Hafıza, projeler, görevler, Fikir Kasası, raporlar, modlar, dosya dizini, sürüm kilidi, Bilgi Kütüphanesi."""

import datetime as dt
import json
import logging
import os
import random
import re
import time
from pathlib import Path

from .isler import DURUM_ADI, zaman_araligi
from .turkce import AYLAR, buyuk_bas, sade
from .veri import simdi

log = logging.getLogger("arya.yonetici2")

# Eyleme özel onay: kritik işlemlerde belirsiz "tamam/olur/yap/evet" yetmez, eylemin adı söylenmeli
ONAY_SOZLERI = {
    "sil": {"sil", "evet sil", "evet sil onu", "sil onu", "onayliyorum sil", "evet hafizadan cikar", "hafizadan cikar",
            "evet cikar", "cikar", "evet kaldir", "kaldir"},
    "arsivle": {"arsivle", "evet arsivle", "arsive al", "evet arsive al", "evet arsivle onu"},
    "tamamla": {"tamamlandi", "evet tamamlandi", "isaretle", "evet isaretle", "tamamlandi olarak isaretle",
                "evet tamamlandi olarak isaretle"},
    "degistir": {"evet", "evet degistir", "degistir", "onayliyorum", "evet onayliyorum", "dogru", "evet dogru"},
    "ara": {"evet", "ara", "evet ara", "arastir", "evet arastir", "olur", "tamam", "evet lutfen", "ac", "evet ac"},
    # ARYA 5.3: "… açayım mı?" (Office internet sürümü, LibreOffice, son kullanılan klasör)
    "ac": {"evet", "ac", "evet ac", "olur", "tamam", "ac onu", "evet lutfen", "acabilirsin", "evet acabilirsin",
           "olur ac", "tamam ac", "ac bakalim"},
    # ARYA 6: "Bu genel soruyu ücretsiz bulut modeline göndereyim mi?"
    "bulut": {"evet", "gonder", "evet gonder", "olur", "tamam", "gonderebilirsin", "evet gonderebilirsin", "buluta gonder",
              "evet lutfen", "evet olur", "sor", "buluta sor"},
    # ARYA 5.4.1: "Panodaki metni … çevireyim mi? Metin Google'a gider." — "Çevir." cevabı da onaydır
    "cevir": {"evet", "cevir", "evet cevir", "olur", "tamam", "tamam cevir", "olur cevir", "evet lutfen", "gonder",
              "evet gonder", "tamam gonder", "cevirebilirsin", "evet cevirebilirsin", "ac", "evet ac", "cevir onu",
              "hadi cevir", "cevir bakalim", "evet olur"},
    # ARYA 5.3: uyku / yeniden başlatma / kapatma — kayıt dışı iş kaybolabilir: açık söz istenir
    "guc": {"evet", "evet yap", "yap", "olur", "evet olur", "onayliyorum", "evet onayliyorum", "evet lutfen",
            "evet uyut", "uyut", "evet yeniden baslat", "yeniden baslat", "evet kapat", "kapat", "evet tamam"},
    # ARYA 5: açıklama sorusuna onay ("Yeni bir hatırlatma mı oluşturacağız?" — evet)
    "kabul": {"evet", "olur", "tamam", "evet olur", "evet lutfen", "olsun", "evet olsun", "dogru", "aynen", "evet aynen",
              "evet kuralim", "kuralim", "evet oyle", "oyle", "evet tamam", "tabii", "tabii ki", "evet tabii"},
}
KRITIK_EYLEMLER = {"sil", "arsivle", "tamamla"}
HAYIR = {"hayir", "vazgec", "iptal", "silme", "bos ver", "bosver", "istemiyorum", "hayir silme", "hayir vazgec",
         "gerek yok", "dur", "yok", "hayir kalsin", "kalsin", "arsivleme", "arama", "hayir arama", "cevirme",
         "gonderme", "hayir cevirme", "hayir gonderme"}
# Onay cümlesinde bu kelimelerden biri varsa ("evet silme", "arşivleme sakın") onay sayılmaz, vazgeçme sayılır
ONAY_OLUMSUZ = {"silme", "arsivleme", "cikarma", "kaldirma", "isaretleme", "yapma", "etme", "degil", "istemiyorum",
                "hayir", "vazgec", "vazgectim", "iptal", "sakin", "dur", "aramayin", "arama", "cevirme", "gonderme"}
AG_GEREKEN = {"muzik", "youtube_ac", "vikipedi", "haber", "web_ara", "site_ac", "site_ara", "ceviri"}  # hava ve döviz: kayıtlı veriyle tarihli cevap
# Seslendirme gizliliği: hangi niyetin cevabı hangi içerik kategorisinde
_KATEGORI3 = {"yz_sor": "kisisel", "radar": "proje", "proje_nerede": "proje", "zaman_makinesi": "rapor",
              "gelistirme": "proje", "toplanti_hazirlik": "toplanti", "gorusmeler": "toplanti", "cevap_modu": "genel",
              "yasam_kayit": "kisisel", "yasam_goster": "kisisel", "fikir_goreve": "fikir", "fikir_gelistir": "fikir",
              "denetle": "genel"}
_KATEGORI = {
    "genel": {"saat", "tarih", "hava", "doviz", "doviz_alarm", "doviz_alarm_eksik", "doviz_alarm_listele",
              "doviz_alarm_sil", "haber", "vikipedi", "muzik", "medya", "ses", "sohbet", "yardim", "tesekkur", "veda",
              "uyu", "youtube_ac", "cikis", "program_kapat", "web_ara", "bilgisayar_durumu", "konusma_modu", "mod_alan",
              "mod_ag", "bildirim_esigi", "geri_al", "panel", "dikte", "aliskanlik", "zamanlayici_saatli",
              "kisi_tarih_eksik", "bilinmiyor", "site_ac", "site_ara", "tanilama", "gun_hesapla", "hesap", "birim", "gun_say",
              "pencere", "guc", "muzik_hafiza", "kronometre", "sans", "parlaklik", "mikrofon", "pil", "internet",
              "ceviri"},
    "brifing": {"brifing", "ozel_gunler"},
    "hatirlatma": {"hatirlatma_saatli", "zamanlayici_kur", "zamanlayici_iptal", "zamanlayici_iptal_son",
                   "zamanlayici_kalan", "hatirlatma_goster", "hatirlatma_duzelt", "hatirlatma_bilgi"},
    "hafiza": {"hafiza_kaydet", "hafiza_sor", "hafiza_listele", "hafiza_sil", "hafiza_sil_son", "son_not", "kararlar",
               "not_ara", "alisveris_ekle", "alisveris_listesi", "kisi_tarih_kaydet", "kisi_tarih_sor",
               "kisi_tarih_sil", "dogum_gunleri", "ne_konustuk", "fikir_kaydet", "fikir_listele", "yedekle"},
    "gorev": {"gorev_ekle", "gorev_tamamla", "oncelik", "odak", "odak_bitir"},
    "proje": {"proje_ac", "proje_eksik", "proje_kapat", "proje_listesi", "nerede_kaldik", "ne_calistim"},
    "rapor": {"gun_sonu", "haftalik", "yarin_plani"},
    "toplanti": {"toplanti", "toplanti_durumu"},
    "dosya": {"ac", "dosya_ara", "baglam_dosya_ac", "kilitle", "kilit_fark", "ekran_goruntusu", "rutin"},
    "kutuphane": {"teknik_soru", "son_kaynak"},
}
KATEGORI_ADI = {"genel": "Genel (saat, hava, müzik, sohbet)", "brifing": "Sabah brifingi", "hatirlatma": "Hatırlatmalar",
                "hafiza": "Notlar ve hafıza", "gorev": "Görevler", "proje": "Projeler", "rapor": "Raporlar",
                "toplanti": "Toplantı", "dosya": "Dosya adları", "kutuphane": "Bilgi Kütüphanesi",
                "bildirim": "Proaktif bildirimler", "kisisel": "Kişisel cevaplar ve yapay zekâ cevapları",
                "fikir": "Fikir Kasası"}


def _yanit(sonuc, kategori=None):
    from .yonetici import Yanit
    if isinstance(sonuc, Yanit):
        if sonuc.kategori is None:
            sonuc.kategori = kategori
        return sonuc
    return Yanit(sonuc or "", kategori=kategori)


def niyet_kategorisi(tur):
    if tur in _KATEGORI3:
        return _KATEGORI3[tur]
    for k, kume in _KATEGORI.items():
        if tur in kume:
            return k
    return "kisisel"


GUN_ADLARI = ("pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar")


def _sade_kisa(metin):
    s = sade(metin)
    s = re.sub(r"^(hey )?(arya|aria|ariya)\s*", "", s).strip()
    return s


def _ilk_cumleler(metin, adet=2):
    parca = re.split(r"(?<=[.!?])\s+", metin.strip())
    return " ".join(parca[:adet])


def gorev_tarihi(S, zaman=None, saat_coz=None):
    """Görev için teslim tarihi (YYYY-MM-DD) ya da None."""
    bugun = dt.date.today()
    if zaman and saat_coz:
        sa, dk, nit, tarih = zaman
        if tarih:
            try:
                return saat_coz(sa, dk, nit, tarih).date().isoformat()
            except Exception:
                pass
    toks = S.split()
    if any(t.startswith("yarin") for t in toks):
        return (bugun + dt.timedelta(days=1)).isoformat()
    if "obur gun" in S or "ertesi gun" in S:
        return (bugun + dt.timedelta(days=2)).isoformat()
    if any(t.startswith("bugun") for t in toks):
        return bugun.isoformat()
    if "hafta sonu" in S or "haftasonu" in S:
        return (bugun + dt.timedelta(days=(5 - bugun.weekday()) % 7)).isoformat()
    if "ay sonu" in S or "ay sonuna" in S:
        sonraki = (bugun.replace(day=28) + dt.timedelta(days=4))
        return (sonraki - dt.timedelta(days=sonraki.day)).isoformat()
    if "haftaya" in toks or "gelecek hafta" in S:
        return (bugun + dt.timedelta(days=7 - bugun.weekday())).isoformat()
    for i, g in enumerate(GUN_ADLARI):
        if any(t.startswith(g) and not (g == "pazar" and t.startswith("pazartesi")) for t in toks):
            fark = (i - bugun.weekday()) % 7 or 7
            return (bugun + dt.timedelta(days=fark)).isoformat()
    return None


def gorev_basligi(baslik):
    """'yarına kadar katalog düzeltmesini' -> 'Katalog düzeltmesi'."""
    b = baslik or ""
    aylar = "|".join(a.lower() for a in AYLAR)
    kaliplar = [
        r"\b(yar[ıi]n(a|ki|dan)?|bug[üu]n(e|k[üu])?|[öo]b[üu]r g[üu]n|ertesi g[üu]n|haftaya|gelecek hafta|hafta ?sonu(na)?|ay sonu(na)?)\b",
        r"\b(pazartesi|sal[ıi]|[çc]ar[şs]amba|per[şs]embe|cuma|cumartesi|pazar)('?(ya|ye|a|e|ya kadar))?( g[üu]n[üu])?\b",
        rf"\b\d{{1,2}} ({aylar})('?(a|e|ya|ye))?\b",
        r"\bsaat \d{1,2}([:.]\d{2})?('?(te|ta|de|da|e|a|ye|ya))?\b",
        r"\b([öo][ğg]leden sonra|sabah|ak[şs]am|[öo][ğg]len)\b",
        r"\b(kadar|i[çc]in|teslim)\b$",
    ]
    for k in kaliplar:
        b = re.sub(k, " ", b, flags=re.I)
    b = re.sub(r"\b(kadar)\b", " ", b, flags=re.I)
    b = re.sub(r"\s+", " ", b).strip(" ,.-")
    kelimeler = b.split()
    if kelimeler:
        son = kelimeler[-1]
        m = re.match(r"^(.*[aeıioöuü])(n[ıiuü])$", son)
        if m and len(m.group(1)) >= 4:
            kelimeler[-1] = m.group(1)
    b = " ".join(kelimeler)
    return buyuk_bas(b) if b else ""


class Yonetici2Mixin:
    # ================= Kurulum =================
    def _arya2_kur(self):
        from .dizin import Dizin
        from .isler import Isler
        from .kilit import Kilitler
        from .kutuphane import Kutuphane
        from .modlar import modlar
        from .rapor import Raporlar
        from .tohum import tohumla
        from .veri import veri

        self.v = veri()
        try:
            tohumla(self.v)
        except Exception:
            log.exception("Başlangıç verisi eklenemedi")
        self._eski_notlari_aktar()
        self.isler = Isler(self.v)
        self.modlar = modlar(self.ayar)
        self.isler.alan_saglayici = self.modlar.alan
        self.dizin = Dizin(self.ayar, self.isler)
        self.isler.dosya_saglayici = lambda n: self.dizin.son_degisenler(n)
        self.acici.dizin_kokleri = self.dizin.aktif_kokler
        self.kilitler = Kilitler(self.v)
        self.kutuphane = Kutuphane(self.v, self.dizin, self.isler, self.ayar)
        self.raporlar = Raporlar(self.ayar, self.isler, self.modlar, self.zaman, self.dizin)
        self.bekleyen = None      # onay ya da devam cümlesi bekleyen işlem
        self.panel_ac = None      # arya.py bağlar
        self.toplanti_id = None

    def _eski_notlari_aktar(self):
        """hafiza.json'daki eski notları veritabanına taşır (dosyanın kendisine dokunmaz).
        Her not kalıcı bir aktarım anahtarıyla işaretlenir: yarıda kalan ya da tekrarlanan açılışta çift kayıt olmaz."""
        notlar = (getattr(self.hafiza, "veri", None) or {}).get("notlar") or []
        if self.v.meta("hafiza_json_aktarildi") and not notlar:
            return
        import hashlib
        from .guvenlik import finansal_kimlik_mi, maskele, sifrele
        eklenen = atlanan = reddedilen = 0
        for n in notlar:
            try:
                metin = n.get("metin") or ""
                anahtar = "aktarim:" + hashlib.sha256(f"{metin}|{n.get('zaman')}".encode("utf-8")).hexdigest()[:20]
                if self.v.sorgu("SELECT 1 FROM kayitlar WHERE etiketler=? LIMIT 1", (anahtar,)):
                    atlanan += 1
                    continue
                t = dt.datetime.fromtimestamp(n.get("zaman") or time.time())
                # ARYA 2'nin ilk sürümü aktarım anahtarı yazmıyordu: aynı zamanlı, aynı görünen metinli kayıt varsa
                # o not zaten aktarılmıştır (yeniden eklenmez; anahtar eklenip işaretlenir).
                onceki = self.v.sorgu("SELECT id FROM kayitlar WHERE kaynak LIKE 'Sesli not (%' AND olusturma=? AND "
                                      "icerik=? AND COALESCE(etiketler,'')='' LIMIT 1",
                                      (t.strftime("%Y-%m-%d %H:%M:%S"), maskele(metin)[0]))
                if onceki:
                    self.v.calistir("UPDATE kayitlar SET etiketler=? WHERE id=?", (anahtar, onceki[0]["id"]))
                    atlanan += 1
                    continue
                gizli = None
                if finansal_kimlik_mi(metin):
                    gorunen, reddedilen = "[Finansal giriş bilgisi içerdiği için aktarılmadı]", reddedilen + 1
                else:
                    gorunen, hassas = maskele(metin)
                    gizli = sifrele(metin) if hassas else None
                self.v.ekle("kayitlar", kategori="not", icerik=gorunen, gizli=gizli, etiketler=anahtar,
                            alan="is", dogrulama="kullanici", kaynak=f"Sesli not ({t.strftime('%d.%m.%Y')})",
                            olusturma=t.strftime("%Y-%m-%d %H:%M:%S"), guncelleme=t.strftime("%Y-%m-%d %H:%M:%S"))
                eklenen += 1
            except Exception as e:
                log.warning("Eski bir not aktarılamadı: %s", type(e).__name__)
        self.v.meta_yaz("hafiza_json_aktarildi", f"{simdi()} ({eklenen} eklendi, {atlanan} zaten vardı, "
                                                 f"{reddedilen} finansal bilgi aktarılmadı)")
        if eklenen or reddedilen:
            log.info("hafiza.json aktarımı: %d eklendi, %d atlandı, %d reddedildi", eklenen, atlanan, reddedilen)

    # ================= Onay / devam akışı =================
    def _bekle(self, tur, sure=45, **kv):
        """Bekleyen işlem: kimlik, tür, eylem, hedef, başlatıldığı kanal ve zaman aşımıyla."""
        import uuid
        self.bekleyen = dict(kimlik=uuid.uuid4().hex[:10], tur=tur, kanal=getattr(self, "_kanal", "ses"),
                             baslangic=time.time(), bitis=time.time() + sure, **kv)
        return self.bekleyen["kimlik"]

    def _bekleyeni_isle(self, metin, kanal="ses"):
        """Bekleyen bir onay/devam varsa ve cevap AYNI kanaldan geldiyse işler; yoksa None."""
        b = self.bekleyen
        if not b:
            return None
        if time.time() > b["bitis"]:
            self.bekleyen = None
            return None
        if b.get("kanal") != kanal:
            return None  # başka kanaldan gelen cümle bu onaya bağlanmaz; normal komut olarak işlenir
        S = _sade_kisa(metin).strip(" .!?")
        if not S:
            return None
        from .yonetici import Yanit
        if b["tur"] == "onay":
            eylem = b.get("eylem", "degistir")
            kabul = ONAY_SOZLERI.get(eylem, ONAY_SOZLERI["degistir"])
            # ARYA 5.4.1: Whisper tek sözü iki kez yazabiliyor ("Çevir. Çevir.", "Evet evet") → tek söz
            _k = S.replace(",", " ").split()
            if len(_k) >= 2 and len(set(_k)) == 1:
                S = _k[0]
            kelimeler = S.replace(",", " ").split()
            if S in HAYIR or S.startswith(("hayir", "vazgec", "iptal")) or any(k in ONAY_OLUMSUZ for k in kelimeler):
                self.bekleyen = None
                if b.get("hayir_fn"):  # ARYA 6: "hayır" da bir yol olabilir (ör. bulut yerine yerel modelle cevapla)
                    return _yanit(b["hayir_fn"](), b.get("kategori"))
                return Yanit(b.get("hayir_metin") or "Peki, vazgeçtim. Hiçbir şeyi değiştirmedim.", kategori="genel")
            S2 = " ".join(k for k in kelimeler if k not in {"lutfen", "tamam", "olur"} or eylem not in KRITIK_EYLEMLER)
            if S in kabul or (eylem in KRITIK_EYLEMLER and S2 in kabul and S2 not in {"evet"}):
                self.bekleyen = None
                return _yanit(b["evet"](), b.get("kategori"))
            if eylem in KRITIK_EYLEMLER and S in {"evet", "tamam", "olur", "yap", "onayla", "onayliyorum", "peki"}:
                b["bitis"] = time.time() + 30
                ornek = {"sil": "evet, sil", "arsivle": "evet, arşivle", "tamamla": "evet, tamamlandı"}[eylem]
                return Yanit(f"Emin olmak için '{ornek}' demen gerekiyor; vazgeçmek için 'hayır' de.", takip=True,
                             kategori="genel")
            self.bekleyen = None
            return None  # başka bir komut: işlem yapılmadı, normal yoldan işlensin
        if b["tur"] == "girdi":
            self.bekleyen = None
            yeni = b.get("yeni_komut_mu")
            if yeni and yeni(S):
                return None  # cevap değil, yeni bir komut: normal yoldan işlensin
            if S in HAYIR:
                return Yanit("Peki.", kategori="genel")
            return _yanit(b["fn"](metin.strip()), b.get("kategori"))
        if b["tur"] == "secim":
            self.bekleyen = None
            for i, (ad, fn) in enumerate(b["secenekler"]):
                if sade(ad) in S or S in {str(i + 1), ["birinci", "ikinci", "ucuncu", "dorduncu"][min(i, 3)]}:
                    return Yanit(fn())
            return None
        return None

    def _sor_onay(self, soru, evet_fn, hayir_metin=None, eylem="degistir", hedef=None, kategori=None, hayir_fn=None):
        from .yonetici import Yanit
        self._bekle("onay", evet=evet_fn, hayir_metin=hayir_metin, eylem=eylem, hedef=hedef, kategori=kategori,
                    hayir_fn=hayir_fn)
        return Yanit(soru, takip=True, kategori=kategori or "genel")

    # ================= Ağ kapısı / konuşma modu =================
    def _ag_kapisi(self, tur):
        if tur in AG_GEREKEN and self.modlar.yerel_mi():
            return ("Çevrimdışı moddayım; bu iş internet gerektiriyor. 'Hibrit moda geç' dersen yaparım.")
        return None

    def _kisalt(self, metin, tur):
        if not metin or self.modlar.konusma() != "kisa":
            return metin
        if tur in {"brifing", "oncelik", "gun_sonu", "haftalik", "yarin_plani", "nerede_kaldik", "proje_eksik",
                   "proje_ac", "vikipedi", "haber", "hafiza_listele", "fikir_listele", "dosya_ara", "teknik_soru",
                   "ne_konustuk", "ne_calistim"} and len(metin) > 220:
            return _ilk_cumleler(metin, 2) + " Ayrıntısı panelde."
        return metin

    def _bildir(self, metin, seviye="normal"):
        """Proaktif konuşma kuyruğu (seviye ve modlara göre arya.py karar verir)."""
        self.gorev.put(("bildirim", (seviye, metin)))

    # ================= Toplantı =================
    def _n_toplanti(self, p):
        if p.get("eylem") == "basla":
            return self._toplanti_basla()
        return self._toplanti_bitir()

    def _toplanti_basla(self):
        if self.modlar.toplanti():
            return "Toplantı modu zaten açık."
        pid = self.isler.baglam.get("proje_id")
        self.toplanti_id = self.v.ekle("toplantilar", baslangic=simdi(), proje_id=pid)
        self.modlar.toplanti_ayarla({"baslangic": simdi(), "id": self.toplanti_id})
        try:
            self.medya.duraklat() if self.medya.durum() == "caliyor" else None
        except Exception:
            pass
        return ("Toplantı modu açık. Yalnızca kritik konularda konuşacağım. Ses kaydı almıyorum; "
                "not almak istersen 'not al' de. Bitince 'toplantı bitti' demen yeterli.")

    def _toplanti_bitir(self):
        t = self.modlar.toplanti()
        if not t:
            return "Toplantı modu zaten kapalı."
        self.modlar.toplanti_ayarla(None)
        tid = (t or {}).get("id") or self.toplanti_id
        parca = ["Toplantı modu kapandı."]
        if tid:
            bas = (self.v.getir("toplantilar", tid) or {}).get("baslangic") or t.get("baslangic")
            notlar = self.v.sorgu("SELECT * FROM kayitlar WHERE silindi=0 AND olusturma >= ? ORDER BY id", (bas,))
            kararlar = [n["icerik"] for n in notlar if n["kategori"] == "karar"]
            digerleri = [n["icerik"] for n in notlar if n["kategori"] == "not"]
            gorevler = self.v.sorgu("SELECT baslik FROM gorevler WHERE silindi=0 AND olusturma >= ?", (bas,))
            self.v.guncelle("toplantilar", tid, bitis=simdi(),
                            kararlar=json.dumps(kararlar, ensure_ascii=False),
                            yapilacaklar=json.dumps([g["baslik"] for g in gorevler], ensure_ascii=False),
                            notlar=json.dumps(digerleri, ensure_ascii=False))
            if kararlar or digerleri or gorevler:
                parca.append(f"Toplantıda {len(digerleri)} not, {len(kararlar)} karar ve {len(gorevler)} görev "
                             "kaydettin; panelde toplantı özeti olarak duruyor.")
        bekleyen = self.modlar.ertelenenleri_al()
        if bekleyen:
            parca.append("Sen toplantıdayken şunlar oldu: " + " ".join(e[2] for e in bekleyen[:3]))
        self.toplanti_id = None
        return " ".join(parca)

    # ================= Geri al / panel =================
    def _n_geri_al(self, p):
        return self.isler.geri_al()

    def _n_panel(self, p):
        if self.panel_ac:
            try:
                self.panel_ac(p.get("sayfa") or "ana", p.get("parametre"))
                return random.choice(["Paneli açıyorum.", "Panel açılıyor."])
            except Exception:
                log.exception("Panel açılamadı")
        return "Paneli şu an açamadım."

    # ================= Modlar =================
    def _n_konusma_modu(self, p):
        self.modlar.konusma_ayarla(p["mod"])
        return {"kisa": "Tamam, kısa konuşacağım.", "ayrintili": "Tamam, bundan sonra daha ayrıntılı anlatacağım.",
                "normal": "Normal konuşmaya döndüm."}[p["mod"]]

    def _n_mod_alan(self, p):
        self.modlar.alan_ayarla(p["alan"])
        if p["alan"] == "is":
            return "İş moduna geçtim. Öncelikleri ve özetleri iş kayıtlarına göre vereceğim."
        return "Kişisel moddayım. Bahçe, araç ve kişisel kayıtlarını öne alacağım."

    def _n_mod_ag(self, p):
        self.modlar.ag_ayarla(p["mod"])
        if p["mod"] == "yerel":
            return ("Çevrimdışı moddayım. İnternete çıkmayacağım: hava, kur, haber, YouTube ve Vikipedi kapalı; "
                    "sesim bilgisayarın yerel sesine geçti. Hafıza, görevler, dosya arama ve kütüphane çalışmaya devam ediyor.")
        net = self.modlar.internet_var(zorla=True)
        return "Hibrit moddayım. " + ("İnternet bağlantısı var; çevrimiçi özellikler açık." if net
                                       else "Ama şu an internet bağlantısı görünmüyor; gelince çevrimiçi özellikler kendiliğinden çalışır.")

    def _n_bildirim_esigi(self, p):
        self.modlar.esik_ayarla(p["esik"], p.get("sure", "gun"))
        if p["esik"] == "kritik":
            return "Sessiz moddayım. Bugün yalnızca kritik konularda konuşacağım; sen çağırınca yine buradayım."
        if p["esik"] == "onemli":
            return "Tamam, bugün yalnızca önemli konularda uyaracağım."
        bekleyen = self.modlar.ertelenenleri_al()
        ek = (" Bu arada biriken: " + " ".join(e[2] for e in bekleyen[:3])) if bekleyen else ""
        return "Normal moda döndüm." + ek

    def _n_odak(self, p):
        dk = int(p.get("dakika") or 60)
        sirali = self.isler.sirali_gorevler(alan=self.modlar.alan())
        gorev = sirali[0]["baslik"] if sirali else None
        self.modlar.odak_baslat(dk, gorev)
        sure = f"{dk // 60} saat" if dk % 60 == 0 else f"{dk} dakika"
        ek = f" Önerim: {gorev} ile başla." if gorev else ""
        return f"Odak modu {sure}. Bu sürede yalnızca önemli konularda konuşacağım.{ek}"

    def _n_odak_bitir(self, p):
        o = self.modlar.odak_bitir()
        if not o:
            return "Şu an açık bir odak oturumu yok."
        gecen = max(1, int((time.time() - o["baslangic"]) / 60))
        parca = [f"Odak oturumu bitti, {gecen} dakika çalıştın."]
        bekleyen = self.modlar.ertelenenleri_al()
        if bekleyen:
            parca.append("Bu sırada biriken: " + " ".join(e[2] for e in bekleyen[:3]))
        if o.get("gorev"):
            parca.append(f"'{o['gorev']}' bittiyse 'bitirdim' demen yeterli.")
        self.v.olay("odak", f"Odak oturumu: {gecen} dk", self.isler.baglam.get("proje_id"), kaynak="sistem")
        return " ".join(parca)

    # ================= Raporlar =================
    def _n_gun_sonu(self, p):
        return self.raporlar.gun_sonu()

    def _n_haftalik(self, p):
        return self.raporlar.haftalik()

    def _n_yarin_plani(self, p):
        return self.raporlar.yarin()

    # ================= Görevler =================
    def _n_oncelik(self, p):
        return self.isler.oncelikler(alan=self.modlar.alan(), giris=p.get("giris"))

    def _n_gorev_ekle(self, p):
        from .zaman import saat_coz
        baslik = p.get("baslik") or ""
        S = sade(p.get("_metin") or baslik)
        tarih = gorev_tarihi(sade(baslik) or S, p.get("tarih"), saat_coz)
        temiz = gorev_basligi(baslik)
        if not temiz:
            self._bekle("girdi", fn=lambda m: self.isler.gorev_ekle(gorev_basligi(m) or m,
                                                                     gorev_tarihi(sade(m)), kaynak="Sesli komut"))
            from .yonetici import Yanit
            return Yanit("Görev ne olsun?", takip=True)
        bugun_ = "bugun" in sade(baslik)
        return self.isler.gorev_ekle(temiz, tarih, bugun_=bugun_)

    def _n_gorev_tamamla(self, p):
        return self.isler.gorev_tamamla(p.get("sorgu") or "")

    # ================= Fikir Kasası =================
    def _fikir_kaydet_ve_cevapla(self, metin):
        tur, fid, proje = self.isler.fikir_kaydet(metin)
        ek = " İçindeki şifre gibi hassas kısmı kaydetmedim." if self.isler.son_maskelendi else ""
        self.son_fikir_id = fid
        try:
            analiz = self.fikir_analizi(fid) or {}
        except Exception:
            analiz = {}
        if analiz.get("benzer"):
            b = analiz["benzer"][0]
            ek += f" Benzer bir fikrin daha önce de vardı: “{b['baslik']}”."
        if analiz.get("kategori") and analiz["kategori"] != "genel":
            ek += f" Kategori önerim: {analiz['kategori']}."
        ek += " İstersen 'bu fikri göreve dönüştür' ya da 'bu fikri geliştir' diyebilirsin."
        return self.isler.kaydet_cevabi("fikir", proje) + ek

    def _n_fikir_kaydet(self, p):
        if not (p.get("icerik") or "").strip():
            self._bekle("girdi", sure=60, fn=self._fikir_kaydet_ve_cevapla)
            from .yonetici import Yanit
            return Yanit(random.choice(["Dinliyorum, fikrini söyle.", "Söyle, kaydediyorum."]), takip=True)
        return self._fikir_kaydet_ve_cevapla(p["icerik"])

    def _n_fikir_listele(self, p):
        S = sade(p.get("_metin") or "")
        return self.isler.fikirleri_soyle(p.get("konu"), zaman_araligi(S))

    # ================= Hafıza =================
    def _n_hafiza_kaydet(self, p):
        icerik = (p.get("icerik") or "").strip()
        if sade(icerik) in {"bunu", "sunu", "onu", "bunlari", "sunlari"}:
            icerik = ""
        if not icerik:
            def girdi(m):
                # ARYA 5.2: cevap yine "benim için not al. …" biçiminde gelirse yalnız notun kendisi kaydedilir
                from .niyet import coz
                n = coz(m, self.ayar.get("uyandirma_kelimeleri") or [])
                if n is not None and n.tur == "hafiza_kaydet" and (n.p.get("icerik") or "").strip():
                    m = n.p["icerik"]
                return self._not_kaydet(m, p.get("gecici"))
            def yeni_komut(S_):
                # ARYA 5.3: "Not al." → "Neyi aklımda tutayım?" → "Yarın 11'de kargonun geleceğini hatırlat" bir NOT
                # değil, hatırlatma isteğidir: normal yoldan işlenir (eskiden not olarak kaydediliyordu)
                if re.search(r"\b(hatirlat|alarm|uyandir|zamanlayici)", S_):
                    return True
                from .niyet import coz
                n = coz(S_, self.ayar.get("uyandirma_kelimeleri") or [])
                return n is not None and n.tur not in {"bilinmiyor", "hafiza_kaydet", "sohbet", "yz_sor", "vikipedi",
                                                       "web_ara", "site_ara", "hafiza_sor", "not_ara"}
            self._bekle("girdi", sure=60, fn=girdi, yeni_komut_mu=yeni_komut)
            from .yonetici import Yanit
            return Yanit("Neyi aklımda tutayım?", takip=True)
        return self._not_kaydet(icerik, p.get("gecici"))

    def _not_kaydet(self, icerik, gecici=False):
        kaynak = "Toplantı notu" if self.modlar.toplanti() else "Sesli komut"
        sonuc = self.isler.kaydet(icerik, gecici=bool(gecici), kaynak=kaynak)
        kategori, _, proje = sonuc
        return self.isler.kaydet_cevabi(kategori, proje, gecici=bool(gecici))

    def _n_hafiza_sor(self, p):
        soru = p.get("soru") or p.get("_metin") or ""
        cevap = self.isler.hafizadan_cevap(soru)
        if cevap:
            return cevap
        return "Bununla ilgili kayıtlı bir notum yok. Bir dahaki sefere 'şunu unutma' de, tutayım."

    def _n_hafiza_listele(self, p):
        return self.isler.notlari_oku(aralik=zaman_araligi(sade(p.get("_metin") or "")))

    def _n_hafiza_sil_son(self, p):
        r = self.isler.kayitlar(kategori="not", sinir=1)
        if not r:
            return "Silinecek bir not yok."
        return self._silme_onayi("kayitlar", r[0])

    def _n_hafiza_sil(self, p):
        aday = self.isler.silme_adayi(p.get("sorgu") or p.get("_metin") or "")
        if not aday:
            return "Hafızamda bununla eşleşen bir kayıt bulamadım. Hangi notu kastettiğini biraz daha açık söyler misin?"
        tablo, r = aday
        return self._silme_onayi(tablo, r)

    def _silme_onayi(self, tablo, r):
        metin = r.get("icerik") or r.get("aciklama") or r.get("baslik")
        kisa = metin if len(metin) < 120 else metin[:117] + "…"

        def evet():
            self.isler.sil_onayli(tablo, r["id"])
            return "Hafızadan çıkardım. Yanlışsa 'geri al' de; panelde çöp kutusundan da geri getirebilirsin."
        return self._sor_onay(f"Şu kaydı hafızadan çıkarayım mı: {kisa}? Çıkarmak için 'evet, sil' de.", evet,
                              eylem="sil", hedef=(tablo, r["id"]), kategori="hafiza")

    def _n_son_not(self, p):
        return self.isler.son_not()

    def _n_kararlar(self, p):
        return self.isler.kararlar()

    def _n_alisveris_ekle(self, p):
        if not (p.get("icerik") or "").strip():
            self._bekle("girdi", fn=self.isler.alisverise_ekle)
            from .yonetici import Yanit
            return Yanit("Neleri ekleyeyim?", takip=True)
        return self.isler.alisverise_ekle(p["icerik"])

    def _n_alisveris_listesi(self, p):
        return self.isler.alisveris_listesi()

    def _n_yedekle(self, p):
        yol, dogru = self.v.yedekle(neden="elle")
        if not dogru:
            return "Yedeği aldım ama doğrulamada sorun çıktı. Ayrıntıyı kayıt dosyasına yazdım."
        return f"Hafızanın yedeğini aldım ve doğruladım. Dosya: {yol.name}, ARYA klasöründeki yedekler klasöründe."

    # ================= Projeler =================
    def _proje_sec(self, metin):
        p, esitler = self.isler.proje_adiyla(metin)
        if p and len(esitler) > 1:
            return None, esitler
        if not p and self.isler.baglam.get("proje_id") and re.search(r"\b(bu|şu|su|o)\b", metin or "", re.I):
            return self.v.getir("projeler", self.isler.baglam["proje_id"]), []
        return p, []

    def _n_nerede_kaldik(self, p):
        return self.isler.nerede_kalmistik()

    def _n_proje_eksik(self, p):
        pid = self.isler.baglam.get("proje_id") or (self.isler.son_proje() or {}).get("id")
        if not pid:
            return "Hangi projeden bahsettiğini bilmiyorum. Önce 'Örnek projesine dön' gibi bir projeyi aç."
        return self.isler.proje_ozeti(pid, kisa=False)

    def _n_proje_kapat(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        proje, esitler = self._proje_sec(metin)
        if not proje:
            if esitler:
                return "Birden fazla proje eşleşti: " + ", ".join(e["ad"] for e in esitler[:3]) + ". Hangisi?"
            return "Hangi projeyi kastettiğini bulamadım."
        hedef = "arsiv" if re.search(r"ar[şs]iv", metin, re.I) else "tamamlandi"

        def evet():
            self.isler.proje_durum(proje["id"], hedef)
            return f"{proje['ad']} {DURUM_ADI[hedef]} olarak işaretlendi. Yanlışsa 'geri al' de."
        soz, onay = (("arşive alayım", "evet, arşivle") if hedef == "arsiv"
                     else ("tamamlandı olarak işaretleyeyim", "evet, tamamlandı"))
        return self._sor_onay(f"{proje['ad']} projesini {soz} mı? Onaylamak için '{onay}' de.", evet,
                              eylem="arsivle" if hedef == "arsiv" else "tamamla", hedef=("projeler", proje["id"]),
                              kategori="proje")

    def _n_proje_listesi(self, p):
        S = sade(p.get("sorgu") or "")
        pr = self.isler.projeler(dahil_arsiv=False)
        if False:  # COMMUNITY: kişisel kurum filtresi kaldırıldı
            pr = [x for x in pr if "ornek" in sade(x.get("kurum") or x.get("kategori") or "")]
        elif "kisisel" in S:
            pr = [x for x in pr if x.get("alan") == "kisisel"]
        if not pr:
            return "Kayıtlı proje bulamadım."
        son = [x for x in pr if x.get("son_calisma")][:3]
        metin = f"{len(pr)} proje kayıtlı."
        if son:
            metin += " En son çalıştıkların: " + ", ".join(x["ad"] for x in son) + "."
        if self.panel_ac:
            try:
                self.panel_ac("projeler", None)
                metin += " Tam listeyi panelde açtım."
            except Exception:
                pass
        return metin

    def _n_proje_ac(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        proje, esitler = self._proje_sec(metin)
        if not proje:
            if esitler:
                from .yonetici import Yanit
                self._bekle("secim", secenekler=[(e["ad"], (lambda e=e: self._proje_goster(e))) for e in esitler[:4]])
                return Yanit("Şu projeler eşleşti: " + ", ".join(e["ad"] for e in esitler[:4]) + ". Hangisi?",
                             takip=True)
            return "Bu adla bir proje bulamadım. Panelde Projelerim bölümünden yeni proje ekleyebilirsin."
        return self._proje_goster(proje)

    def _proje_goster(self, proje):
        self.isler.baglam["proje_id"] = proje["id"]
        self.v.olay("proje_acildi", f"Proje açıldı: {proje['ad']}", proje["id"], kaynak="kullanici")
        ozet = self.isler.proje_ozeti(proje["id"], kisa=self.modlar.konusma() != "ayrintili")
        if self.panel_ac:
            try:
                self.panel_ac("proje", proje["id"])
            except Exception:
                log.exception("Proje masası açılamadı")
        return ozet

    def _n_not_ara(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        proje, esitler = self.isler.proje_eslestir(metin)
        if proje and len(esitler) <= 1:
            r = self.isler.kayitlar(proje_id=proje["id"], sinir=50)
            r = [x for x in r if x["kategori"] != "alisveris"]
            if not r:
                return f"{proje['ad']} için kayıtlı bir not yok."
            self.isler.baglam["proje_id"] = proje["id"]
            self.isler.baglam["kayit"] = ("kayitlar", r[0]["id"])
            if p.get("son"):
                return f"{proje['ad']} ile ilgili son notun: {r[0]['icerik']}"
            return f"{proje['ad']} için {len(r)} kayıt var. " + " ".join(
                f"{i + 1}) {x['icerik'].rstrip('.')}." for i, x in enumerate(r[:3]))
        cevap = self.isler.hafizadan_cevap(metin, esik=0.4)
        return cevap or "Bununla ilgili bir not bulamadım."

    # ================= Bağlam / dosyalar =================
    def _baglam_dosyasi(self):
        adaylar = []
        if self.isler.baglam.get("dosya"):
            adaylar.append(self.isler.baglam["dosya"])
        if getattr(self.acici, "son_acilan", None):
            adaylar.append(self.acici.son_acilan)
        for y in adaylar:
            if y and Path(y).exists():
                return y
        return None

    def _n_baglam_dosya_ac(self, p):
        yol = self._baglam_dosyasi()
        if not yol:
            son = self.dizin.son_degisenler(1)
            if not son:
                return "Hangi dosyayı açacağımı bilmiyorum. Dosyanın adını söyler misin?"
            yol = son[0]["yol"]
        self.acici._ac_kaydet(yol)
        self.isler.baglam["dosya"] = yol
        self._dosya_olayi(yol)
        return f"{Path(yol).name} açılıyor."

    def _dosya_olayi(self, yol):
        """Açılan dosyayı (tahmini) bir projeyle ilişkilendirip çalışma geçmişine yazar."""
        try:
            proje, esitler = self.isler.proje_eslestir(str(Path(yol).with_suffix("")).replace("\\", " ").replace("/", " "))
            pid = proje["id"] if proje and len(esitler) <= 1 else None
            if pid:
                self.isler.baglam["proje_id"] = pid
                self.v.calistir("INSERT OR IGNORE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                                (pid, str(yol), "tahmin", simdi()))
            self.v.olay("dosya_acildi", f"Açıldı: {Path(yol).name}", pid, dosya=str(yol), kaynak="kullanici")
        except Exception:
            log.exception("Dosya olayı yazılamadı")

    def _n_dosya_ara(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        S = sade(metin)
        aralik = zaman_araligi(S)
        alan = self.modlar.alan() if ("sirket" in S or "is " in f"{S} ") else None
        if "kisisel" in S:
            alan = "kisisel"
        if not self.dizin.hazir.is_set():
            return "Dosya dizinini hâlâ hazırlıyorum; ilk tarama birkaç dakika sürebilir. Birazdan tekrar dener misin?"
        sonuc = self.dizin.ara(metin, aralik=aralik[:2] if aralik else None, alan=alan, sinir=5)
        if not sonuc:
            ek = f" {aralik[2]} içinde" if aralik else ""
            return f"Dizinlenen klasörlerde{ek} uygun bir dosya bulamadım."
        self.isler.baglam["dosya"] = sonuc[0]["yol"]
        self.isler.baglam["arama"] = sonuc

        def satir(r):
            t = dt.datetime.fromtimestamp(r["mtime"])
            klasor = Path(r["klasor"]).name
            ek = " (içeriğinde geçiyor)" if r["eslesme"] == "içerik" else ""
            return f"{r['ad']}, {klasor} klasöründe, {t.day} {AYLAR[t.month - 1]}{ek}"
        if len(sonuc) == 1:
            return f"Buldum: {satir(sonuc[0])}. Açmamı istersen 'onu aç' de."
        return (f"{len(sonuc)} dosya buldum. En uygun: {satir(sonuc[0])}. Diğerleri: " +
                "; ".join(r["ad"] for r in sonuc[1:3]) + ". Açmamı istersen 'onu aç' de.")

    def _n_ekran_goruntusu(self, p):
        if os.name != "nt":
            return "Ekran görüntüsünü yalnızca Windows'ta alabilirim."
        import ctypes
        u = ctypes.windll.user32
        VK_LWIN, VK_SNAPSHOT, KEYUP = 0x5B, 0x2C, 0x0002
        u.keybd_event(VK_LWIN, 0, 0, 0)
        u.keybd_event(VK_SNAPSHOT, 0, 0, 0)
        u.keybd_event(VK_SNAPSHOT, 0, KEYUP, 0)
        u.keybd_event(VK_LWIN, 0, KEYUP, 0)
        self.v.olay("ekran", "Ekran görüntüsü alındı", kaynak="kullanici")
        return "Ekran görüntüsünü aldım; Resimler klasöründeki Ekran Görüntüleri'ne kaydedildi."

    # ================= Sürüm kilidi =================
    def _hedef_dosya(self, metin, kalip_kelimeler):
        s = sade(metin)
        kalan = [t for t in s.split() if t not in kalip_kelimeler]
        if kalan and self.dizin.hazir.is_set():
            r = self.dizin.ara(" ".join(kalan), sinir=1, icerik_ile=False)
            if r and r[0]["puan"] >= 0.9:
                return r[0]["yol"]
        return self._baglam_dosyasi()

    def _n_kilitle(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        yol = self._hedef_dosya(metin, {"bu", "surumu", "surumunu", "kilitle", "kilitler", "misin", "onayli", "olarak",
                                        "koruma", "altina", "al", "dosyayi", "dosyasini", "son", "hali", "halini", "su"})
        if not yol:
            return ("Hangi dosyayı kilitleyeceğimi bilmiyorum. Önce dosyayı aç ya da bul, sonra 'bu sürümü kilitle' de. "
                    "Panelden de kilitleyebilirsin.")
        try:
            k, yeni = self.kilitler.kilitle(yol, proje_id=self.isler.baglam.get("proje_id"))
        except FileNotFoundError:
            return "Dosyayı bulamadım; taşınmış olabilir."
        if not yeni:
            return f"{Path(yol).name} zaten bu hâliyle kilitli."
        return (f"{Path(yol).name} onaylı sürüm olarak kilitlendi. Bir kopyasını sakladım; değişirse haber veririm. "
                "Dosyayı hiçbir zaman kendiliğimden eski hâline döndürmem.")

    def _n_kilit_fark(self, p):
        yol = self._baglam_dosyasi()
        k = self.kilitler.bul(yol) if yol else None
        if k:
            self.isler.baglam["kilit"] = k["id"]
            return self.kilitler.sesli_fark(k)
        degisen = []
        for kk in self.kilitler.liste():
            f = self.kilitler.kontrol(kk)
            if f["durum"] != "ayni":
                degisen.append(kk["ad"])
        if yol and not k:
            ek = (" Kilitli dosyalardan değişenler: " + ", ".join(degisen) + ".") if degisen else ""
            return (f"{Path(yol).name} kilitli değil; karşılaştıracağım onaylı bir sürüm yok. 'Bu sürümü kilitle' "
                    "dersen bundan sonrasını takip ederim." + ek)
        if degisen:
            return "Onaylı sürümünden sonra değişen kilitli dosyalar: " + ", ".join(degisen) + ". Ayrıntı panelde."
        return "Kilitli dosyalarının hiçbiri değişmemiş." if self.kilitler.liste() else "Henüz kilitlenmiş bir dosya yok."

    # ================= Bilgi Kütüphanesi =================
    def _n_teknik_soru(self, p):
        return self.kutuphane.cevapla(p.get("soru") or p.get("_metin") or "")

    def _n_son_kaynak(self, p):
        return self.kutuphane.son_kaynak()

    # ================= Zaman aralıklı özetler =================
    def _n_ne_konustuk(self, p):
        a = zaman_araligi(sade(p.get("_metin") or "")) or (dt.date.today(), dt.date.today(), "bugün")
        return self.isler.ne_konustuk(a)

    def _n_ne_calistim(self, p):
        a = zaman_araligi(sade(p.get("_metin") or "")) or (dt.date.today(), dt.date.today(), "bugün")
        metin = self.isler.ne_ustunde_calistim(a)
        try:
            d = self.dizin.degisen_dosyalar(a[0], a[1], sinir=200)
            if d:
                metin += f" Ayrıca dizinlenen klasörlerinde bu aralıkta {len(d)} dosya değişmiş; en sonuncusu {d[0]['ad']}."
        except Exception:
            pass
        return metin
