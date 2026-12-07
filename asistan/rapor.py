"""Akıllı sabah brifingi, yarının planı, gün sonu raporu ve haftalık özet.
Kaynak ayrımı: 'sistem gözlemi' (ARYA'nın gördüğü) ile 'senin kayıtların' (senin söylediğin) ayrı yazılır.
ARYA görmediği bir işi tamamlanmış göstermez."""

import datetime as dt
import html
import json
import logging
import random
import re
import zipfile
from pathlib import Path

from . import brifing as brf
from .isler import _tarih_metni
from .turkce import AYLAR, GUNLER, tarih_soyle
from .yollar import KOK, durum_oku, durum_yaz

AYLAR_KISA = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
log = logging.getLogger("arya.rapor")
RAPOR_KLASORU = KOK / "raporlar"


def _zaman_kisa(ts):
    t = dt.datetime.fromtimestamp(ts)
    return f"{t.hour}:{t.minute:02d}"



def _tarih_dilli(gun):
    from .dil import ingilizce
    if ingilizce():
        from .ingilizce import tarih_en
        return tarih_en(gun)
    return tarih_soyle(gun)

class Raporlar:
    def __init__(self, ayar, isler, modlar, zaman=None, dizin=None):
        self.ayar = ayar
        self.i = isler
        self.v = isler.v
        self.m = modlar
        self.zaman = zaman      # Zamanlayicilar
        self.dizin = dizin      # dosya dizini (varsa)

    # ---------------- Hava (önbellekli) ----------------
    def hava(self, yer=None, gun=0):
        """Hava durumu. yer=None → varsayılan konum. Başka şehir sorusu varsayılanı değiştirmez.
        Önbellek konuma bağlıdır; çevrimdışıyken yalnızca AYNI konumun son bilgisi tarihiyle söylenir."""
        from . import konum
        varsayilan = konum.varsayilan(self.ayar)
        k = varsayilan
        if yer:
            try:
                k = yer if isinstance(yer, dict) else konum.coz(self.ayar, yer)
            except Exception as e:
                ad = yer if isinstance(yer, str) else yer.get("ad")
                if self.m.yerel_mi() or type(e).__name__ == "AgKapali":
                    return f"Çevrimdışı moddayım; {ad} için konum ve hava bilgisine ulaşamıyorum."
                log.warning("Konum bulunamadı: %s", type(e).__name__)
                return f"{ad} diye bir yer bulamadım. Şehri ya da ilçeyi biraz farklı söyler misin?"
        anah = konum.anahtar(k)
        if not self.m.yerel_mi():
            try:
                metin = brf.hava_durumu(k, gun)
                kayit = {"konum": anah, "zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "metin": metin}
                if anah == konum.anahtar(varsayilan) and gun == 0:
                    durum_yaz(son_hava=kayit)
                else:
                    onb = durum_oku().get("hava_onbellek") or {}
                    onb[f"{anah}|{gun}"] = kayit
                    durum_yaz(hava_onbellek=dict(list(onb.items())[-6:]))
                return metin
            except Exception as e:
                log.warning("Hava durumu alınamadı: %s", type(e).__name__)
        d = durum_oku()
        son = d.get("son_hava") if (anah == konum.anahtar(varsayilan) and gun == 0) else \
            (d.get("hava_onbellek") or {}).get(f"{anah}|{gun}")
        neden = "Çevrimdışı moddayım" if self.m.yerel_mi() else "Şu an hava durumuna ulaşamıyorum"
        if son and son.get("konum") == anah:
            t = dt.datetime.strptime(son["zaman"], "%Y-%m-%d %H:%M")
            ne = "bugün" if t.date() == dt.date.today() else f"{t.day} {AYLAR[t.month - 1]}"
            return f"{neden}. {k['ad']} için son kayıtlı bilgi {ne} saat {t.hour}:{t.minute:02d} tarihli: {son['metin']}"
        return f"{neden} ve {k['ad']} için kayıtlı bir hava bilgisi yok."

    # ---------------- Hatırlatmalar ----------------
    def gun_hatirlatmalari(self, gun):
        h = durum_oku().get("hatirlatmalar") or []
        sonuc = []
        for x in h:
            t = dt.datetime.fromtimestamp(x["bitis"])
            if t.date() == gun:
                sonuc.append((t, x.get("mesaj") or "alarm"))
        return sorted(sonuc)

    # ---------------- Sabah brifingi ----------------
    def brifing_en(self, ayrintili=False):
        """İngilizce günün özeti (Community Edition). Türkiye'ye özgü günler ve TL kurları okunmaz."""
        from .ingilizce import DAY, MONTH, yanit_cevir
        simdi = dt.datetime.now()
        bugun = simdi.date()
        alan = self.m.alan()
        ad = (self.ayar.get("hitap") or "").strip()
        s = simdi.hour
        selam = "Good morning" if 5 <= s < 12 else "Good afternoon" if 12 <= s < 17 else "Good evening" if s < 22 \
            else "Good night"
        parca = [f"{selam}{', ' + ad if ad else ''}! Today is {DAY[bugun.weekday()]}, {MONTH[bugun.month - 1]} {bugun.day}."]
        hava = yanit_cevir(self.hava() or "")
        if not ayrintili:
            hava = re.sub(r" Today's high is [^.]*degrees\.", "", hava)
        if hava and not re.search(r"[çğıöşüÇĞİÖŞÜ]", hava):
            parca.append(hava)
        hat = [(t, m) for t, m in self.gun_hatirlatmalari(bugun) if t > simdi]
        if hat:
            t, m = hat[0]
            parca.append(f"You have {len(hat)} reminder{'s' if len(hat) != 1 else ''} today. "
                         f"The first one is at {t.hour}:{t.minute:02d}: {m}.")
        sirali = self.i.sirali_gorevler(alan=alan)
        gecikmis = [g for g in sirali if g.get("son_tarih") and g["son_tarih"][:10] < bugun.isoformat()]
        bugunku = [g for g in sirali if g.get("son_tarih") and g["son_tarih"][:10] == bugun.isoformat()]
        if sirali:
            ozet = f"You have {len(sirali)} open task{'s' if len(sirali) != 1 else ''}"
            if bugunku:
                ozet += f", {len(bugunku)} due today"
            if gecikmis:
                ozet += f", {len(gecikmis)} overdue"
            parca.append(ozet + ".")
        sp = self.i.son_proje()
        if sp and (not alan or sp.get("alan") == alan):
            acik = sorted(self.i.acik_gorevler(proje_id=sp["id"]), key=self.i.puan, reverse=True)
            parca.append(f"There's an unfinished task in {sp['ad']}: {acik[0]['baslik']}." if acik
                         else f"You last worked on {sp['ad']}.")
        gecici = [k for k in self.i.kayitlar(sinir=50) if k.get("gecici_bitis")]
        if gecici:
            parca.append("Keeping in mind for today: " + "; ".join(k["icerik"] for k in gecici[:3]) + ".")
        if sirali:
            parca.append(f"I suggest starting the day with: {sirali[0]['baslik']}.")
        elif not sp:
            parca.append("You have no tasks yet. Say “add task: …” to plan your day.")
        durum_yaz(son_brifing=bugun.isoformat())
        return " ".join(p for p in parca if p)

    def brifing(self, ayrintili=False):
        from .dil import ingilizce
        if ingilizce():
            return self.brifing_en(ayrintili)
        simdi = dt.datetime.now()
        bugun = simdi.date()
        alan = self.m.alan()
        ad = self.ayar.get("hitap") or ""
        selam = brf.selam(simdi, ad)
        parca = [f"{selam}! Bugün {tarih_soyle(bugun, yil=False)}."]
        hava = self.hava()
        if not ayrintili:
            hava = re.sub(r" Gün içinde en yüksek [^.]*derece\.", "", hava)
        parca.append(hava)
        # Hatırlatmalar / ajanda
        hat = self.gun_hatirlatmalari(bugun)
        hat = [(t, m) for t, m in hat if t > simdi]
        if hat:
            ilk = hat[0]
            parca.append(f"Bugün {len(hat)} hatırlatman var. İlki saat {ilk[0].hour}:{ilk[0].minute:02d}: {ilk[1]}.")
        # Görevler
        sirali = self.i.sirali_gorevler(alan=alan)
        gecikmis = [g for g in sirali if g.get("son_tarih") and g["son_tarih"][:10] < bugun.isoformat()]
        bugunku = [g for g in sirali if g.get("son_tarih") and g["son_tarih"][:10] == bugun.isoformat()]
        if sirali:
            ozet = f"{len(sirali)} açık işin var"
            if bugunku:
                ozet += f", {len(bugunku)} tanesinin teslimi bugün"
            if gecikmis:
                ozet += f", {len(gecikmis)} tanesinin süresi geçmiş"
            parca.append(ozet + ".")
        # Yarım kalan
        sp = self.i.son_proje()
        if sp and (not alan or sp.get("alan") == alan):
            acik = sorted(self.i.acik_gorevler(proje_id=sp["id"]), key=self.i.puan, reverse=True)
            if acik:
                parca.append(f"{sp['ad']} projesinde yarım kalan bir iş var: {acik[0]['baslik']}.")
            else:
                parca.append(f"En son {sp['ad']} üzerinde çalışmıştın.")
        # Yaklaşan teslimler
        yakin = [g for g in sirali if g.get("son_tarih") and 0 < (dt.date.fromisoformat(g["son_tarih"][:10]) - bugun).days <= 3]
        if yakin and ayrintili:
            parca.append("Yaklaşan teslimler: " + "; ".join(
                f"{g['baslik']} {_tarih_metni(g['son_tarih'])}" for g in yakin[:3]) + ".")
        # Geçici notlar
        gecici = [k for k in self.i.kayitlar(sinir=50) if k.get("gecici_bitis")]
        if gecici:
            parca.append("Bugün için aklımda tuttuğum: " + "; ".join(k["icerik"] for k in gecici[:3]) + ".")
        # Özel günler
        ozel = brf.ozel_gunler_cumlesi(bugun, 3 if not ayrintili else int(self.ayar.get("ozel_gun_onceden_haber_gun") or 7))
        if ozel:
            parca.append(ozel)
        if self.ayar.get("brifing_doviz", True) and self.m.internet_var():
            try:
                from . import bilgi
                d = bilgi.doviz_cumlesi()
                if d:
                    parca.append(f"{bilgi.SON_KAYNAK} kurları: " + d[0].lower() + d[1:])
            except Exception:
                log.exception("Döviz")
        if ayrintili and self.ayar.get("brifing_haber", True) and self.m.internet_var() and self.ayar.get("haber_rss"):
            try:
                from . import bilgi
                h = bilgi.haber_basliklari(self.ayar["haber_rss"], 3)
                if h:
                    parca.append(f"{self.ayar.get('haber_kaynagi_adi') or 'Haber'} başlıkları: " + ". ".join(h) + ".")
            except Exception:
                log.exception("Haber")
        # Öneri
        if sirali:
            parca.append(random.choice(["İstersen önce {} ile başlayalım.", "Bence güne {} ile başlayabiliriz.",
                                        "İlk iş olarak {} uygun görünüyor."]).format(sirali[0]["baslik"]))
        elif not sp:
            parca.append("Henüz görev kaydın yok. 'Görev ekle' diyerek gününü planlayabiliriz.")
        durum_yaz(son_brifing=bugun.isoformat())
        return " ".join(p for p in parca if p)

    def brifing_veri(self):  # noqa: D401
        """Panel ana sayfası için."""
        bugun = dt.date.today()
        alan = self.m.alan()
        sirali = self.i.sirali_gorevler(alan=alan)
        sp = self.i.son_proje()
        son = durum_oku().get("son_hava")
        return {
            "tarih": _tarih_dilli(bugun),
            "hava": son,
            "hatirlatmalar": [{"saat": f"{t.hour}:{t.minute:02d}", "mesaj": m} for t, m in self.gun_hatirlatmalari(bugun)],
            "oncelikler": sirali[:3],
            "diger_gorev_sayisi": max(0, len(sirali) - 3),
            "son_proje": sp,
            "son_proje_gorev": (sorted(self.i.acik_gorevler(proje_id=sp["id"]), key=self.i.puan, reverse=True)[:1]
                                if sp else []),
            "ozel_gunler": [{"tarih": t.isoformat(), "ad": a, "kalan": (t - bugun).days}
                            for t, a in brf.ozel_gunler_dilli(brf.gunleri_listele(bugun, 30))][:6],
            "gecici": [k for k in self.i.kayitlar(sinir=50) if k.get("gecici_bitis")],
            "modlar": self.m.ozet(),
        }

    # ---------------- Yarın ----------------
    def yarin(self):
        yarin = dt.date.today() + dt.timedelta(days=1)
        parca = [f"Yarın {GUNLER[yarin.weekday()]}, {yarin.day} {AYLAR[yarin.month - 1]}."]
        hat = self.gun_hatirlatmalari(yarin)
        if hat:
            parca.append("Hatırlatmalar: " + "; ".join(f"{t.hour}:{t.minute:02d} {m}" for t, m in hat) + ".")
        sirali = self.i.sirali_gorevler(alan=self.m.alan())
        teslim = [g for g in sirali if (g.get("son_tarih") or "")[:10] == yarin.isoformat()]
        if teslim:
            parca.append("Yarın teslimi olanlar: " + "; ".join(g["baslik"] for g in teslim) + ".")
        oz = [x for t, x in brf.gunleri_listele(yarin, 0)]
        if oz:
            parca.append("Yarın " + " ve ".join(oz) + ".")
        if sirali:
            parca.append("Öncelik sırası: " + "; ".join(g["baslik"] for g in sirali[:3]) + ".")
        if len(parca) == 1:
            parca.append("Yarın için kayıtlı bir hatırlatma ya da görev yok.")
        return " ".join(parca)

    # ---------------- Gün sonu ----------------
    def gun_verisi(self, gun=None):
        gun = gun or dt.date.today()
        g = gun.isoformat()
        olay = self.v.sorgu("SELECT * FROM olaylar WHERE substr(zaman,1,10)=? ORDER BY zaman", (g,))
        projeler = self.i.calisilan_projeler(gun, gun)
        tamamlanan = self.v.listele("gorevler", "durum='tamamlandi' AND substr(tamamlanma,1,10)=?", (g,), sinir=100)
        yeni_not = [k for k in self.v.listele("kayitlar", "substr(olusturma,1,10)=?", (g,), sinir=200)
                    if not (k.get("kaynak") or "").startswith("Kullanıcı talimatı")]
        yeni_fikir = self.v.listele("fikirler", "substr(olusturma,1,10)=?", (g,), sinir=100)
        sirali = self.i.sirali_gorevler()
        yakin = [x for x in sirali if x.get("son_tarih") and
                 0 <= (dt.date.fromisoformat(x["son_tarih"][:10]) - gun).days <= 3]
        degisen = []
        if self.dizin:
            try:
                degisen = self.dizin.degisen_dosyalar(gun, gun, sinir=15)
            except Exception:
                log.exception("Değişen dosyalar")
        kaydedilmemis = []
        try:
            from .sistem import kaydedilmemis_pencereler
            kaydedilmemis = kaydedilmemis_pencereler()
        except Exception:
            pass
        son_yedek = self.v.meta("son_yedek")
        return {"tarih": g, "olaylar": olay, "projeler": projeler, "tamamlanan": tamamlanan, "notlar": yeni_not,
                "fikirler": yeni_fikir, "acik": sirali, "yakin": yakin, "degisen_dosyalar": degisen,
                "kaydedilmemis": kaydedilmemis, "son_yedek": son_yedek}

    def hatirlatma_ozeti(self, simdi=None):
        """ARYA 5: gün sonunda kapanmamış hatırlatmalar ve yarının ilk hatırlatması (kısa cümleler)."""
        simdi = simdi or dt.datetime.now()
        bas = simdi.replace(hour=0, minute=0, second=0, microsecond=0)
        parca = []
        try:
            acik = self.v.sorgu("SELECT mesaj, bitis, durum FROM hatirlatmalar WHERE durum IN ('tetiklendi','ertelendi') "
                                "AND COALESCE(ilk_bitis, bitis) BETWEEN ? AND ? ORDER BY bitis",
                                (bas.timestamp(), simdi.timestamp()))
            yarin_bas = bas + dt.timedelta(days=1)
            yarin = self.v.sorgu("SELECT mesaj, bitis FROM hatirlatmalar WHERE durum IN ('bekliyor','ertelendi') "
                                 "AND bitis BETWEEN ? AND ? ORDER BY bitis",
                                 (yarin_bas.timestamp(), (yarin_bas + dt.timedelta(days=1)).timestamp()))
        except Exception:
            return parca
        if acik:
            adlar = [(h["mesaj"] or "adsız hatırlatma") + (" (ertelendi)" if h["durum"] == "ertelendi" else "")
                     for h in acik[:3]]
            parca.append(f"Bugün {len(acik)} hatırlatma kapanmadı: " + "; ".join(adlar) +
                         ". Hallettiysen 'hallettim' demen ya da panelden kapatman yeterli.")
        if yarin:
            t = dt.datetime.fromtimestamp(yarin[0]["bitis"])
            parca.append(f"Yarın {len(yarin)} hatırlatman var; ilki saat {t.hour:02d}.{t.minute:02d}"
                         + (f": {yarin[0]['mesaj']}." if yarin[0]["mesaj"] else "."))
        return parca

    def gun_sonu(self, kaydet=True):
        d = self.gun_verisi()
        parca = []
        if d["projeler"]:
            parca.append(f"Bugün {len(d['projeler'])} projeyle ilgili kayıt var: " +
                         ", ".join(p["ad"] for p in d["projeler"][:3]) + ".")
        if d["tamamlanan"]:
            parca.append(f"{len(d['tamamlanan'])} görevi tamamlandı olarak işaretledin.")
        if d["notlar"] or d["fikirler"]:
            parca.append(f"{len(d['notlar'])} yeni not ve {len(d['fikirler'])} yeni fikir kaydettin.")
        if d["degisen_dosyalar"]:
            parca.append(f"Dizinlenen klasörlerinde bugün {len(d['degisen_dosyalar'])} dosya değişmiş.")
        if d["acik"]:
            parca.append(f"{len(d['acik'])} iş açık. Yarın için önceliğim: {d['acik'][0]['baslik']}.")
        if d["yakin"]:
            parca.append("Yaklaşan teslim: " + "; ".join(f"{g['baslik']} {_tarih_metni(g['son_tarih'])}"
                                                         for g in d["yakin"][:2]) + ".")
        parca.extend(self.hatirlatma_ozeti())
        if d["kaydedilmemis"]:
            parca.append("Kaydedilmemiş olabilecek pencereler var: " + ", ".join(d["kaydedilmemis"][:3]) +
                         ". Kapatmadan önce bir kontrol et.")
        if not d["son_yedek"]:
            parca.append("Hafızanın henüz yedeği yok; 'hafızayı yedekle' dersen hemen alırım.")
        elif (dt.datetime.now() - dt.datetime.fromisoformat(d["son_yedek"])).days >= 7:
            parca.append("Hafızanın yedeği bir haftadan eski; 'hafızayı yedekle' dersen hemen alırım.")
        if not parca:
            parca.append("Bugün için kayıtlı bir çalışma görünmüyor.")
        metin = " ".join(parca)
        if kaydet:
            try:
                self.kaydet("gun", d, metin)
            except Exception:
                log.exception("Gün sonu raporu kaydedilemedi")
        return "Tamamdır. " + metin + " Raporu kaydettim; panelde Günlük Raporlar'da duruyor."

    # ---------------- Haftalık ----------------
    def hafta_verisi(self, bas=None):
        bugun = dt.date.today()
        bas = bas or (bugun - dt.timedelta(days=bugun.weekday()))
        bit = bugun
        b, e = bas.isoformat(), bit.isoformat()
        return {
            "bas": b, "bit": e,
            "tamamlanan": self.v.listele("gorevler", "durum='tamamlandi' AND substr(tamamlanma,1,10) BETWEEN ? AND ?", (b, e), sinir=200),
            "projeler": self.i.calisilan_projeler(bas, bit),
            "fikirler": self.v.listele("fikirler", "substr(olusturma,1,10) BETWEEN ? AND ?", (b, e), sinir=200),
            "kararlar": self.v.listele("kayitlar", "kategori='karar' AND substr(olusturma,1,10) BETWEEN ? AND ?", (b, e), sinir=100),
            "acik": self.i.sirali_gorevler(),
        }

    def _tablo(self, ad):
        try:
            return bool(self.v.sorgu("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (ad,)))
        except Exception:
            return False

    def hafta_ek_verisi(self, bas, bit):
        """Haftalık değerlendirme için ARYA 4 ekleri: geciken işler, kesinleşen sürümler, değişen yazılım projeleri."""
        b, e = bas.isoformat(), bit.isoformat()
        ek = {"geciken": [], "kesinlesen": [], "gelistirme": []}
        try:
            ek["geciken"] = self.v.sorgu("SELECT baslik, son_tarih FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' "
                                         "AND son_tarih IS NOT NULL AND son_tarih!='' AND substr(son_tarih,1,10) < ? "
                                         "ORDER BY son_tarih LIMIT 20", (dt.date.today().isoformat(),))
        except Exception:
            pass
        if self._tablo("kilitler"):
            ek["kesinlesen"] = self.v.sorgu("SELECT ad, onay_tarihi FROM kilitler WHERE substr(onay_tarihi,1,10) BETWEEN ? AND ? "
                                            "ORDER BY onay_tarihi DESC LIMIT 20", (b, e))
        if self._tablo("gelistirme"):
            t0 = dt.datetime.combine(bas, dt.time()).timestamp()
            ek["gelistirme"] = self.v.sorgu("SELECT ad, son_degisim FROM gelistirme WHERE son_degisim >= ? "
                                            "ORDER BY son_degisim DESC LIMIT 10", (t0,))
        return ek

    def haftalik(self, kaydet=True):
        """Haftalık değerlendirme. Hafta başındaysak (Pzt–Çar) son 7 güne bakar; yalnızca kayıtlı veriden konuşur."""
        bugun = dt.date.today()
        hafta_basi = bugun - dt.timedelta(days=bugun.weekday())
        erken = bugun.weekday() < 3
        bas = bugun - dt.timedelta(days=6) if erken else hafta_basi
        d = self.hafta_verisi(bas)
        d.update(self.hafta_ek_verisi(bas, bugun))
        kisa = lambda g: f"{g.day} {AYLAR_KISA[g.month - 1]}"
        giris = (f"Bu hafta henüz başında olduğu için son 7 güne baktım ({kisa(bas)}–{kisa(bugun)}). " if erken
                 else "Bu hafta: ")
        parca = [f"{len(d['tamamlanan'])} görev tamamlandı" +
                 (" (" + "; ".join(g["baslik"] for g in d["tamamlanan"][:3]) + ")" if d["tamamlanan"] else "") + "."]
        if d["geciken"]:
            parca.append(f"Teslimi geçmiş {len(d['geciken'])} iş var: " + "; ".join(g["baslik"] for g in d["geciken"][:3]) + ".")
        if d["projeler"]:
            parca.append("En çok ilgilendiğin projeler: " + ", ".join(p["ad"] for p in d["projeler"][:3]) + ".")
        if d["kararlar"]:
            parca.append(f"{len(d['kararlar'])} karar kaydedildi: " +
                         "; ".join((k.get("icerik") or "")[:70] for k in d["kararlar"][:3]) + ".")
        if d["kesinlesen"]:
            parca.append(f"{len(d['kesinlesen'])} sürüm kesinleştirildi: " + ", ".join(k["ad"] or "?" for k in d["kesinlesen"][:3]) + ".")
        if d["gelistirme"]:
            parca.append("Değişiklik görülen yazılım projeleri: " + ", ".join(g["ad"] for g in d["gelistirme"][:4]) + ".")
        if d["fikirler"]:
            parca.append(f"{len(d['fikirler'])} yeni fikir kaydettin.")
        if d["acik"]:
            parca.append(f"{len(d['acik'])} iş açık. Öncelik önerim: " + "; ".join(g["baslik"] for g in d["acik"][:3]) + ".")
        if not any(d[k] for k in ("tamamlanan", "geciken", "projeler", "kararlar", "kesinlesen", "gelistirme", "fikirler", "acik")):
            parca.append("ARYA'da bu döneme ait kayıtlı iş, karar ya da kesinleşen sürüm yok. ARYA yalnızca kendisine "
                         "söylenen ve dizinde görünen işleri bilir; e-posta ya da toplantılarını göremez.")
        metin = giris + " ".join(parca)
        if kaydet:
            try:
                self.kaydet("hafta", d, metin)
            except Exception:
                log.exception("Haftalık rapor kaydedilemedi")
        return metin + " Ayrıntılı raporu panelde görebilirsin."

    # ---------------- Kaydet ve dışa aktar ----------------
    def kaydet(self, tur, veri, ozet):
        tarih = veri.get("tarih") or veri.get("bit") or dt.date.today().isoformat()
        icerik = json.dumps(veri, ensure_ascii=False, default=str)
        mevcut = self.v.sorgu("SELECT id FROM raporlar WHERE tur=? AND tarih=?", (tur, tarih))
        if mevcut:
            self.v.calistir("UPDATE raporlar SET ozet=?, icerik=?, olusturma=? WHERE id=?",
                            (ozet, icerik, dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), mevcut[0]["id"]))
            rid = mevcut[0]["id"]
        else:
            rid = self.v.ekle("raporlar", tur=tur, tarih=tarih, ozet=ozet, icerik=icerik,
                              olusturma=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.disa_aktar(rid, ("md",))
        return rid

    def rapor_satirlari(self, rapor):
        veri = json.loads(rapor["icerik"] or "{}")
        tur = rapor["tur"]
        baslik = ("Gün sonu raporu — " if tur == "gun" else "Haftalık özet — ") + rapor["tarih"]
        bolumler = [("Özet", [rapor.get("ozet") or ""])]
        if veri.get("projeler"):
            bolumler.append(("Çalışılan projeler (kayıtlarına göre)",
                             [f"{p['ad']} — {p['adet']} kayıt" for p in veri["projeler"]]))
        if veri.get("tamamlanan"):
            bolumler.append(("Tamamlanan görevler (senin işaretlediklerin)", [g["baslik"] for g in veri["tamamlanan"]]))
        if veri.get("notlar"):
            bolumler.append(("Yeni notlar (senin kayıtların)", [n["icerik"] for n in veri["notlar"]]))
        if veri.get("fikirler"):
            bolumler.append(("Yeni fikirler", [f["baslik"] for f in veri["fikirler"]]))
        if veri.get("kararlar"):
            bolumler.append(("Önemli kararlar", [k["icerik"] for k in veri["kararlar"]]))
        if veri.get("degisen_dosyalar"):
            bolumler.append(("Değişen dosyalar (sistem gözlemi)",
                             [f"{d['ad']} — {d.get('klasor', '')}" for d in veri["degisen_dosyalar"]]))
        if veri.get("kaydedilmemis"):
            bolumler.append(("Kaydedilmemiş olabilecek pencereler (sistem gözlemi, tahmini)", veri["kaydedilmemis"]))
        if veri.get("acik"):
            bolumler.append(("Açık işler (öncelik sırasıyla)",
                             [g["baslik"] + (f" — teslim {g['son_tarih'][:10]}" if g.get("son_tarih") else "")
                              for g in veri["acik"][:15]]))
        if veri.get("yakin"):
            bolumler.append(("Yaklaşan teslimler", [f"{g['baslik']} — {g['son_tarih'][:10]}" for g in veri["yakin"]]))
        return baslik, bolumler

    def disa_aktar(self, rid, bicimler=("md", "html", "docx")):
        r = self.v.getir("raporlar", rid)
        if not r:
            return []
        baslik, bolumler = self.rapor_satirlari(r)
        RAPOR_KLASORU.mkdir(parents=True, exist_ok=True)
        ad = f"{r['tarih']}_{'gun_sonu' if r['tur'] == 'gun' else 'haftalik'}"
        yollar = []
        if "md" in bicimler:
            satir = [f"# {baslik}", ""]
            for b, maddeler in bolumler:
                satir += [f"## {b}", ""] + [f"- {m}" for m in maddeler if m] + [""]
            p = RAPOR_KLASORU / f"{ad}.md"
            p.write_text("\n".join(satir), "utf-8")
            yollar.append(str(p))
        if "html" in bicimler:
            govde = "".join(f"<h2>{html.escape(b)}</h2><ul>" + "".join(f"<li>{html.escape(str(m))}</li>" for m in maddeler if m)
                            + "</ul>" for b, maddeler in bolumler)
            p = RAPOR_KLASORU / f"{ad}.html"
            p.write_text(f"<!DOCTYPE html><html lang='tr'><meta charset='utf-8'><title>{html.escape(baslik)}</title>"
                         "<style>body{font-family:Segoe UI,Arial,sans-serif;max-width:760px;margin:40px auto;color:#111;"
                         "line-height:1.5}h1{font-size:22px}h2{font-size:16px;margin-top:24px;border-bottom:1px solid #ddd}"
                         "</style><h1>" + html.escape(baslik) + "</h1>" + govde + "</html>", "utf-8")
            yollar.append(str(p))
        if "docx" in bicimler:
            p = RAPOR_KLASORU / f"{ad}.docx"
            basit_docx(p, baslik, bolumler)
            yollar.append(str(p))
        return yollar


def basit_docx(yol, baslik, bolumler):
    """Ek kütüphane gerektirmeyen, Word'ün açabildiği sade bir .docx yazar."""
    def p(metin, stil=None):
        s = f'<w:pPr><w:pStyle w:val="{stil}"/></w:pPr>' if stil else ""
        return f'<w:p>{s}<w:r><w:t xml:space="preserve">{html.escape(str(metin))}</w:t></w:r></w:p>'
    govde = p(baslik, "Title")
    for b, maddeler in bolumler:
        govde += p(b, "Heading1") + "".join(p("• " + str(m)) for m in maddeler if m)
    belge = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
             f'<w:body>{govde}<w:sectPr/></w:body></w:document>')
    stiller = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
               '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:style>'
               '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
               '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
               '<w:pPr><w:spacing w:before="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style></w:styles>')
    with zipfile.ZipFile(yol, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>')
        z.writestr("word/_rels/document.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '</Relationships>')
        z.writestr("word/document.xml", belge)
        z.writestr("word/styles.xml", stiller)
    return Path(yol)
