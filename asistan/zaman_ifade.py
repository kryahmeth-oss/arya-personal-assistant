"""ARYA 5 — Türkçe tarih ve saat ifadelerini çözümleme.

Kurallar (kullanıcının açık isteği):
  * Saat söylenmediyse saat UYDURULMAZ: sonuç "eksik: saat" der, ARYA sorar.
  * "Yarın sabah 14" gibi çelişkiler, tarih ile gün adının uyuşmaması ve geçmişteki açık tarih HATA olarak döner;
    ARYA kullanıcıya sorar. Geçmiş tarih kendiliğinden gelecek yıla KAYDIRILMAZ.
  * Türkiye saat dilimi (bilgisayarın yerel saati; ARYA Europe/Istanbul'u kullanır).

Kullanım:
    s = cozumle("yarın saat 10'da Mehmet Bey'i aramayı hatırlat")
    s.zaman        -> datetime ya da None
    s.eksik        -> None | "saat" | "tarih" | "mesai_bitis"
    s.hatalar      -> [(kod, açıklama)]
    s.kullanilan   -> zaman ifadesine ait sözcük sıra numaraları (konuyu ayıklamak için)
"""
import datetime as dt
import re
from dataclasses import dataclass, field

from .turkce import kucuk

_ASCII = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"})
AYLAR = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim", "aralik"]
AY_ADI = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
GUNLER = ["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar"]
GUN_ADI = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
BIRLER = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50}
# Sayı ve tarihlerin aldığı ekler (10'da, onda, 15'inde, 30'unda, bire, ikiye…)
EKLER = ("inde", "sinde", "unda", "sunda", "ünde", "sinda", "ında", "nda", "nde", "inci", "uncu",
         "den", "dan", "ten", "tan", "de", "da", "te", "ta", "ye", "ya", "si", "su", "i", "u", "e", "a", "ne", "na")
YER_EKLERI = ("de", "da", "te", "ta", "inde", "sinde", "unda", "sunda", "nda", "nde", "sinda")
BIRIMLER = {"dakika", "dakikalik", "dk", "saniye", "saat", "saatlik", "gun", "gunluk", "hafta", "ay", "yil", "mm", "cm", "kg",
            "tl", "lira", "euro", "dolar", "metre", "adet", "kisi", "tane", "yuzde", "derece", "kat", "numara", "nolu"}
DILIMLER = {
    "sabah": "sabah", "sabahleyin": "sabah", "sabahtan": "sabah", "sabaha": "sabah",
    "ogle": "ogle", "oglen": "ogle", "ogleyin": "ogle", "oglende": "ogle", "ogle vakti": "ogle",
    "ikindi": "ogleden_sonra", "ikindin": "ogleden_sonra",
    "aksamustu": "aksamustu", "aksam ustu": "aksamustu",
    "aksam": "aksam", "aksamleyin": "aksam", "aksama": "aksam", "aksamki": "aksam",
    "gece": "gece", "geceleyin": "gece", "geceye": "gece",
}
DILIM_ADI = {"sabah": "sabah", "ogle": "öğlen", "ogleden_sonra": "öğleden sonra", "ogleden_once": "öğleden önce",
             "aksamustu": "akşamüstü", "aksam": "akşam", "gece": "gece"}


def norm(sozcuk):
    """Tek sözcüğü karşılaştırma biçimine getirir: küçük harf, Türkçe karakterler ASCII, kesme işareti yok."""
    s = kucuk(sozcuk or "").translate(_ASCII)
    s = re.sub(r"['’`´‘]", "", s)
    s = re.sub(r"^[^\w]+|[^\w.:]+$", "", s)
    s = re.sub(r"(?<!\d)[.:]|[.:](?!\d)", "", s)
    return s


def sozcukler(metin):
    """Metni özgün sözcüklere böler (kesme işareti sözcüğün içinde kalır; virgül ayrı belirteç olur)."""
    m = re.sub(r"([,;!?])", r" \1 ", metin or "")
    m = re.sub(r"(?<!\d)\.(?!\d)", " . ", m)
    return [s for s in m.split() if s]


def _ek_ayir(t):
    """'10da' -> ('10', 'da'), 'onda' -> ('on', 'da'), '15inde' -> ('15', 'inde')."""
    m = re.fullmatch(r"(\d{1,4}(?:[.:]\d{2,3})?)([a-z]*)", t)
    if m:
        return m.group(1), m.group(2)
    for kelime in sorted(list(BIRLER) + list(ONLAR), key=len, reverse=True):
        if t.startswith(kelime):
            ek = t[len(kelime):]
            if ek == "" or ek in EKLER or ek in ("ye", "ya", "yi", "yu", "e", "a"):
                return kelime, ek
    return None, None


def _sayi_degeri(t):
    if t is None:
        return None
    if t.isdigit():
        return int(t)
    if t in BIRLER:
        return BIRLER[t]
    if t in ONLAR:
        return ONLAR[t]
    return None


@dataclass
class Sonuc:
    tarih: dt.date = None
    tarih_turu: str = None           # "acik" | "goreli" | "gun_adi" | "ayin_gunu"
    saat: tuple = None               # (saat, dakika) — söylenen biçim, dilim uygulanmış
    saat_acik: bool = False
    dilim: str = None
    goreli_sn: int = None
    tekrar: dict = None
    gun_adi: int = None
    hatalar: list = field(default_factory=list)
    kullanilan: set = field(default_factory=set)
    zaman: dt.datetime = None
    eksik: str = None
    mesai_bitimi: bool = False

    def bos_mu(self):
        return not (self.tarih or self.saat or self.dilim or self.goreli_sn or self.tekrar or self.gun_adi is not None
                    or self.mesai_bitimi)

    def ozet(self):
        return {"tarih": self.tarih.isoformat() if self.tarih else None, "saat": self.saat, "dilim": self.dilim,
                "goreli_sn": self.goreli_sn, "tekrar": self.tekrar, "eksik": self.eksik,
                "hatalar": [k for k, _ in self.hatalar],
                "zaman": self.zaman.strftime("%Y-%m-%d %H:%M") if self.zaman else None}


def _gun_farki(hedef_gun, bugun, kip):
    """kip: 'bu' (bu haftanın), 'sonraki' (en yakın gelecek), 'haftaya' (gelecek haftanın)."""
    fark = (hedef_gun - bugun.weekday()) % 7
    if kip == "haftaya":
        return (7 - bugun.weekday()) + hedef_gun
    if kip == "bu":
        return fark
    return fark  # 0 ise bugün; saat geçmişse çözümde bir hafta sonrasına alınır


def cozumle(metin, simdi=None, mesai_bitis=None, tarih_varsayilan=None, alarm=False):
    """Metindeki zaman ifadesini çözer. tarih_varsayilan: bekleyen işlemden gelen tarih (yalnız saat söylenirse)."""
    simdi = (simdi or dt.datetime.now()).replace(second=0, microsecond=0)
    bugun = simdi.date()
    ham = sozcukler(metin)
    T = [norm(s) for s in ham]
    S = Sonuc()
    n = len(T)

    def kullan(*idx):
        S.kullanilan.update(i for i in idx if 0 <= i < n)

    def tok(i):
        return T[i] if 0 <= i < n else ""

    # ---------- 1) Tekrarlama: "her pazartesi", "her ayın 5'inde", "her sabah", "her yıl", "hafta içi her gün" ----------
    for i, t in enumerate(T):
        if t != "her":
            continue
        s1, s2 = tok(i + 1), tok(i + 2)
        g = next((k for k, ad in enumerate(GUNLER) if s1.startswith(ad) and not (ad == "pazar" and s1.startswith("pazartesi"))), None)
        if g is not None:
            S.tekrar = {"tur": "haftalik", "gun": g}
            kullan(i, i + 1)
            if s2 == "gunu":
                kullan(i + 2)
        elif s1 in ("gun", "gunu", "sabah", "aksam", "gece", "oglen"):
            S.tekrar = {"tur": "gunluk"}
            kullan(i, i + 1)
            if s1 in ("sabah", "aksam", "gece", "oglen"):
                S.dilim = DILIMLER[s1]
            if tok(i - 2) == "hafta" and tok(i - 1) == "ici":
                S.tekrar = {"tur": "hafta_ici"}
                kullan(i - 2, i - 1)
        elif s1 == "hafta":
            S.tekrar = {"tur": "haftalik", "gun": None}
            kullan(i, i + 1)
        elif s1 in ("ay", "ayin", "ayin"):
            kullan(i, i + 1)
            if s2 == "ilk" and tok(i + 3).startswith("gun"):
                S.tekrar = {"tur": "aylik", "gun": 1}
                kullan(i + 2, i + 3)
            elif s2 == "son" and tok(i + 3).startswith("gun"):
                S.tekrar = {"tur": "aylik", "gun": -1}
                kullan(i + 2, i + 3)
            else:
                sayi, _ = _ek_ayir(s2)
                v = _sayi_degeri(sayi)
                if v and 1 <= v <= 31:
                    S.tekrar = {"tur": "aylik", "gun": v}
                    kullan(i + 2)
                else:
                    S.tekrar = {"tur": "aylik", "gun": None}
        elif s1 in ("yil", "sene"):
            S.tekrar = {"tur": "yillik"}
            kullan(i, i + 1)
        break

    # ---------- 2) Göreli süre: "15 dakika sonra", "yarım saat sonra", "iki saat sonra", "bir buçuk saat sonra" ----------
    for i, t in enumerate(T):
        if t not in ("sonra", "sonraya", "icinde", "sonrasina") and not (t.startswith("dakikaya") or t.startswith("saate")):
            continue
        j = i - 1 if t in ("sonra", "sonraya", "icinde", "sonrasina") else i
        birim = T[j] if j >= 0 else ""
        if t.startswith("dakikaya"):
            birim = "dakika"
        if birim.startswith("dakika") or birim == "dk":
            carpan = 60
        elif birim.startswith("saat"):
            carpan = 3600
        elif birim.startswith("saniye"):
            carpan = 1
        else:
            continue
        k = j - 1
        miktar = None
        if tok(k) == "yarim":
            miktar, bas = 0.5, k
        elif tok(k) == "ceyrek":
            miktar, bas = 0.25, k
        elif tok(k) == "bucuk":
            v = _sayi_degeri(_ek_ayir(tok(k - 1))[0])
            if v is not None:
                miktar, bas = v + 0.5, k - 1
        else:
            v = _sayi_degeri(_ek_ayir(tok(k))[0])
            if v is not None:
                bas = k
                if tok(k - 1) in ONLAR and tok(k) in BIRLER:
                    v, bas = ONLAR[tok(k - 1)] + BIRLER[tok(k)], k - 1
                miktar = v
        if miktar is None:
            continue
        S.goreli_sn = int(miktar * carpan)
        kullan(*range(bas, i + 1))
        break

    # ---------- 3) Tarih ----------
    if S.goreli_sn is None:
        for i, t in enumerate(T):
            if i in S.kullanilan:
                continue
            # "15 Aralık('ta)", "24 Kasım 2026"
            ay = next((k for k, ad in enumerate(AYLAR) if t.startswith(ad)), None)
            if ay is not None and i > 0:
                sayi, _ = _ek_ayir(tok(i - 1))
                v = _sayi_degeri(sayi)
                if tok(i - 2) in ONLAR and tok(i - 1) in BIRLER:
                    v = ONLAR[tok(i - 2)] + BIRLER[tok(i - 1)]
                    kullan(i - 2)
                if v and 1 <= v <= 31:
                    yil = bugun.year
                    yil_s = re.fullmatch(r"(20\d\d)[a-z]*", tok(i + 1))
                    if yil_s:
                        yil = int(yil_s.group(1))
                        kullan(i + 1)
                    else:  # 6.2 (B30): yıl söylenmediyse ve tarih 60 günden çok gerideyse gelecek yıl kastedilir (Aralık'ta "15 Ocak")
                        try:
                            if (bugun - dt.date(yil, ay + 1, v)).days > 60:
                                yil += 1
                        except ValueError:
                            pass
                    try:
                        S.tarih = dt.date(yil, ay + 1, v)
                        S.tarih_turu = "acik"
                    except ValueError:
                        S.hatalar.append(("gecersiz_tarih", f"{v} {AY_ADI[ay]} diye bir gün yok"))
                    kullan(i - 1, i)
                    break
            # "ayın 30'unda", "ayın 5'i"
            if t in ("ayin",) and not S.tekrar:
                sayi, _ = _ek_ayir(tok(i + 1))
                v = _sayi_degeri(sayi)
                if v and 1 <= v <= 31:
                    # 6.2 (B19): bu ayda o gün yoksa ya da geçtiyse ve gelecek ayda da yoksa SORULUR (sessizce bugüne/başka aya
                    # kurulmaz: 31 Ocak'ta "ayın 30'u" bugüne, Kasım'da "ayın 31'i" 31 Aralık'a kuruluyordu)
                    try:
                        d = dt.date(bugun.year, bugun.month, v)
                    except ValueError:
                        d = None
                        S.hatalar.append(("gecersiz_tarih", f"{AY_ADI[bugun.month - 1]} ayında {v}. gün yok"))
                    if d is not None and d < bugun:
                        ay2 = bugun.month % 12 + 1
                        try:
                            d = dt.date(bugun.year + (bugun.month == 12), ay2, v)
                        except ValueError:
                            d = None
                            S.hatalar.append(("gecersiz_tarih", f"bu ayın {v}'i geçti, {AY_ADI[ay2 - 1]} ayında {v}. gün yok"))
                    if d:
                        S.tarih, S.tarih_turu = d, "ayin_gunu"
                    kullan(i, i + 1)
                    break
    if S.tarih is None and S.goreli_sn is None:
        for i, t in enumerate(T):
            if i in S.kullanilan:
                continue
            if t in ("bugun", "bugunku", "bugune"):
                S.tarih, S.tarih_turu = bugun, "goreli"
                kullan(i)
            elif t in ("yarin", "yarina", "yarinki", "yarindan"):
                if t == "yarina" and tok(i + 1) == "kadar":
                    continue  # "yarına kadar" bir son tarihtir, hatırlatma zamanı değil
                S.tarih, S.tarih_turu = bugun + dt.timedelta(days=1), "goreli"
                kullan(i)
            elif t in ("obur", "obür", "ertesi") and tok(i + 1).startswith("gun"):
                S.tarih, S.tarih_turu = bugun + dt.timedelta(days=2), "goreli"
                kullan(i, i + 1)
            elif t.startswith("gun") and t in ("gun", "gunu") and tok(i - 1) == "bu" and tok(i - 2) != "her":
                pass
            else:
                sayi, _ = _ek_ayir(t)
                v = _sayi_degeri(sayi)
                if v and tok(i + 1) == "gun" and tok(i + 2) in ("sonra", "sonraya"):
                    S.tarih, S.tarih_turu = bugun + dt.timedelta(days=v), "goreli"
                    kullan(i, i + 1, i + 2)
            if S.tarih:
                break
    # Gün adları: "pazartesi", "haftaya cuma", "önümüzdeki salı", "bu cuma", "cuma günü", "perşembeye"
    if S.goreli_sn is None and not (S.tekrar and S.tekrar.get("tur") == "haftalik"):
        for i, t in enumerate(T):
            if i in S.kullanilan:
                continue
            g = next((k for k, ad in enumerate(GUNLER) if t.startswith(ad)), None)
            if g == 6 and (t.startswith("pazartesi") or t.startswith("pazara") and tok(i + 1) not in ("gunu",)):
                g = 0 if t.startswith("pazartesi") else None
            if g is None:
                continue
            if g == 6 and t not in ("pazar", "pazari", "pazara", "pazarki") and tok(i + 1) != "gunu":
                continue
            kip = "sonraki"
            if tok(i - 1) in ("haftaya",) or (tok(i - 2), tok(i - 1)) in (("gelecek", "hafta"), ("onumuzdeki", "hafta"),
                                                                           ("gelecek", "haftanin"), ("onumuzdeki", "haftanin")):
                kip = "haftaya"
                kullan(i - 1)
                if tok(i - 1) not in ("haftaya",):
                    kullan(i - 2)
            elif tok(i - 1) in ("onumuzdeki", "gelecek", "ilk"):
                kip = "sonraki"
                kullan(i - 1)
            elif tok(i - 1) == "bu":
                kip = "bu"
                kullan(i - 1)
            kullan(i)
            if tok(i + 1) in ("gunu", "gunune"):
                kullan(i + 1)
            S.gun_adi = g
            hedef = bugun + dt.timedelta(days=_gun_farki(g, bugun, kip))
            if S.tarih is not None and S.tarih_turu == "acik":
                if S.tarih.weekday() != g:
                    S.hatalar.append(("gun_uyusmazligi",
                                      f"{S.tarih.day} {AY_ADI[S.tarih.month - 1]} {GUN_ADI[S.tarih.weekday()]} günü; "
                                      f"sen {GUN_ADI[g]} dedin"))
            elif S.tarih is not None and S.tarih_turu == "goreli":
                if S.tarih.weekday() != g:
                    S.hatalar.append(("gun_uyusmazligi",
                                      f"{'yarın' if S.tarih == bugun + dt.timedelta(days=1) else 'o gün'} "
                                      f"{GUN_ADI[S.tarih.weekday()]}; sen {GUN_ADI[g]} dedin"))
            else:
                S.tarih, S.tarih_turu = hedef, "gun_adi"
                S._kip = kip
            break
    if S.tarih is None and S.goreli_sn is None:
        for i, t in enumerate(T):
            if t in ("haftaya", "gelecek", "onumuzdeki") and (t == "haftaya" or tok(i + 1).startswith("hafta")) \
                    and i not in S.kullanilan:
                S.hatalar.append(("gun_belirsiz", "haftanın hangi günü olsun"))
                kullan(i, i + 1)
                break

    # ---------- 4) Gün dilimi ----------
    for i, t in enumerate(T):
        if i in S.kullanilan and not (S.tekrar and t in DILIMLER):
            continue
        if t == "ogleden" and tok(i + 1) in ("sonra", "once"):
            S.dilim = "ogleden_sonra" if tok(i + 1) == "sonra" else "ogleden_once"
            kullan(i, i + 1)
        elif t == "aksam" and tok(i + 1) == "ustu":
            S.dilim = "aksamustu"
            kullan(i, i + 1)
        elif t == "gece" and tok(i + 1) in ("yarisi", "yarisinda"):
            S.dilim = "gece"
            S.saat, S.saat_acik = (0, 0), True
            S._gece_yarisi = True  # 6.2 (B26): "gece yarısı" o günün bitişi = ertesi gün 00.00
            kullan(i, i + 1)
        elif t in ("mesai", "is", "isten") and tok(i + 1) in ("bitimi", "bitiminde", "bitince", "sonu", "sonunda", "cikisi",
                                                              "cikisinda", "biterken", "bitiminden"):
            S.mesai_bitimi = True
            kullan(i, i + 1)
        elif t in DILIMLER and S.dilim is None:
            S.dilim = DILIMLER[t]
            kullan(i)
        else:
            continue
        if tok(i - 1) == "bu" and S.tarih is None:
            S.tarih, S.tarih_turu = bugun, "goreli"
            kullan(i - 1)

    # ---------- 5) Saat ----------
    if S.goreli_sn is None and S.saat is None:
        saat_var = False
        zaman_baglami = bool(S.tarih or S.dilim or S.tekrar or "saat" in T)
        for i, t in enumerate(T):
            if i in S.kullanilan and t != "saat":
                continue
            if t == "saat":
                # "saat 10", "saat 10.30", "saat on bir buçukta", "saat üç buçukta", "saat on otuzda"
                sayi, ek = _ek_ayir(tok(i + 1))
                if sayi is None:
                    continue
                j = i + 1
                if ":" in sayi or "." in sayi:
                    a, b = re.split(r"[.:]", sayi)
                    sa, dk = int(a), int(b)
                else:
                    sa = _sayi_degeri(sayi)
                    dk = 0
                    if tok(i + 1) in ONLAR and _ek_ayir(tok(i + 2))[0] in BIRLER:
                        sa = ONLAR[tok(i + 1)] + BIRLER[_ek_ayir(tok(i + 2))[0]]
                        j = i + 2
                    # "on otuzda" -> 10:30
                    s2, _ = _ek_ayir(tok(j + 1))
                    if s2 in ONLAR and ONLAR[s2] in (30, 40, 50, 20, 10) and tok(j) in ONLAR | BIRLER.keys():
                        if j + 1 < n and tok(j + 1).startswith(s2) and ek == "":
                            dk = ONLAR[s2]
                            j += 1
                    elif s2 and s2.isdigit() and len(s2) == 2 and ek == "":
                        dk = int(s2)
                        j += 1
                if tok(j + 1).startswith("bucuk"):
                    dk = 30
                    j += 1
                elif tok(j + 1) == "ceyrek" and tok(j + 2) in ("gece", "gecesi"):
                    dk = 15
                    j += 2
                if sa is None or sa > 24 or dk > 59:
                    continue
                S.saat, S.saat_acik = (sa, dk), True
                kullan(*range(i, j + 1))
                saat_var = True
                break
        if not saat_var:
            for i, t in enumerate(T):
                if i in S.kullanilan:
                    continue
                sayi, ek = _ek_ayir(t)
                if sayi is None:
                    continue
                sonraki = tok(i + 1)
                # "5 hafta", "10 dakikalık" miktardır; ama "8'de haftalık rapor" (bulunma ekli sayı) saattir
                if ek not in YER_EKLERI and (sonraki in BIRIMLER or
                                            sonraki.startswith(("dakika", "saniye", "gun", "hafta", "kilo", "metre"))):
                    continue
                # "3 gün 5 saat" miktardır; ama "her gün 7'de" (ARYA 5.2) tekrarlayan işin saatidir
                if tok(i - 1) in BIRIMLER and tok(i - 1) != "saat" and tok(i - 2) != "her":
                    continue
                sa, dk, j = None, 0, i
                if ":" in sayi or "." in sayi:
                    a, b = re.split(r"[.:]", sayi)
                    if len(b) == 3:  # 100.000 gibi sayı
                        continue
                    sa, dk = int(a), int(b)
                    if not (ek in YER_EKLERI or ek in ("e", "a", "ye", "ya", "") ):
                        continue
                else:
                    v = _sayi_degeri(sayi)
                    if v is None:
                        continue
                    if t in ONLAR and _ek_ayir(sonraki)[0] in BIRLER:
                        v = ONLAR[t] + BIRLER[_ek_ayir(sonraki)[0]]
                        sayi, ek = _ek_ayir(sonraki)
                        j = i + 1
                    if sonraki.startswith("bucuk") or tok(j + 1).startswith("bucuk"):
                        dk = 30
                        j = j + 1 if tok(j + 1).startswith("bucuk") else j
                        if sonraki.startswith("bucuk"):
                            j = i + 1
                        ek = "da"
                    sa = v
                    # Ekli sayı ("10'da", "üçte") ya da zaman bağlamında yalın sayı ("yarın sabah 10")
                    # ARYA 5.1: yönelme eki ("sabah 7'ye alarm", "yediye kur") zaman bağlamında ya da alarmda saattir
                    datif = ek in ("e", "a", "ye", "ya") and (alarm or zaman_baglami)
                    if not (ek in YER_EKLERI or datif or (ek == "" and zaman_baglami and dk == 0 and tok(i - 1) in
                                                 ("sabah", "aksam", "ogleden", "sonra", "gece", "aksamustu", "ustu",
                                                  "yarin", "bugun", "ogle", "oglen") + tuple(GUNLER)) or dk == 30):
                        continue
                if sa is None or not (0 <= sa <= 24) or dk > 59:
                    continue
                S.saat, S.saat_acik = (sa, dk), True
                kullan(*range(i, j + 1))
                break
    if S.saat is None and S.dilim == "ogle":
        S.saat, S.saat_acik = (12, 0), True

    # ---------- 6) Saati dilime göre yorumla, çelişkileri bul ----------
    if S.saat and S.saat_acik and S.saat != (0, 0):
        sa, dk = S.saat
        d = S.dilim
        if d in ("sabah", "ogleden_once"):
            if sa >= 13:
                S.hatalar.append(("dilim_celiskisi", f"{DILIM_ADI[d]} ile saat {sa} çelişiyor"))
        elif d in ("ogleden_sonra", "aksamustu"):
            if 1 <= sa <= 11:
                sa += 12
            elif sa < 12 or sa > 21:
                S.hatalar.append(("dilim_celiskisi", f"{DILIM_ADI[d]} ile saat {sa} çelişiyor"))
        elif d == "aksam":
            if 1 <= sa <= 4:
                S.hatalar.append(("dilim_celiskisi", f"akşam ile saat {sa} çelişiyor (akşam {sa + 12}.00 olmaz)"))
            elif 5 <= sa <= 11:
                sa += 12
            elif 12 <= sa < 16:
                S.hatalar.append(("dilim_celiskisi", f"akşam ile saat {sa} çelişiyor"))
        elif d == "gece":
            if 6 <= sa <= 11:
                sa += 12
            elif 12 <= sa < 20 and sa != 12:
                S.hatalar.append(("dilim_celiskisi", f"gece ile saat {sa} çelişiyor"))
            elif sa == 12:
                sa = 0
        elif d is None and 1 <= sa <= 6 and not S.tekrar:
            if not (alarm and sa >= 4):  # ARYA 5.1: "6.30'a alarm kur" sabahtır; diğer işlerde "3'te" = 15.00
                sa += 12  # mesai varsayımı: "3'te" = 15.00 (ARYA 1'den beri)
        elif d is None and 1 <= sa <= 6 and S.tekrar:
            sa += 12
        S.saat = (sa % 24 if sa != 24 else 0, dk)
    if S.mesai_bitimi and S.saat is None:
        if mesai_bitis:
            S.saat, S.saat_acik = tuple(mesai_bitis), True
        else:
            S.eksik = "mesai_bitis"

    # ---------- 7) Çözüm ----------
    if S.goreli_sn is not None:
        S.zaman = simdi + dt.timedelta(seconds=S.goreli_sn)
        return S
    if S.tekrar:
        if S.saat is None:
            S.eksik = S.eksik or "saat"
            return S
        S.zaman = sonraki_tekrar(S.tekrar, S.saat, simdi, ilk_tarih=S.tarih)
        return S
    if S.tarih is None and tarih_varsayilan is not None and S.saat is not None:
        S.tarih, S.tarih_turu = tarih_varsayilan, "bekleyen"
    if S.saat is None and S.tarih is None:
        # ARYA 5.2: "saat sonra(ya)" ama sayı yok (Whisper baştaki "bir"i kaçırmış olabilir): kaç saat olduğu sorulur
        m = re.search(r"\b(saat|dakika)\s+sonra", " ".join(T))
        if m:
            S.eksik = "sure_" + m.group(1)
            return S
    if S.saat is None:
        if S.tarih is not None or S.dilim or S.gun_adi is not None:
            S.eksik = S.eksik or "saat"
        if S.tarih is not None and S.tarih < bugun and S.tarih_turu == "acik":
            S.hatalar.append(("gecmis_tarih", f"{S.tarih.day} {AY_ADI[S.tarih.month - 1]} geçti"))
        return S
    if S.hatalar:
        return S
    if getattr(S, "_gece_yarisi", False) and S.saat == (0, 0):
        S.tarih = (S.tarih or bugun) + dt.timedelta(days=1)
    tarih = S.tarih
    if tarih is None:
        aday = dt.datetime.combine(bugun, dt.time(*S.saat))
        if aday > simdi:
            S.zaman = aday
        else:
            sa, dk = S.saat
            S.hatalar.append(("gecmis_saat", f"bugün saat {sa:02d}.{dk:02d} geçti"))
        return S
    aday = dt.datetime.combine(tarih, dt.time(*S.saat))
    if aday <= simdi:
        if S.tarih_turu == "gun_adi" and getattr(S, "_kip", "sonraki") == "sonraki":
            aday += dt.timedelta(days=7)
        elif S.tarih_turu == "acik":
            S.hatalar.append(("gecmis_tarih", f"{tarih.day} {AY_ADI[tarih.month - 1]} {tarih.year} saat "
                                              f"{S.saat[0]:02d}.{S.saat[1]:02d} geçti"))
            return S
        else:
            S.hatalar.append(("gecmis_saat", f"{'bugün ' if tarih == bugun else ''}saat {S.saat[0]:02d}.{S.saat[1]:02d} geçti"))
            return S
    S.zaman = aday
    return S


def sonraki_tekrar(tekrar, saat, simdi, ilk_tarih=None):
    """Tekrarlayan hatırlatmanın 'simdi'den sonraki ilk zamanı."""
    sa, dk = saat
    tur = tekrar.get("tur")
    bugun = simdi.date()
    for gun in range(0, 400):
        d = bugun + dt.timedelta(days=gun)
        if ilk_tarih and d < ilk_tarih:
            continue
        uygun = False
        if tur == "gunluk":
            uygun = True
        elif tur == "hafta_ici":
            uygun = d.weekday() < 5
        elif tur == "haftalik":
            uygun = tekrar.get("gun") is None or d.weekday() == tekrar["gun"]
            if tekrar.get("gun") is None and ilk_tarih is None:
                uygun = d.weekday() == bugun.weekday()
        elif tur == "aylik":
            g = tekrar.get("gun")
            if g == -1:
                uygun = (d + dt.timedelta(days=1)).month != d.month
            elif g:
                uygun = d.day == g
            else:
                uygun = d.day == (ilk_tarih or bugun).day
        elif tur == "yillik":
            ref = ilk_tarih or bugun
            uygun = (d.month, d.day) == (ref.month, ref.day)
        if uygun:
            t = dt.datetime.combine(d, dt.time(sa, dk))
            if t > simdi:
                return t
    return None


def tekrar_metni(tekrar):
    if not tekrar:
        return ""
    tur = tekrar.get("tur")
    if tur == "gunluk":
        return "her gün"
    if tur == "hafta_ici":
        return "hafta içi her gün"
    if tur == "haftalik":
        return f"her {GUN_ADI[tekrar['gun']]}" if tekrar.get("gun") is not None else "her hafta"
    if tur == "aylik":
        g = tekrar.get("gun")
        return "her ayın ilk günü" if g == 1 and tekrar.get("ilk") else (
            "her ayın son günü" if g == -1 else f"her ayın {g}'i" if g else "her ay")
    if tur == "yillik":
        return "her yıl"
    return ""


def zaman_metni(t, simdi=None, saat_ile=True):
    """'Yarın saat 10.00', '27 Kasım Cuma saat 14.00', 'bugün saat 15.30'."""
    simdi = simdi or dt.datetime.now()
    fark = (t.date() - simdi.date()).days
    if fark == 0:
        gun = "bugün"
    elif fark == 1:
        gun = "yarın"
    elif fark == 2:
        gun = f"öbür gün ({GUN_ADI[t.weekday()]})"
    elif 0 < fark < 7:
        gun = f"{t.day} {AY_ADI[t.month - 1]} {GUN_ADI[t.weekday()]}"
    else:
        gun = f"{t.day} {AY_ADI[t.month - 1]} {t.year if t.year != simdi.year else ''} {GUN_ADI[t.weekday()]}".replace("  ", " ")
    return f"{gun} saat {t.hour:02d}.{t.minute:02d}" if saat_ile else gun
