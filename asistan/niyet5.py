"""ARYA 5.3 niyetleri: hesap, birim çevirme, gün sayma, müzik hafızası, son kullanılanlar, pencere düzeni,
bilgisayar gücü. Kurallar dar tutulur: başka bir komutu (ses, döviz, hatırlatma, müzik açma) kapmazlar."""
import re


def coz5(kelimeler, T, TS, S, metin, N):
    bas = lambda *on: any(t.startswith(on) for t in T)  # noqa: E731

    # ---- Bilgisayar gücü (yalnız "bilgisayar" sözü ya da açık "uyku modu" ile; "Arya uyu" ARYA'nın kendisidir)
    bilg = bas("bilgisayar", "pc", "laptop", "makine")
    if bas("iptal") and re.search(r"\b(yeniden baslat|kapatma|kapanma|kapatmayi|baslatmayi|kapanmayi)", S):
        return N("guc", eylem="iptal")
    if bilg and re.search(r"\b(yeniden baslat|resetle|restart|yeniden ac)", S):
        return N("guc", eylem="yeniden")
    if (bilg and re.search(r"\b(uyut|uyku|uykuya)", S)) or re.search(r"\buyku moduna (al|gec|sok)", S):
        return N("guc", eylem="uyku")
    if bilg and bas("kapat") and not bas("pencere", "program", "uygulama", "tarayici"):
        return N("guc", eylem="kapat")

    # ---- ARYA 5.4: kronometre, şans, parlaklık, mikrofon, pil, internet, pano, çeviri
    y = _coz54(kelimeler, T, TS, S, metin, N, bas)
    if y is not None:
        return y

    # ---- Pencere düzeni
    pencere_s = bas("pencere", "ekran")
    # ARYA 5.4: adıyla pencere ("Claude penceresini aç", "Chrome'u büyüt", "Excel ile Chrome'u yan yana koy")
    ad = _pencere_adi(kelimeler, T)
    pencere_fiil = bas("kucult", "buyut", "genislet", "simge") or "tam ekran" in S or "one getir" in S or \
        re.search(r"\b(sola|saga|sol tarafa|sag tarafa) (al|yasla|kaydir|tasi|koy)", S) or "yan yana" in S
    if ad and "yan yana" in S:
        parca = [x for x in re.split(r"\s+(?:ile|ve)\s+", " ".join(ad)) if x.strip()]
        if len(parca) >= 2:
            return N("pencere", eylem="yan_yana", hedef=parca[0].split(), hedef2=parca[1].split())
    if ad and (pencere_fiil or (bas("pencer") and bas("ac", "goster", "getir", "haci", "aci"))
               or "one getir" in S):
        if bas("kucult", "simge") or re.search(r"\basagi al\b", S):
            e = "kucult"
        elif bas("buyut", "genislet") or "tam ekran" in S:
            e = "buyut"
        elif re.search(r"\b(sola|sol tarafa)\b", S):
            e = "sol"
        elif re.search(r"\b(saga|sag tarafa)\b", S):
            e = "sag"
        elif re.search(r"\b(eski|normal) (boyut|haline)", S):
            e = "normal"
        else:
            e = "one"
        return N("pencere", eylem=e, hedef=ad)
    if re.search(r"\bmasaustunu goster\b|\b(her seyi|tum pencereleri|butun pencereleri|hepsini|pencerelerin hepsini) "
                 r"(kucult|asagi al|indir)", S):
        return N("pencere", eylem="hepsi_kucult")
    if re.search(r"\bpencereleri (geri getir|geri ac|eski haline|duzelt)|\bgeri getir pencereleri", S):
        return N("pencere", eylem="geri_getir")
    if "yan yana" in S and (pencere_s or bas("koy", "diz", "yerlestir", "al", "getir")):
        return N("pencere", eylem="yan_yana")
    if pencere_s or (len(T) <= 3 and bas("kucult", "buyut")):
        if bas("kucult", "simge") or re.search(r"\basagi al\b", S):
            return N("pencere", eylem="kucult")
        if bas("buyut", "genislet") or "tam ekran" in S:
            return N("pencere", eylem="buyut")
        if re.search(r"\b(eski|normal) (boyut|haline)", S):
            return N("pencere", eylem="normal")
        if re.search(r"\b(sola|sol tarafa|sol yariya) (al|yasla|kaydir|tasi|koy)", S):
            return N("pencere", eylem="sol")
        if re.search(r"\b(saga|sag tarafa|sag yariya) (al|yasla|kaydir|tasi|koy)", S):
            return N("pencere", eylem="sag")

    # ---- Müzik hafızası
    dinledigim = bas("dinledi", "actirdi", "cald", "dinlenen", "sevdigim", "dinlerim")
    # 6.2: SORU ("en çok dinlediğim şarkı hangisi") geçmişi söyler; İŞLEM ("en çok dinlediğim şarkıyı aç/çal") çalar.
    calma_fiili = bool(TS & {"ac", "cal", "oynat", "dinlet", "baslat", "acsana", "calsana", "acar", "calar", "acarmisin",
                             "calarmisin", "acabilir", "calabilir"}) or bool(re.search(r"(ac|cal|oynat)(ar|sana|ir) ", S + " "))
    soru_sozu = bool(TS & {"hangisi", "hangisiydi", "hangileri", "hangi", "ne", "neydi", "nedir", "kim", "kac"}) or metin.strip().endswith("?")
    if ("en cok" in S or "en sevdigim" in S or "en cok sevdigim" in S or "en sik" in S) and \
            (dinledigim or bas("sarki", "muzik", "parca")) and not bas("hatirlat"):
        if calma_fiili and not (soru_sozu and not TS & {"acar", "calar", "acarmisin", "calarmisin"}):
            return N("muzik_hafiza", eylem="en_cok_cal")
        return N("muzik_hafiza", eylem="en_cok")
    if bas("favori", "favoriler", "favorilerim"):
        if bas("ekle", "kaydet", "koy", "at"):
            return N("muzik_hafiza", eylem="fav_ekle")
        if bas("cikar", "sil", "kaldir"):
            return N("muzik_hafiza", eylem="fav_cikar")
        if bas("cal", "ac", "dinle", "oynat", "baslat"):
            return N("muzik_hafiza", eylem="fav_cal")
        return N("muzik_hafiza", eylem="fav_liste")
    if re.search(r"\bmuzik gecmis", S) and bas("sil", "temizle", "bosalt"):
        return N("muzik_hafiza", eylem="gecmis_sil")
    if re.search(r"\bson (dinledigim|dinlenen|caldigin|actigin|actirdigim|caldigim|dinledigimiz|actigimiz) (sarki|muzik|parca|video)", S):
        if TS & {"ac", "cal", "oynat", "tekrar", "acsana", "calsana", "acar", "calar", "acarmisin", "calarmisin"}:
            return N("muzik_hafiza", eylem="tekrar")
        return N("muzik_hafiza", eylem="son")
    if re.search(r"\b(son|ayni|onceki|o|bu) (sarkiyi|muzigi|parcayi|videoyu)? ?(tekrar|yeniden|bir daha) (ac|cal|oynat)",
                 S) or S in {"tekrar cal", "bir daha cal", "yeniden cal", "bunu tekrar cal", "onu tekrar cal",
                             "tekrar ac sarkiyi", "sarkiyi tekrar cal", "sarkiyi tekrar ac"}:
        return N("muzik_hafiza", eylem="tekrar")

    # ---- Son kullanılanlar
    son = "son" in TS or "en son" in S
    if son and bas("indirdig", "indirilen", "indirdim", "indirmis", "indirmist"):
        return N("son_kullanilan", cesit="indirilen", ac=bas("ac", "goster"))
    if son and bas("kullandig", "actig", "calistig", "baktig", "duzenledig"):
        tur = "klasor" if bas("klasor") else ("dosya" if bas("dosya", "belge") else None)
        if tur or re.search(r"\b(hangisi|neydi|ne|nedir|hangisiydi)\b", S):
            return N("son_kullanilan", cesit=tur or "dosya", ac=bas("ac", "goster") and not
                     re.search(r"\b(hangisi|neydi|nedir|hangisiydi)\b", S))

    # ---- Hesap, birim çevirme, gün sayma (sayı içeren kısa sorular)
    from .hesap import birim_mi, gun_say_mi, hesap_mi
    if gun_say_mi(metin):
        return N("gun_say")
    if birim_mi(metin):
        return N("birim")
    if hesap_mi(metin):
        return N("hesap")
    return None


_PENCERE_DOLGU = {"pencere", "pencereyi", "penceresini", "penceresi", "pencereleri", "pencerisin", "pencerisini",
                  "kucult", "kucultur", "kucultsene", "kucultu", "buyut", "buyutur", "buyutsene", "genislet", "ac", "aci",
                  "haci", "acar", "acsana", "goster", "getir", "one", "geri", "sola", "saga", "al", "yasla", "kaydir",
                  "tasi", "koy", "yan", "yana", "tam", "ekran", "ekrani", "yap", "simge", "durumuna", "asagi", "eski",
                  "normal", "boyutuna", "haline", "sol", "sag", "tarafa", "bu", "su", "o", "lutfen", "misin", "mi",
                  "arya", "hey", "bana", "biraz", "diz", "yerlestir", "butun", "tum", "tumunu", "hepsini", "hepsi", "her",
                  "sey", "seyi", "iki", "ikisini", "ikisi", "acik", "olan", "son", "en"}


def _pencere_adi(kelimeler, T):
    """Pencere komutundaki program adı sözcükleri ('Claude', 'Chrome', 'not defteri'); 'ile/ve' korunur."""
    ad = [k.sk if k.sk else k.s for k in kelimeler if k.s not in _PENCERE_DOLGU and not k.s.startswith("pencer")]
    if not any(t.startswith("pencer") for t in T) and not any(t.startswith(("kucult", "buyut", "genislet")) for t in T) \
            and "yana" not in T and not ("one" in T and "getir" in T):
        return []
    ad = [a for a in ad if a]
    return ad if [a for a in ad if a not in ("ile", "ve")] else []


def _coz54(kelimeler, T, TS, S, metin, N, bas):
    # Kronometre
    if bas("kronometre") or re.search(r"\bsure (tut|tutmaya)", S):
        if bas("durdur", "bitir", "kapat", "dur"):
            return N("kronometre", eylem="durdur")
        if bas("sifirla", "sifir"):
            return N("kronometre", eylem="sifirla")
        if bas("baslat", "ac", "calistir", "basla", "tut", "kur"):
            return N("kronometre", eylem="baslat")
        return N("kronometre", eylem="durum")
    # Şans
    if "yazi tura" in S or "yazi mi tura mi" in S:
        return N("sans", eylem="yazi_tura")
    if bas("zar") and bas("at", "atar", "atsana", "salla", "atabilir"):
        return N("sans", eylem="zar")
    if (bas("sayi") and bas("tut", "sec", "uret", "soyle", "ver")) or "rastgele sayi" in S or "rasgele sayi" in S:
        return N("sans", eylem="sayi")
    # Parlaklık
    if bas("parlak"):
        if bas("artir", "arttir", "yukselt", "ac", "fazla"):
            return N("parlaklik", eylem="artir")
        if bas("azalt", "kis", "dusur", "az"):
            return N("parlaklik", eylem="azalt")
        if re.search(r"\d", sayilari_rakama_kisa(S)) and bas("yap", "ayarla", "getir", "cek", "ver"):
            return N("parlaklik", eylem="ayarla")
        return N("parlaklik", eylem="oku")
    # Mikrofon
    if bas("mikrofon"):
        if bas("kapat", "sessiz", "sustur", "kes"):
            return N("mikrofon", eylem="kapat")
        if bas("ac"):
            return N("mikrofon", eylem="ac")
    # Pil
    if (bas("pil", "batarya", "sarj") and (bas("kac", "durum", "yuzde", "ne", "kaldi", "dolu", "bitiyor", "seviye")
                                         or len(T) <= 2)) and not bas("pilot"):
        return N("pil")
    # İnternet / Wi-Fi ("Wi-Fi şifresi neydi?" bir NOT sorusudur, bağlantı sorusu değil)
    if bas("sifre", "parola", "sifresi") or bas("not"):
        pass
    elif (bas("internet") and bas("var", "bagli", "calisiyor", "durum", "geliyor", "gidiyor", "yok")) or \
            (bas("wifi", "kablosuz", "wi") and bas("bagli", "hangi", "durum", "sinyal", "ag", "nedir", "ne")):
        return N("internet")
    # Pano
    pano = bas("pano") or bas("kopyaladig") or "kopyaladigim" in S
    if pano:
        dil = _dil_bul(T)
        if dil and bas("cevir", "tercume"):
            return N("ceviri", pano=True, dil=dil)
        if bas("kelime", "karakter", "harf", "uzun"):
            return N("pano", eylem="say")
        return N("pano", eylem="oku")
    # Çeviri: "Günaydın'ı İngilizceye çevir", "teşekkürler Almanca ne demek", "İngilizcede masa nasıl denir"
    dil = _dil_bul(T)
    if dil and (bas("cevir", "tercume") or "ne demek" in S or re.search(r"nasil (denir|soylenir|deriz)", S)):
        icerik = _ceviri_metni(metin)
        if sade_kisa(icerik) in {"bunu", "onu", "sunu", "bunlari", "metni", "yaziyi"}:
            return N("ceviri", pano=True, dil=dil)  # "bunu İngilizceye çevir": panodaki metin
        if icerik:
            return N("ceviri", metin=icerik, dil=dil)
        return N("ceviri", metin="", dil=dil)
    return None


def sayilari_rakama_kisa(S):
    from .turkce import sayilari_rakama
    return sayilari_rakama(S)


def _dil_bul(T):
    from .ozellik53 import DILLER
    for t in T:
        for k in DILLER:
            if t.startswith(k[:-1]) and t[:len(k) - 1] == k[:-1]:  # "ingilizceye", "almancada", "turkceye"
                return k
    return None


def _ceviri_metni(metin):
    """Çevrilecek kısmı ham cümleden ayırır (dil adı ve fiiller atılır)."""
    from .ozellik53 import DILLER
    s = re.sub(r"(?i)^\s*(hey\s+)?(arya|aria|araya)\b[\s,.:;!]*", "", metin or "").strip()
    dil_re = r"(?:" + "|".join(k[:-1] for k in sorted(DILLER, key=len, reverse=True)) + r")\w*"
    tr = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "İ": "i", "Ç": "c", "Ğ": "g",
                        "Ö": "o", "Ş": "s", "Ü": "u"})
    s_sade = s.translate(tr).lower()
    # Kalıp 1: "<X> <dil>(y)e çevir / <dil> ne demek"
    m = re.search(r"^(?P<x>.+?)\s+" + dil_re + r"\s+(cevir|tercume|ne demek|nasil)", s_sade)
    if m:
        x = s[:m.end("x")]
    else:
        # Kalıp 2: "<dil>(d)e <X> nasıl denir / ne demek"
        m = re.search(r"^" + dil_re + r"\s+(?P<x>.+?)\s+(nasil (denir|soylenir|deriz)|ne demek)", s_sade)
        if not m:
            return ""
        x = s[m.start("x"):m.end("x")]
    x = re.sub(r"['’](y?[ıiuü]|n[ıiuü]|y?[ae]|n[ıiuü]n)$", "", x.strip(" ,.?!:;\"“”"))  # "Günaydın'ı" → "Günaydın"
    return x.strip()


def sade_kisa(x):
    from .turkce import sade
    return sade(x or "").strip()
