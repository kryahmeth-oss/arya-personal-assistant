"""Bilgi Kütüphanesi: senin seçtiğin kataloglar, teknik föyler ve sunumlar üzerinden soru-cevap.

Kurallar:
- Teknik değerleri (sıcaklık, yoğunluk, ısı iletkenliği, yangın sınıfı, ölçü, ürün kodu...) yalnızca bu belgelerden
  okur; bulamazsa tahmin etmez, uydurmaz.
- Cevabın hangi dosyadan, hangi sayfadan geldiğini söyler.
- Farklı belgelerde farklı değerler varsa bunu açıkça bildirir.
- Senin açıkça verdiğin kurallar (Kullanıcı talimatı) ayrı bir kaynak olarak gösterilir."""

import datetime as dt
import logging
import re
import threading
from pathlib import Path

from .dizin import alinti_bul
from .hafiza import anahtar_kelimeler
from .turkce import sade
from .veri import simdi
from .yollar import genislet

log = logging.getLogger("arya.kutuphane")

SORU_DOLGU = {"nedir", "nelerdir", "ne", "kac", "kactir", "hangi", "hangisi", "arasindaki", "arasinda", "fark",
              "farki", "farklari", "nedir", "neler", "nasil", "icin", "olan", "urun", "urunun", "urunu",
              "degeri", "degerleri", "bilgisi", "bilgileri", "soyle", "anlat", "tanit", "acikla", "bana", "kisaca"}
OZELLIK = {  # sade (Türkçe karaktersiz) kökler: "sıcaklığı" -> "sicakligi" de "sicakl" ile yakalanır
    "sicaklik": ("sicakl",),
    "yogunluk": ("yogunl",),
    "iletkenlik": ("iletken", "lambda"),
    "yangin": ("yangin",),
    "kalinlik": ("kalinl",),
    "kod": ("kodu", "kod "),
}
URUN_ADLARI = ()  # COMMUNITY: kurum ürün adları kaldırıldı; kullanıcının kendi ürün adları ayardan gelmeli
GUVEN_ADI = {1: "düşük", 2: "belgede bulundu; güncelliği ve onayı belirsiz", 3: "güvenilir kaynak",
             4: "kullanıcı onaylı"}
ONAY_ADI = {"kesfedildi": "keşfedildi (onay bekliyor)", "kullanici_onayli": "kullanıcı onaylı", "taslak": "taslak",
            "eski": "eski sürüm"}


class Kutuphane:
    def __init__(self, veri, dizin, isler, ayar):
        self.v = veri
        self.dizin = dizin
        self.isler = isler
        self.ayar = ayar
        self.son_kaynaklar = []

    # ---------------- Belgeler ----------------
    def belgeler(self):
        return self.v.listele("kutuphane", sira="guven DESC, ad", sinir=2000)

    def ekle(self, yol, guven=3, surum=None, notlar=None, proje_id=None):
        p = Path(yol)
        if not p.is_file():
            raise FileNotFoundError(yol)
        mevcut = self.v.sorgu("SELECT id FROM kutuphane WHERE yol=?", (str(p),))
        if mevcut:
            self.v.calistir("UPDATE kutuphane SET silindi=0, guven=?, surum=COALESCE(?, surum), notlar=COALESCE(?, notlar) "
                            "WHERE id=?", (guven, surum, notlar, mevcut[0]["id"]))
            kid = mevcut[0]["id"]
        else:
            kid = self.v.ekle("kutuphane", yol=str(p), ad=p.name, guven=guven, surum=surum, notlar=notlar,
                              proje_id=proje_id, eklenme=simdi())
        threading.Thread(target=self.dizin.icerik_ekle, args=(str(p),), kwargs={"kutuphane": True},
                         daemon=True).start()
        return kid

    def klasorleri_tara(self):
        """Ayarlardaki kütüphane klasörlerindeki belgeleri kütüphaneye alır (yalnızca okur)."""
        from .icerik import BELGE_UZANTI
        eklenen = 0
        bilinen = {b["yol"] for b in self.v.sorgu("SELECT yol FROM kutuphane")}
        for k in self.ayar.get("kutuphane_klasorleri") or []:
            kok = genislet(k)
            if not kok.exists():
                continue
            for p in kok.rglob("*"):
                if p.is_file() and p.suffix.lower() in BELGE_UZANTI and not p.name.startswith("~$") \
                        and str(p) not in bilinen:
                    self.v.ekle("kutuphane", yol=str(p), ad=p.name, guven=3, eklenme=simdi())
                    eklenen += 1
        for b in self.belgeler():
            d = self.dizin.dosya(b["yol"])
            try:
                mt = Path(b["yol"]).stat().st_mtime
            except OSError:
                continue
            if not d or d.get("icerik_mtime") != mt or not d.get("kutuphane"):
                self.dizin.icerik_ekle(b["yol"], mt, kutuphane=True)
        return eklenen

    def _yollar(self):
        return {b["yol"]: b for b in self.belgeler()}

    # ---------------- Soru-cevap ----------------
    def ara(self, soru, sinir=8):
        """Belgelerden ilgili parçaları bulur. Ürün adı belgenin adında ya da içinde geçmeli;
        özellik kelimeleri (sıcaklık, yoğunluk...) parçanın kendisinde aranır."""
        belgeler = self._yollar()
        if not belgeler:
            return [], []
        s = sade(soru)
        kelimeler = [k for k in anahtar_kelimeler(soru, soru=True) if k not in SORU_DOLGU and len(k) > 1]
        urunler = [u for u in URUN_ADLARI if re.search(rf"\b{u}\b", s)]
        urun_kel = {w for u in urunler for w in u.split()}
        ozellik = [k for k in kelimeler if k not in urun_kel] or kelimeler
        sonuc = self.dizin._icerik_ara(ozellik, yollar=set(belgeler), sinir=400, veya=True) if ozellik else []
        # Belgenin tamamında ürün adı geçiyor mu? (ürün adı kapakta, değer iç sayfada olabilir)
        belge_metni = {}
        for yol in {r["yol"] for r in sonuc}:
            belge_metni[yol] = sade(Path(yol).name + " " + " ".join(p["ham"] for p in self.dizin.parcalar(yol)))
        puanli = []
        for r in sonuc:
            ham_s = sade(r["ham"])
            if urunler and not all(all(w in belge_metni[r["yol"]] for w in u.split()) for u in urunler):
                continue
            kapsam = sum(1 for k in ozellik if k[:5] in ham_s) / max(1, len(ozellik))
            if kapsam == 0:
                continue
            urun_yakin = sum(1 for w in urun_kel if w in ham_s or w in sade(Path(r["yol"]).name)) / max(1, len(urun_kel)) \
                if urun_kel else 1
            sayi = 0.1 if re.search(r"\d", r["ham"]) else 0
            b = belgeler[r["yol"]]
            ad_s = sade(Path(r["yol"]).name)
            ad_urun = 0.05 if urun_kel and all(w in ad_s for w in urun_kel) else 0
            puan = 1.2 * kapsam + 0.2 * urun_yakin + sayi + 0.05 * (b.get("guven") or 3) + ad_urun
            puanli.append((puan, r, b))
        puanli.sort(key=lambda x: x[0], reverse=True)
        gorulen, secilen = set(), []
        for puan, r, b in puanli:
            anahtar = (r["yol"], r["sayfa"])
            if anahtar in gorulen:
                continue
            gorulen.add(anahtar)
            secilen.append({"yol": r["yol"], "ad": b["ad"], "sayfa": r["sayfa"], "guven": b.get("guven") or 3,
                            "surum": b.get("surum"), "alinti": alinti_bul(r["ham"], ozellik, 260),
                            "parca": r["ham"], "puan": round(puan, 2)})
            if len(secilen) >= sinir:
                break
        return secilen, kelimeler

    def celiskiler(self, sonuclar, soru):
        """Aynı özellik için farklı belgelerde farklı sayısal değer var mı?"""
        s = sade(soru)
        ozellik = next((o for o, k in OZELLIK.items() if any(x in s for x in k)), None)
        if not ozellik:
            return []
        degerler = {}
        for r in sonuclar[:8]:
            if r["ad"] in degerler:
                continue
            for cumle in re.split(r"(?<=[.;\n])", r["parca"]):
                cs = sade(cumle)
                if any(x in cs for x in OZELLIK[ozellik]):
                    sayilar = tuple(dict.fromkeys(re.findall(r"[-+]?\d+(?:[.,]\d+)?", cumle)))
                    if sayilar:
                        degerler.setdefault(r["ad"], set()).add(sayilar)
                        break
        farkli = {ad: v for ad, v in degerler.items()}
        tum = {x for v in farkli.values() for x in v}
        if len(farkli) >= 2 and len(tum) >= 2:
            return [{"belge": ad, "degerler": [" / ".join(x) for x in v]} for ad, v in farkli.items()]
        return []

    def kullanici_kurallari(self, soru):
        """Senin verdiğin teknik/mesleki kurallar (ör. iki ürün ailesi arasındaki teknik ayrım)."""
        b = self.isler.hafizada_ara(soru, esik=0.5, tablolar=("kayitlar",))
        if b and b[2].get("kategori") in ("teknik", "mesleki", "tercih", "karar"):
            return b[2]
        return None

    def cevapla(self, soru):
        """Sesli cevap metni. Kaynak yoksa uydurmaz."""
        kural = self.kullanici_kurallari(soru)
        sonuclar, _ = self.ara(soru)
        self.son_kaynaklar = []
        parca = []
        if kural:
            parca.append(f"Senin verdiğin bilgiye göre: {kural['icerik']}")
            self.son_kaynaklar.append({"ad": "Senin talimatın", "kaynak": kural.get("kaynak"), "sayfa": None})
        if sonuclar:
            en = sonuclar[0]
            sayfa = f", {en['sayfa']}. sayfa" if en.get("sayfa") and Path(en["yol"]).suffix.lower() in (".pdf", ".pptx") else ""
            parca.append(f"{Path(en['ad']).stem}{sayfa} şöyle diyor: {en['alinti']}")
            durum = self.onay_durumu(en["yol"])
            if durum != "kullanici_onayli":
                parca.append("Bu belge keşifle bulundu, senin onayın yok; güncel ve onaylı sürüm olduğunu doğrulaman "
                             "gerekir." if durum != "taslak" else "Dikkat: bu belge taslak olarak işaretli.")
            self.son_kaynaklar += sonuclar[:3]
            self.isler.baglam["kaynak"] = sonuclar[:3]
            self.isler.baglam["dosya"] = en["yol"]
            cel = self.celiskiler(sonuclar, soru)
            if cel:
                parca.append("Dikkat: belgeler arasında farklı değerler var — " + "; ".join(
                    f"{c['belge']}: {', '.join(c['degerler'])}" for c in cel[:3]) +
                    ". Hangisinin güncel olduğunu senin doğrulaman gerekiyor.")
            elif len(sonuclar) > 1 and sonuclar[1]["yol"] != en["yol"]:
                parca.append(f"{Path(sonuclar[1]['ad']).stem} belgesinde de ilgili bilgi var.")
        if not parca:
            if not self.belgeler():
                return ("Bilgi Kütüphanesi'ne henüz belge eklenmedi. Katalog ve teknik föylerinin klasörünü "
                        "panelde Bilgi Kütüphanesi bölümünden eklersen, cevapları oradan kaynağıyla veririm. "
                        "Teknik değerleri tahmin etmem.")
            return ("Kütüphanedeki belgelerde bu bilgiyi bulamadım. Teknik değerleri uydurmamak için tahmin "
                    "vermiyorum; ilgili katalog ya da teknik föyü kütüphaneye eklersen tekrar bakarım.")
        return " ".join(parca)

    # ---------------- ARYA 4: keşif ≠ onay ----------------
    def onay_durumu(self, yol):
        r = self.v.sorgu("SELECT onay_durumu FROM kutuphane WHERE yol=? AND silindi=0", (str(yol),))
        return (r[0].get("onay_durumu") if r else None) or "kesfedildi"

    def onayla(self, kid, durum="kullanici_onayli", notlar=None):
        """Kullanıcı onayı kaydedilir (kim/ne zaman). ARYA hiçbir belgeyi kendiliğinden onaylı ilan etmez."""
        if durum not in ONAY_ADI:
            raise ValueError("geçersiz durum")
        guven = {"kullanici_onayli": 4, "kesfedildi": 2, "taslak": 1, "eski": 1}[durum]
        self.v.calistir("UPDATE kutuphane SET onay_durumu=?, guven=?, onay_tarihi=?, notlar=COALESCE(?, notlar) "
                        "WHERE id=?", (durum, guven, simdi(), notlar, int(kid)))
        self.v.olay("kutuphane", f"Kütüphane belgesi #{kid}: {ONAY_ADI[durum]}", kaynak="kullanici")
        return {"id": int(kid), "onay_durumu": durum}

    @staticmethod
    def belge_bilgisi(yol):
        """Belge tarihi ve sürüm ipuçları: dosya adındaki sürüm/tarih, PDF üst verisi. Taslak ibaresi ayrıca aranır."""
        p = Path(yol)
        bilgi = {"surum": None, "belge_tarihi": None, "kaynak": None}
        m = re.search(r"(?i)(?:^|[\s_\-.])(v|rev|r|sürüm|surum)\s*[\-_.]?(\d+(?:[.,]\d+)*)", p.stem)
        if m:
            bilgi["surum"] = m.group(2)
        m = re.search(r"(20\d{2})[\-_.]?(0[1-9]|1[0-2])?", p.stem)
        if m:
            bilgi["belge_tarihi"], bilgi["kaynak"] = m.group(1) + (f"-{m.group(2)}" if m.group(2) else ""), "dosya adı"
        if p.suffix.lower() == ".pdf" and p.exists():
            try:
                from pypdf import PdfReader
                md = PdfReader(str(p)).metadata or {}
                ham = md.get("/ModDate") or md.get("/CreationDate")
                if ham:
                    t = re.search(r"(\d{4})(\d{2})(\d{2})", str(ham))
                    if t:
                        bilgi["belge_tarihi"], bilgi["kaynak"] = f"{t.group(1)}-{t.group(2)}-{t.group(3)}", "PDF üst verisi"
            except Exception:
                pass
        if not bilgi["belge_tarihi"] and p.exists():
            bilgi["belge_tarihi"] = dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
            bilgi["kaynak"] = "dosya değişiklik tarihi (belge tarihi değil)"
        return bilgi

    def denetim_raporu(self, urunler=None):
        """Ürün başına kütüphane belgeleri: tarih/sürüm, onay durumu, taslak ibaresi ve belgeler arası değer farkı.
        Hiçbir belge değiştirilmez; hiçbir değer uydurulmaz."""
        harita = {}  # COMMUNITY: kurum ürün ailesi eşlemesi kaldırıldı
        urunler = urunler or list(harita)
        belgeler = self.belgeler()
        rapor = []
        for urun in urunler:
            anahtarlar = harita.get(urun, (sade(urun),))
            ilgili = [b for b in belgeler if any(k in (b["ad"] or "").lower() for k in anahtarlar)]
            if not ilgili:
                rapor.append({"urun": urun, "belgeler": [], "not": "Kütüphanede bu ürüne ait belge yok."})
                continue
            satir = []
            for b in ilgili:
                bilgi = self.belge_bilgisi(b["yol"])
                taslak = False
                try:
                    with self.dizin._kilit:
                        ham = " ".join(x[0] for x in self.dizin.db.execute("SELECT ham FROM parcalar WHERE yol=? LIMIT 6",
                                                                             (b["yol"],)))
                    taslak = bool(re.search(r"taslak|yayınlanmamalı|yayinlanmamali|draft|do not publish", ham, re.I))
                except Exception:
                    pass
                satir.append({"id": b["id"], "ad": b["ad"], "onay": ONAY_ADI.get(b.get("onay_durumu") or "kesfedildi"),
                              "surum": bilgi["surum"], "tarih": bilgi["belge_tarihi"], "tarih_kaynagi": bilgi["kaynak"],
                              "taslak_ibaresi": taslak})
            cel = []
            for ozellik in ("yogunluk", "sicaklik", "iletkenlik", "yangin"):
                if ozellik in OZELLIK:
                    sonuclar, _ = self.ara(f"{urun} {ozellik}", sinir=8)
                    c = self.celiskiler([x for x in sonuclar if any(x["yol"] == b["yol"] for b in ilgili)], ozellik)
                    if c:
                        cel.append({"ozellik": ozellik, "farklar": c})
            rapor.append({"urun": urun, "belgeler": sorted(satir, key=lambda x: x["tarih"] or "", reverse=True),
                          "celiskiler": cel})
        return rapor

    def son_kaynak(self):
        if not self.son_kaynaklar:
            return "Son cevapta bir belge kaynağı kullanmadım."
        parca = []
        for k in self.son_kaynaklar[:3]:
            if k.get("yol"):
                s = f" {k['sayfa']}. sayfa" if k.get("sayfa") else ""
                g = GUVEN_ADI.get(k.get("guven"), "")
                parca.append(f"{k['ad']}{s}" + (f" (güven: {g})" if g else ""))
            else:
                parca.append(f"senin talimatın ({k.get('kaynak') or 'kayıtlı kural'})")
        return "Şu kaynaklardan aldım: " + "; ".join(parca) + "."

    def istatistik(self):
        b = self.belgeler()
        icerikli = 0
        for x in b:
            d = self.dizin.dosya(x["yol"])
            if d and d.get("icerik_durum") == "var":
                icerikli += 1
        return {"belge": len(b), "icerikli": icerikli,
                "son": max((x.get("eklenme") or "" for x in b), default=None),
                "zaman": dt.datetime.now().strftime("%H:%M")}
