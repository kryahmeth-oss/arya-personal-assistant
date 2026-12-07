"""Söylenen cümleden ne istendiğini çıkaran kural tabanlı ayrıştırıcı (yapay zekâ gerektirmez)."""

import re
from dataclasses import dataclass, field

from .turkce import kelimelere_ayir, kucuk, sade, sayilari_rakama


@dataclass
class Niyet:
    tur: str
    p: dict = field(default_factory=dict)
    metin: str = ""


ACILIS = {"hey", "hay", "ey", "hei", "he", "hi", "alo", "heey"}
SORU = {"mi", "mu", "misin", "musun", "misiniz", "musunuz", "miyim", "muyum"}
DOLGU_MUZIK = {"lutfen", "bana", "hadi", "haydi", "simdi", "biraz", "bakalim", "ya", "acaba", "bize"}
DOLGU = DOLGU_MUZIK | {"benim", "icin", "sunu", "bunu", "su", "bu", "sen", "de", "da", "ki", "bir", "o", "onu"}

AC_FIIL = {"ac", "acar", "acsana", "acabilir", "acin", "aciver", "acarsin", "acalim", "acmak",
           "acarmisin", "acabilirmisin", "baslat", "baslatir", "baslatsana", "baslatabilir",
           "calistir", "calistirir", "calistirsana", "calistirabilir", "goster", "gosterir",
           "gostersene", "gosterebilir", "getir", "getirir", "getirsene"}
MUZIK_FIIL = {"cal", "calar", "calsana", "calabilir", "caliver", "calin", "calalim", "calarmisin",
              "oynat", "oynatir", "oynatsana", "oynatabilir", "oynatin", "dinlet", "dinletir",
              "dinletsene", "dinle", "dinleyelim", "dinlemek", "dinletebilir", "acalim"}
MUZIK_ISIM = ("sarki", "muzik", "muzig", "parca", "album", "klip", "klib", "video", "playlist")
YT = ("youtube", "yutub", "yutup", "youtub")

KAPAT_FIIL = {"kapat", "kapatir", "kapatsana", "kapatabilir", "kapatirmisin", "kapatin", "kapativer", "kapatalim",
              "kapatabilirmisin"}
DURDUR = {"durdur", "duraklat", "dur", "durdursana", "durdurur", "beklet", "pause", "durdurabilir"}
DEVAM = {"devam", "surdur", "kaldigi", "kaldigin"}
SONRAKI = {"sonraki", "siradaki", "sonrakine", "siradakine", "gec", "atla", "degistir", "sonrakini"}
ONCEKI = {"onceki", "oncekine", "oncekini"}

SES_KELIME = {"ses", "sesi", "sesini", "sesin", "sese", "sesler"}
YUKARI = {"ac", "yukselt", "arttir", "artir", "yukari", "fazla", "yukseltir", "acar", "acsana",
          "arttirir", "acabilir"}
ASAGI = {"kis", "azalt", "dusur", "alcalt", "asagi", "kisar", "kissana", "azaltir", "kisabilir"}

DOSYA_KELIME = ("dosya", "pdf", "katalog", "sunum", "belge", "rapor", "tablo", "teklif", "fatura",
                "sozlesme", "brosur", "afis", "logo", "slayt", "resim", "fotograf", "gorsel")
GENEL_DOSYA = {"dosya", "dosyasi", "dosyasini", "dosyayi", "dosyami", "dosyalari", "dosyalarimi",
               "klasor", "klasoru", "klasorunu", "klasorum", "klasorumu", "klasorune", "son", "en",
               "yeni", "guncel", "sonuncu", "indirdigim", "indirilen", "indirdigin",
               "masaustundeki", "masaustunde", "kaydettigim", "kaydedilen", "olan"}
TUR_KELIME = {
    "pdf": {".pdf"}, "pdfi": {".pdf"}, "pdfini": {".pdf"},
    "sunum": {".pptx", ".ppt"}, "sunumu": {".pptx", ".ppt"}, "sunumunu": {".pptx", ".ppt"},
    "slayt": {".pptx", ".ppt"}, "slaytlari": {".pptx", ".ppt"}, "powerpoint": {".pptx", ".ppt"},
    "excel": {".xlsx", ".xls", ".xlsm", ".csv"}, "tablo": {".xlsx", ".xls", ".xlsm", ".csv"},
    "tabloyu": {".xlsx", ".xls", ".xlsm", ".csv"}, "tablosu": {".xlsx", ".xls", ".xlsm", ".csv"},
    "tablosunu": {".xlsx", ".xls", ".xlsm", ".csv"},
    "word": {".docx", ".doc"}, "belge": {".docx", ".doc", ".pdf"}, "belgesi": {".docx", ".doc", ".pdf"},
    "belgesini": {".docx", ".doc", ".pdf"}, "belgeyi": {".docx", ".doc", ".pdf"},
    "resim": {".jpg", ".jpeg", ".png", ".webp", ".svg"}, "resmi": {".jpg", ".jpeg", ".png", ".webp", ".svg"},
    "resmini": {".jpg", ".jpeg", ".png", ".webp", ".svg"},
    "fotograf": {".jpg", ".jpeg", ".png", ".heic", ".webp"}, "fotografi": {".jpg", ".jpeg", ".png", ".heic", ".webp"},
    "fotografini": {".jpg", ".jpeg", ".png", ".heic", ".webp"},
    "gorsel": {".jpg", ".jpeg", ".png", ".webp", ".svg", ".ai", ".psd"},
    "gorseli": {".jpg", ".jpeg", ".png", ".webp", ".svg", ".ai", ".psd"},
    "gorselini": {".jpg", ".jpeg", ".png", ".webp", ".svg", ".ai", ".psd"},
}
SURE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(saniye|saniyelik|sn|dakika|dakikalik|dk|saat|saatlik)\b")
BIRIM = {"saniye": 1, "saniyelik": 1, "sn": 1, "dakika": 60, "dakikalik": 60, "dk": 60,
         "saat": 3600, "saatlik": 3600}


def _bas(t, *onekler):
    return any(t.startswith(o) for o in onekler)


def _sure_bul(sade_metin):
    m = sayilari_rakama(sade_metin)
    toplam, bulundu = 0.0, False
    for sayi, birim in SURE_RE.findall(m):
        toplam += float(sayi) * BIRIM[birim]
        bulundu = True
    if not bulundu and "ceyrek saat" in sade_metin:
        return 900
    return int(round(toplam)) if bulundu else None


_SAAT_EKLI = {"birde": "bir", "ikide": "iki", "ucte": "uc", "dortte": "dort", "beste": "bes",
              "altida": "alti", "yedide": "yedi", "sekizde": "sekiz", "dokuzda": "dokuz", "onda": "on",
              "yirmide": "yirmi", "otuzda": "otuz", "kirkta": "kirk", "ellide": "elli", "bucukta": "bucuk",
              "yarimda": "yarim",
              # yönelme eki: "on bire", "üçe", "dokuz buçuğa"
              "bire": "bir", "ikiye": "iki", "uce": "uc", "dorde": "dort", "bese": "bes", "altiya": "alti",
              "yediye": "yedi", "sekize": "sekiz", "dokuza": "dokuz", "yirmiye": "yirmi", "bucuga": "bucuk"}
_SAYI_EKI = re.compile(r"(\d{1,2})(te|ta|de|da|e|a|ye|ya)")
GUN_ADLARI = [("pazartesi", 0), ("sali", 1), ("carsamba", 2), ("persembe", 3), ("cumartesi", 5),
              ("cuma", 4), ("pazar", 6)]
AY_ADLARI = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul",
             "ekim", "kasim", "aralik"]
_AY_RE = re.compile(r"\b(\d{1,2})[a-z]{0,4} (" + "|".join(AY_ADLARI) + r")[a-z]*")


def _hafta_gunu(t, sonraki=""):
    for ad, i in GUN_ADLARI:
        if t.startswith(ad):
            if ad == "pazar" and t not in {"pazar", "pazari"} and sonraki != "gunu":
                return None  # "pazara gitmek" gibi
            return i
    return None


def zaman_bul(S):
    """Söylenen zamanı çözer -> (saat, dakika, nitelik, tarih) ya da None.
    tarih: {} | {"gun": n} | {"hafta_gunu": i, "haftaya": bool} | {"ay": a, "gun_no": g}
    Örnekler: "saat 3'te", "yarın sabah 9'da", "pazartesi 11'de", "23 kasım saat 11'e", "akşam 6 buçukta"."""
    toks = S.split()
    tarih = {}
    # Ekli sayı kelimeleri: "on bire" -> "on bir", "üçte" -> "üç"
    ekli_var = False
    duz = []
    for i, t in enumerate(toks):
        if t in _SAAT_EKLI:
            duz.append(_SAAT_EKLI[t])
            ekli_var = True
        elif t == "ona" and i > 0 and toks[i - 1] == "saat":
            duz.append("on")
        else:
            duz.append(t)
    # 1) Tarih
    rakamli = sayilari_rakama(" ".join(duz))
    m = _AY_RE.search(rakamli)
    if m:
        tarih = {"ay": AY_ADLARI.index(m.group(2)) + 1, "gun_no": int(m.group(1))}
        rakamli = rakamli[:m.start()] + " " + rakamli[m.end():]
    else:
        m = re.search(r"\bayin (\d{1,2})[a-z]*", rakamli)
        if m:
            tarih = {"ay": 0, "gun_no": int(m.group(1))}
            rakamli = rakamli[:m.start()] + " " + rakamli[m.end():]
    if not tarih:
        for i, t in enumerate(toks):
            hg = _hafta_gunu(t, toks[i + 1] if i + 1 < len(toks) else "")
            if hg is not None:
                tarih = {"hafta_gunu": hg,
                         "haftaya": "haftaya" in toks or "gelecek hafta" in S or "onumuzdeki hafta" in S}
                break
    if not tarih:
        if "obur gun" in S or "ertesi gun" in S:
            tarih = {"gun": 2}
        elif "yarin" in toks:
            tarih = {"gun": 1}
        elif "bugun" in toks:
            tarih = {"gun": 0}
        else:
            m = re.search(r"\b(\d{1,2}) gun sonra\b", rakamli)
            if m:
                tarih = {"gun": int(m.group(1))}
                rakamli = rakamli[:m.start()] + " " + rakamli[m.end():]
    # 2) Saat
    yeni = []
    for t in rakamli.split():
        m = _SAYI_EKI.fullmatch(t)
        if m:
            yeni.append(m.group(1))
            ekli_var = True
            continue
        yeni.append(t)
    s = " ".join(yeni)
    m = re.search(r"\bsaat (\d{1,2})(\.5)?(?: (\d{1,2}))?\b", s)
    if not m and ekli_var:
        m = re.search(r"\b(\d{1,2})(\.5)?(?: (\d{2}))?\b(?! (dakika|saniye|saat|gun))", s)
    if "ogleden once" in S or "sabah" in toks:
        nitelik = "sabah"
    elif any(t in toks for t in ("aksam", "ogleden", "aksamustu", "gece", "ogle")):
        nitelik = "aksam"
    else:
        nitelik = None
    if not m:
        if tarih:  # saat söylenmediyse sabah 9
            return 9, 0, "sabah", tarih
        return None
    sa = int(m.group(1))
    dk = 30 if m.group(2) else int(m.group(3) or 0)
    if sa > 24 or dk > 59:
        return None
    return sa % 24, dk, nitelik, tarih


def _tek_harfleri_birlestir(kelimeler):
    """Whisper bazen 'ABC'yi 'A B C' diye yazar; tek harfleri birleştirir."""
    sonuc, tampon = [], []
    for k in kelimeler:
        if len(k.sk) == 1 and k.sk.isalpha():
            tampon.append(k)
            continue
        if tampon:
            sonuc.append(_birlestir(tampon))
            tampon = []
        sonuc.append(k)
    if tampon:
        sonuc.append(_birlestir(tampon))
    return sonuc


def _birlestir(parcalar):
    from .turkce import Kelime
    if len(parcalar) == 1:
        return parcalar[0]
    kok = "".join(p.kok for p in parcalar)
    s = "".join(p.sk for p in parcalar)
    return Kelime(ham=kok, kok=kok, s=s, sk=s)


def coz(metin, uyandirma=(), rutinler=()):
    """Metni Niyet'e çevirir. Boş/yalnızca uyandırma kelimesiyse None döner.
    rutinler: [(rutin_adı, [tetikleyici cümleler]), ...]"""
    uyan = {sade(u).replace(" ", "") for u in uyandirma} | {"arya", "aria", "ariya", "harya"}
    # ARYA 5.2: Whisper'ın "Word sayfası aç"ı "word sayfa saç" diye yazması
    metin = re.sub(r"(?i)\bsayfa\s+s[aâ][çc]\b", "sayfası aç", metin or "")
    # ARYA 5.4: Whisper "not al"ı bitişik yazıyor ("Arya Notal.", "notalır mısın")
    metin = re.sub(r"(?i)\bnotal(ır|ir|abilir|sana|ın|in)?\b", lambda m: "not al" + (m.group(1) or ""), metin)
    # ARYA 5.4.1: Whisper'ın bitişik/yanlış yazımları: "Zarat" (zar at), "Yazıtura", "Banodakini" (panodakini)
    metin = re.sub(r"(?i)\bzarat\b", "zar at", metin)
    metin = re.sub(r"(?i)\byazı?tura\b", "yazı tura", metin)
    metin = re.sub(r"(?i)\b[bp]ano'?(dakin[iı]|daki|day[iı]|du|yu)\b", lambda m: "pano" + m.group(1), metin)
    # "Pil kaç?" kısa söylenince Whisper "Birkaç." / "Bil kaç?" yazıyor: yalnız cümlenin tamamı buysa pil sorusu sayılır
    if re.fullmatch(r"(?i)\s*(?:(?:hey\s+)?ar[iy]a[,.]?\s+)?(?:birkaç|bir kaç|bil kaç|pilkaç|pil kaç)\s*[.?!]?\s*", metin):
        metin = "pil kaç"
    # Tek başına "Notla." / "Nota al." (Whisper'ın "Not al" yazımları)
    if re.fullmatch(r"(?i)\s*(?:(?:hey\s+)?ar[iy]a[,.]?\s+)?(?:notla|nota al|not'al)\s*[.?!]?\s*", metin):
        metin = "not al"
    kelimeler = kelimelere_ayir(metin)
    # Cümle başındaki "Araya" çoğunlukla Whisper'ın "Arya"sıdır ("Araya paneli aç", "Araya aldığın notu söyle")
    if len(kelimeler) > 1 and kelimeler[0].s == "araya":
        kelimeler = kelimeler[1:]
    # "Arya'yı kapat" gibi: uyandırma kelimesi nesne olarak geçiyor mu?
    arya_gecti = any(k.s in {u + "yi" for u in uyan} or (k.sk in uyan and k.s != k.sk) for k in kelimeler)
    # Başındaki "hey" ve uyandırma kelimelerini at
    while kelimeler and (kelimeler[0].s in ACILIS or kelimeler[0].sk in uyan or kelimeler[0].s in uyan):
        kelimeler.pop(0)
    kelimeler = [k for k in kelimeler if k.sk not in uyan and k.s not in uyan]
    kelimeler = _tek_harfleri_birlestir(kelimeler)
    if not kelimeler:
        return None
    # Whisper'ın yanlış yazdığı "hatırlat" biçimleri: hatılat, haterlat, hatrlat
    for k in kelimeler:
        if re.match(r"hat[ie]?r?la", k.s) and not k.s.startswith("hatirla"):
            k.s = re.sub(r"^hat[ie]?r?la", "hatirla", k.s)
            k.sk = re.sub(r"^hat[ie]?r?la", "hatirla", k.sk)

    T = [k.s for k in kelimeler]
    TS = set(T)
    S = " ".join(T)
    temiz = " ".join(k.ham for k in kelimeler)

    def var(*kumeler):
        return any(t in k for k in kumeler for t in TS)

    def N(tur, **p):
        return Niyet(tur, p, temiz)

    # ---- 0) Web adresi: "hürriyet.com.tr'yi aç", "X.com adresinden aç" (ARYA 5.1) ----
    alan = re.search(r"(?<![\w.])((?:www\.)?[a-z0-9çğıöşü][a-z0-9çğıöşü-]*\.(?:com|net|org|io|tv|co|edu|gov|info|me|app|"
                     r"dev|gen|bel|biz)(?:\.tr)?|(?:www\.)?[a-z0-9çğıöşü][a-z0-9çğıöşü-]*\.tr)(?![\w])",
                     kucuk(metin or ""))
    if alan and (var(AC_FIIL | {"git", "gir", "gidelim", "girsene", "ac", "acsana", "acacaksin", "acabilir"})
                 or any(t.startswith(("adres", "site", "sayfa")) for t in T) or len(T) <= 3):
        return N("site_ac", adres=alan.group(1))

    # ---- 0b) Adıyla site: "HD Film Cehennemi sitesini aç", "Sahibinden sitesine gir" (ARYA 5.2) ----
    site_i = next((i for i, t in enumerate(T) if t.startswith(("sitesi", "sitesin", "siteyi", "siteye"))), None)
    if site_i is not None and site_i > 0 and (var(AC_FIIL | {"git", "gir", "gidelim", "girsene", "girer", "gider"})
                                              or T[site_i].startswith(("sitesine", "siteye"))):
        ad = [k for k in kelimeler[:site_i] if k.s not in DOLGU and k.s not in {"web", "internet", "internetten"}]
        if ad:
            devami = len([c for c in re.split(r"[.!?]+\s", (metin or "").strip()) if c.strip()]) > 1
            return N("site_ara", ad=" ".join(k.ham.strip(",.;:") for k in ad), devami=devami)

    # ---- 1) Arya'nın kendisi ----
    if var({"kapat", "kapatir", "kapatsana", "kapan"}) and (arya_gecti or "kendini" in TS):
        return N("cikis")
    if S in {"cikis", "cikis yap", "kapan", "kendini kapat"}:
        return N("cikis")
    soru = soru_mu(T, metin)
    # Soru biçimindeki cümle durum değiştiren bir rutini ÇALIŞTIRMAZ ("Toplantı bitti mi?")
    if soru and any(t.startswith("toplanti") for t in T):
        return N("toplanti_durumu")
    # Rutinler ("işe başlıyorum", "toplantıya giriyorum"...)
    en_uzun = None
    for ad, tetikler in rutinler:
        for tet in tetikler:
            ts = sade(tet)
            if ts and not soru and not olumsuz_mu(T) and f" {ts} " in f" {S} " and \
                    (en_uzun is None or len(ts) > en_uzun[1]):
                en_uzun = (ad, len(ts))
    if en_uzun:
        return N("rutin", ad=en_uzun[0])
    # Dikte
    if S in {"yaz", "yazmaya basla", "dikte", "dikte et", "dikte modu", "yazi yaz", "benim icin yaz",
             "yazar misin", "yazabilir misin", "sen yaz", "ben soyleyeyim sen yaz", "yazmaya basla lutfen"}:
        return N("dikte", icerik=None)
    if T[0] == "yaz" or T[:2] in (["sunu", "yaz"], ["bunu", "yaz"]):
        m = re.search(r"(?i)\byaz\b[\s:,.]*(.+)$", metin or "")
        icerik = m.group(1).strip() if m else ""
        if icerik:
            return N("dikte", icerik=icerik)
    if S in {"gorusuruz", "hosca kal", "hoscakal", "bay bay", "bye", "sonra gorusuruz",
             "gorusmek uzere", "simdilik bu kadar", "iyi geceler"}:
        return N("veda")
    if S in {"uyu", "sus", "tamam", "iptal", "vazgec", "bos ver", "bosver", "yok", "bir sey yok",
             "hicbir sey", "gerek yok", "tamam sag ol", "yok sag ol"}:
        return N("uyu")
    if _bas(S, "tesekkur", "sag ol", "sagol", "eyvallah", "cok sag ol", "tesekkurler") and len(T) <= 4:
        return N("tesekkur")
    ozel_gun_sozu = ("ozel" in TS or "onemli" in TS) and any(t.startswith("gun") for t in T)
    if ozel_gun_sozu:  # ARYA 5.3: "Bu ayın özel günleri neler yapabilirsin?" (Whisper ekledi) → özel günler
        pass
    elif (any(t.startswith(("yapabilir", "yapabiliyor")) for t in T) and var({"ne", "neler", "nelerdir"})
            and len(T) <= 6 and not var(AC_FIIL)) or \
            ("neler" in TS and _bas(S, "neler yapabilir", "neler yapar", "neler biliyor")) or \
            S in {"yardim", "yardim et", "komutlar", "ne yapabilirsin", "neler yapabiliyorsun", "ne yapabiliyorsun",
                  "ne ise yararsin", "sen ne yaparsin", "neler biliyorsun"}:
        return N("yardim")
    if _bas(S, "beni duyuyor mu", "duyuyor musun", "beni duyabiliyor mu", "orada misin", "burada misin",
            "beni duydun mu", "evet beni duyuyor mu") or S in {"duyuyor musun", "orada misin"}:
        return N("sohbet", konu="duyuyor")
    if S in {"nasilsin", "nasil gidiyor", "naber", "ne haber", "iyi misin", "nasilsin bugun"}:
        return N("sohbet", konu="nasilsin")
    if S in {"kimsin", "sen kimsin", "adin ne", "senin adin ne", "kendini tanit"}:
        return N("sohbet", konu="kimsin")
    if _bas(S, "fikra anlat", "saka yap", "beni guldur", "bir fikra anlat", "bir saka yap"):
        return N("sohbet", konu="fikra")
    if ("su" in TS and any(t.startswith("ict") for t in T)) and len(T) <= 5:
        return N("sohbet", konu="su_ictim")
    if any(t.startswith(("yemek", "yedim", "yemegimi")) for t in T) and \
            any(t in {"yedim", "yedik", "yedi", "geldim", "dondum", "bitti", "yemegimi"} for t in T) and len(T) <= 6:
        return N("sohbet", konu="yemek_yedim")
    if S in {"merhaba", "selam", "selamlar", "selamun aleykum"}:
        return N("sohbet", konu="selam")

    # ---- 1--) ARYA 6: Görev Yönetmeni, Ekran Arkadaşım, Yayın Kontrol Kulesi (dar kurallar) ----
    from .niyet6 import coz6
    y = coz6(kelimeler, T, TS, S, metin, N)
    if y is not None:
        return y

    # ---- 1-) ARYA 5.3: hesap, birim, gün sayma, müzik hafızası, son kullanılanlar, pencere, bilgisayar gücü ----
    from .niyet5 import coz5
    y = coz5(kelimeler, T, TS, S, metin, N)
    if y is not None:
        return y

    # ---- 1a) ARYA 3: yapay zekâ, radar, zaman makinesi, geliştirme defteri, toplantı hazırlığı, yaşam ----
    from .niyet4 import coz4
    y = coz4(kelimeler, T, TS, S, metin, N, zaman_bul=zaman_bul)
    if y is not None:
        return y
    from .niyet3 import coz3
    y = coz3(kelimeler, T, TS, S, metin, N, zaman_bul=zaman_bul)
    if y:
        return y

    # ---- 1b) ARYA 2: hafıza, projeler, görevler, raporlar, modlar, dosya kilidi, kütüphane ----
    from .niyet2 import coz2
    y = coz2(kelimeler, T, TS, S, metin, N, zaman_bul=zaman_bul)
    if y:
        return y

    # ---- 1b) Hafıza, doğum günleri, döviz alarmı, bilgisayar durumu ----
    h = _hafiza_niyeti(kelimeler, T, TS, S, N)
    if h:
        return h

    # ---- 2) Zamanlayıcı / hatırlatma ----
    zaman_k = any(_bas(t, "zamanlayici", "alarm", "hatirlat") for t in T) or "geri sayim" in S
    if "gunluk" in TS and zaman_k:
        if var({"kapat", "durdur", "iptal", "sustur", "kaldir"}):
            return N("aliskanlik", durum="kapat")
        if var({"ac", "baslat", "acar", "geri"}):
            return N("aliskanlik", durum="ac")
    if "rahatsiz" in TS and var({"etme", "etmesin", "edme"}):
        return N("aliskanlik", durum="bugun_kapat")
    if zaman_k and var({"iptal", "sil", "kapat", "durdur", "kaldir", "vazgec"}):
        if var({"son", "sonuncu", "sonuncuyu", "sonu", "yanlis"}):
            return N("zamanlayici_iptal_son")
        return N("zamanlayici_iptal")
    if (zaman_k or "kaldi" in TS) and ("kalan" in TS or "kaldi" in TS or ("ne" in TS and "kadar" in TS)):
        return N("zamanlayici_kalan")
    if zaman_k and var({"neler", "listele", "soyle", "oku", "hangileri", "ne", "var"}) and not _sure_bul(S) \
            and not zaman_bul(S):
        return N("zamanlayici_kalan")
    sure = _sure_bul(S)
    if sure and (zaman_k or "sonra" in TS or var({"kur", "kurar", "kursana", "baslat"})):
        mesaj = _hatirlatma_mesaji(kelimeler)
        return N("zamanlayici_kur", saniye=sure, mesaj=mesaj)
    uyar_k = any(t.startswith("uyar") for t in T) and not zaman_k
    etkinlik = re.search(r"(\S+)\s+(var|varmis|olacak)$", (metin or "").strip().rstrip(".!"), re.I)
    etkinlik_k = bool(etkinlik) and any(sade(etkinlik.group(1)).startswith(k) for k in
                                         ("toplanti", "randevu", "gorusme", "ziyaret", "sunum", "ders", "mac", "dugun",
                                          "doktor", "muayene", "ucus", "toren"))
    if (uyar_k or etkinlik_k) and zaman_bul(S) and not soru:
        sa, dk, nitelik, tarih = zaman_bul(S)
        mesaj = _etkinlik_adi(etkinlik.group(1)) if etkinlik_k else _hatirlatma_mesaji(kelimeler, saatli=True)
        return N("hatirlatma_saatli", saat=sa, dakika=dk, nitelik=nitelik, tarih=tarih, mesaj=mesaj)
    zaman = zaman_bul(S) if zaman_k else None
    if zaman:
        sa, dk, nitelik, tarih = zaman
        return N("hatirlatma_saatli", saat=sa, dakika=dk, nitelik=nitelik, tarih=tarih,
                 mesaj=_hatirlatma_mesaji(kelimeler, saatli=True))
    if any(t.startswith("hatirlat") for t in T):
        return N("zamanlayici_saatli")

    # ---- 3) Ses seviyesi ----
    yt = any(_bas(t, *YT) for t in T) or "you tube" in S or "yu tub" in S
    muzik_fiil = var(MUZIK_FIIL - {"acalim"})
    kontrol = var(DURDUR | DEVAM | SONRAKI | ONCEKI)
    if muzik_fiil and not kontrol:
        return _muzik_niyeti(kelimeler, yt, N)
    ses_k = var(SES_KELIME) or any(t.startswith("sessiz") for t in T)
    muzik_isim = any(_bas(t, *MUZIK_ISIM) for t in T)
    if ses_k or (muzik_isim and var(ASAGI | {"yukselt", "arttir", "artir"})):
        if any(t.startswith("sessiz") for t in T) and not var({"cikar", "kaldir", "ac"}):
            return N("ses", mod="sessiz")
        if ses_k and var({"kapat", "sustur"}):
            return N("ses", mod="sessiz")
        if any(t.startswith("sessiz") for t in T):
            return N("ses", mod="sesli")
        rakamli = sayilari_rakama(S)
        m = re.search(r"yuzde\s*(\d+)", rakamli)
        if not m and var({"yap", "ayarla", "getir", "olsun", "seviyesine", "seviyesini", "cek"}):
            m = re.search(r"\b(\d{1,3})\b", rakamli)
        if m:
            return N("ses", mod="yuzde", deger=max(0, min(100, int(m.group(1)))))
        if var({"sonuna", "tamamen", "full", "maksimum"}):
            return N("ses", mod="yuzde", deger=100)
        adim = 20 if var({"cok", "epey", "baya", "bayagi"}) else 10
        if var(ASAGI):
            return N("ses", mod="asagi", adim=adim)
        if var(YUKARI):
            return N("ses", mod="yukari", adim=adim)
        if var({"kac", "ne", "seviyesi", "seviye"}):
            return N("ses", mod="sor")

    # ---- 4) Medya kontrolü ----
    # ARYA 5.2: "filmi / videoyu / YouTube'u kapat" → durdurur ve (güvenliyse) o sekmeyi kapatır
    gorsel = any(_bas(t, "video", "film", "dizi", "klip", "klib") and not t.startswith("dizin") for t in T) or yt
    if gorsel and var(KAPAT_FIIL) and not ses_k:
        return N("medya", eylem="kapat")
    if var(DURDUR) or (muzik_isim and var({"kapat", "sustur", "kes"})):
        return N("medya", eylem="duraklat")
    if var(DEVAM) and len(T) <= 5 and not any(re.search(r"(ecegiz|acagiz|iyoruz|uyoruz|ecegim|acagim|ecekler|acaklar)$", t)
                                              for t in T):
        return N("medya", eylem="devam")
    # "geç / atla / değiştir" tek başına belirsiz ("Toplantıya geç kalmayalım"): kısa komut ya da müzik bağlamı gerekir
    zayif_sonraki = {"gec", "atla", "degistir"}
    if var(SONRAKI - zayif_sonraki) or ("baska" in TS and muzik_isim) or \
            (var(zayif_sonraki) and not any(t.startswith(("kal", "gecik")) for t in T)
             and (len(T) <= 3 or muzik_isim or var({"bunu", "sarkiyi", "parcayi", "sarki", "parca", "videoyu", "reklami"}))):
        return N("medya", eylem="sonraki")
    if var(ONCEKI):
        return N("medya", eylem="onceki")
    if ("caliyor" in TS or "calan" in TS) and var({"ne", "hangi", "kim", "kimin", "simdi"}):
        return N("medya", eylem="ne_caliyor")
    if muzik_isim and var({"ne", "hangi", "kimin"}) and var({"bu", "su", "simdi"}) and len(T) <= 5:
        return N("medya", eylem="ne_caliyor")

    # ---- 5) Güçlü müzik işareti: YouTube adı ya da çal/oynat ----
    if yt or muzik_fiil:
        return _muzik_niyeti(kelimeler, yt, N)

    # ---- 6) Bilgi: brifing, hava, özel günler, saat, tarih ----
    if any(t.startswith("haber") for t in T) or var({"gundem", "gundemde", "gundemi"}):
        return N("haber")
    doviz = {"doviz", "dolar", "dolari", "dolarin", "dolarla", "euro", "euroyu", "euronun", "avro", "sterlin",
             "kurlar", "kurlari", "kuru", "kurlarini", "frank", "ruble", "yen"}
    if var(doviz):
        kodlar = []
        if var({"dolar", "dolari", "dolarin", "dolarla"}):
            kodlar.append("USD")
        if var({"euro", "euroyu", "euronun", "avro"}):
            kodlar.append("EUR")
        if "sterlin" in TS:
            kodlar.append("GBP")
        if "frank" in TS:
            kodlar.append("CHF")
        if "ruble" in TS:
            kodlar.append("RUB")
        return N("doviz", kodlar=kodlar or ["USD", "EUR"])
    if var({"gunaydin", "brifing", "brifingi"}) or ("gunun" in TS and _bas(S, "gunun ozet")) \
            or ("bugun" in TS and var({"neler", "program", "programim", "plan"})):
        return N("brifing")
    if any(_bas(t, "hava", "yagmur", "sicaklik", "derece", "semsiye") for t in T):
        return N("hava", gun=1 if var({"yarin", "yarinki"}) else 0)
    g = _gun_hesabi(T, TS, S)  # ARYA 5.2: "9 Mayıs 2027 hangi güne denk geliyor?"
    if g:
        return N("gun_hesapla", **g)
    onemli_gun = ("onemli" in TS or "ozel" in TS) and any(t.startswith("gun") for t in T)
    if any(_bas(t, "bayram", "kandil", "arife", "arefe") for t in T) or "ozel gun" in S or onemli_gun \
            or ("bugun" in TS and "ne" in TS and "gunu" in TS) or ("yaklasan" in TS and "gun" in S):
        return N("ozel_gunler", ay=_soylenen_ay(T, TS))
    if ("saat" in TS or "saati" in TS) and var({"kac", "kacta", "ne", "soyle", "soyler", "oldu"}):
        return N("saat")
    if S in {"saat", "bugun saat", "saati", "su an saat", "saat simdi"}:
        return N("saat")
    if var({"tarih", "tarihi"}) or ("ayin" in TS and "kaci" in TS) or \
            ("bugun" in TS and var({"gunlerden", "kaci"})) or ("hangi" in TS and "gun" in S and "bugun" in TS) or \
            ("gunlerden" in TS and len(T) <= 4) or "gundeyiz" in TS:
        return N("tarih")

    # ---- 7) Zayıf müzik işareti: şarkı/müzik + aç ----
    if muzik_isim and var(AC_FIIL | {"istiyorum", "dinlemek", "koy", "koysana", "acalim"}):
        return _muzik_niyeti(kelimeler, False, N)

    # ---- 8) İnternette arama ----
    if var({"internette", "googleda", "google", "arat", "aratir", "arastir", "ara", "arar", "arasana"}) \
            and var({"ara", "arat", "aratir", "arastir", "arar", "arasana", "aratsana"}):
        sorgu = _kalan(kelimeler, {"internette", "googleda", "google", "ara", "arat", "aratir",
                                   "arastir", "arar", "arasana", "aratsana", "lutfen", "bana",
                                   "misin", "mi"})
        return N("web_ara", sorgu=sorgu)

    # ---- 8b) Vikipedi: "X kimdir / nedir / ne demek" ----
    soru_k = {"kimdir", "nedir", "nerededir", "nerede", "hakkinda", "anlamı", "anlami"}
    if (var(soru_k) or "ne demek" in S) and not var(AC_FIIL):
        at = soru_k | {"ne", "demek", "bilgi", "ver", "verir", "misin", "anlat", "anlatir", "bana", "biraz",
                       "acaba", "peki", "kim", "dir", "mi", "mu", "sence", "nedir?"}
        konu = " ".join(k.kok for k in kelimeler if k.s not in at)
        if konu:
            return N("vikipedi", konu=konu)

    # ---- 9) Aç / başlat ----
    if var(AC_FIIL):
        return _ac_niyeti(kelimeler, N)

    # ---- 10) Program / pencere kapatma (ARYA 5.2: kapatır, ama zorla değil; program kaydetmeyi kendisi sorar) ----
    if var(KAPAT_FIIL):
        hedef = [k for k in kelimeler if k.s not in KAPAT_FIIL and k.s not in SORU and k.s not in DOLGU
                 and k.s not in {"tum", "butun", "hepsini", "acik", "olan", "programi", "programini", "uygulamayi",
                                 "uygulamasini"}]
        return N("program_kapat", hedef=" ".join(k.kok for k in hedef), tokenler=[k.s for k in hedef])

    # ---- 11) Bilinmeyen ----
    soru = var({"nedir", "kimdir", "nerede", "nasil", "neden", "nicin", "kac", "hangisi", "ne"}) \
        or metin.strip().endswith("?") or "ne demek" in S
    return N("bilinmiyor", soru=soru)


NOT_AL = {"al", "alir", "alirmisin", "alabilir", "alabilirmisin", "alsana", "aliver", "alin", "alirsin", "alalim",
          "alabilirsin", "tut", "tutar", "tutarmisin", "tutabilir", "almani", "almanizi", "almak", "alir misin", "alirmi",
          "alsin", "aliniz", "alabilir misin", "yaz", "yazar", "yazarmisin", "yazsana", "yazabilir", "yazabilirmisin"}
_HAFIZA_TETIK = [("sunu", "unutma"), ("bunu", "unutma"), ("unutma",), ("aklinda", "tut"), ("not", "al"),
                 ("not", "et"), ("bunu", "hatirla"), ("sunu", "hatirla"), ("hafizana", "al"),
                 ("hafizana", "kaydet"), ("aklinda", "bulunsun")]
_DOVIZ_ADI = {"dolar": "USD", "dolari": "USD", "dolarin": "USD", "euro": "EUR", "euroyu": "EUR", "euronun": "EUR",
              "avro": "EUR", "sterlin": "GBP", "sterlini": "GBP", "frank": "CHF"}
_ALT = {"altina", "duserse", "inerse", "gerilerse", "dusunce", "duserse", "altina"}
_UST = {"gecerse", "gecince", "asarsa", "ustune", "cikarsa", "yukselirse", "gecti", "asinca"}


def _gecmis_fiil(t):
    return len(t) > 4 and t.endswith(("dim", "dum", "tim", "tum", "mistim", "mustum"))


def _genitif(kelime):
    s = sade(kelime)
    if "'" in kelime or "’" in kelime or re.search(r"(in|un|nin|nun)$", s) and len(s) > 4:
        return kelime
    son_unlu = next((h for h in reversed(kucuk(kelime)) if h in "aeıioöuü"), "e")
    ek = {"a": "ın", "ı": "ın", "e": "in", "i": "in", "o": "un", "u": "un", "ö": "ün", "ü": "ün"}[son_unlu]
    return f"{kelime}'{'n' if kucuk(kelime)[-1] in 'aeıioöuü' else ''}{ek}"


def _hafiza_niyeti(kelimeler, T, TS, S, N):
    from .hafiza import sizin_icin

    def var(*kumeler):
        return any(t in k for k in kumeler for t in TS)

    # Not al: "şunu unutma: ..." · ARYA 5.2: "not alır mısın", "benim için not al" (dolgu not sayılmaz)
    dolgu = {"benim", "icin", "bana", "lutfen", "hey", "bir", "misin", "mi", "musun", "mu", "sen", "simdi", "hemen",
             "arya", "araya", "sunu", "bunu"}
    yalniz_dolgu = {"istiyorum", "rica", "ederim", "edeyim", "lazim", "gerek", "musun", "misin"}  # "Not almanı istiyorum"
    for i in range(len(T)):
        tet_n = 0
        for tet in _HAFIZA_TETIK:
            if tuple(T[i:i + len(tet)]) == tet:
                tet_n = len(tet)
                break
        if not tet_n and T[i] == "not" and i + 1 < len(T) and T[i + 1] in NOT_AL:
            tet_n = 2
        if tet_n:
            sonra = [k.ham for k in kelimeler[i + tet_n:] if k.s not in dolgu]
            once = [k.ham for k in kelimeler[:i] if k.s not in dolgu]
            icerik = " ".join(sonra or once).strip(" ,:.")
            if icerik and all(sade(w).strip(" ,:.?!") in yalniz_dolgu for w in icerik.split()):
                icerik = ""  # içerik yalnız dolgu sözü: ARYA "Neyi aklımda tutayım?" diye sorar
            return N("hafiza_kaydet", icerik=icerik)
    # Notları listele / sil
    if any(t.startswith("not") for t in T) and not any(t.startswith("hatirlat") for t in T):
        if var({"sil", "kaldir", "unut"}):
            return N("hafiza_sil_son")
        if any(t.startswith("notlar") for t in T) and var({"oku", "neler", "listele", "soyle", "goster"}):
            return N("hafiza_listele")
    if S in {"aklinda neler var", "hafizanda neler var", "neler not aldin", "neleri hatirliyorsun"}:
        return N("hafiza_listele")
    # Doğum günü / yıldönümü
    if ("dogum" in TS and any(t.startswith("gun") for t in T)) or any(t.startswith("yildonum") for t in T):
        if var({"sil", "kaldir"}):
            return N("kisi_tarih_sil", kisi=" ".join(k.kok for k in kelimeler))
        if "yaklasan" in TS or any(t in {"gunleri", "gunlerini"} for t in T) or "kimin" in TS:
            return N("dogum_gunleri")
        if var({"ne", "kac", "hangi", "kacinda", "zaman"}):
            return N("kisi_tarih_sor", kisi=" ".join(k.kok for k in kelimeler))
        rakamli = sayilari_rakama(S)
        m = _AY_RE.search(rakamli)
        if not m:
            return N("kisi_tarih_eksik")
        ay, gun = AY_ADLARI.index(m.group(2)) + 1, int(m.group(1))
        ana = next(i for i, t in enumerate(T) if t == "dogum" or t.startswith("yildonum"))
        dolgu = {"benim", "bil", "ki", "kaydet", "ekle", "unutma", "not", "al", "lutfen", "bunu", "sunu", "hey"}
        kisi = [k.ham for k in kelimeler[:ana]
                if k.s not in dolgu and not re.fullmatch(r"\d+[a-z]*", k.s)
                and not any(k.s.startswith(a) for a in AY_ADLARI)]
        if any(t.startswith("yildonum") for t in T):
            ad = "evlilik yıldönümünüz" if "evlilik" in TS else f"{' '.join(kisi) or 'senin'} yıldönümün".strip()
        elif "gunum" in TS or not kisi:
            ad = "senin doğum günün"
        else:
            donusen = sizin_icin(kisi[-1])
            if donusen != kisi[-1]:
                donusen = kucuk(donusen)
            kisi[-1] = _genitif(donusen)
            ad = f"{' '.join(kisi)} doğum günü"
        return N("kisi_tarih_kaydet", ad=ad, ay=ay, gun=gun)
    # Döviz alarmı
    if var(set(_DOVIZ_ADI)) and (var(_ALT | _UST) or ("alarm" in S and var({"kur", "kurar"}))):
        kod = next(_DOVIZ_ADI[t] for t in T if t in _DOVIZ_ADI)
        m = re.search(r"(\d+(?:[.,]\d+)?)", " ".join(k.ham for k in kelimeler))
        deger = float(m.group(1).replace(",", ".")) if m else None
        if deger is None:
            m2 = re.search(r"\b(\d+(?:\.5)?)\b", sayilari_rakama(S))
            deger = float(m2.group(1)) if m2 else None
        if deger is None:
            return N("doviz_alarm_eksik")
        return N("doviz_alarm", kod=kod, yon="alt" if var(_ALT) else "ust", deger=deger)
    if any(t.startswith("alarm") for t in T) and (var(set(_DOVIZ_ADI)) or "doviz" in TS or "kurlar" in S):
        if var({"sil", "iptal", "kaldir", "kapat"}):
            return N("doviz_alarm_sil")
        return N("doviz_alarm_listele")
    # Bilgisayarın durumu
    if (any(t.startswith("bilgisayar") for t in T) and var({"nasil", "durumu", "durum", "sagligi", "saglik",
                                                             "nasilsin", "iyi"})) \
            or (var({"pil", "pili", "pilim", "sarj", "sarji", "batarya", "bataryam", "disk", "diskte", "bellek",
                     "ram", "islemci"}) and var({"kac", "ne", "nasil", "durumu", "kaldi", "dolu", "doluluk"})):
        return N("bilgisayar_durumu")
    # Hafızadan sor: "Arabam nerede?", "Wi-Fi şifresi neydi?", "Nereye koymuştum?"
    if "hatirliyor musun" in S or "ne demistim" in S or "ne soylemistim" in S or var({"neydi", "nerdeydi",
                                                                                         "neredeydi", "kimdi"}) \
            or (var({"nerede", "nereye", "nerde"}) and (any(_gecmis_fiil(t) for t in T)
                                                        or any(len(t) > 3 and t.endswith("m") for t in T))):
        return N("hafiza_sor", soru=" ".join(k.ham for k in kelimeler))
    return None


def _kalan(kelimeler, atilacak):
    return " ".join(k.kok for k in kelimeler if k.s not in atilacak and k.sk not in atilacak).strip()


SORU_EKLERI = {"mi", "mu", "misin", "musun", "miyim", "muyum", "miydi", "muydu", "misiniz", "musunuz", "midir",
               "mudur", "mii", "neden", "niye", "nasil"}
OLUMSUZ = {"bitmedi", "tamamlanmadi", "bitmedi", "silme", "silmeyin", "kapatma", "kapatmayin", "arsivleme",
           "kilitleme", "acma", "bitirmedim", "tamamlamadim", "baslamadi", "hayir"}


_RICA_EKI = re.compile(r"(ar|er|ir|ur|abilir|ebilir|ır|ür)$")


def soru_mu(T, metin=""):
    """Soru cümlesi mi? ('mi/mu' eki, soru işareti, 'neden/nasıl'). Kibar rica biçimleri ('hatırlatır mısın',
    'açar mısın') soru sayılmaz; bunlar komuttur."""
    for i, t in enumerate(T):
        if t in {"misin", "musun", "misiniz", "musunuz"} and i > 0 and _RICA_EKI.search(T[i - 1]) \
                and not T[i - 1].endswith("yor"):
            return False
        if len(t) > 6 and t.endswith(("rmisin", "rmusun")):
            return False
    return (metin or "").strip().endswith("?") or any(t in SORU_EKLERI for t in T) or \
        any(len(t) > 4 and t.endswith(("misin", "musun", "miyim")) for t in T)


def olumsuz_mu(T):
    return any(t in OLUMSUZ for t in T)


def _etkinlik_adi(kelime):
    """'toplantım' -> 'toplantı', 'randevum' -> 'randevu', 'görüşmemiz' -> 'görüşme'."""
    k = kelime.strip(".,!?").rstrip("'’")
    for ek in ("ımız", "imiz", "umuz", "ümüz", "m"):
        if k.lower().endswith(ek) and len(k) > len(ek) + 2:
            return k[:-len(ek)]
    return k


def _hatirlatma_mesaji(kelimeler, saatli=False):
    at = {"sonra", "bana", "hatirlat", "hatirlatir", "hatirlatsana", "hatirlatin", "lutfen", "kur",
          "kurar", "kursana", "zamanlayici", "zamanlayicisi", "alarm", "misin", "mi", "bir",
          "saniye", "saniyelik", "sn", "dakika", "dakikalik", "dk", "saat", "saatlik", "bucuk",
          "yarim", "ceyrek", "icin", "hatirlatabilir", "hatirlatma", "sure", "geri", "sayim", "baslat",
          "yap", "yapar", "yapsana", "olarak", "olustur", "olusturur", "olustursana", "olusturabilir", "beni",
          "uyar", "uyarir", "uyarsana", "uyarabilir", "hatirlatmalarina", "hatirlatmalara", "hatirlatmalarima",
          "listeme", "listesine", "onumuzdeki"}
    if saatli:
        at |= {"yarin", "bugun", "sabah", "aksam", "ogleden", "once", "gece", "ogle", "aksamustu",
               "saatte", "te", "ta", "de", "da", "gunu", "gun", "haftaya", "gelecek", "onumuzdeki",
               "hafta", "obur", "ertesi", "ayin", "tarihinde", "tarihli", "ekle", "ekler", "eklesene",
               "bunu", "sunu", "yaz", "kaydet", "not", "olarak"} | set(_SAAT_EKLI)
    sayi = {"sifir", "bir", "iki", "uc", "dort", "bes", "alti", "yedi", "sekiz", "dokuz", "on",
            "yirmi", "otuz", "kirk", "elli", "altmis", "yetmis", "seksen", "doksan", "yuz"}
    parca = []
    for i, k in enumerate(kelimeler):
        sonraki = kelimeler[i + 1].s if i + 1 < len(kelimeler) else ""
        if k.s in at or k.sk in sayi or k.sk.isdigit() or k.s.startswith("hatirlat"):
            continue
        if re.fullmatch(r"\d+(\.\d+)?", k.sk):
            continue
        if saatli and (_SAYI_EKI.fullmatch(k.s) or re.fullmatch(r"\d{1,2}[a-z]{1,4}", k.s)
                       or any(k.s.startswith(a) for a in AY_ADLARI)
                       or _hafta_gunu(k.s, sonraki) is not None):
            continue
        parca.append(k.ham)
    m = " ".join(parca).strip()
    return m or None


YER_TUTUCU = {"su", "bu", "o", "sey", "bisey", "birsey", "seyi", "biseyi", "guzel", "hos", "bir", "biraz", "baska",
              "bi", "sunu", "bunu", "onu", "kendine", "ona", "gore", "tamam", "yani", "iste", "hani"}


def _fiil_cumlesi(kelimeler):
    """Birden çok cümle varsa yalnız müzik/aç fiilinin geçtiği son cümle ('Tamam ona göre. Yani videoyu açsana.')."""
    cumleler, simdiki = [], []
    for k in kelimeler:
        simdiki.append(k)
        if k.ham.rstrip().endswith((".", "?", "!")):
            cumleler.append(simdiki)
            simdiki = []
    if simdiki:
        cumleler.append(simdiki)
    if len(cumleler) <= 1:
        return kelimeler
    fiilli = [c for c in cumleler if any(k.s in MUZIK_FIIL | AC_FIIL or _bas(k.s, *MUZIK_ISIM) for k in c)]
    return fiilli[-1] if fiilli else kelimeler


def _muzik_niyeti(kelimeler, yt, N):
    kelimeler = _fiil_cumlesi(kelimeler)
    video = any(_bas(k.s, "video", "klip", "klib") for k in kelimeler)
    karisik = any(k.s in {"karisik", "mix", "radyo", "listesi", "liste"} for k in kelimeler)
    at = (MUZIK_FIIL | AC_FIIL | SORU | DOLGU_MUZIK | {"istiyorum", "koy", "koysana", "karisik", "mix"})
    kalan = []
    for k in kelimeler:
        if _bas(k.sk, *YT) or k.s in {"you", "tube", "yu", "tub"}:
            continue
        if k.s in at:
            continue
        if _bas(k.s, *MUZIK_ISIM) and len(k.s) >= 4:
            continue
        kalan.append(k.kok)
    sorgu = " ".join(kalan).strip()
    sorgu = re.sub(r"(?i)\s+(bir|bi)$", "", sorgu)
    sorgu = re.sub(r"(?i)['’]?(dan|den|tan|ten)$", "", sorgu) if len(sorgu.split()) <= 3 and re.search(
        r"(?i)['’](dan|den|tan|ten)$", sorgu) else sorgu  # "Sezen Aksu'dan" -> "Sezen Aksu"
    belirsiz = bool(sorgu) and all(sade(x) in YER_TUTUCU for x in sorgu.split())
    if belirsiz or sorgu.lower() in {"bir", "biraz", "güzel bir", "guzel bir", "güzel", "guzel"}:
        sorgu = ""
    if not sorgu and (any(k.s in {"su", "sunu", "o", "onu"} for k in kelimeler) or
                      (video and not any(k.s in {"bir", "bi"} for k in kelimeler))):
        # "Bana şu şarkıyı açar mısın" / "videoyu aç": hangisi söylenmedi → sor
        return N("muzik", sorgu=None, video=video, karisik=karisik, sor=True)
    if not sorgu:
        if yt and not any(_bas(k.s, *MUZIK_ISIM) for k in kelimeler):
            return N("youtube_ac")
        return N("muzik", sorgu=None, video=video, karisik=karisik)
    return N("muzik", sorgu=sorgu, video=video, karisik=karisik)


GUN_ADI_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def _soylenen_ay(T, TS):
    """'bu ay' → 0 (içinde bulunulan ay), 'gelecek ay' → 1, ay adı → 'ay:N'; yoksa None."""
    for t in T:
        for i, a in enumerate(AY_ADLARI):
            if t.startswith(a):
                return f"ay:{i + 1}"
    if "ay" in TS or any(t in {"ayki", "ayin", "ayinda", "ayindaki", "ayinin"} for t in T):
        if TS & {"gelecek", "onumuzdeki", "sonraki"}:
            return "1"
        if "bu" in TS or "ay" in TS:
            return "0"
    return None


def _gun_hesabi(T, TS, S):
    """ARYA 5.2: bir tarihin haftanın hangi gününe denk geldiği. Döner: {yil, ay, gun} ya da None."""
    soru = re.search(r"\bhangi gun", S) or re.search(r"\bne gun(u|e)\b", S) or "denk" in TS or \
        re.search(r"haftanin hangi", S) or ("gunlerden" in TS and "ne" in TS)
    if not soru or any(t.startswith(("hatirlat", "alarm", "toplanti", "randevu")) for t in T):
        return None
    rak = sayilari_rakama(S)
    tok = rak.split()
    ay_yer = [(i, j + 1) for i, t in enumerate(tok) for j, a in enumerate(AY_ADLARI) if t.startswith(a)]
    if not ay_yer:
        return None
    yil = None
    m = re.search(r"\b(19\d{2}|20\d{2})\b", rak)
    if m:
        yil = int(m.group(1))
    else:
        m = re.search(r"\b(?:10|20) (\d{2}) yil", rak)  # Whisper: "2027 yılı" → "10.27 yılı"
        if m:
            yil = 2000 + int(m.group(1))
    adaylar = []
    for i, t in enumerate(tok):
        m2 = re.match(r"^(\d{1,2})(?:[a-z]{0,4})?$", t)
        if not m2 or (yil and t == str(yil)):
            continue
        if i + 1 < len(tok) and tok[i + 1].startswith("yil"):
            continue
        if i > 0 and re.fullmatch(r"(10|20)", tok[i - 1] or "") and i + 1 < len(tok) and tok[i + 1].startswith("yil"):
            continue
        v = int(m2.group(1))
        if 1 <= v <= 31:
            uzak = min(abs(i - k) for k, _ in ay_yer)
            adaylar.append((uzak, -i, v))
    if not adaylar:
        return None
    gun = min(adaylar)[2]
    ay = min(ay_yer, key=lambda a: min(abs(a[0] - (-x[1])) for x in adaylar if x[2] == gun))[1]
    return {"yil": yil, "ay": ay, "gun": gun}


def _konum(t):
    """Söylenen konum sözcüğü → kapsam ('masaüstündeki', 'Desktop', 'indirilenlerde', 'belgelerimdeki')."""
    if t.startswith(("masaust", "desktop")):
        return "masaustu"
    if t.startswith(("indirilen", "indirmeler", "download")):
        return "indirilenler"
    if t.startswith(("belgelerim", "belgelerde", "belgelerdeki", "documents")):
        return "belgeler"
    return None


def _ac_niyeti(kelimeler, N):
    # "masa üstünden" / Whisper'ın "ması üstünden"i tek sözcük olsun
    birlesik = []
    for k in kelimeler:
        if birlesik and birlesik[-1].s in {"masa", "masi", "masam", "masamin"} and k.s.startswith("ust"):
            birlesik[-1] = _birlestir([birlesik[-1], k])
            birlesik[-1].s = "masa" + k.s
            birlesik[-1].sk = "masa" + k.sk
            continue
        birlesik.append(k)
    kelimeler = birlesik
    T = [k.s for k in kelimeler]
    klasor = any(t.startswith("klasor") for t in T)
    dosya = any(_bas(t, *DOSYA_KELIME) for t in T)
    en_son = "son" in T or "sonuncu" in T or ("en" in T and ("yeni" in T or "guncel" in T))
    kapsam = None
    if any(t.startswith("indir") for t in T):
        kapsam = "indirilenler"
    elif any(t.startswith("masaust") for t in T):
        kapsam = "masaustu"
    uzantilar = set()
    for t in T:
        uzantilar |= TUR_KELIME.get(t, set())
    hedef = []
    for k in kelimeler:
        if k.s in AC_FIIL or k.s in SORU or k.s in DOLGU or k.s == "herhangi":
            continue
        hedef.append(k)
    # ARYA 5.2: tekrar edilen komut ("Excel sayfası aç. Arya Excel sayfası aç") hedefi ikilemesin
    if len(hedef) >= 2 and len(hedef) % 2 == 0 and [k.s for k in hedef[:len(hedef) // 2]] == \
            [k.s for k in hedef[len(hedef) // 2:]]:
        hedef = hedef[:len(hedef) // 2]
    # ARYA 5.2: konum sözcüğü ayrı tutulur ("Desktop, Yeni Drone klasörünü aç" → masaüstünde 'yeni drone')
    konum_i = [i for i, k in enumerate(hedef) if _konum(k.s)]
    if konum_i:
        yer = _konum(hedef[konum_i[0]].s)
        atilacak = set(konum_i)
        for i in konum_i:  # "bilgisayarımın masaüstünden": konumun sahibi de atılır
            if i > 0 and (hedef[i - 1].s.startswith("bilgisayar") or hedef[i - 1].s.endswith(("imin", "imizin", "nin"))):
                atilacak.add(i - 1)
        kalan = [k for i, k in enumerate(hedef) if i not in atilacak and not k.s.startswith("bilgisayar")]
        if [k for k in kalan if k.s not in GENEL_DOSYA]:
            hedef, kapsam = kalan, yer
        else:  # yalnız konum söylendi: o klasörün kendisi açılır
            hedef = [_Kelime(ham={"masaustu": "Masaüstü", "indirilenler": "İndirilenler", "belgeler": "Belgeler"}[yer],
                             s=yer)] + [k for k in kalan if k.s.startswith("klasor")]
            kapsam = None
    return N("ac",
             hedef=" ".join(k.kok for k in hedef).strip(),
             tokenler=[k.sk for k in hedef],
             hedef_turu="klasor" if klasor else ("dosya" if dosya else "genel"),
             en_son=en_son, kapsam=kapsam, uzantilar=sorted(uzantilar))


def _Kelime(ham, s):
    from .turkce import Kelime
    return Kelime(ham=ham, kok=ham, s=s, sk=s)
