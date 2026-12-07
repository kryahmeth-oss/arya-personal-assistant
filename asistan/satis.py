"""ARYA — E-ticaret / pazaryeri sipariş dökümü satış analizi — kuruş doğruluğunda (Türkiye KDV kurallarıyla).

Bütün tutarlar Decimal ile hesaplanır; yuvarlama yalnız satır düzeyinde, kuruşa yarım-yukarı (Türkiye muhasebe uygulaması).
Kurallar rapora "Hesap kuralları" sayfası olarak eklenir ve aşağıdaki gibidir:

 R1  Satır tutarı: "Satır Tutarı" sütunu doluysa o; boşsa Adet × Birim fiyat (kuruşa yuvarlı). İkisi kuruştan fazla farklıysa
     satır tutarı esas alınır ve fark "veri sorunu" olarak listelenir.
 R2  KDV dahil (brüt) = tutar (KDV dahil=Evet) ya da tutar + KDV (Hayır).
 R3  KDV dahil fiyatta önce matrah: KDV hariç = brüt × 100/(100+oran) kuruşa yuvarlı, KDV = brüt − KDV hariç (e-fatura uygulaması).
     KDV hariç fiyatta KDV = tutar × oran/100 kuruşa yuvarlı. "Fiyat Tipi: KDV Dahil/Hariç" sütunu da tanınır.
 R4  Komisyon: satırda komisyon TUTARI varsa o; yoksa komisyon ORANI × brüt (kuruşa yuvarlı). Yalnız satış satırlarında.
 R5  Kargo sipariş düzeyindedir: siparişin satırlarındaki dolu kargo değerlerinden bir kez (en büyüğü) alınır; satırlarda
     farklı değerler varsa ayrıca listelenir. Hiç değer yoksa "kargo eksik" sayılır ve tahmin edilmez.
 R6  İade: "İade" sütunundaki tutar (işaret yok sayılır, KDV dahil) ve Durum=İade olan NEGATİF (ya da iade sütunu olmayan)
     satırların |brüt| tutarı; bu satırlar satış sayılmaz. İade sütunu varken Durum=İade olan pozitif satır asıl satıştır.
     İade komisyonu ve kargoyu geri almaz.
 R7  İptal satırlar hiçbir toplama girmez; bütün satırları iptal olan siparişin kargosu sayılmaz.
 R8  Bütün alanları birebir aynı olan satırlar mükerrer kabul edilir, bir kez alınır, sayısı ve satırları raporlanır.
 R9  Boş satırlar ve "Toplam" satırları atlanır. Gizli satırlar veridir: hesaba katılır, sayısı raporlanır.
 R10 Para birimleri ayrı raporlanır; kur verilmediği için hiçbir tutar TL'ye çevrilmez.
 R11 Okunamayan/geçersiz tarihli satırlar toplamlara girer, aylık tabloda "Geçersiz tarih" olarak görünür.
 R12 Sipariş sayısı: en az bir satış satırı olan (iptal/iade dışı) farklı sipariş numaraları.
 R13 Satıcıya kalan = brüt − iade − komisyon − hizmet bedeli − kargo (KDV dahil, para birimi başına). Sabit hizmet bedeli
     kargo gibi sipariş düzeyindedir: siparişte bir kez sayılır.
 R14 Sayı/tarih biçimi dosya düzeyinde kanıtla belirlenir: ondalık ayırıcı yalnız tek yönlü kanıt varsa (ör. 12.50 var, 12,50 yok)
     belirsiz yazımlara (2.125) uygulanır; kanıt yoksa TR kabul edilir ve belirsiz değerler listelenir. Eğik çizgili tarihlerde
     yalnız ay/gün kanıtı (gün>12) varsa bütün eğik çizgili tarihler ay/gün okunur. 1'den küçük oranlar (0,20) yüzdeye çevrilir;
     '%' işaretiyle yazılmış oranlar çevrilmez.
"""

import datetime as dt
import re
from collections import Counter, OrderedDict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .turkce import sade

K = Decimal("0.01")
SIFIR = Decimal("0")
KURALLAR = [re.sub(r"\s+", " ", s).strip() for s in re.findall(r"(R\d+ .*?)(?=\n R\d+ |\Z)", __doc__.split("aşağıdaki gibidir:")[1], re.S)]

ALANLAR = OrderedDict([
    ("siparis", r"siparis( no| numarasi| id)?|order( id| no| number)?|siparis kodu|sip\.? ?no\.?|sip\.? numarasi|siparis no\."),
    ("tarih", r"(siparis )?tarih(i)?|order date|date|islem tarihi"),
    ("magaza", r"magaza( adi)?|pazar ?yeri( adi)?|kanal|channel|sales channel|store( name)?|shop|platform|satis kanali|marketplace|"
               r"market ?place|seller|satici|site"),
    ("urun_kodu", r"urun kodu|stok kodu|sku|barkod|product code|item code"),
    ("urun_adi", r"urun( adi)?|product( name)?|aciklama|item"),
    ("adet", r"adet|miktar|qty|quantity"),
    ("birim_fiyat", r"birim fiyat( \w+)?|unit price|fiyat|price"),
    ("tutar", r"satir tutari|tutar|toplam tutar|line total|amount|satis tutari|brut tutar|satir brut( tutari)?|gross amount|line amount"),
    ("kdv_orani", r"kdv( orani)?( %)?|kdv %|vat( %| rate)?|tax rate"),
    ("kdv_dahil", r"kdv dahil( mi)?|vat included|tax included|fiyatlara kdv dahil|fiyat tipi|price type|kdv durumu|vergi durumu|tax type"),
    ("kom_orani", r"komisyon orani( %)?|commission %|commission rate( %)?|komisyon %|fee rate|fee %|kom\.? orani( %)?|kom\.? %"),
    ("hizmet", r"hizmet bedeli|hizmet ucreti|islem bedeli|sabit komisyon|service fee|transaction fee|fixed fee|platform hizmet bedeli"),
    ("kom_tutari", r"komisyon( tutari| bedeli| ucreti)?|commission( amount| fee)?|marketplace fee|platform fee|fee"),
    ("kargo", r"kargo( bedeli| ucreti| tutari)?|shipping( fee| cost)?|cargo"),
    ("iade", r"iade( tutari)?|refund( amount)?|return amount"),
    ("para", r"para birimi|doviz|currency|kur cinsi"),
    ("durum", r"(siparis )?durum(u)?|status|order status"),
])


class SatisHatasi(Exception):
    pass


# ---------------------------------------------------------------- çözümleyiciler
def kurus(x):
    return x.quantize(K, rounding=ROUND_HALF_UP)


_PARA_SEMBOL = re.compile(r"(?i)\s*(₺|tl|try|€|eur|euro|\$|usd)\s*")


_BOSLUK = re.compile(r"[\s\u00a0\u202f\u2009\u2007]")
_TR_BINLIK = re.compile(r"[1-9]\d{0,2}(\.\d{3})+")
_ABD_BINLIK = re.compile(r"[1-9]\d{0,2}(,\d{3})+")


def para_coz(v, ondalik=None):
    """Döner: (Decimal|None, metin_mi, sembol_para|None).

    TR (1.234,56), ABD (1,234.56 / 1234.56), sembollü, parantezli/eksi işaretli metin sayılar.
    ondalik: dosyanın ondalık ayırıcısı biliniyorsa "." ya da "," — yalnız belirsiz yazımlarda (2.125, 1,250) kullanılır.
    Bilinmiyorsa (None) TR varsayımı geçerlidir: 2.125 → 2125. Biçimi bozuk sayılar (1.2.3, 12.34.5) None döner, tahmin edilmez.
    6.2 denetimi: '0.123' → 123 ve '1.2.3' → 123 okunuyordu; binlik grubunun 0 ile başlayamayacağı ve grupların 3 hane
    olması gerektiği artık denetleniyor."""
    if v is None or isinstance(v, bool):
        return None, False, None
    if isinstance(v, Decimal):
        return v, False, None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and v != v:
            return None, False, None
        return Decimal(repr(v)) if isinstance(v, float) else Decimal(v), False, None
    s = _BOSLUK.sub("", str(v)).replace("\u2212", "-").replace("\u2013", "-")
    if not s:
        return None, False, None
    sembol = None
    m = _PARA_SEMBOL.search(s)
    if m:
        sembol = {"₺": "TRY", "tl": "TRY", "try": "TRY", "€": "EUR", "eur": "EUR", "euro": "EUR", "$": "USD", "usd": "USD"}[m.group(1).lower()]
        s = _PARA_SEMBOL.sub("", s)
    s = s.lstrip("'")
    negatif = False
    if s.startswith("(") and s.endswith(")"):
        negatif, s = True, s[1:-1]
    if s.startswith("-"):
        negatif, s = True, s[1:]
    elif s.endswith("-"):  # bazı muhasebe dökümleri: 1.234,50-
        negatif, s = True, s[:-1]
    if s.startswith("+"):
        s = s[1:]
    if not re.fullmatch(r"\d[\d.,]*", s) or s.endswith((".", ",")):
        return None, True, sembol
    nokta, virgul = s.count("."), s.count(",")
    if nokta and virgul:  # son ayırıcı ondalıktır; tam kısım geçerli binlik gruplarından oluşmalı
        if s.rfind(",") > s.rfind("."):
            tam, kesir = s.rsplit(",", 1)
            if not (_TR_BINLIK.fullmatch(tam) or re.fullmatch(r"\d+", tam)):
                return None, True, sembol
            s = tam.replace(".", "") + "." + kesir
        else:
            tam, kesir = s.rsplit(".", 1)
            if not (_ABD_BINLIK.fullmatch(tam) or re.fullmatch(r"\d+", tam)):
                return None, True, sembol
            s = tam.replace(",", "") + "." + kesir
    elif virgul:
        if virgul > 1:  # 1,234,567 → ABD binlik
            if not _ABD_BINLIK.fullmatch(s):
                return None, True, sembol
            s = s.replace(",", "")
        elif ondalik == "." and _ABD_BINLIK.fullmatch(s):  # ABD dosyasında 1,250 → 1250
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")  # TR ondalık virgül (1250,5 / 1,25)
    elif nokta:
        if nokta > 1:  # 1.234.567 → TR binlik
            if not _TR_BINLIK.fullmatch(s):
                return None, True, sembol
            s = s.replace(".", "")
        elif _TR_BINLIK.fullmatch(s) and ondalik != ".":  # 1.234 → TR binlik (ABD dosyasında ondalık)
            s = s.replace(".", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None, True, sembol
    return (-d if negatif else d), True, sembol


def oran_coz(v, ondalik=None):
    """KDV/komisyon oranı: 20, '20', '%20', '20 %', '0,20', 0.2 → Decimal yüzde (20). Boş → None."""
    yuzde_isareti = isinstance(v, str) and "%" in v
    if isinstance(v, str):
        v = v.replace("%", "").strip()
        if not v:
            return None
    d, _, _ = para_coz(v, ondalik)
    if d is not None and 0 < abs(d) < 1 and not yuzde_isareti:
        d = d * 100  # 0,20 (Excel yüzde biçimli hücre) → %20; '%0,5' yazılmışsa olduğu gibi kalır
    return d


def sayi_belirsiz(v):
    """'2.125' / '1,250' gibi hem binlik hem ondalık okunabilecek metin mi?"""
    if not isinstance(v, str):
        return False
    s = _PARA_SEMBOL.sub("", _BOSLUK.sub("", v)).strip("()-+'")
    return bool(re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}", s))


def ondalik_kaniti(v):
    """Metin sayıdan dosyanın ondalık ayırıcısına kanıt: '.', ',' ya da None (belirsiz/kanıt yok)."""
    if not isinstance(v, str):
        return None
    s = _PARA_SEMBOL.sub("", _BOSLUK.sub("", v)).strip("()-+'")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+|\d+,\d{1,2}|\d+,\d{4,}", s):
        return ","
    if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+|\d+\.\d{1,2}|\d+\.\d{4,}", s):
        return "."
    return None


_AY_ADI = {"oca": 1, "sub": 2, "mar": 3, "nis": 4, "may": 5, "haz": 6, "tem": 7, "agu": 8, "eyl": 9, "eki": 10, "kas": 11, "ara": 12,
           "jan": 1, "feb": 2, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def tarih_coz(v, abd=False):
    """Döner: (date|None, durum) durum: tamam | abd_bicimi | gecersiz | bos.
    abd=True: dosyadaki eğik çizgili tarihlerin ay/gün/yıl yazıldığı kanıtlanmışsa (gün>12 örnekleri var, tersi yok) 03/04/2026 → 4 Mart."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, "bos"
    if isinstance(v, dt.datetime):
        return v.date(), "tamam"
    if isinstance(v, dt.date):
        return v, "tamam"
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        from .tablo_oku import seri_tarih
        d = seri_tarih(float(v)) if 20000 < float(v) < 80000 else None
        return (d if isinstance(d, dt.date) and not isinstance(d, dt.datetime) else (d.date() if d else None)), ("tamam" if d else "gecersiz")
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})\.?\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)\s+(\d{4})(?:\s.*)?", s)  # "5 Mart 2026" (6.2 kör test)
    if m:
        ay = _AY_ADI.get(sade(m.group(2))[:3])
        if ay:
            try:
                return dt.date(int(m.group(3)), ay, int(m.group(1))), "tamam"
            except ValueError:
                return None, "gecersiz"
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", s)
    try:
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))), "tamam"
        m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?: .*)?", s)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if "/" in s and (b > 12 >= a or (abd and a <= 12)):  # 03/15/2026 → ABD biçimi (ay/gün)
                return dt.date(y, a, b), "abd_bicimi"
            return dt.date(y, b, a), "tamam"
    except ValueError:
        return None, "gecersiz"
    return None, "gecersiz"


def evet_hayir(v):
    if v is None:
        return None
    s = sade(str(v)).strip()
    if s in ("evet", "yes", "true", "1", "dahil", "e", "y", "var"):
        return True
    if s in ("hayir", "no", "false", "0", "haric", "h", "n", "yok"):
        return False
    # 6.2 (kör test): "Fiyat Tipi" sütunu — "KDV Dahil" / "KDV Hariç" / "incl. VAT" / "excl. VAT" / "Net" / "Brüt"
    if re.search(r"haric|excl|exclusive|\bnet\b|without", s):
        return False
    if re.search(r"dahil|incl|inclusive|brut|gross|with vat", s):
        return True
    return None


def para_birimi(v, sembol=None):
    s = sade(str(v or "")).strip().upper()
    if s in ("TRY", "TL", "₺", "YTL", "TURK LIRASI") or str(v or "").strip() == "₺":
        return "TRY"
    if s in ("EUR", "EURO", "€") or str(v or "").strip() == "€":
        return "EUR"
    if s in ("USD", "$", "DOLAR", "US$") or str(v or "").strip() == "$":
        return "USD"
    if s in ("GBP", "£", "STERLIN"):
        return "GBP"
    if not s and sembol:
        return sembol
    return s or None


def durum_coz(v):
    s = sade(str(v or ""))
    if re.search(r"iptal|cancel", s):
        return "iptal"
    if re.search(r"iade|return|refund", s):
        return "iade"
    return "satis"


# ---------------------------------------------------------------- başlık eşleme
def baslik_esle(basliklar):
    """{alan: sütun indeksi}. Önce tam eşleşme; çakışmada daha özel alan kazanır (kom_orani > kom_tutari, kdv_dahil > kdv_orani)."""
    sade_b = [sade(str(b or "")).strip() for b in basliklar]
    esle = {}
    for alan, desen in ALANLAR.items():
        for j, b in enumerate(sade_b):
            if j in esle.values() or not b:
                continue
            if re.fullmatch(desen, b):
                esle[alan] = j
                break
    return esle


def baslik_satiri_bul(satirlar, azami=25):
    en_iyi, en_say = None, 0
    for i, r in enumerate(satirlar[:azami]):
        if sum(1 for x in r if isinstance(x, str)) < 3:
            continue
        e = baslik_esle(r)
        if len(e) > en_say:
            en_iyi, en_say = i, len(e)
    if en_say < 4:
        raise SatisHatasi("Satış tablosu başlıkları tanınamadı (sipariş, tarih, tutar/adet-fiyat, durum gibi sütunlar bulunamadı).")
    return en_iyi


# ---------------------------------------------------------------- analiz
def analiz(sayfa, dosya_adi="dosya"):
    """sayfa: tablo_oku.xlsx_sayfalar/csv_sayfa çıktısı (kesin=True önerilir). Döner: sonuç sözlüğü (Decimal)."""
    satirlar, satir_no, gizli = sayfa["satirlar"], sayfa["satir_no"], sayfa.get("gizli", set())
    b_i = baslik_satiri_bul(satirlar)
    basliklar = satirlar[b_i]
    E = baslik_esle(basliklar)
    eksik_zorunlu = [a for a in ("siparis",) if a not in E]
    if "tutar" not in E and not ("adet" in E and "birim_fiyat" in E):
        eksik_zorunlu.append("tutar (ya da adet + birim fiyat)")
    if eksik_zorunlu:
        raise SatisHatasi("Zorunlu sütun bulunamadı: " + ", ".join(eksik_zorunlu))
    sayfa_adi = sayfa.get("ad") or "Sayfa"

    def al(r, alan):
        j = E.get(alan)
        return r[j] if j is not None and j < len(r) else None

    # Dosya düzeyinde biçim kanıtı (6.2): ondalık ayırıcı ve eğik çizgili tarihlerin gün/ay sırası.
    # Kanıt tek yönlüyse belirsiz yazımlar (2.125 / 03/04/2026) o yöne göre okunur; iki yönlü kanıt varsa TR varsayımı
    # sürer ve belirsiz değerler veri sorunu olarak listelenir.
    kanit = Counter()
    tarih_kanit = Counter()
    for r in satirlar[b_i + 1:]:
        for alan in ("adet", "birim_fiyat", "tutar", "kom_tutari", "kargo", "iade"):
            k = ondalik_kaniti(al(r, alan))
            if k:
                kanit[k] += 1
        t = al(r, "tarih")
        if isinstance(t, str):
            m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", t)
            if m:
                a_, b_ = int(m.group(1)), int(m.group(2))
                if b_ > 12 >= a_:
                    tarih_kanit["abd"] += 1
                elif a_ > 12 >= b_:
                    tarih_kanit["tr"] += 1
    ondalik = "." if kanit["."] and not kanit[","] else ("," if kanit[","] and not kanit["."] else None)
    abd = bool(tarih_kanit["abd"]) and not tarih_kanit["tr"]
    bicim = {"ondalik": ondalik or ("belirsiz" if kanit else "kanıt yok"), "ondalik_kanit": dict(kanit),
             "egik_tarih": "ay/gün/yıl (ABD)" if abd else ("karışık" if tarih_kanit["abd"] and tarih_kanit["tr"] else "gün/ay/yıl"),
             "tarih_kanit": dict(tarih_kanit)}

    say = Counter()
    sorunlar = []  # (tür, excel_hücresi, açıklama)
    from .tablo_oku import hucre_adresi

    def sorun(tur, idx, alan, aciklama):
        say["sorun_" + tur] += 1
        if sum(1 for s in sorunlar if s[0] == tur) < 200:
            j = E.get(alan, 0)
            sorunlar.append((tur, f"{sayfa_adi}!{hucre_adresi(j, satir_no[idx])}", aciklama))

    gorulen = {}
    kayitlar = []
    son_siparis = None
    for i in range(b_i + 1, len(satirlar)):
        r = satirlar[i]
        if i > b_i + 1 and satir_no[i] - satir_no[i - 1] > 1:  # Excel'de hiç hücresi olmayan satırlar dosyada yer almaz
            say["bos_satir"] += satir_no[i] - satir_no[i - 1] - 1
        if not any(x not in (None, "") for x in r):
            say["bos_satir"] += 1
            continue
        sip = al(r, "siparis")
        if sip in (None, "") or (isinstance(sip, str) and re.fullmatch(r"(?i)\s*(genel )?(toplam|total|ara toplam|subtotal)\s*:?", sip)):
            metinler = " ".join(str(x) for x in r if isinstance(x, str))
            if re.search(r"(?i)toplam|total", metinler):
                say["toplam_satiri"] += 1
                continue
            if sip in (None, ""):
                sorun("siparis_yok", i, "siparis", "Sipariş numarası boş; satır hesaba katılmadı.")
                say["siparis_yok"] += 1
                continue
        sip = str(sip).strip()
        if i in gizli:
            say["gizli_satir"] += 1
        anahtar = tuple(str(x) if x is not None else "" for x in r)
        if anahtar in gorulen:
            say["mukerrer_satir"] += 1
            sorun("mukerrer", i, "siparis", f"Satır {satir_no[gorulen[anahtar]]} ile birebir aynı; bir kez sayıldı.")
            continue
        gorulen[anahtar] = i
        # sayılar
        adet, m1, _ = para_coz(al(r, "adet"), ondalik)
        birim, m2, sem2 = para_coz(al(r, "birim_fiyat"), ondalik)
        tutar, m3, sem3 = para_coz(al(r, "tutar"), ondalik)
        if ondalik is None and any(sayi_belirsiz(al(r, a)) for a in ("birim_fiyat", "tutar")):
            sorun("belirsiz_sayi", i, "tutar", "Değer hem binlik hem ondalık okunabilir (ör. 2.125); dosyada kesin kanıt yok, TR binlik kabul edildi.")
        if m1 or m2 or m3:
            say["metin_sayi"] += 1
        if tutar is None and adet is not None and birim is not None:
            tutar = adet * birim
        if tutar is None:
            sorun("tutar_yok", i, "tutar", "Tutar okunamadı; satır hesaba katılmadı.")
            say["tutar_yok"] += 1
            continue
        tutar = kurus(tutar)
        if adet is not None and birim is not None and abs(kurus(adet * birim) - tutar) > K:
            sorun("tutar_uyusmaz", i, "tutar", f"Satır tutarı {tutar} ama adet × birim fiyat {kurus(adet * birim)}.")
        para = para_birimi(al(r, "para"), sem3 or sem2)
        if not para:
            para = "Bilinmiyor"
            sorun("para_yok", i, "para", "Para birimi yok; TL varsayılmadı, 'Bilinmiyor' olarak ayrı raporlandı.")
        oran = oran_coz(al(r, "kdv_orani"), ondalik)
        dahil = evet_hayir(al(r, "kdv_dahil"))
        if oran is None:
            oran = SIFIR
            if "kdv_orani" in E:
                sorun("kdv_orani_yok", i, "kdv_orani", "KDV oranı boş; %0 alındı.")
        if dahil is None:
            dahil = True
            if "kdv_dahil" in E:
                sorun("kdv_belirsiz", i, "kdv_dahil", "KDV dahil/hariç bilgisi yok; tutar KDV dahil kabul edildi.")
        tarih, t_durum = tarih_coz(al(r, "tarih"), abd)
        if t_durum == "tamam" and not abd and tarih_kanit["abd"] and isinstance(al(r, "tarih"), str) and \
                re.fullmatch(r"\s*(0?[1-9]|1[0-2])/(0?[1-9]|1[0-2])/\d{4}\s*", al(r, "tarih")):
            sorun("belirsiz_tarih", i, "tarih", f"'{al(r, 'tarih')}' gün/ay ya da ay/gün olabilir; dosyada iki biçim de var, gün/ay kabul edildi.")
        if t_durum == "gecersiz":
            sorun("gecersiz_tarih", i, "tarih", f"'{al(r, 'tarih')}' tarih olarak okunamadı; 'Geçersiz tarih' ayına yazıldı.")
        elif t_durum == "abd_bicimi":
            say["abd_tarih"] += 1
        elif t_durum == "bos" and "tarih" in E:
            sorun("gecersiz_tarih", i, "tarih", "Tarih boş; 'Geçersiz tarih' ayına yazıldı.")
        durum = durum_coz(al(r, "durum"))
        if durum == "iade" and tutar > 0 and "iade" in E:
            # 6.2 (kör test): "İade Edildi / Kısmi İade" durumlu POZİTİF satır asıl satıştır; iade tutarı "İade" sütunundan okunur
            durum = "satis"
            say["iade_durumlu_satis"] += 1
        if tutar < 0 and durum == "satis":
            durum = "iade"  # negatif satış satırı iade olarak sınıflanır
            sorun("negatif_satis", i, "tutar", "Negatif tutarlı satır iade olarak sınıflandı.")
        kom_t, _, _ = para_coz(al(r, "kom_tutari"), ondalik)
        kom_o = oran_coz(al(r, "kom_orani"), ondalik)
        kargo, _, _ = para_coz(al(r, "kargo"), ondalik)
        hizmet, _, _ = para_coz(al(r, "hizmet"), ondalik)
        iade_t, _, _ = para_coz(al(r, "iade"), ondalik)
        kayitlar.append({"i": i, "sip": sip, "magaza": str(al(r, "magaza") or "Belirtilmemiş").strip(), "para": para, "tarih": tarih,
                         "t_durum": t_durum, "durum": durum, "tutar": tutar, "oran": oran, "dahil": dahil,
                         "kom_t": kom_t, "kom_o": kom_o, "kargo": kurus(abs(kargo)) if kargo is not None else None,
                         "hizmet": kurus(abs(hizmet)) if hizmet is not None else None,
                         "iade_t": kurus(abs(iade_t)) if iade_t is not None else None, "urun": str(al(r, "urun_kodu") or al(r, "urun_adi") or "")})
    if not kayitlar:
        raise SatisHatasi("Tabloda işlenebilir satış satırı bulunamadı.")
    # 6.2 (kör test): 'TRENDYOL' / 'Trendyol' / 'Hepsiburada ' aynı mağazadır; en sık yazım gösterilir
    yazim = {}
    for k in kayitlar:
        anahtar = re.sub(r"\s+", " ", k["magaza"]).strip().replace("İ", "i").replace("I", "ı").casefold()
        yazim.setdefault(anahtar, Counter())[re.sub(r"\s+", " ", k["magaza"]).strip()] += 1
        k["_mk"] = anahtar
    for k in kayitlar:
        sayac = yazim[k["_mk"]]
        k["magaza"] = max(sayac, key=lambda x: (sayac[x], not x.isupper() and not x.islower()))
    birlesen = {a: list(c) for a, c in yazim.items() if len(c) > 1}
    if birlesen:
        say["magaza_yazim_birlestirildi"] = len(birlesen)

    # ---- toplama
    def bos():
        return {"siparis": set(), "satir": 0, "brut": SIFIR, "net": SIFIR, "kdv": SIFIR, "iade": SIFIR, "komisyon": SIFIR,
                "kargo": SIFIR, "hizmet": SIFIR, "kargo_eksik": set(), "iptal_satir": 0, "iptal_tutar": SIFIR, "iade_satir": 0}
    magaza, toplam, aylik, urun, aylik_magaza = {}, {}, {}, {}, {}
    siparisler = {}
    iade_listesi, iptal_siparis = [], {}
    for k in kayitlar:
        m = magaza.setdefault((k["magaza"], k["para"]), bos())
        t = toplam.setdefault(k["para"], bos())
        ay = k["tarih"].strftime("%Y-%m") if k["tarih"] else "Geçersiz tarih"
        a = aylik.setdefault((ay, k["para"]), {"brut": SIFIR, "iade": SIFIR, "komisyon": SIFIR, "satir": 0})
        am = aylik_magaza.setdefault((ay, k["para"], k["magaza"]), {"brut": SIFIR, "iade": SIFIR, "komisyon": SIFIR, "satir": 0})
        sp = siparisler.setdefault(k["sip"], {"magaza": k["magaza"], "para": k["para"], "kargo": [], "hizmet": [], "satis": False, "iptal": 0, "satir": 0})
        sp["satir"] += 1
        brut = k["tutar"] if k["dahil"] else kurus(k["tutar"] * (1 + k["oran"] / 100))
        if k["durum"] == "iptal":
            for h in (m, t):
                h["iptal_satir"] += 1
                h["iptal_tutar"] += brut
            sp["iptal"] += 1
            continue
        if k["durum"] == "iade":
            for h in (m, t, a, am):
                h["iade"] += abs(brut)
            for h in (m, t):
                h["iade_satir"] += 1
            iade_listesi.append([k["sip"], k["magaza"], k["para"], ay, abs(brut), "İade satırı", satir_no[k["i"]]])
            continue
        if k["dahil"]:  # 6.2: önce matrah (KDV hariç) kuruşa yuvarlanır, KDV = brüt − matrah (e-fatura uygulaması)
            net = kurus(brut * 100 / (100 + k["oran"]))
            kdv_t = brut - net
        else:
            kdv_t = kurus(k["tutar"] * k["oran"] / 100)
            net = brut - kdv_t
        if k["kom_t"] is not None:
            kom = kurus(k["kom_t"])
        elif k["kom_o"] is not None:
            kom = kurus(brut * k["kom_o"] / 100)
        else:
            kom = SIFIR
        for h in (m, t):
            h["satir"] += 1
            h["brut"] += brut
            h["net"] += net
            h["kdv"] += kdv_t
            h["komisyon"] += kom
            h["siparis"].add(k["sip"])
        for h in (a, am):
            h["brut"] += brut
            h["komisyon"] += kom
            h["satir"] += 1
        u = urun.setdefault((k["urun"], k["para"]), {"brut": SIFIR, "satir": 0})
        u["brut"] += brut
        u["satir"] += 1
        if k["iade_t"] is not None and k["iade_t"] > 0:
            for h in (m, t, a, am):
                h["iade"] += k["iade_t"]
            iade_listesi.append([k["sip"], k["magaza"], k["para"], ay, k["iade_t"], "İade tutarı sütunu", satir_no[k["i"]]])
        sp["satis"] = True
        if k["kargo"] is not None:
            sp["kargo"].append(k["kargo"])
        if k.get("hizmet") is not None:
            sp["hizmet"].append(k["hizmet"])
    kargo_celiski = []
    for sip, sp in siparisler.items():
        if not sp["satis"]:
            if sp["iptal"] and sp["iptal"] == sp["satir"]:
                iptal_siparis[sip] = sp
            continue
        m = magaza[(sp["magaza"], sp["para"])]
        t = toplam[sp["para"]]
        if sp["kargo"]:
            deg = max(sp["kargo"])
            if len(set(sp["kargo"])) > 1:
                kargo_celiski.append([sip, sp["magaza"], ", ".join(str(x) for x in sorted(set(sp["kargo"]))), str(deg)])
            m["kargo"] += deg
            t["kargo"] += deg
        else:
            m["kargo_eksik"].add(sip)
            t["kargo_eksik"].add(sip)
            say["kargo_eksik_siparis"] += 1
        if sp["hizmet"]:  # sabit hizmet bedeli: siparişte bir kez (en büyük değer)
            m["hizmet"] += max(sp["hizmet"])
            t["hizmet"] += max(sp["hizmet"])

    # ---- mutabakat (bağımsız toplama yolları birbirini tutmalı)
    mutabakat = []
    for para, t in toplam.items():
        for alan in ("brut", "net", "kdv", "iade", "komisyon", "hizmet", "kargo"):
            ms = sum((v[alan] for (mg, p), v in magaza.items() if p == para), SIFIR)
            mutabakat.append({"kontrol": f"{para} {alan}: mağazalar toplamı = genel toplam", "beklenen": t[alan], "bulunan": ms, "tamam": ms == t[alan]})
        ay_b = sum((v["brut"] for (ay, p), v in aylik.items() if p == para), SIFIR)
        ay_i = sum((v["iade"] for (ay, p), v in aylik.items() if p == para), SIFIR)
        mutabakat.append({"kontrol": f"{para} brüt: aylar toplamı = genel toplam", "beklenen": t["brut"], "bulunan": ay_b, "tamam": ay_b == t["brut"]})
        mutabakat.append({"kontrol": f"{para} iade: aylar toplamı = genel toplam", "beklenen": t["iade"], "bulunan": ay_i, "tamam": ay_i == t["iade"]})
        mutabakat.append({"kontrol": f"{para}: KDV hariç + KDV = brüt", "beklenen": t["brut"], "bulunan": t["net"] + t["kdv"],
                          "tamam": t["net"] + t["kdv"] == t["brut"]})
        ay_k = sum((v["komisyon"] for (ay, p), v in aylik.items() if p == para), SIFIR)
        mutabakat.append({"kontrol": f"{para} komisyon: aylar toplamı = genel toplam", "beklenen": t["komisyon"], "bulunan": ay_k,
                          "tamam": ay_k == t["komisyon"]})
        for (mg, p), v in magaza.items():
            if p != para:
                continue
            am_b = sum((x["brut"] for (ay, p2, mg2), x in aylik_magaza.items() if p2 == para and mg2 == mg), SIFIR)
            if am_b != v["brut"]:
                mutabakat.append({"kontrol": f"{para} {mg}: aylık brüt toplamı = mağaza brüt", "beklenen": v["brut"], "bulunan": am_b,
                                  "tamam": False})
        mutabakat.append({"kontrol": f"{para}: mağaza×ay tablosu toplamı = genel brüt", "beklenen": t["brut"],
                          "bulunan": sum((x["brut"] for (ay, p2, mg2), x in aylik_magaza.items() if p2 == para), SIFIR),
                          "tamam": sum((x["brut"] for (ay, p2, mg2), x in aylik_magaza.items() if p2 == para), SIFIR) == t["brut"]})
    # Eşleşmeyen sütunlar ve eksik alanlar sessizce geçilmez (6.2: 'Marketplace' / 'Commission Fee' tanınmamış, bütün satırlar
    # 'Belirtilmemiş' mağazaya, sabit komisyonlar sıfıra düşmüştü — sonuç yanlış ama hatasız görünüyordu).
    kullanilmayan = [str(b) for j, b in enumerate(basliklar) if j not in E.values() and b not in (None, "")]
    uyarilar = []
    eksik_ad = {"magaza": "Mağaza/kanal sütunu bulunamadı: bütün satırlar 'Belirtilmemiş' mağazada toplandı.",
                "kom_tutari": None, "kargo": "Kargo sütunu bulunamadı: kargo kesintisi hesaplanmadı.",
                "iade": None, "para": "Para birimi sütunu bulunamadı: tutarlar 'Bilinmiyor' para biriminde raporlandı (TL varsayılmadı).",
                "tarih": "Tarih sütunu bulunamadı: aylık tablo üretilemedi.", "durum": "Durum sütunu bulunamadı: iptaller ayırt edilemedi."}
    for alan, m in eksik_ad.items():
        if m and alan not in E:
            uyarilar.append(m)
    if "kom_tutari" not in E and "kom_orani" not in E:
        uyarilar.append("Komisyon sütunu bulunamadı: komisyon kesintisi hesaplanmadı.")
    if kullanilmayan:
        uyarilar.append("Hesaba katılmayan sütunlar: " + ", ".join(kullanilmayan[:15]) + " — bunlardan biri tutar/komisyon/kargo ise "
                        "sütun adını belirtin.")
    return {"dosya": dosya_adi, "sayfa": sayfa_adi, "baslik_satiri": satir_no[b_i], "eslesen_sutunlar": {a: str(basliklar[j]) for a, j in E.items()},
            "kullanilmayan_sutunlar": kullanilmayan, "uyarilar": uyarilar,
            "magaza": magaza, "toplam": toplam, "aylik": aylik, "aylik_magaza": aylik_magaza, "urun": urun, "iadeler": iade_listesi, "iptal_siparis": iptal_siparis,
            "kargo_celiski": kargo_celiski, "sorunlar": sorunlar, "sayim": dict(say), "mutabakat": mutabakat, "bicim": bicim,
            "kayit": len(kayitlar), "sayfa_bilgi": {"gizli": len(gizli), "birlesik_dolgu": sayfa.get("birlesik_dolgu", 0),
                                                     "formul_degersiz": sayfa.get("formul_degersiz", 0), "satir": len(satirlar)}}


def ozet_satiri(d):
    return {"siparis": len(d["siparis"]), "satir": d["satir"], "brut": d["brut"], "net": d["net"], "kdv": d["kdv"], "iade": d["iade"],
            "komisyon": d["komisyon"], "hizmet_bedeli": d.get("hizmet", SIFIR), "kargo": d["kargo"],
            "kargo_eksik_siparis": len(d["kargo_eksik"]),
            "kalan": d["brut"] - d["iade"] - d["komisyon"] - d.get("hizmet", SIFIR) - d["kargo"]}
