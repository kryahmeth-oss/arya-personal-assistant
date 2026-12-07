"""ARYA 3 komutları: yapay zekâya açık uçlu soru, Proje Radarı, Zaman Makinesi, Geliştirme Defteri,
toplantı hazırlığı, görüşmeler (Ajanda), cevap modu, kişisel yaşam kayıtları, Fikir Kasası geliştirmeleri,
Teknik Yayın Denetçisi. niyet.coz() bunu ARYA 2 kurallarından önce dener."""

import re

GUN_ADLARI = {"pazartesi": 0, "sali": 1, "carsamba": 2, "persembe": 3, "cuma": 4, "cumartesi": 5, "pazar": 6}

# Açık uçlu, değerlendirme/üretim isteyen ifadeler -> yerel yapay zekâ
YZ_KALIPLARI = (
    r"\bsence\b", r"\bne dusunuyorsun\b", r"\bdegerlendir", r"\bkarsilastir", r"\bfikir (ver|gelistir|uret|bul)",
    r"\b(uc|birkac|bir kac|iki|bes|3|5) (farkli )?fikir", r"\bkampanya\w* (dusun|olustur|hazirla|gelistir|onerisi|oner)", r"\b(dusun|dusunur musun|dusunelim)$",
    r"\bnasil planla", r"\bplanlamaliyim\b", r"\boner(ir misin|i ver|ilerin|ide bulun)?\b", r"\bonerin ne\b",
    r"\byorumla", r"\banaliz et", r"\beksik(ler)? (ne|neler)", r"\bne eksik\b", r"\b(bu|su) (belge|dosya|katalog|metin|foy|dokuman)\w* ozetle", r"\btaslak (yaz|hazirla)",
    r"\b(bir|kisa bir) (metin|haber|yazi|paylasim|slogan|baslik|e ?posta|mail) (yaz|hazirla|olustur)",
    r"\bsenaryo (yaz|gelistir|dusun)", r"\bsahne(si)? icin", r"\bbeyin firtinasi", r"\bacikla bana\b",
    r"\bnasil yapmaliyim\b", r"\bne yapmaliyim\b", r"\bhangisi daha iyi\b", r"\bavantaj", r"\bdezavantaj",
)


def coz3(kelimeler, T, TS, S, metin, N, zaman_bul=None):
    s = f" {S} "

    def icinde(*ifadeler):
        return any(f" {i} " in s for i in ifadeler)

    def bas(*ifadeler):
        return any(S.startswith(i) for i in ifadeler)

    from .niyet import olumsuz_mu, soru_mu
    soru = soru_mu(T, metin)
    olumsuz = olumsuz_mu(T)

    # ---- Cevap modu (yazılı / sesli / ikisi) ----
    if re.search(r"\b(hem sesli hem yazili|sesli ve yazili)\b", S):
        return N("cevap_modu", mod="sesli_yazili")
    if re.search(r"\b(yazili|sessiz yazisma|sadece yazi|yalnizca yazi)\b.*\b(mod|gec|cevap ver|konus)", S) or \
            S in {"yazili mod", "yazili moda gec", "sessiz yazisma", "sessiz yazismaya gec", "yaziyla cevap ver"}:
        return N("cevap_modu", mod="yazili")
    if S in {"sesli mod", "sesli moda gec", "sesli cevap ver", "sadece sesli", "yalnizca sesli"}:
        return N("cevap_modu", mod="sesli")

    # ---- Proje Radarı ----
    if not olumsuz and (icinde("proje radari", "radari ac", "radari goster") or
                        re.search(r"\b(uzun (suredir|zamandir)|uzun sure) (bekleyen|dokunmadigim|calismadigim)", S) or
                        re.search(r"\b(bekleyen|aktif|unutulmus|ihmal edilen|son calistigim) projeler(im)?i?\b", S)):
        tur = "bekleyen" if re.search(r"bekleyen|uzun|unutulmus|ihmal|dokunmadigim|calismadigim", S) else \
            "son" if "son calistigim" in S else "aktif"
        return N("radar", kapsam=tur)

    # ---- Geliştirme Defteri ----
    if re.search(r"\b(son )?(hangi )?degisiklik(ler)?i? (yaptik|yaptim|yapmistik|neydi|ne)\b", S) or \
            re.search(r"\bson surum(un)?de ne degisti\b", S) or icinde("gelistirme defteri") or \
            re.search(r"\b(yazilim|program|uygulama) projelerim(i)?\b", S):
        hedef = re.sub(r"\b(arya|aria)\b\s*,?\s*(?=.)", "", metin, count=1, flags=re.I) if S.startswith("arya") else metin
        return N("gelistirme", sorgu=hedef)

    # ---- Zaman Makinesi ----
    gun = None
    m = re.search(r"\b(gecen|onceki) (" + "|".join(GUN_ADLARI) + r")\b", S)
    if m:
        gun = {"hafta_gunu": GUN_ADLARI[m.group(2)], "gecen": True}
    elif re.search(r"\bdun\b", S):
        gun = {"gun": -1}
    elif re.search(r"\bevvelsi gun\b|\bonceki gun\b", S):
        gun = {"gun": -2}
    else:
        m = re.search(r"\b(\d{1,2}) (ocak|subat|mart|nisan|mayis|haziran|temmuz|agustos|eylul|ekim|kasim|aralik)\b", S)
        if m:
            aylar = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim",
                     "kasim", "aralik"]
            gun = {"gun_no": int(m.group(1)), "ay": aylar.index(m.group(2)) + 1}
    if gun and re.search(r"\bne (yapmistim|yaptim|yapmisim|uzerinde calistim|uzerinde calismistim)\b|"
                         r"\bneler yaptim\b|\bne is yaptim\b|\bcalisma gecmisi", S):
        return N("zaman_makinesi", tarih=gun)
    if icinde("zaman makinesi"):
        return N("zaman_makinesi", tarih={"gun": -1})

    # ---- Toplantı hazırlığı / görüşmeler ----
    if re.search(r"\b(toplanti|gorusme|ziyaret|randevu)\w* (icin )?hazirlan", S) or \
            re.search(r"\bhazirlik (yap|ekrani)\b.*\b(toplanti|gorusme)", S):
        gun_farki = 1 if "yarin" in S else 0
        return N("toplanti_hazirlik", gun=gun_farki, sorgu=metin)
    if re.search(r"\b(bugun|yarin|bu hafta)\w* (hangi |kimlerle |ne )?(gorusme|ziyaret|toplanti)\w*", S) and \
            (soru or re.search(r"\b(var|neler|goster|listele)\b", S)):
        return N("gorusmeler", gun=1 if "yarin" in S else (7 if "hafta" in S else 0))

    # ---- Kişisel yaşam: araç / bahçe / ev ----
    if re.search(r"\b(araba|arac|aracim|arabam)\w*\b", S) and \
            re.search(r"\b(yag|bakim|muayene|lastik|fren|aku|triger|filtre|sigorta|kasko|servis)\w*", S):
        if re.search(r"\b(degistirdim|degistirildi|yaptirdim|yaptim|yenilendi|taktim|aldim|odedim|gecti|oldu)\b", S) \
                and not soru:
            return N("yasam_kayit", modul="arac", metin=metin)
        if soru or re.search(r"\b(kayitlari|gecmisi|goster|ne zaman)\b", S):
            return N("yasam_goster", modul="arac")
    if re.search(r"\b(bahce|bahceye|bahcede)\b", S) and \
            re.search(r"\b(ektim|diktim|suladim|budadim|topladim|hasat|ilacladim|gubreledim)\b", S) and not soru:
        return N("yasam_kayit", modul="bahce", metin=metin)

    # ---- Fikir Kasası geliştirmeleri ----
    if re.search(r"\b(bu |son )?fikr(i|imi) (gorev|is)(e|lere) (donustur|cevir|ekle)", S):
        return N("fikir_goreve")
    if re.search(r"\b(bu |son )?fikr(i|imi) gelistir", S) or re.search(r"\bfikir (icin )?oneri", S):
        return N("fikir_gelistir")

    # ---- Teknik Yayın Denetçisi ----
    if re.search(r"\b(bu |son )?(foy|foyu|tds|katalog|katalogu|dosya|dosyayi|belge|belgeyi)\w* (yayin oncesi )?"
                 r"(denetle|kontrol et|dogrula)", S) or icinde("yayin denetimi", "teknik denetim"):
        return N("denetle", sorgu=metin)

    # ---- Proje: "X'te nerede kalmıştık" ----
    if re.search(r"\bnerede kalmistik\b|\bnerede kaldik\b|\bne durumda\b", S) and len(T) > 3:
        return N("proje_nerede", sorgu=metin)

    # ---- Açık uçlu sorular -> yerel yapay zekâ ----
    if not olumsuz and any(re.search(k, S) for k in YZ_KALIPLARI) and len(T) >= 3:
        return N("yz_sor", soru=metin)
    return None
