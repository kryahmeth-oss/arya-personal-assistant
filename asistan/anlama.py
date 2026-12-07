"""ARYA 5 — doğal Türkçe anlama katmanı.

Eski kural motoru (niyet.py … niyet4.py) her cümleyi tek başına ve anahtar sözcükle yorumluyordu. Bu katman,
hatırlatma ailesini (oluştur / sorgula / iptal / olumsuz / ertele / tamamlandı / düzelt) ve konuşma içindeki
düzeltmeleri anlamına göre çözer; konuyu ve zamanı ayıklar, eksik bilgiyi bildirir. Hiçbir işlem yapmaz:
yalnızca yapılandırılmış bir öneri döndürür; işlemi diyalog yöneticisi doğrulayarak uygular.
"""
import re

from .zaman_ifade import cozumle, norm, sozcukler

UYANDIRMA = {"arya", "aria", "ariya", "harya", "arye", "hey", "ey"}
DOLGU = {"ee", "eee", "ii", "hmm", "sey", "yani", "hani", "iste", "lutfen", "bakalim", "pardon", "efendim", "aa", "ay"}
SORU_EKLERI = {"mi", "mu", "mı", "mü", "misin", "musun", "misiniz", "musunuz", "miyiz", "muyuz"}
RICA = {"hatirlatir", "hatirlatabilir", "ekler", "ekleyebilir", "kurar", "kurabilir", "yapar", "yapabilir", "olusturur",
        "olusturabilir", "tutar", "tutabilir", "dusurur", "dusebilir", "uyarir", "uyarabilir", "verir", "verebilir",
        "kaydeder", "kaydedebilir", "alir", "alabilir"}
OLUSTURMA_FIIL = ("yap", "kur", "ekle", "olustur", "koy", "ayarla", "kaydet", "al")
SORGU_SOZ = {"var", "neler", "hangi", "hangileri", "ne", "nedir", "neymis", "listele", "goster", "soyle", "oku", "kac",
             "kacta", "say", "sirala", "neydi", "nelerdi", "kurulu", "kurdun", "kurdum"}
IPTAL_SOZ = {"sil", "iptal", "kaldir", "vazgec", "silsene", "sil", "silebilir", "kapat"}
BELIRSIZ_KONU = {"birini", "birine", "birisini", "birisine", "biri", "bir", "sey", "seyi", "seyler", "bisey", "bir sey",
                 "birseyi", "bir yere", "yere", "onu", "bunu", "sunu", "bunlari", "sunlari", "onlari"}
ZAMIR = {"bunu", "sunu", "onu", "bunlari", "sunlari", "bununla", "onunla", "bunun", "onun"}
TAMAM_SOZ = {"hallettim", "hallettik", "halloldu", "tamamladim", "tamamlandi", "tamamdir", "yaptim", "yapildi",
             "bitirdim", "bitti", "aradim", "gorustum", "gonderdim", "odedim", "aldim", "teslim"}
VAZGEC_SOZ = {"vazgectim", "vazgec", "bosver", "iptal", "gerek yok", "bos ver", "unut gitsin", "unut", "kalsin",
              "bos ver gitsin", "vazgectik", "iptal et", "gerek kalmadi", "neyse"}
OLAY_SOZ = ("toplanti", "randevu", "gorusme", "ziyaret", "sunum", "ders", "mac", "dugun", "doktor", "muayene", "ucus",
            "toren", "egitim", "webinar", "fuar", "telekonferans")


def _harf_uyumu(kok):
    son = next((h for h in reversed(kok.lower()) if h in "aıoueiöüâî"), "a")
    return "ma" if son in "aıouâ" else "me"


def fiilden_ad(sozcuk):
    """'arayacağım' -> 'aramayı', 'aramam' -> 'aramayı', 'edeceğim' -> 'etmeyi', 'gideceğim' -> 'gitmeyi'.
    Döner: (yeni sözcük, değişti_mi)."""
    s = sozcuk
    k = s.lower().replace("ı", "ı")
    m = re.fullmatch(r"(.+?)y?(acağ|eceğ|acag|eceg)(ım|im|ız|iz|um|üm)", k)
    kok = None
    if m:
        kok = m.group(1)
    else:
        m = re.fullmatch(r"(.+?)(mam|mem|mamız|memiz|malıyım|meliyim|malıyız|meliyiz)", k)
        if m:
            kok = m.group(1)
    if not kok or len(kok) < 2:
        return sozcuk, False
    if kok.endswith("ed"):
        kok = kok[:-2] + "et"
    elif kok in ("gid", "gıd"):
        kok = "git"
    elif kok.endswith("d") and kok[:-1] in ("e", "ed"):
        kok = kok[:-1] + "t"
    ek = _harf_uyumu(kok)
    return kok + ek + ("yı" if ek == "ma" else "yi"), True


def temizle(metin):
    """Başındaki uyandırma sözcüğünü ve dolgu sözcüklerini atar; Whisper'ın bilinen hatalarını düzeltir."""
    s = (metin or "").strip()
    s = re.sub(r"^\s*(hey|ey)?\s*(arya|aria|ariya|harya|arye)\b[\s,.:;!-]*", "", s, flags=re.I)
    s = re.sub(r"^\s*(ee+|ıı+|hmm+|şey|yani|hani)\b[\s,]*", "", s, flags=re.I)
    # Whisper'ın 'hatırlat' biçimlerini yanlış yazması: hatılat, haterlat, hatrlat, hatırlad
    s = re.sub(r"\bhat[ıie]?r?la(t|d)", "hatırlat", s, flags=re.I)
    s = re.sub(r"\bhatırlatma\s+yazısı\b", "hatırlatma yap", s, flags=re.I)
    from .sozluk import duzelt
    return duzelt(s).strip()


def _belirtec(metin):
    """[(özgün, normal)] — virgül/nokta belirteçleri korunur."""
    return [(h, norm(h)) for h in sozcukler(metin)]


_SAYI_SOZ = {"on", "yirmi", "otuz", "kirk", "elli", "saat"}


def _cumle_bol(metin):
    """'…, bir de …', '… ayrıca …' ile ayrılmış iki ayrı işi böler. 'on birde' (saat 11) bölünmez."""
    parca, son = [], 0
    for m in re.finditer(r",?\s+\b(bir de|birde|ayrıca|ayrica|ve bir de|sonra da)\b\s*,?\s*", metin, flags=re.I):
        onceki = norm((metin[:m.start()].split() or [""])[-1])
        if onceki in _SAYI_SOZ and m.group(1).lower() in ("birde", "bir de") and "," not in m.group(0):
            continue
        parca.append(metin[son:m.start()])
        son = m.end()
    parca.append(metin[son:])
    parca = [p.strip(" ,.") for p in parca if p and p.strip(" ,.")]
    # "Yarın sabah 9'da X'i, öğleden sonra 4'te de Y'yi hatırlat": virgülün iki yanında da ayrı zaman varsa iki iş
    ince = []
    for p in parca:
        ince.extend(_virgulle_bol(p))
    return ince if len(ince) > 1 else [metin]


def _virgulle_bol(p):
    from .zaman_ifade import cozumle
    if "," not in p:
        return [p]
    bolum = [x.strip() for x in p.split(",") if x.strip()]
    if len(bolum) < 2:
        return [p]
    def icerikli(x):
        z = cozumle(x)
        ham = [norm(t) for t in sozcukler(x)]
        return any(i not in z.kullanilan and t not in (",", ".", "saat", "de", "da", "ve") and t not in UYANDIRMA | DOLGU
                   and not t.startswith("hatirlat") for i, t in enumerate(ham))
    zamanli = [not cozumle(x).bos_mu() for x in bolum]
    if sum(zamanli) < 2:
        return [p]
    sonuc = [bolum[0]]
    for x, z in zip(bolum[1:], zamanli[1:]):
        if z and icerikli(sonuc[-1]) and icerikli(x):
            sonuc.append(x)
        else:
            sonuc[-1] += ", " + x
    # "… 4'te de faturayı …": zamandan sonra gelen "de/da" (ayrıca) eki konuya karışmasın
    return [re.sub(r"(\S+'?(?:te|ta|de|da))\s+(?:de|da)\s+", r"\1 ", x, count=1, flags=re.I) for x in sonuc]


DOVIZ_SOZ = {"dolar", "dolari", "dolarin", "euro", "euroyu", "avro", "avroyu", "sterlin", "sterlini", "altin", "altini",
             "doviz", "dovizi", "kur", "kuru", "kurlari", "frank", "yen"}


UYANDIR_SOZ = {"uyandir", "uyandirir", "uyandirsana", "uyandirabilir", "uyandirin", "uyandiriver", "kaldir"}


def alarm_mi(t):
    """'alarm', 'alarmı', Whisper'ın duyduğu 'alern', 'alarım', 'alerm' gibi biçimler; 'beni uyandır'."""
    return (t.startswith(("alarm", "alern", "alerm", "alarim", "alarin", "alaram")) and not t.startswith("alarmist")) or \
        t in UYANDIR_SOZ - {"kaldir"}


def alarm_cumlesi(T):
    """Uyandırma/hatırlatma alarmı mı (döviz alarmı değil)?"""
    if not any(alarm_mi(t) for t in T):
        return False
    # "dolar 40'ı geçince alarm kur": döviz alarmı. ('kur' fiili tek başına döviz sayılmaz.)
    return not any(t in DOVIZ_SOZ - {"kur"} for t in T)


def aile_mi(T):
    """Cümle hatırlatma ailesinden mi? (oluştur/sorgula/sil/ertele/olumsuz)"""
    S = " ".join(T)
    if any(t.startswith("hatirlat") for t in T):
        return True
    if alarm_cumlesi(T):
        return True
    if any(t.startswith("unutma") for t in T) or re.search(r"\bunut(mayalim|mayayim|mamam|mamamiz|mamaliyim)\b", S):
        return True
    if re.search(r"\b(aklimda|aklinda|aklimizda)\s+(tut|tutar|tutsana|olsun|bulunsun)", S):
        return True
    if any(t.startswith("ertele") for t in T):
        return True
    return False


def _olumsuz(T):
    S = " ".join(T)
    if re.search(r"\bhatirlatma(yi)?\s+(yapma|kurma|ekleme|olusturma|koyma)\b", S):
        return True
    if re.search(r"\bhatirlat(mana|maya|mak|man)\s+(gerek|lazim)\s+(yok|degil)", S):
        return True
    if re.search(r"\bhatirlat(masan|mayin|masin|mayiver|manı istemiyorum|mani istemiyorum)\b", S):
        return True
    if re.search(r"\bistemiyorum\b", S) and any(t.startswith("hatirlat") for t in T):
        return True
    # "Mehmet Bey'i hatırlatma" — nesne + olumsuz emir; "hatırlatma yap/kur" değil
    if T and T[-1] in ("hatirlatma",) and len(T) >= 2 and not any(t.startswith(OLUSTURMA_FIIL) for t in T) \
            and re.search(r"(yi|yu|i|u|ı|ü|yı|yü)$", T[-2]) and T[-2] not in ("bir", "bi"):
        return True
    return False


def _sorgu(T):
    if not any(t.startswith("hatirlatma") or t.startswith("hatirlatacak") or alarm_mi(t) for t in T):
        return False
    if any(t.startswith(f) for t in T for f in ("ekle", "kur", "olustur", "koy", "ayarla")):
        return False
    if any(t in RICA for t in T):
        return False
    if set(T) & SORGU_SOZ:
        return True
    return any(t in SORU_EKLERI for t in T) and any(t.startswith(("hatirlatmam", "hatirlatmalar")) for t in T)


def _iptal(T):
    return any(t.startswith(("hatirlatma", "alarm")) for t in T) and \
        any(t in IPTAL_SOZ or t.startswith(("sil", "iptal", "kaldir")) for t in T)


def _konu_ayikla(belirtecler, kullanilan):
    """Zaman ifadesi ve komut sözcükleri dışındaki özgün sözcüklerden konu."""
    kalan = []
    for i, (h, t) in enumerate(belirtecler):
        if i in kullanilan or t in (",", ".", "") or not t:
            continue
        if t in UYANDIRMA:
            # Hitap ("Arya, …" / "…, Arya") konuya girmez; ama "ARYA kalıcılık denemesi" gibi ad olarak geçen ARYA kalır
            onceki = belirtecler[i - 1][1] if i > 0 else ","
            sonraki = belirtecler[i + 1][1] if i + 1 < len(belirtecler) else ","
            if i <= 1 or onceki in (",", ".") or sonraki in (",", ".") or t in ("hey", "ey"):
                continue
        if t in DOLGU or t in SORU_EKLERI:
            continue
        if t.startswith(("hatirlat", "unutma", "unutmay", "ertele")) or alarm_mi(t):
            continue
        if t in RICA or t in ("bana", "beni", "bize", "icin", "lutfen", "aklimda", "aklinda", "aklimizda", "tut", "tutar",
                              "tutsana", "olsun", "lazim", "gerekiyor", "gerek", "gerekli", "istiyorum", "isterim",
                              "saat", "da", "de", "not", "dus", "dusur", "dusersin", "yap", "yapsana", "yapar", "kur",
                              "kursana", "ekle", "eklesene", "olustur", "olusturur", "kaydet", "kaydedecegiz", "kaydedelim",
                              "kaydeder", "haber", "ver", "versene", "uyar", "uyarsana", "uyar", "beni", "sana", "tamam",
                              "evet", "zorundayim", "sart", "unut", "et", "diye", "kadar"):
            continue
        if t.startswith("uyar") and not t.startswith("uyari"):
            continue
        kalan.append(h.strip(",.!?;:"))
    # ARYA 5.3: konunun başındaki ay adına çok benzeyen ama ay olmayan sözcük ("Klasım pazartesi…") Whisper hatasıdır
    if kalan and len(kalan) > 1:
        ilk = norm(kalan[0])
        if len(ilk) >= 4 and ilk not in _AYLAR_SADE and any(_mesafe1(ilk, a) for a in _AYLAR_SADE):
            kalan = kalan[1:]
    # Fiil biçimini addan konuya çevir: "arayacağım" -> "aramayı", "kontrol edeceğim" -> "kontrol etmeyi"
    for i, h in enumerate(kalan):
        sonraki = norm(kalan[i + 1]) if i + 1 < len(kalan) else ""
        if sonraki.startswith(("gerek", "lazim")):
            # ARYA 5.3: "su içmem gerektiğini" → "su içmen gerektiğini" (ARYA sana söyler); 'içmeyi' yapılmaz
            kalan[i] = re.sub(r"(m[ae])m(ız|iz)?$", lambda m: m.group(1) + ("n" + ("ız" if m.group(2) == "ız" else
                              "iz") if m.group(2) else "n"), h)
            continue
        yeni, degisti = fiilden_ad(h)
        if degisti:
            kalan[i] = yeni
    konu = " ".join(k for k in kalan if k)
    konu = re.sub(r"\s+", " ", konu).strip(" ,.;:")
    return konu


_AYLAR_SADE = ("ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim",
               "aralik")


def _mesafe1(a, b):
    """Tam bir harf eklenmiş/çıkarılmış/değişmiş mi (eşit değil)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    kisa, uzun = (a, b) if len(a) < len(b) else (b, a)
    return any(uzun[:i] + uzun[i + 1:] == kisa for i in range(len(uzun)))


def konu_belirsiz_mi(konu):
    if not konu:
        return True
    k = " ".join(norm(s) for s in konu.split())
    if k in BELIRSIZ_KONU or k in ("bir sey", "bir seyi", "birseyi", "sey"):
        return True
    sozler = k.split()
    return all(s in BELIRSIZ_KONU or s in ("bir", "sey", "seyi") for s in sozler)


def zamir_mi(konu):
    return bool(konu) and all(norm(s) in ZAMIR or norm(s) in ("ilgili", "hakkinda", "icin") for s in konu.split())


def hatirlatma_coz(metin, simdi=None, mesai_bitis=None, tarih_varsayilan=None, kesin_aile=False):
    """Bir cümle(cik) için hatırlatma önerisi ya da None.
    Döner: {"islem": "olustur"|"sorgu"|"olumsuz"|"iptal"|"ertele"|"duzelt", "konu", "zaman" (Sonuc),
            "acik_istek": bool (hatırlat/unutma/uyar gibi açık sözcük var mı), "uyar": bool}"""
    m = temizle(metin)
    B = _belirtec(m)
    T = [t for _, t in B if t not in (",", ".")]
    if not T:
        return None
    S = " ".join(T)
    aile = aile_mi(T)
    uyar = any(t.startswith("uyar") and not t.startswith("uyari") for t in T)
    gerek = bool(re.search(r"\b(lazim|gerekiyor|gerek|zorundayim|sart|gerekli)\b", S)) and \
        any(re.search(r"(mam|mem|mamiz|memiz|maliyim|meliyim|mak|mek)$", t) for t in T)
    gelecek = any(re.search(r"y?(acag|eceg)(im|iz)$", t) for t in T)
    kaydet_gelecek = bool(re.search(r"\b(kaydedecegiz|kaydedelim|kaydedecegim|not alalim|not dus|not dusur|not dusersin)\b",
                                    S))
    olay = bool(re.search(r"\b(" + "|".join(OLAY_SOZ) + r")\w*\s+(var|olacak|varmis)\b", S))
    haber = bool(re.search(r"\bhaber\s+ver", S))
    zs = cozumle(m, simdi=simdi, mesai_bitis=mesai_bitis, tarih_varsayilan=tarih_varsayilan, alarm=alarm_cumlesi(T))
    zaman_var = not zs.bos_mu() or bool(zs.hatalar)
    acik_hat = any(t.startswith("hatirlat") for t in T)
    soru_kelime = bool(set(T) & {"ne", "neler", "nereye", "nerede", "kim", "kimi", "hangi", "nasil", "neden", "niye"}) or \
        "?" in m and not any(t in RICA for t in T)
    # "Bugün beni yalnızca önemli konularda uyar": bildirim eşiği (mod), hatırlatma değil
    if re.search(r"\b(yalniz|yalnizca|sadece|bir tek)\b.*\b(onemli|kritik|acil)\b", S) and not acik_hat:
        return None
    # Soru cümlesi ("Yarın neler yapacağız?") hatırlatma değildir — "hatırlatmam var mı?" gibi sorgular hariç
    alarm = alarm_cumlesi(T)
    if soru_kelime and not acik_hat and not alarm and not kesin_aile:
        return None
    # "Son hatırlatmayı göster", zamansız "son hatırlatmayı düzelt": ARYA 2'nin yerleşik akışları işler
    if acik_hat and re.search(r"\b(son|onceki|biraz once|az once|sonuncu)\b", S) and not kesin_aile:
        if re.search(r"\b(goster|oku|soyle|neydi|nedir|ne)\b", S) or (re.search(r"\b(duzelt|degistir|guncelle)\w*", S)
                                                                      and not zaman_var):
            return None
    # "Unutma / aklında tut": zaman ya da gelecek/gereklilik fiili yoksa bu bir not ya da karardır (hafıza), hatırlatma değil
    unut_aile = aile and not acik_hat and not any(t.startswith("ertele") for t in T) and not alarm_cumlesi(T)
    if unut_aile and not kesin_aile and not (zaman_var or gerek or gelecek):
        icerik = [t for t in T if t not in UYANDIRMA | DOLGU and not t.startswith(("unut", "aklim", "aklin", "tut"))
                  and t not in ("sunu", "bunu", "onu", "bir", "sey", "var", "gereken", "gerekiyor", "lazim", "mam", "mem",
                                "olsun", "bunun", "icin", "seyi", "da", "de", "ki")]
        if icerik:
            return None
    if not (aile or kesin_aile):
        if uyar and zaman_var:
            aile = True
        elif haber and zaman_var:
            aile = True
        elif (gerek or gelecek or olay or kaydet_gelecek) and zaman_var:
            aile = True
        else:
            return None
    if any(t.startswith("ertele") for t in T) or re.search(r"\btekrar\s+(hatirlat|soyle|uyar|sor)", S) or \
            (re.search(r"\bsonra\s+tekrar\b", S)):
        islem = "ertele"
    elif _olumsuz(T):
        islem = "olumsuz"
    elif _iptal(T):
        islem = "iptal"
    elif _sorgu(T):
        islem = "sorgu"
    elif re.search(r"\b(son|onceki|biraz once|az once)\b.*\bhatirlatma", S) and \
            re.search(r"\b(yap|olsun|al|cek|tasi|degistir|duzelt|guncelle)\w*", S) and zaman_var:
        islem = "duzelt"
    else:
        islem = "olustur"
    if islem == "olustur" and alarm and not zs.tarih_turu and not zs.tekrar and not zs.goreli_sn:
        # Alarm: "7'de beni uyandır" (saat geçtiyse yarın), "sabaha alarm kur" (sabah = ertesi sabah)
        import datetime as dt
        simdi_ = simdi or dt.datetime.now()
        if zs.saat and any(h[0] == "gecmis_saat" for h in zs.hatalar):
            zs.hatalar = [h for h in zs.hatalar if h[0] != "gecmis_saat"]
            zs.tarih = simdi_.date() + dt.timedelta(days=1)
            zs.zaman = dt.datetime.combine(zs.tarih, dt.time(*zs.saat))
            zs.eksik = None
        elif "sabaha" in T and zs.tarih is None and simdi_.hour >= 5:
            zs.tarih = simdi_.date() + dt.timedelta(days=1)
            if zs.saat:
                zs.zaman = dt.datetime.combine(zs.tarih, dt.time(*zs.saat))
                zs.eksik = None
    konu = _konu_ayikla(B, zs.kullanilan) if islem in ("olustur", "duzelt") else None
    # 6.2 (gerçek konuşma, 30.11 13:15): "1 dakika sonra hatırlat: Kahve makinana bağlanmamı ister misin" konusu
    # "Kahve makinana bağlanmamı ister" diye bozuluyordu. İki noktadan sonra yazılan metin konunun KENDİSİDİR, aynen alınır.
    iki_nokta = re.search(r"(?is)(?:hat[ıi]rlat\w*|uyar\w*|alarm\w*)\s*(?:şunu|sunu|bunu)?\s*[:：]\s*(.+)$", metin or "")
    if islem == "olustur" and iki_nokta and iki_nokta.group(1).strip(" .\n"):
        konu = re.sub(r"\s+", " ", iki_nokta.group(1)).strip(" .")
    if islem == "olustur" and konu and re.fullmatch(r"(bir|bi)?\s*(hatırlatma|alarm)\w*", konu, flags=re.I):
        konu = ""
    if islem == "olustur" and alarm_cumlesi(T):
        # "Sabaha alarm kur/dur(!)": konu yoksa 'Alarm' — ARYA "neyi hatırlatayım" diye sormaz
        artik = [w for w in (konu or "").split() if norm(w) not in ("dur", "kurar", "kurarmisin", "mi", "misin", "bir", "bi")]
        konu = " ".join(artik) or "Alarm"
    if islem == "olustur" and olay and not acik_hat:
        mo = re.search(r"(?i)(\S+)\s+(var|olacak|varmış|varmis)\b", m)
        if mo:
            from .niyet import _etkinlik_adi
            konu = _etkinlik_adi(mo.group(1))
    if islem == "olustur" and konu:
        konu = re.sub(r"(?i)^(yaz|kaydet|ekle|kur|oluştur|olustur)\s+", "", konu).strip()
    return {"islem": islem, "konu": konu or "", "zaman": zs, "acik_istek": aile and not (gerek or gelecek or olay) or
            any(t.startswith("hatirlat") for t in T), "uyar": uyar, "metin": m}


def _ayni_istek(a, b):
    """İki çözüm aynı isteğin tekrarı mı? ("…7'ye alarm kurar mısın? Sabah 7'ye alarm kur.")"""
    if a["islem"] != b["islem"]:
        return False
    za, zb = a["zaman"], b["zaman"]
    if za.saat and zb.saat:
        return za.saat == zb.saat and (za.tarih is None or zb.tarih is None or za.tarih == zb.tarih
                                       or bool(zb.hatalar) or bool(za.hatalar))
    if za.goreli_sn or zb.goreli_sn:
        return za.goreli_sn == zb.goreli_sn
    ka = {norm(x)[:5] for x in (a.get("konu") or "").split()}
    kb = {norm(x)[:5] for x in (b.get("konu") or "").split()}
    return a["islem"] in ("sorgu", "olumsuz", "iptal") or (bool(ka) and ka == kb)


# ---------------------------------------------------------------- ARYA 5.4.2: hatırlatmanın söyleyeceği söz
# 29.11 11:01: "Yarın 10.30'da kargo geleceğini hatırlat. Ama bunu [AD], mağazadan kargo gelecek. Aldığın
# kulaklık gelmiş mi bir kontrol (et diye hatırlat)." — ikinci kısım yoksayılmış, yalnız "kargo geleceğini" kurulmuştu.
_SOZ_FIIL = r"(?:hatırlat|hatirlat|söyle|soyle|uyar|de)\w*"
_SOZ_YASAK_BAS = ("unutma", "hatırlat", "hatirlat", "ertele", "iptal", "sil", "kur", "ayarla", "da ", "de ")


def soz_duzelt(soz):
    """Whisper yazımlarını düzeltir, tırnak/dolgu temizler, ilk harfi büyütür, sonuna nokta koyar."""
    s = (soz or "").strip().strip("\"'“”‘’«»:;,. ")
    s = re.sub(r"(?i)\bcargo\b", "kargo", s)
    s = re.sub(r"(?i)\bhepsi ?burada(?:'?dan|n)\b", "Hepsiburada'dan", s)
    s = re.sub(r"(?i)\bhepsi ?burada(?=\s+(?:kargo|sipariş|siparis|paket|ürün|urun)\b)", "Hepsiburada", s)
    s = re.sub(r"(?i)\btrend ?yol(dan|'dan)?\b", lambda m: "Trendyol" + ("'dan" if m.group(1) else ""), s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    return s if s[-1] in ".!?" else s + "."


def ozel_soz_ayir(metin):
    """Hatırlatmanın ZAMANI GELİNCE söyleyeceği özel sözü ayırır. Döner: (kalan_metin, söz | None).
    Kalıplar: «… hatırlat, ama bunu şöyle söyle: X» · «hatırlatırken / zamanı gelince X de» · «bunu X diye hatırlat» ·
    «'X' diye hatırlat» · ayrı cümlede «Ama bunu X.» (Whisper «diye hatırlat»ı kesmiş olabilir)."""
    m = metin or ""
    kal = [
        # 'X' diye hatırlat / "X" şeklinde söyle
        r"[\"“'‘](?P<s>[^\"”'’]{6,})[\"”'’]\s*(?:diye|şeklinde|seklinde|olarak)\s+" + _SOZ_FIIL,
        # (ama/ve) (bunu) şöyle/şu şekilde söyle/hatırlat: X
        r"(?:\b(?:ama|ve|fakat)\s+)?(?:\b(?:bunu|onu|bana)\s+)?\b(?:şöyle|soyle|şu şekilde|su sekilde|şu sözle|şu cümleyle)\s+"
        r"(?:hatırlat|hatirlat|söyle|soyle|de|uyar)\w*\s*[:,.]?\s*(?P<s>.{6,})$",
        # hatırlatırken / hatırlattığında / zamanı gelince (bana) X (de / diye söyle)
        r"\b(?:hatırlatırken|hatirlatirken|hatırlattığında|hatirlattiginda|zamanı gel(?:ince|diğinde)|"
        r"zamani gel(?:ince|diginde)|vakti gel(?:ince|diğinde)|saati gel(?:ince|diğinde)|çaldığında|caldiginda)\s*,?\s*"
        r"(?:bana\s+)?(?:şunu söyle|sunu soyle|şöyle de|soyle de|şöyle söyle)?\s*[:,]?\s*(?P<s>.{6,}?)"
        r"(?:\s+(?:de|diye söyle|diye hatırlat|diye hatirlat|söyle|soyle))?\s*[.!]?$",
        # (ama) bunu X diye/şeklinde hatırlat
        r"(?:\b(?:ama|ve|fakat)\s+)?\b(?:bunu|onu)\s+(?P<s>.{6,}?)\s+(?:diye|şeklinde|seklinde|olarak)\s+" + _SOZ_FIIL,
    ]
    for k in kal:
        mo = re.search(k, m, flags=re.I | re.S)
        if mo:
            soz = mo.group("s")
            if soz.lower().startswith(_SOZ_YASAK_BAS) or len(soz.split()) < 2:
                continue
            once, sonra = m[:mo.start()].rstrip(" ,"), m[mo.end():].lstrip()
            if re.search(r"(?i)hat[ıi]rlat", m) and not re.search(r"(?i)hat[ıi]rlat|alarm|unutma|uyar", once + sonra):
                once += " hatırlat"  # "… 'X' diye hatırlat": fiil sözle birlikte gitti, hatırlatma isteği kalsın
            kalan = re.sub(r"\s+([.,!?])", r"\1", (once + " " + sonra).strip(" ,"))
            return kalan, soz_duzelt(soz)
    # Ayrı cümle: "… hatırlat. Ama bunu [AD], mağazadan kargo gelecek. Aldığın kulaklık …"
    mo = re.search(r"(?:(?<=[.?!])|^)\s*(?:ama|fakat|ve)\s+(?:bunu|onu)\s+(?P<s>.+)$", m, flags=re.I | re.S)
    if mo and mo.start() > 0 and re.search(r"(?i)hat[ıi]rlat", m[:mo.start()]):
        soz = re.sub(r"(?i)\s+(?:diye|şeklinde)\s+" + _SOZ_FIIL + r"\s*[.!]?\s*$", "", mo.group("s"))
        if len(soz.split()) >= 3 and not soz.lower().startswith(_SOZ_YASAK_BAS):
            return m[:mo.start()].strip(), soz_duzelt(soz)
    return m, None


def cozumle_cok(metin, simdi=None, mesai_bitis=None):
    """Hatırlatma işleri + ARYA 5.4.2: zamanı gelince söylenecek özel söz ("soz") ayrılır ve kurulan hatırlatmaya bağlanır."""
    kalan, soz = ozel_soz_ayir(metin)
    if not soz:
        isler = _cozumle_cok(metin, simdi=simdi, mesai_bitis=mesai_bitis)
        # "Yarın 10.30'da kargo geldi mi diye hatırlat" → zamanı gelince "Kargo geldi mi?"
        if re.search(r"(?i)\b(mi|mı|mu|mü)\s+diye\s+(hatırlat|hatirlat|sor|uyar)", metin or ""):
            ol = [r for r in isler if r["islem"] == "olustur" and r.get("konu")]
            if len(ol) == 1:
                k = ol[0]["konu"].strip(" '\"“”‘’")
                son = next((h for h in reversed(k.lower()) if h in "aıoueiöü"), "i")
                ek = {"a": "mı", "ı": "mı", "e": "mi", "i": "mi", "o": "mu", "u": "mu", "ö": "mü", "ü": "mü"}[son]
                ol[0]["soz"] = soz_duzelt(k + " " + ek).rstrip(".") + "?"
        return isler
    isler = _cozumle_cok(kalan, simdi=simdi, mesai_bitis=mesai_bitis)
    olusturlar = [r for r in isler if r["islem"] == "olustur"]
    if not olusturlar:
        return _cozumle_cok(metin, simdi=simdi, mesai_bitis=mesai_bitis)
    olusturlar[-1]["soz"] = soz
    if not olusturlar[-1].get("konu"):
        olusturlar[-1]["konu"] = konu_sozden(soz)
    return isler


def konu_sozden(soz):
    """Söz verildi ama konu yoksa listede görünecek kısa konu: sözün ilk 6 sözcüğü."""
    w = soz.rstrip(".!?").split()
    return " ".join(w[:6]) + ("…" if len(w) > 6 else "")


def soz_duzenleme_mi(metin):
    """Zaman ve yeni hatırlatma içermeyen, yalnız 'şöyle söyle / … diye hatırlat' cümlesi: son hatırlatmanın sözü.
    Döner: söz | None."""
    kalan, soz = ozel_soz_ayir(metin)
    if not soz:
        mo = re.match(r"(?is)^\s*(?:ama|fakat)\s+(?:bunu|onu)\s+(?P<s>.{6,})$", metin or "")
        if mo and len(mo.group("s").split()) >= 3 and not mo.group("s").lower().startswith(_SOZ_YASAK_BAS) and \
                not re.search(r"(?i)\b(unutma|sil|iptal et|ertele|kaydet|aç|oku|göster|söyle|soyle|gönder|yolla|paylaş|"
                              r"ekle|yaz|not al)\s*[.!?]?$", mo.group("s")):
            soz = soz_duzelt(mo.group("s"))
            kalan = ""
        else:
            return None
    # Zaman ifadesi sözün DIŞINDA ya da sözün başındaysa bu yeni bir hatırlatmadır, söz düzeltmesi değil
    bas = " ".join(norm(soz).split()[:3])
    k = norm(kalan) + " | " + bas
    if re.search(r"\d", k) or re.search(r"\b(yarin|bugun|aksam|sabah|saat|dakika|haftaya|pazartesi|sali|carsamba|"
                                         r"persembe|cuma|cumartesi|pazar)\b", k):
        return None
    return soz


def _cozumle_cok(metin, simdi=None, mesai_bitis=None):
    """Cümledeki birden çok işi ayırır. İlk parçanın tarihi sonraki parçalara aktarılır ('yarın …, bir de öğleden sonra …').
    ARYA 5.1: Ayrı cümleler ayrı çözülür; aynı isteği iki kez söylemek ("…kurar mısın? Sabah 7'ye kur.") TEK iştir."""
    cumleler = [c.strip() for c in re.split(r"(?<=[.?!])\s+", temizle(metin)) if c.strip(" .?!,")]
    if len(cumleler) > 1:
        sonuc = []
        onceki_tarih = None
        for c in cumleler:
            for r in _cozumle_cok(c, simdi=simdi, mesai_bitis=mesai_bitis):
                zs = r["zaman"]
                if zs.tarih is None and zs.saat and onceki_tarih and zs.goreli_sn is None:
                    import datetime as dt
                    zs.tarih, zs.hatalar = onceki_tarih, [h for h in zs.hatalar if h[0] != "gecmis_saat"]
                    zs.zaman, zs.eksik = dt.datetime.combine(onceki_tarih, dt.time(*zs.saat)), None
                esi = next((x for x in sonuc if _ayni_istek(x, r)), None)
                if esi is not None:
                    if (not esi["konu"] or esi["konu"] == "Alarm") and r["konu"]:
                        esi["konu"] = r["konu"]
                    # ARYA 5.3: "Alarm kur. Yarın sabah 7.45'te alarm kur." — zamansız ilk istek, zamanlı tekrarla tamamlanır
                    ez, rz = esi["zaman"], r["zaman"]
                    if ez.saat is None and ez.goreli_sn is None and ez.tarih is None and \
                            (rz.saat is not None or rz.goreli_sn is not None or rz.tarih is not None):
                        konu = esi["konu"]
                        sonuc[sonuc.index(esi)] = r
                        if konu and konu != "Alarm" and (not r["konu"] or r["konu"] == "Alarm"):
                            r["konu"] = konu
                        if zs.tarih:
                            onceki_tarih = zs.tarih
                    continue
                if zs.tarih:
                    onceki_tarih = zs.tarih
                sonuc.append(r)
        return sonuc
    parcalar = _cumle_bol(temizle(metin))
    if len(parcalar) == 1:
        r = hatirlatma_coz(metin, simdi=simdi, mesai_bitis=mesai_bitis)
        return [r] if r else []
    sonuclar = []
    onceki_tarih = None
    # Cümlenin herhangi bir yerinde "hatırlat/unutma" varsa bütün parçalar hatırlatmadır ("…ara, bir de … hatırlat")
    butun_aile = aile_mi([norm(s) for s in sozcukler(metin)])
    for p in parcalar:
        r = hatirlatma_coz(p, simdi=simdi, mesai_bitis=mesai_bitis, tarih_varsayilan=onceki_tarih,
                           kesin_aile=bool(sonuclar) or butun_aile)
        if r is None:
            continue
        zs = r["zaman"]
        if zs.tarih is None and onceki_tarih is not None and zs.goreli_sn is None:
            zs.tarih = onceki_tarih
            if zs.saat is not None and not zs.hatalar:
                import datetime as dt
                zs.zaman = dt.datetime.combine(onceki_tarih, dt.time(*zs.saat))
                zs.eksik = None
            elif zs.saat is None:
                zs.eksik = "saat"
        if zs.tarih:
            onceki_tarih = zs.tarih
        sonuclar.append(r)
    return sonuclar


# ---------------------------------------------------------------- Düzeltme ve vazgeçme ifadeleri
DUZELTME_BAS = ("yok", "hayir", "hayır", "yanlis", "yanlış", "pardon", "aslinda", "aslında", "ay", "aa", "dur")


def vazgec_mi(metin):
    S = " ".join(norm(s) for s in sozcukler(temizle(metin)) if norm(s) not in (",", "."))
    S = S.strip()
    if S in VAZGEC_SOZ:
        return True
    return bool(re.fullmatch(r"(tamam |yok |hayir )?(vazgectim|vazgec|bos ver|bosver|iptal( et)?|gerek yok|unut gitsin|"
                             r"kalsin|neyse|vazgectik|onu bosver|bunu bosver|onu unut|bunu unut)( gitsin| lutfen| boyle)?",
                             S))


def duzeltme_coz(metin, simdi=None, mesai_bitis=None, varsayilan_tarih=None):
    """'Yok, 11 olsun', 'Yarın değil cuma günü olsun', 'Mehmet değil Ahmet Bey', 'Saat 11 olsun' ->
    {"saat": (s, d)|None, "tarih": date|None, "konu_degis": (eski, yeni)|None, "zaman": Sonuc} ya da None."""
    m = temizle(metin)
    B = _belirtec(m)
    T = [t for _, t in B if t not in (",", ".")]
    if not T:
        return None
    S = " ".join(T)
    # "X değil, Y" — konu ya da zaman değişikliği
    konu_degis = None
    sonrasi = m
    mm = re.search(r"(?i)^(?:(?:yok|hayır|hayir|pardon)[,\s]+)?(.+?)\s+değil[,\s]+(.+?)(?:\s+olsun|\s+olacak)?[.!]?$", m)
    if mm:
        eski, yeni = mm.group(1).strip(" ,"), mm.group(2).strip(" ,")
        z_eski = cozumle(eski, simdi=simdi)
        z_yeni = cozumle(yeni, simdi=simdi, mesai_bitis=mesai_bitis)
        if z_eski.bos_mu() and z_yeni.bos_mu():
            konu_degis = (eski, re.sub(r"(?i)\s*(olsun|olacak)$", "", yeni))
        sonrasi = yeni
    zs = cozumle(sonrasi, simdi=simdi, mesai_bitis=mesai_bitis, tarih_varsayilan=varsayilan_tarih)
    if zs.saat is None and not zs.tarih and not konu_degis and not zs.goreli_sn and zs.gun_adi is None:
        # yalın sayı: "11 olsun", "11", "yok 11'de"
        sayi = re.fullmatch(r"(?:(?:yok|hayir|hayır|tamam|pardon)\s*,?\s*)?(?:saat\s+)?(\d{1,2})(?:[.:](\d{2}))?"
                            r"(?:'?(?:de|da|te|ta|e|a|ye|ya))?\s*(?:olsun|olacak|yap|al|kur)?[.!]?", m.strip(), flags=re.I)
        if sayi:
            sa, dk = int(sayi.group(1)), int(sayi.group(2) or 0)
            if 0 <= sa <= 24 and dk < 60:
                sa = sa + 12 if 1 <= sa <= 6 else sa % 24
                zs.saat, zs.saat_acik = (sa, dk), True
    if zs.saat is None and zs.tarih is None and not konu_degis and zs.goreli_sn is None and not zs.hatalar:
        return None
    return {"saat": zs.saat if zs.saat_acik else None, "tarih": zs.tarih, "konu_degis": konu_degis, "zaman": zs,
            "goreli_sn": zs.goreli_sn}


def duzeltme_gibi_mi(metin):
    """Cümle bir önceki işlemi düzeltiyor gibi mi? (yeni bir komut değil)"""
    m = temizle(metin).strip()
    T = [norm(s) for s in sozcukler(m) if norm(s) not in (",", ".")]
    if not T:
        return False
    S = " ".join(T)
    if T[0] in ("yok", "hayir", "yanlis", "pardon", "aslinda", "dur") and len(T) <= 8:
        return True
    if " degil" in f" {S}" and len(T) <= 9:
        return True
    if T[-1] in ("olsun", "olacak") and len(T) <= 6:
        return True
    if re.fullmatch(r"(saat )?\d{1,2}([.:]\d{2})?(de|da|te|ta|e|a|ye|ya)?( olsun)?", S):
        return True
    return False


# ---------------------------------------------------------------- Bağlam göndermeleri
def gonderme_coz(metin):
    """'Onu aç', 'öbürünü aç', 'diğerini aç', 'bu dosyada ne eksik', 'bunu proje notlarına ekle', 'son raporu aç'.
    Döner: {"tur": ..., "sira": int|None} ya da None."""
    T = [norm(s) for s in sozcukler(temizle(metin)) if norm(s) not in (",", ".")]
    if not T:
        return None
    S = " ".join(T)
    ac = any(t in ("ac", "acsana", "acar", "acabilir", "goster", "getir") for t in T)
    if ac and re.search(r"\b(obur|oburu|oburunu|digeri|digerini|ikinci|ikinciyi|ikincisini|oteki|otekini)\b", S):
        sira = 2
        m = re.search(r"\b(ucuncu|ucuncuyu|ucuncusunu)\b", S)
        if m:
            sira = 3
        return {"tur": "dosya_ac", "sira": sira}
    if ac and re.search(r"\b(birinci|birinciyi|ilkini|ilki|ilk)\b", S):
        return {"tur": "dosya_ac", "sira": 1}
    if ac and re.search(r"\b(ucuncu|ucuncuyu|ucuncusunu)\b", S):
        return {"tur": "dosya_ac", "sira": 3}
    # ARYA 5.3: "son indirdiğim / son kullandığım dosyayı aç" bağlam değil, Windows'un son kullanılanlarıdır (niyet5)
    if re.search(r"\b(indirdigim|indirdim|kullandigim|indirilen|actigim|calistigim)\b", S):
        return None
    if ac and re.search(r"\b(onu|bunu|sunu|dosyayi|o dosyayi|bu dosyayi|son dosyayi)\b", S) and len(T) <= 5:
        return {"tur": "dosya_ac", "sira": None}
    if ac and re.search(r"\bson\s+(rapor|raporu|raporunu)\b", S):
        return {"tur": "son_rapor_ac", "sira": None}
    if re.search(r"\b(bu|o|su)\s+(dosya|dosyada|dosyanin|belge|belgede|belgenin|katalog|katalogda|foy|foyde)\b", S) or \
            re.search(r"^(bunda|onda|sunda)\b", S):
        if re.search(r"\b(eksik|kontrol|denetle|incele|hata|sorun|yanlis)\w*", S):
            return {"tur": "dosya_incele", "sira": None}
    if re.search(r"\b(bunu|onu|sunu|bu dosyayi|o dosyayi)\b", S) and re.search(r"\bproje\w*\b", S) and \
            re.search(r"\b(not|notlar|notlari|notlarina|ekle|bagla|kaydet)\w*", S):
        return {"tur": "proje_notu", "sira": None}
    if re.search(r"\b(baska|diger)\s+(dosya|dosyayi|belge)\w*\s+(kastettim|demek istedim|dedim)", S) or \
            S in ("onu degil", "bunu degil", "o degil", "yanlis dosya"):
        return {"tur": "dosya_secenekleri", "sira": None}
    return None


def acik_komut_mu(metin, uyandirma_kelimeleri=(), bekleyen=None):
    """Uyandırma sözcüğü Whisper'da duyulmadıysa (TV, başka konuşma) yalnızca AÇIK bir komut uygulanır.
    Açık komut: eski komut motorunun tanıdığı bir iş, açık sözcüklü bir hatırlatma isteği ('… hatırlat', 'unutma'),
    ya da süren bir soruya açık cevap (saat beklerken zaman ifadesi, 'vazgeçtim'). 'Akşam maç var' gibi
    TV'den gelebilecek cümleler komut sayılmaz."""
    if not metin or not metin.strip():
        return False
    try:
        from .niyet import coz
        n = coz(metin, list(uyandirma_kelimeleri or []))
    except Exception:
        n = None
    if n is not None and n.tur not in ("bilinmiyor", "yz_sor", "sohbet"):
        return True
    if any(r.get("acik_istek") and r.get("islem") in ("olustur", "sorgu", "iptal", "ertele", "duzelt")
           for r in cozumle_cok(metin)):
        return True
    if bekleyen:
        if vazgec_mi(metin):
            return True
        if bekleyen.get("bekledigi") in ("saat", "mesai_bitis", "zaman", "tarih"):
            from .zaman_ifade import cozumle
            return not cozumle(metin).bos_mu()
    return False


def zayif_cagri_karari(metin, acik, guven=None):
    """ARYA 5.4.1: "Arya"yı yalnız dilbilgisi tanıyıcısı duyduysa (zayıf çağrı) ARYA "Efendim {hitap}" der; arkasından
    gelen cümle için karar. Döner: 'uygula' | 'sor' | 'sessiz'.
      uygula — tanınan bir komut (acik=True; çağıran taraf cümle/sözcük/güven sınırını da denetler)
      sor    — komut tanınmadı ama cevap kısa (≤4 sözcük), tek cümle ve Whisper makul güvende: büyük olasılıkla
               kullanıcının "Efendim"e verdiği cevaptır → BİR KEZ "Anlayamadım, tekrar söyler misin?"
               (28.11 18:13–18:18 arası 7 gerçek komut sessizce düşmüştü)
      sessiz — boş, uzun ya da çok cümleli (çoğunlukla ortam sohbeti): hiçbir şey söylenmez, okunmaz."""
    import re as _re
    if acik:
        return "uygula"
    m = (metin or "").strip()
    if not m:
        return "sessiz"
    cumle = len([c for c in _re.split(r"[.!?]+", m) if c.strip()])
    if len(m.split()) <= 4 and cumle == 1 and (guven is None or guven >= -1.0):
        return "sor"
    return "sessiz"
