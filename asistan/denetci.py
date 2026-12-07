"""Teknik Yayın Denetçisi: katalog, TDS ve teknik Excel dosyalarını yayın öncesi kontrol eder.

Yalnızca BULGU üretir; hiçbir dosyayı düzeltmez ya da değiştirmez. Her bulgu kaynağıyla birlikte gösterilir.
Yayın onayı her zaman kullanıcıdadır."""

import re
from pathlib import Path

from .turkce import sade

RAKIP_MARKALAR = ("armaflex", "armacell", "k-flex", "kflex", "kaiflex", "kaimann", "climaflex", "nmc",
                  "thermaflex", "isover", "izocam", "rockwool", "knauf", "eurobatex", "aeroflex", "insul-tube",
                  "tubolit", "superlon", "frigo", "frigoflex", "ode", "odeon", "teknofoam", "isoflex")
TASLAK_IFADE = ("taslak", "draft", "revize edilecek", "kontrol edilecek", "yayinlanmamali", "yayinlamayin",
                "do not publish", "not for publication", "dahili kullanim", "internal use", "onaylanmadi",
                "onaysiz", "ornek deger", "placeholder", "lorem ipsum", "xxx", "tbd", "doldurulacak", "eklenecek",
                "guncellenecek", "kesin degil", "teyit edilecek", "sorulacak")
# Bir TDS'de beklenen başlıklar (sade biçimde aranır)
BEKLENEN = {
    "Yoğunluk": ("yogunluk", "density"),
    "Isı iletkenlik": ("isi iletkenlik", "thermal conductivity", "lambda", "λ"),
    "Çalışma sıcaklığı": ("calisma sicakligi", "sicaklik araligi", "temperature range", "service temperature",
                          "kullanim sicakligi"),
    "Yangın sınıfı": ("yangin", "fire", "reaction to fire", "euroclass", "b1", "b s3", "bl s1"),
    "Su buharı direnci (μ)": ("su buhari", "water vapour", "water vapor", "μ", "mu degeri", "difuzyon"),
    "Standart / test yöntemi": (" en ", " ts ", "astm", "iso ", " din "),
    "Ölçü / kalınlık": ("kalinlik", "olcu", "ebat", "thickness", "dimension", " mm"),
    "Revizyon / tarih": ("revizyon", "rev.", "rev ", "tarih", "date", "versiyon", "surum"),
}
OZELLIK_KALIPLARI = {
    "yoğunluk": (r"yo[ğg]unluk|density", r"(\d+(?:[.,]\d+)?)\s*(kg\s*/\s*m[³3]|kg/m3|kg\s*/\s*m2|kg/m²)"),
    "ısı iletkenlik": (r"[ıi]s[ıi] iletkenli[ğg]i?|thermal conductivity|lambda|λ",
                       r"(\d+(?:[.,]\d+)?)\s*(m?w\s*/\s*\(?m\s*[·.\s]?\s*k\)?|w/mk)"),
    "sıcaklık": (r"s[ıi]cakl[ıi]k|temperature", r"([+-−]?\s?\d+(?:[.,]\d+)?)\s*(°\s?c|℃|derece)"),
}


def _sayi(s):
    try:
        return float(s.replace("−", "-").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def degerleri_cikar(metin):
    """[(özellik, sayı, birim, satır)] — satır bazında, birimiyle birlikte geçen değerler."""
    sonuc = []
    for satir in (metin or "").splitlines():
        alt = satir.lower()
        for ozellik, (anahtar, deger) in OZELLIK_KALIPLARI.items():
            if re.search(anahtar, alt):
                for m in re.finditer(deger, alt):
                    sonuc.append((ozellik, _sayi(m.group(1)), m.group(2).replace(" ", ""), satir.strip()[:160]))
    return sonuc


class Denetci:
    def __init__(self, veri, kutuphane=None, kilitler=None):
        self.v = veri
        self.kutuphane = kutuphane
        self.kilitler = kilitler

    def denetle(self, ad, sayfalar, yol=None, onceki_metin=None):
        """sayfalar: [(sayfa_no, metin)]. Dönüş: {'ozet', 'bulgular': [{'seviye','tur','aciklama','kaynak'}]}"""
        bulgular = []

        def ekle(seviye, tur, aciklama, kaynak=None):
            bulgular.append({"seviye": seviye, "tur": tur, "aciklama": aciklama, "kaynak": kaynak})

        if not sayfalar:
            return {"ozet": "Bu dosyanın içeriğini okuyamadım; denetim yapılamadı (desteklenmeyen tür ya da "
                            "taranmış PDF olabilir).", "bulgular": [], "okunamadi": True}
        tum = "\n".join(m for _, m in sayfalar)
        S = " " + sade(tum) + " "
        # 1) Taslak / yayın engeli
        for ifade in TASLAK_IFADE:
            if f" {ifade} " in S or (len(ifade) > 6 and ifade in S):
                sayfa = next((n for n, m in sayfalar if ifade in sade(m)), None)
                ekle("kritik" if ifade in ("yayinlanmamali", "do not publish", "not for publication", "yayinlamayin")
                     else "uyari", "Taslak / yayın notu", f"Belgede '{ifade}' ifadesi geçiyor.",
                     f"{ad}, sayfa {sayfa}" if sayfa else ad)
        # 2) Başka üreticiye ait isim
        for marka in RAKIP_MARKALAR:
            if re.search(rf"(?<![a-z]){re.escape(marka)}(?![a-z])", S):
                sayfa = next((n for n, m in sayfalar if marka in sade(m)), None)
                ekle("kritik", "Başka üretici adı", f"'{marka}' adı geçiyor; başka üreticiye ait bir sonuç ya da "
                     "metin kullanılmış olabilir.", f"{ad}, sayfa {sayfa}" if sayfa else ad)
        # 3) Eksik bilgiler (TDS beklentisi)
        teknik_belge = any(k in S for k in ("teknik", "tds", "technical", "data sheet", "foy", "ozellik"))
        if teknik_belge:
            eksik = [ad_ for ad_, anahtarlar in BEKLENEN.items() if not any(a in S for a in anahtarlar)]
            if eksik:
                ekle("bilgi", "Eksik bilgi", "Teknik föylerde genelde bulunan şu başlıkları bulamadım: "
                     + ", ".join(eksik) + ".", ad)
        # 4) Birim kontrolleri
        degerler = degerleri_cikar(tum)
        for ozellik, sayi, birim, satir in degerler:
            if sayi is None:
                continue
            if ozellik == "ısı iletkenlik":
                if birim.startswith("mw") and not (15 <= sayi <= 80):
                    ekle("uyari", "Şüpheli değer", f"Isı iletkenliği {sayi} mW/mK alışılmadık.", satir)
                elif not birim.startswith("mw") and sayi > 1:
                    ekle("kritik", "Yanlış birim olabilir", f"Isı iletkenliği {sayi} W/mK yazılmış; "
                         "yalıtım malzemesi için çok yüksek (mW/mK mı olmalıydı?).", satir)
            if ozellik == "yoğunluk" and ("m2" in birim or "m²" in birim):
                ekle("kritik", "Yanlış birim olabilir", "Yoğunluk kg/m² yazılmış; yoğunluk birimi kg/m³ olmalı.",
                     satir)
            if ozellik == "sıcaklık" and not (-200 <= sayi <= 400):
                ekle("uyari", "Şüpheli değer", f"Sıcaklık {sayi} °C alışılmadık.", satir)
        if re.search(r"\bw\s*/\s*mk\b", tum) and re.search(r"\bW/mK\b", tum) is None and "w/mk" in tum:
            ekle("bilgi", "Birim yazımı", "Birim 'w/mk' küçük harfle yazılmış; standart yazım 'W/(m·K)'.", ad)
        # 5) Bilgi Kütüphanesi (onaylı kaynaklar) ile karşılaştırma
        if self.kutuphane:
            from .kutuphane import URUN_ADLARI
            urunler = [u for u in URUN_ADLARI if f" {u} " in S][:3]
            for urun in urunler:
                for ozellik, sayi, birim, satir in degerler[:30]:
                    if sayi is None or urun not in sade(satir + " " + ad):
                        continue
                    try:
                        kaynak, _ = self.kutuphane.ara(f"{urun} {ozellik}", sinir=3)
                    except Exception:
                        kaynak = []
                    for k in kaynak:
                        if yol and Path(k["yol"]).resolve() == Path(yol).resolve():
                            continue  # belgeyi kendisiyle karşılaştırma
                        ks = [d for d in degerleri_cikar(k["parca"]) if d[0] == ozellik and d[1] is not None]
                        if ks and any(abs(d[1] - sayi) <= 1e-9 for d in ks):
                            onay = self.kutuphane.onay_durumu(k["yol"]) if hasattr(self.kutuphane, "onay_durumu") else None
                            ekle("dogrulandi", "Kaynakla uyumlu", f"{urun} {ozellik}: {sayi:g} {birim} kütüphanedeki "
                                 f"{k['ad']} ile aynı" + ("" if onay == "kullanici_onayli" else
                                                         " (o belge senin onayını bekliyor)") + ".",
                                 f"{k['ad']}, sayfa {k.get('sayfa') or '?'}")
                            break
                        if ks and all(abs(d[1] - sayi) > 1e-9 for d in ks):
                            ekle("kritik", "Kaynakla çelişki",
                                 f"{urun} {ozellik}: bu belgede {sayi} {birim}, onaylı kaynakta "
                                 + ", ".join(f"{d[1]:g} {d[2]}" for d in ks[:3]) + ".",
                                 f"{k['ad']}, sayfa {k.get('sayfa') or '?'}")
                            break
        # 6) Önceki onaylı sürümle fark
        if onceki_metin is not None:
            from .kilit import metin_farki
            fark = metin_farki(onceki_metin, tum, azami=20)
            if fark:
                ekle("bilgi", "Onaylı sürümden fark", f"Onaylı sürüme göre {len(fark)} satır farklı. İlk fark: "
                     + fark[0][1][:120], "Onaylı sürüm (Sürüm kilidi)")
        elif yol and self.kilitler:
            k = self.kilitler.bul(yol)
            if k:
                from .kilit import karsilastir
                f = karsilastir(k.get("kopya_yolu"), yol, k.get("metin"), None)
                if not f.get("ayni"):
                    ekle("uyari", "Onaylı sürümden fark", f["ozet"], "Sürüm kilidi")
        # 7) ARYA 4 ek denetimleri: ürün adı/kodu, sürüm tarihi, kaynaksız teknik değer, Excel hücre konumu, onay
        from .kutuphane import URUN_ADLARI
        urun_var = [u for u in URUN_ADLARI if f" {u} " in S]
        if teknik_belge and not urun_var:
            ekle("uyari", "Ürün adı", "Belgede tanıdığım bir ürün adı bulamadım.", ad)
        if teknik_belge and not re.search(r"\b(urun kodu|stok kodu|kod no|product code|item code)\b", S):
            ekle("bilgi", "Ürün kodu", "Ürün/stok kodu alanı bulamadım (gerekli değilse yok say).", ad)
        if not re.search(r"\b(rev|revizyon|surum|versiyon|version|tarih|date)\b", S) and \
                not re.search(r"\b(19|20)\d{2}\b", S):
            ekle("uyari", "Sürüm tarihi", "Belgede sürüm/revizyon ya da tarih bilgisi göremedim.", ad)
        dogrulanan = {b["aciklama"].split(":")[0] for b in bulgular if b["seviye"] == "dogrulandi"}
        celisen = {b["aciklama"].split(":")[0] for b in bulgular if b["tur"] == "Kaynakla çelişki"}
        for ozellik, sayi, birim, satir in degerler[:40]:
            if sayi is None or not urun_var:
                continue
            anahtar = f"{urun_var[0]} {ozellik}"
            if anahtar not in dogrulanan and anahtar not in celisen:
                ekle("eksik_kaynak", "Kaynaksız değer", f"{anahtar}: {sayi:g} {birim} — kütüphanede bu değeri "
                     "doğrulayan bir belge bulamadım.", satir[:80])
                dogrulanan.add(anahtar)
        if yol and str(yol).lower().endswith((".xlsx", ".xlsm")):
            try:
                from .icerik import xlsx_hucreler
                for ref, deger in list(xlsx_hucreler(yol).items())[:3000]:
                    d = sade(str(deger))
                    if re.search(r"kg\s*/\s*m2|kg/m²", str(deger)) and "yogunl" in d:
                        ekle("kritik", "Yanlış birim olabilir", "Yoğunluk kg/m² yazılmış (kg/m³ olmalı).", f"{ad}, hücre {ref}")
                    if any(t in d for t in TASLAK_IFADE):
                        ekle("uyari", "Taslak / yayın notu", f"Hücrede '{str(deger)[:40]}' yazıyor.", f"{ad}, hücre {ref}")
            except Exception:
                pass
        onayli = False
        if yol and self.kilitler:
            try:
                onayli = bool(self.kilitler.bul(yol))
            except Exception:
                onayli = False
        if not onayli:
            ekle("onay_bekliyor", "Yayın onayı", "Bu dosyanın onaylı (kilitli) bir sürümü yok; yayından önce "
                 "“bu sürüm kesinleşti” diyerek onaylayabilirsin.", ad)
        # ARYA 6: değer bulgularına sayfa numarası (satır hangi sayfada geçiyorsa) — dosya + sayfa birlikte görünsün
        if len(sayfalar) >= 1:
            for b_ in bulgular:
                k_ = b_.get("kaynak")
                if not isinstance(k_, str) or len(k_) < 6 or k_ == ad or k_.startswith(ad) or "hücre" in k_ or k_ == "Sürüm kilidi" \
                        or re.match(r"(?i)^(s\.|sayfa)\s*\d", k_):
                    continue
                parca = k_.strip()[:40]
                no = next((n for n, m in sayfalar if parca and parca in m), None)
                if no is not None:
                    b_["sayfa"] = no
                    b_["kaynak"] = f"{ad}, s.{no}: {k_}"
        for b_ in bulgular:
            b_["kategori"] = {"kritik": "Kritik çelişki", "uyari": "Kontrol gerekiyor", "bilgi": "Kontrol gerekiyor",
                              "eksik_kaynak": "Eksik kaynak", "dogrulandi": "Doğrulandı",
                              "onay_bekliyor": "Yayın onayı bekleniyor"}.get(b_["seviye"], "Kontrol gerekiyor")
        sayac = {}
        for b_ in bulgular:
            sayac[b_["kategori"]] = sayac.get(b_["kategori"], 0) + 1
        kritik = sum(1 for b in bulgular if b["seviye"] == "kritik")
        uyari = sum(1 for b in bulgular if b["seviye"] == "uyari")
        if not bulgular:
            ozet = (f"{ad}: belirgin bir sorun bulmadım. Bu yayın onayı değildir; son kontrol ve onay sende.")
        else:
            sira = ["Kritik çelişki", "Kontrol gerekiyor", "Eksik kaynak", "Doğrulandı", "Yayın onayı bekleniyor"]
            ozet = (f"{ad}: " + ", ".join(f"{sayac[k]} {k.lower()}" for k in sira if sayac.get(k)) +
                    ". Hiçbir şeyi düzeltmedim; her bulgunun sayfası/hücresi listede. Yayın kararı sende.")
        sira_no = {"Kritik çelişki": 0, "Kontrol gerekiyor": 1, "Eksik kaynak": 2, "Doğrulandı": 3, "Yayın onayı bekleniyor": 4}
        bulgular.sort(key=lambda b: sira_no.get(b.get("kategori"), 9))
        return {"ozet": ozet, "bulgular": bulgular, "deger_sayisi": len(degerler), "kategoriler": sayac}
