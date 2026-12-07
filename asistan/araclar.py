"""ARYA 6.1 — Ortak araç kataloğu.

Bütün ARYA yetenekleri (dosya bulma, belge okuma, tablo analizi, karşılaştırma, grafik, Word/Excel/PDF/HTML yazma,
proje hafızası, karar defteri, teknik kaynaklar, yayın kontrolü, görsel teknik bilgisi, şablon görevleri) tek bir
standart arabirimle sunulur. Planlayıcı (Groq vb.) bu kataloğu görür ve iş planını YALNIZ bu araçlarla kurar.

Her araç: ad, açıklama, girdiler (ad → tür, zorunlu, açıklama), çıktı türü, yan etki, alternatifler.
Türler: dosya, tablo, belge, slaytlar, analiz, grafik, metin, sayi, liste, dosyalar, nesne.

Güvenlik:
* Araçlar YALNIZ okur; yazan araçlar yalnız görevin rapor klasörüne yazar. Kaynak dosya değiştirilmez/taşınmaz/silinmez.
* Dosya girdisi yalnız ajanın çözdüğü dosyalar (dosya_N), ARYA dizini/proje araçlarının bulduğu yollar ya da ARYA'nın kendi
  rapor klasörü olabilir. Şifre/anahtar adlı dosyalar okunmaz. Planlayıcının yazdığı keyfî yol açılmaz.
* Hiçbir araç dışarıya veri göndermez. Sayılar kaynaktan hesaplanır; eksik değer tahmin edilmez."""

import ast
import csv
import datetime as dt
import logging
import math
import operator
import re
import statistics
from decimal import Decimal
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.araclar")


class AracHatasi(Exception):
    pass


class Arac:
    def __init__(self, ad, aciklama, girdiler, cikti, fn, yan_etki="okur", alternatifler=(), ornek=None):
        self.ad, self.aciklama, self.girdiler, self.cikti, self.fn = ad, aciklama, girdiler, cikti, fn
        self.yan_etki, self.alternatifler, self.ornek = yan_etki, tuple(alternatifler), ornek

    def tanim(self):
        return {"ad": self.ad, "aciklama": self.aciklama, "cikti": self.cikti,
                "girdiler": {k: {"tur": v[0], "zorunlu": v[1], "aciklama": v[2]} for k, v in self.girdiler.items()}}


ARACLAR = {}


def arac(ad, aciklama, girdiler, cikti, yan_etki="okur", alternatifler=()):
    def kaydet(fn):
        ARACLAR[ad] = Arac(ad, aciklama, girdiler, cikti, fn, yan_etki, alternatifler)
        return fn
    return kaydet


def katalog(kisa=False):
    """Planlayıcıya gönderilen katalog (yalnız ad/açıklama/girdi; kod yok)."""
    if kisa:
        return [{"ad": a.ad, "aciklama": a.aciklama, "girdiler": {k: f"{v[0]}{'' if v[1] else ' (isteğe bağlı)'}" for k, v in a.girdiler.items()},
                 "cikti": a.cikti} for a in ARACLAR.values()]
    return [a.tanim() for a in ARACLAR.values()]


# ================================================================ Bağlam
class AracBaglami:
    """Araçların çalıştığı ortam: ARYA yöneticisi, çıktı klasörü, izinli dosyalar, kaynak/bulgu kayıtları."""

    def __init__(self, y, klasor, dosyalar=None, durdu=None):
        self.y = y
        self.klasor = Path(klasor)
        self.dosyalar = dict(dosyalar or {})  # dosya_1 → yol
        self.izinli = {str(Path(p)) for p in self.dosyalar.values()}
        self.kaynaklar, self.bulgular, self.ciktilar = [], [], []
        self.durdu = durdu or (lambda: False)
        self.sayac = 0

    def yol(self, deger, uzantilar=None):
        """Dosya girdisini güvenle çözer."""
        from .ekran import HASSAS_AD
        from .yollar import KOK
        if isinstance(deger, dict) and deger.get("yol"):
            deger = deger["yol"]
        if not isinstance(deger, str) or not deger.strip():
            raise AracHatasi("dosya girdisi boş")
        deger = deger.strip()
        if deger in self.dosyalar:
            p = Path(self.dosyalar[deger])
        else:
            p = Path(deger)
            if str(p) not in self.izinli and not str(p.resolve()).startswith(str((KOK / "raporlar").resolve())):
                raise AracHatasi(f"'{p.name}' bu görev için çözülmüş bir dosya değil; planlayıcının yazdığı yol açılmaz")
        if HASSAS_AD.search(str(p)):
            raise AracHatasi("şifre/anahtar adlı dosya okunmaz")
        if not p.exists():
            raise AracHatasi(f"dosya yerinde yok: {p.name}")
        if uzantilar and p.suffix.lower() not in uzantilar:
            raise AracHatasi(f"{p.name} bu araç için uygun türde değil ({', '.join(sorted(uzantilar))} bekleniyor)")
        return p

    def izin_ver(self, yollar):
        for y in yollar:
            self.izinli.add(str(Path(y)))

    def kaynak(self, yol, tur, aciklama=None):
        if not any(k.get("yol") == str(yol) for k in self.kaynaklar):
            self.kaynaklar.append({"ad": Path(str(yol)).name, "yol": str(yol), "tur": tur, "aciklama": aciklama})

    def yeni_ad(self, kok):
        self.sayac += 1
        return f"{kok}_{self.sayac}"


# ================================================================ Yardımcılar: sayılar ve tablolar
def sayiya(v):
    """Hücre değeri → float ya da None. TR (1.234,5), ABD (1,234.5), sembollü (₺ $ € TL), yüzde işaretli, parantezli/Unicode eksi
    işaretli yazımlar. Biçimi bozuk sayılar (1.2.3) ve belirsiz olmayan metinler None döner; tahmin edilmez.
    6.2: çözümleme satis.para_coz ile ortak (denetimde '0.123'→123, '0.500'→500, '1,234.56'→None, '(1.234)'→None bulunmuştu)."""
    from decimal import Decimal
    from .satis import para_coz
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if (isinstance(v, float) and math.isnan(v)) else float(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return None
    s = str(v).strip()
    if not s:
        return None
    s = re.sub(r"^%|%$", "", s.strip())
    d, _, _ = para_coz(s)
    return None if d is None else float(d)


def _bos(v):
    return v is None or (isinstance(v, str) and not v.strip())


def tablo_yap(ad, basliklar, satirlar, kaynak=None, sayfa=None):
    basliklar = [str(b).strip() if not _bos(b) else f"Sütun {i + 1}" for i, b in enumerate(basliklar)]
    gorulen = {}
    for i, b in enumerate(basliklar):  # aynı adlı sütunları ayırt et
        if b in gorulen:
            gorulen[b] += 1
            basliklar[i] = f"{b} ({gorulen[b]})"
        else:
            gorulen[b] = 1
    n = len(basliklar)
    satirlar = [list(r[:n]) + [None] * (n - len(r[:n])) for r in satirlar if any(not _bos(x) for x in r)]
    t = {"tur": "tablo", "ad": ad, "kaynak": kaynak, "sayfa": sayfa, "basliklar": basliklar, "satirlar": satirlar}
    t["sutun_turleri"] = sutun_turleri(t)
    return t


def sutun_turleri(t):
    turler = {}
    for j, b in enumerate(t["basliklar"]):
        degerler = [r[j] for r in t["satirlar"] if not _bos(r[j])]
        if not degerler:
            turler[b] = "bos"
            continue
        sayi = sum(1 for v in degerler if sayiya(v) is not None)
        tarih = sum(1 for v in degerler if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}|^\d{1,2}[./]\d{1,2}[./]\d{2,4}$", v.strip()))
        if sayi >= 0.7 * len(degerler):
            turler[b] = "sayi"
        elif tarih >= 0.7 * len(degerler):
            turler[b] = "tarih"
        else:
            turler[b] = "metin"
    return turler


def _anahtar_metni(v):
    """Eşleştirme anahtarı: Türkçe büyük/küçük harf (İ/ı) ve fazla boşluk farkı yok sayılır (6.2 denetimi B14)."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    m = str(v).strip()
    if re.fullmatch(r"\d+\.0", m):
        m = m[:-2]
    m = m.replace("İ", "i").replace("I", "ı").lower()
    return re.sub(r"\s+", " ", m)


def sutun_bul(t, ad, tur=None):
    """6.2 (B12): önce tam ad; sonra sözcük düzeyinde eşleşme (bütün sözcükleri içeren). 'Aylık Tutar' → 'Ay' ya da
    'Net' → 'Kabinet No' gibi alt dize eşleşmeleri yapılmaz; birden çok aday varsa hata verilir."""
    if ad is None:
        return None
    if isinstance(ad, int) and 0 <= ad < len(t["basliklar"]):
        return ad
    s = sade(str(ad)).strip()
    for j, b in enumerate(t["basliklar"]):
        if sade(b).strip() == s:
            return j
    sk = set(re.findall(r"[\wçğıöşü%]+", s))
    adaylar = []
    for j, b in enumerate(t["basliklar"]):
        bk = set(re.findall(r"[\wçğıöşü%]+", sade(b)))
        if sk and bk and (sk <= bk or bk <= sk) and min(len(sk), len(bk)) >= 1 and \
                (tur is None or t["sutun_turleri"].get(b) == tur):
            ortak = sk & bk
            if sum(len(x) for x in ortak) >= 3:
                adaylar.append((len(ortak) / max(len(sk), len(bk)), j))
    if adaylar:
        adaylar.sort(reverse=True)
        if len(adaylar) == 1 or adaylar[0][0] > adaylar[1][0]:
            return adaylar[0][1]
        raise AracHatasi(f"'{ad}' birden çok sütuna uyuyor: {', '.join(t['basliklar'][j] for _, j in adaylar[:4])}; tam adı belirtin")
    raise AracHatasi(f"'{ad}' sütunu bulunamadı. Sütunlar: {', '.join(t['basliklar'][:20])}")


_DEGER_ADI = re.compile(r"(?i)(?<![\wçğıöşü])(tutar\w*|toplam\w*|satis\w*|satış\w*|ciro\w*|gelir\w*|hasilat\w*|hasılat\w*|adet\w*|miktar\w*|"
                        r"fiyat\w*|tl|deger\w*|değer\w*|maliyet\w*|kar|kâr|kari|kârı|net|brut|brüt|stok\w*|amount|total|price|qty|"
                        r"quantity|revenue|sales)(?![\wçğıöşü])")
_KIMLIK_ADI = re.compile(r"(?i)(?<![\wçğıöşü])(no|numara\w*|kod\w*|id|takip|telefon|tel|posta|vergi|tc|barkod|sku|iban|sicil|"
                         r"sipariş|siparis|fatura|order|code|number)(?![\wçğıöşü])")


def deger_sutunu(t, haric=()):
    """Ana sayısal sütun. 6.2 (B11): kimlik/numara sütunları (Takip No, Kod, Telefon) değer sayılmaz; ad eşleşmesi sözcük düzeyinde."""
    sayilar = [j for j, b in enumerate(t["basliklar"]) if t["sutun_turleri"].get(b) == "sayi" and j not in haric
               and not _KIMLIK_ADI.search(sade(b))]
    if not sayilar:
        return None
    adli = [j for j in sayilar if _DEGER_ADI.search(sade(t["basliklar"][j]))]
    aday = adli or sayilar

    def toplam(j):
        return sum(abs(sayiya(r[j]) or 0) for r in t["satirlar"])
    return max(aday, key=toplam)


def anahtar_sutunu(t, diger=None):
    metinler = [j for j, b in enumerate(t["basliklar"]) if t["sutun_turleri"].get(b) in ("metin", "tarih") or
                (t["sutun_turleri"].get(b) == "sayi" and _KIMLIK_ADI.search(sade(b)))]  # 6.2 (B14): sayısal ürün kodu anahtar olabilir
    if diger is not None:
        ortak = {sade(b) for b in diger["basliklar"]}
        metinler = [j for j in metinler if sade(t["basliklar"][j]) in ortak] or metinler
    if not metinler:
        return None

    def benzersizlik(j):
        d = [str(r[j]).strip() for r in t["satirlar"] if not _bos(r[j])]
        return (len(set(d)) / max(1, len(d)), len(d))
    return max(metinler, key=benzersizlik)


_KATEGORI_ADI = re.compile(r"(?i)magaza|kanal|channel|store|marketplace|pazar ?yeri|bolge|region|sehir|il\b|kategori|category|grup|"
                           r"urun( adi)?|product|musteri|customer|bayi|tedarikci|supplier|departman|birim|marka|brand|satici|platform")
_EVET_HAYIR = {"evet", "hayir", "yes", "no", "true", "false", "var", "yok", "dahil", "haric", "e", "h", "y", "n", "1", "0"}


def kategori_sutunu(t):
    """Gruplamaya uygun metin sütunu. 6.2: adı kategori bildiren sütun (mağaza, kanal, bölge, ürün...) önce gelir; Evet/Hayır
    türü iki değerli bayrak sütunları ve tarih sütunları seçilmez (6.1 satış dosyasında 'KDV Dahil' sütununa göre gruplamıştı)."""
    aday = []
    for j, b in enumerate(t["basliklar"]):
        if t["sutun_turleri"].get(b) != "metin":
            continue
        d = [str(r[j]).strip() for r in t["satirlar"] if not _bos(r[j])]
        if len(d) < 2:
            continue
        farkli = set(d)
        if {sade(x) for x in farkli} <= _EVET_HAYIR:
            continue
        if 1 < len(farkli) < len(d):
            adli = 0 if _KATEGORI_ADI.search(sade(b)) else 1
            aday.append((adli, len(farkli) / len(d), -len(d), j))
    return min(aday)[3] if aday else anahtar_sutunu(t)


def tabloya(x, ad="tablo"):
    """Tablo bekleyen araçlara gelen girdiyi tabloya çevirir: analiz çıktısı → ilk tablosu; liste → ilk tablo.
    (6.1 gerçek testi: planlayıcı karşılaştırma ANALİZİNİ tablo_ozetle'ye vermişti.)"""
    if isinstance(x, list):
        x = next((i for i in x if isinstance(i, dict) and i.get("tur") in ("tablo", "analiz")), None)
    if isinstance(x, dict) and x.get("tur") == "analiz":
        tl = x.get("tablolar") or []
        if not tl:
            raise AracHatasi(f"'{ad}' girdisi tablo içermeyen bir analiz")
        x = tl[0]
    if not isinstance(x, dict) or x.get("tur") != "tablo" or "satirlar" not in x:
        raise AracHatasi(f"'{ad}' girdisi tablo değil")
    if "sutun_turleri" not in x:
        x["sutun_turleri"] = sutun_turleri(x)
    return x


def tablo_kisalt(t, azami=40):
    return {"basliklar": t["basliklar"], "satirlar": t["satirlar"][:azami]}


# ================================================================ Dosya ve belge araçları
@arac("dosya_bul", "ARYA'nın dosya dizininde ada göre dosya arar (en yeni önce).",
      {"sorgu": ("metin", True, "aranacak ad parçası"), "uzanti": ("metin", False, "örn. .xlsx")}, "dosyalar")
def _dosya_bul(c, sorgu, uzanti=None):
    sonuc = []
    for r in c.y.dizin.ara(str(sorgu), sinir=30, icerik_ile=False):
        if uzanti and not r["ad"].lower().endswith(str(uzanti).lower()):
            continue
        sonuc.append(r["yol"])
    c.izin_ver(sonuc)
    return sonuc[:15]


@arac("klasor_listele", "Görev için çözülmüş bir klasörün dosyalarını listeler.",
      {"klasor": ("dosya", True, "klasör"), "uzanti": ("metin", False, "örn. .pdf")}, "dosyalar")
def _klasor_listele(c, klasor, uzanti=None):
    k = c.yol(klasor)
    if not k.is_dir():
        raise AracHatasi("klasör değil")
    sonuc = [str(p) for p in sorted(k.iterdir()) if p.is_file() and (not uzanti or p.suffix.lower() == str(uzanti).lower())]
    c.izin_ver(sonuc)
    return sonuc[:200]


_TOPLAM_SATIRI = re.compile(r"(?i)^\s*(genel |ara )?(toplam|total|sub ?total|grand total|toplamlar)\s*:?\s*$")


def _hucre_metne(v):
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M") if (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, dt.date):
        return v.strftime("%Y-%m-%d")
    return v


def _excel_tablosu(yol, sayfa=None):
    """6.2: tablo_oku (akışlı, kesmeyen) okuyucu. Tarih hücreleri ISO metin olur (6.1'de seri sayı 46096 olarak toplanıyordu);
    gizli satırlar ve birleşik hücreler sayılır; 'Toplam' satırları veri dışı bırakılır ve bildirilir."""
    from .tablo_oku import TabloOkumaHatasi, xlsx_sayfalar
    try:
        sayfalar = xlsx_sayfalar(str(yol))
    except TabloOkumaHatasi as e:
        raise AracHatasi(str(e))
    except Exception as e:
        raise AracHatasi(f"Excel okunamadı: {e}")
    if not sayfalar:
        raise AracHatasi("Excel'de sayfa yok")
    if sayfa is not None:
        sec = [s for s in sayfalar if sade(s["ad"]) == sade(str(sayfa))] or \
              ([sayfalar[int(sayfa)]] if str(sayfa).isdigit() and int(sayfa) < len(sayfalar) else [])
        if not sec:
            raise AracHatasi(f"'{sayfa}' sayfası yok: {', '.join(s['ad'] for s in sayfalar)}")
    else:  # en çok dolu hücreli görünür sayfa
        gorunur = [s for s in sayfalar if s.get("durum", "visible") == "visible"] or sayfalar
        sec = [max(gorunur, key=lambda s: s.get("hucre") or 0)]
    s = sec[0]
    satirlar = [[_hucre_metne(v) for v in r] for r in s["satirlar"]]
    no = s["satir_no"]
    # başlık satırı: ilk 15 satırda, en az 2 metin hücresi olan ve dolu hücrelerin yarısından fazlası metin olan ilk satır
    # (birleşik başlık hücresi bütün sütunlara aynı metni doldurur: farklı değer sayısı 2'den azsa başlık satırı değildir)
    # 6.2 (B08): 'Dönem: | Ocak 2025' gibi bilgi satırı başlık sanılmasın: en çok FARKLI metin hücresi olan satır seçilir
    bas, en_iyi = 0, 0
    genis = max([sum(1 for x in r if not _bos(x)) for r in satirlar[:15]] + [1])
    for i, r in enumerate(satirlar[:15]):
        dolu = [x for x in r if not _bos(x)]
        metin = {str(x).strip() for x in dolu if isinstance(x, str) and sayiya(x) is None and not re.search(r":\s*$", str(x))}
        if len(metin) >= 2 and len(metin) >= 0.5 * len(dolu) and len(set(map(str, dolu))) >= max(2, 0.5 * genis) and len(metin) > en_iyi:
            bas, en_iyi = i, len(metin)
    veri, satir_no, notlar, toplam_satirlari = [], [], [], []
    for r, n in zip(satirlar[bas + 1:], no[bas + 1:]):
        ilk = next((x for x in r if not _bos(x)), None)
        if isinstance(ilk, str) and _TOPLAM_SATIRI.match(ilk):
            toplam_satirlari.append(n)
            continue
        veri.append(r)
        satir_no.append(n)
    gizli_veri = sorted(set(s.get("gizli") or set()) & set(satir_no))
    if toplam_satirlari:
        notlar.append(f"{len(toplam_satirlari)} 'Toplam' satırı (Excel satırı {', '.join(map(str, toplam_satirlari[:5]))}) veri dışı bırakıldı; "
                      "çift sayılmaz.")
    if gizli_veri:
        notlar.append(f"{len(gizli_veri)} gizli satır var (ör. {', '.join(map(str, gizli_veri[:5]))}); veridir, hesaplara katıldı.")
    if s.get("birlesik_dolgu"):
        notlar.append(f"{s['birlesik_aralik']} birleşik hücre aralığı çözüldü; boş görünen {s['birlesik_dolgu']} hücreye sol üst değer yazıldı.")
    if s.get("formul_degersiz"):
        notlar.append(f"{s['formul_degersiz']} formülün kayıtlı sonucu yok (dosya hesaplanmadan kaydedilmiş); bu hücreler boş okundu.")
    t = tablo_yap(f"{Path(yol).stem} · {s['ad']}", satirlar[bas] if satirlar else [], veri, kaynak=str(yol), sayfa=s["ad"])
    t["notlar"], t["baslik_satiri"] = notlar, no[bas] if no else 1
    return t, [x["ad"] for x in sayfalar]


@arac("excel_oku", "Excel dosyasının bir sayfasını tabloya çevirir (başlık satırını kendisi bulur).",
      {"dosya": ("dosya", True, "dosya_N"), "sayfa": ("metin", False, "sayfa adı; yoksa en dolu sayfa")}, "tablo",
      alternatifler=("csv_oku",))
def _excel_oku(c, dosya, sayfa=None):
    p = c.yol(dosya, {".xlsx", ".xlsm"})
    t, sayfalar = _excel_tablosu(p, sayfa)
    t["diger_sayfalar"] = [s for s in sayfalar if s != t["sayfa"]]
    c.kaynak(p, "Excel", f"sayfa {t['sayfa']}, {len(t['satirlar'])} satır")
    return t


@arac("csv_oku", "CSV dosyasını tabloya çevirir.", {"dosya": ("dosya", True, "dosya_N")}, "tablo")
def _csv_oku(c, dosya):
    """6.2 (B15): kodlama katı UTF-8 → cp1254 sırasıyla denenir (eskiden cp1254 dosyada Türkçe harfler sessizce siliniyordu)."""
    from .tablo_oku import csv_sayfa
    p = c.yol(dosya, {".csv", ".txt"})
    s = csv_sayfa(p)
    satirlar = [[_hucre_metne(x) for x in r] for r in s["satirlar"] if r]
    if not satirlar:
        raise AracHatasi("CSV boş")
    c.kaynak(p, "CSV", f"{len(satirlar) - 1} satır" + (f", kodlama {s.get('kodlama')}" if s.get("kodlama") else ""))
    return tablo_yap(p.stem, satirlar[0], satirlar[1:], kaynak=str(p))


def _belge(c, dosya, uzantilar, tur):
    from .ekran import belge_metni
    p = c.yol(dosya, uzantilar)
    parcalar, basliklar = belge_metni(p)
    if not parcalar:
        raise AracHatasi(f"{p.name} içinde okunabilir metin yok (taranmış belge olabilir)")
    c.kaynak(p, tur, f"{len(parcalar)} paragraf")
    return {"tur": "belge", "ad": p.name, "yol": str(p), "parcalar": [[k, m] for k, m in parcalar], "basliklar": list(basliklar)}


@arac("word_oku", "Word belgesini paragraf ve başlıklarıyla okur.", {"dosya": ("dosya", True, "dosya_N")}, "belge")
def _word_oku(c, dosya):
    return _belge(c, dosya, {".docx"}, "Word")


@arac("pdf_oku", "PDF belgesinin metnini sayfa bilgisiyle okur.", {"dosya": ("dosya", True, "dosya_N")}, "belge")
def _pdf_oku(c, dosya):
    return _belge(c, dosya, {".pdf"}, "PDF")


@arac("metin_oku", "Markdown/TXT belgesini okur.", {"dosya": ("dosya", True, "dosya_N")}, "belge")
def _metin_oku(c, dosya):
    p = c.yol(dosya, {".md", ".txt"})
    m = p.read_text(encoding="utf-8", errors="ignore")[:300000]
    parcalar = [[p.name, x.strip()] for x in re.split(r"\n\s*\n", m) if len(x.strip()) > 2]
    c.kaynak(p, "metin", f"{len(parcalar)} paragraf")
    return {"tur": "belge", "ad": p.name, "yol": str(p), "parcalar": parcalar, "basliklar": re.findall(r"(?m)^#+\s*(.+)$", m)[:40]}


@arac("pptx_oku", "PowerPoint sunumunu slayt slayt okur (başlık, metin, tablo, notlar).", {"dosya": ("dosya", True, "dosya_N")}, "slaytlar")
def _pptx_oku(c, dosya):
    from .belge_oku import pptx_oku
    p = c.yol(dosya, {".pptx"})
    sl = pptx_oku(str(p))
    if not sl:
        raise AracHatasi("sunumda slayt yok")
    c.kaynak(p, "PowerPoint", f"{len(sl)} slayt")
    return {"tur": "slaytlar", "ad": p.name, "yol": str(p), "slaytlar": sl}


@arac("belge_ozetle", "Belgenin yönetici özeti: belgenin KENDİ cümlelerinden seçilir (yeni bilgi üretilmez).",
      {"belge": ("belge", True, "okunmuş belge"), "cumle": ("sayi", False, "özet cümle sayısı (varsayılan 7)")}, "analiz")
def _belge_ozetle(c, belge, cumle=7):
    from .ekran import ozetle
    o = ozetle([tuple(x) for x in belge["parcalar"]], belge.get("basliklar") or (), cumle_sayisi=int(cumle or 7))
    return {"tur": "analiz", "alt_tur": "ozet", "baslik": f"{belge['ad']} — özet", "bulgular": list(o["ozet"]),
            "anahtar_sayilar": list(o.get("anahtar_sayilar") or [])[:10], "kaynak": belge.get("yol")}


@arac("kararlari_cikar", "Belgedeki karar, görev ve tarih cümlelerini AYNEN çıkarıp tabloya koyar.",
      {"belge": ("belge", True, "okunmuş belge")}, "tablo")
def _kararlar(c, belge):
    from .ekran import kararlari_cikar
    k = kararlari_cikar([tuple(x) for x in belge["parcalar"]], azami=200)
    return tablo_yap(f"{belge['ad']} — kararlar ve görevler", ["Tür", "Madde (aynen)", "Tarih", "Kaynak"],
                     [[x.get("tur"), x.get("cumle"), x.get("tarih") or "", x.get("kaynak")] for x in k], kaynak=belge.get("yol"))


@arac("metin_karsilastir", "İki belge sürümünü karşılaştırır: eklenen, çıkan, değişen paragraflar ve değişen sayılar.",
      {"a": ("dosya", True, "eski sürüm dosya_N"), "b": ("dosya", True, "yeni sürüm dosya_N")}, "analiz")
def _metin_karsilastir(c, a, b):
    from .ekran import surum_karsilastir
    pa, pb = c.yol(a, {".docx", ".pdf", ".md", ".txt", ".pptx"}), c.yol(b, {".docx", ".pdf", ".md", ".txt", ".pptx"})
    f = surum_karsilastir(pa, pb)
    c.kaynak(pa, "eski sürüm")
    c.kaynak(pb, "yeni sürüm")
    satirlar = [["Eklendi", "", x[:300]] for x in f["eklenen"][:200]] + [["Çıkarıldı", x[:300], ""] for x in f["cikan"][:200]] + \
               [["Değişti", (x[0] if isinstance(x, (list, tuple)) else str(x))[:300], (x[1] if isinstance(x, (list, tuple)) and len(x) > 1 else "")[:300]]
                for x in f["degisen"][:200]]
    return {"tur": "analiz", "alt_tur": "belge_farki", "baslik": f"{pa.name} → {pb.name}",
            "bulgular": [f"{len(f['eklenen'])} paragraf eklenmiş, {len(f['cikan'])} çıkarılmış, {len(f['degisen'])} değişmiş.",
                         f"{len(f['sayi_degisimi'])} paragrafta sayı değişmiş."],
            "tablolar": [tablo_yap("Paragraf farkları", ["Değişim", "Eski", "Yeni"], satirlar)]}


@arac("sunum_anlatim", "Sunumu sayfa sayfa anlatım metnine dönüştürür (yalnız slayttaki bilgiden; yeni sayı eklenmez).",
      {"slaytlar": ("slaytlar", True, "pptx_oku çıktısı")}, "tablo")
def _sunum_anlatim(c, slaytlar):
    from .ekran import sunum_notlari
    n = sunum_notlari(slaytlar["slaytlar"])
    return tablo_yap(f"{slaytlar['ad']} — anlatım metni", ["Slayt", "Başlık", "Anlatım metni", "Slayttaki sayılar"],
                     [[x["no"], x.get("baslik") or "", x.get("not") or "", ", ".join(map(str, x.get("sayilar") or []))] for x in n],
                     kaynak=slaytlar.get("yol"))


# ================================================================ Tablo analizi
@arac("tablo_ozetle", "Tablonun sütun istatistikleri (adet, toplam, ortalama, en küçük/büyük), en sık değerler ve önemli bulgular.",
      {"tablo": ("tablo", True, "tablo")}, "analiz")
def _tablo_ozetle(c, tablo):
    t = tabloya(tablo)
    istat, bulgular = [], []
    n = len(t["satirlar"])
    bulgular.append(f"{t['ad']}: {n} satır, {len(t['basliklar'])} sütun.")
    for j, b in enumerate(t["basliklar"]):
        tur = t["sutun_turleri"].get(b)
        degerler = [r[j] for r in t["satirlar"]]
        dolu = [v for v in degerler if not _bos(v)]
        if tur == "sayi":
            s = [x for x in (sayiya(v) for v in dolu) if x is not None]
            if not s:
                continue
            istat.append([b, "sayı", len(s), sum(s), statistics.mean(s), min(s), max(s), n - len(dolu)])
        elif tur in ("metin", "tarih"):
            sik = {}
            for v in dolu:
                sik[str(v).strip()] = sik.get(str(v).strip(), 0) + 1
            en = sorted(sik.items(), key=lambda x: x[1], reverse=True)[:5]
            istat.append([b, tur, len(dolu), None, None, min(map(str, dolu)) if tur == "tarih" and dolu else None,
                          max(map(str, dolu)) if tur == "tarih" and dolu else None, n - len(dolu), "; ".join(f"{k} ({v})" for k, v in en)])
    from .grafik import sayi_tr
    dj = deger_sutunu(t)
    kj = anahtar_sutunu(t)
    if dj is not None:
        s = [(r, sayiya(r[dj])) for r in t["satirlar"]]
        s = [(r, v) for r, v in s if v is not None]
        top = sum(v for _, v in s)
        bulgular.append(f"{t['basliklar'][dj]} toplamı {sayi_tr(top)}, ortalaması {sayi_tr(top / max(1, len(s)))}.")
        if kj is not None and s:
            en_b = max(s, key=lambda x: x[1])
            en_k = min(s, key=lambda x: x[1])
            bulgular.append(f"En yüksek {t['basliklar'][dj]}: {en_b[0][kj]} ({sayi_tr(en_b[1])}); en düşük: {en_k[0][kj]} ({sayi_tr(en_k[1])}).")
            if top:
                pay = sorted(s, key=lambda x: x[1], reverse=True)[:3]
                bulgular.append("İlk üç kalemin toplam içindeki payı %" + sayi_tr(100 * sum(v for _, v in pay) / top, 1) + ".")
        negatif = sum(1 for _, v in s if v < 0)
        if negatif:
            bulgular.append(f"{t['basliklar'][dj]} sütununda {negatif} negatif değer var.")
    bos = sum(1 for r in t["satirlar"] for v in r if _bos(v))
    if bos:
        bulgular.append(f"Tabloda {bos} boş hücre var; bu hücreler hesaplara katılmadı (tahmin edilmedi).")
    return {"tur": "analiz", "alt_tur": "tablo_ozeti", "baslik": f"{t['ad']} — özet", "bulgular": bulgular,
            "anahtar_sutun": t["basliklar"][kj] if kj is not None else None, "deger_sutunu": t["basliklar"][dj] if dj is not None else None,
            "tablolar": [tablo_yap("Sütun istatistikleri", ["Sütun", "Tür", "Dolu", "Toplam", "Ortalama", "En küçük", "En büyük", "Boş", "En sık değerler"],
                                   [r + [None] * (9 - len(r)) for r in istat])], "kaynak_tablo": t["ad"]}


@arac("tablo_karsilastir", "İki tabloyu anahtar sütuna göre karşılaştırır: ortak sayısal sütunlarda fark ve yüzde değişim, "
      "yalnız birinde olan kayıtlar, toplamlar. Sayısal ortak sütun yoksa hücre hücre (değişen değerler) karşılaştırır. "
      "Anahtar verilmezse kendisi bulur.",
      {"a": ("tablo", True, "ilk (eski/önceki) tablo"), "b": ("tablo", True, "ikinci (yeni/sonraki) tablo"),
       "anahtar": ("metin", False, "eşleştirme sütunu"), "deger": ("metin", False, "karşılaştırılacak sayısal sütun")}, "analiz")
def _tablo_karsilastir(c, a, b, anahtar=None, deger=None):
    from .grafik import sayi_tr
    a, b = tabloya(a, "a"), tabloya(b, "b")
    etiket_a = str(a.get("ad") or "İlk tablo").split(" · ")[0][:30]
    etiket_b = str(b.get("ad") or "İkinci tablo").split(" · ")[0][:30]
    if etiket_a == etiket_b:
        etiket_a, etiket_b = f"{etiket_a} (1)", f"{etiket_b} (2)"
    ka = sutun_bul(a, anahtar) if anahtar else anahtar_sutunu(a, b)
    kb = None
    if ka is not None:
        try:
            kb = sutun_bul(b, a["basliklar"][ka])
        except AracHatasi:
            kb = anahtar_sutunu(b, a)
    ortak = [(i, sutun_bul(b, ba)) for i, ba in enumerate(a["basliklar"])
             if a["sutun_turleri"].get(ba) == "sayi" and any(sade(ba) == sade(bb) for bb in b["basliklar"])]
    ortak = [(i, j) for i, j in ortak if b["sutun_turleri"].get(b["basliklar"][j]) == "sayi"
             and i != ka and not _KIMLIK_ADI.search(sade(a["basliklar"][i]))]  # 6.2: kod/no sütunları toplanmaz
    ortak_tum = list(ortak)
    if deger:
        i = sutun_bul(a, deger)
        if a["sutun_turleri"].get(a["basliklar"][i]) != "sayi":  # 6.1 gerçek test: planlayıcı 'Bölge'yi değer sütunu vermişti
            raise AracHatasi(f"'{a['basliklar'][i]}' sayısal bir sütun değil; karşılaştırılacak sayısal sütun seçilmeli")
        ortak = [(i, sutun_bul(b, a["basliklar"][i]))]
    else:  # ana değer sütunu (Tutar/Satış/Ciro…) fark tablosunun esası olsun
        ana = deger_sutunu(a)
        ortak.sort(key=lambda x: x[0] != ana)
    if not ortak:  # ortak sayısal sütun yok: hücre/satır bazında karşılaştır (ör. süreç listeleri, metin tabloları)
        return _hucre_karsilastir(a, b, ka, kb, etiket_a, etiket_b)
    bulgular, toplamlar = [], []
    for i, j in ortak:
        ta = sum(x for x in (sayiya(r[i]) for r in a["satirlar"]) if x is not None)
        tb = sum(x for x in (sayiya(r[j]) for r in b["satirlar"]) if x is not None)
        yuzde = (tb - ta) / abs(ta) * 100 if ta else None
        toplamlar.append([a["basliklar"][i], ta, tb, tb - ta, yuzde])
        bulgular.append(f"{a['basliklar'][i]} toplamı {sayi_tr(ta)} → {sayi_tr(tb)} ({'+' if tb >= ta else ''}{sayi_tr(tb - ta)}"
                        + (f", %{sayi_tr(yuzde, 1)}" if yuzde is not None else "") + ").")
    fark_tablo, eklenen, cikan, ek_tablolar = None, [], [], []
    if ka is not None and kb is not None:
        gorunen = {}

        def harita(t, k):
            h = {}
            for r in t["satirlar"]:
                key = _anahtar_metni(r[k]) if not _bos(r[k]) else None
                if key:
                    h.setdefault(key, []).append(r)
                    gorunen.setdefault(key, str(int(r[k]) if isinstance(r[k], float) and r[k].is_integer() else r[k]).strip())
            return h
        ha, hb = harita(a, ka), harita(b, kb)
        i0, j0 = ortak[0]
        satirlar = []
        for key in list(dict.fromkeys(list(ha) + list(hb))):
            va = sum(x for x in (sayiya(r[i0]) for r in ha.get(key, [])) if x is not None) if key in ha else None
            vb = sum(x for x in (sayiya(r[j0]) for r in hb.get(key, [])) if x is not None) if key in hb else None
            if key not in hb:
                cikan.append(gorunen[key])
                durum = "Yalnız ilk tabloda"
            elif key not in ha:
                eklenen.append(gorunen[key])
                durum = "Yalnız ikinci tabloda"
            else:
                durum = "Arttı" if (vb or 0) > (va or 0) else ("Azaldı" if (vb or 0) < (va or 0) else "Aynı")
            fark = (vb or 0) - (va or 0) if (va is not None and vb is not None) else None
            yuzde = fark / abs(va) * 100 if (fark is not None and va) else None
            satirlar.append([gorunen[key], va, vb, fark, round(yuzde, 1) if yuzde is not None else None, durum])
        satirlar.sort(key=lambda r: abs(r[3]) if r[3] is not None else -1, reverse=True)
        ad_k, ad_d = a["basliklar"][ka], a["basliklar"][i0]
        fark_tablo = tablo_yap(f"{ad_d} farkları ({ad_k} bazında)", [ad_k, f"{ad_d} · {etiket_a}", f"{ad_d} · {etiket_b}", "Fark", "Değişim %", "Durum"],
                               satirlar)
        fark_tablo["seri_adlari"] = [etiket_a, etiket_b]
        # Diğer ortak sayısal sütunlar da (en fazla 2) ayrı fark tablosu olur: yalnız ilk sütuna bakıp
        # "değişiklik yok" demek yanıltıcıydı (6.1 gerçek test: Adet aynı, Tutar %12 artmıştı).
        for i2, j2 in [x for x in ortak_tum if x != ortak[0]][:2]:
            sat2 = []
            for key in list(dict.fromkeys(list(ha) + list(hb))):
                if key not in ha or key not in hb:
                    continue
                v1 = sum(x for x in (sayiya(r[i2]) for r in ha[key]) if x is not None)
                v2 = sum(x for x in (sayiya(r[j2]) for r in hb[key]) if x is not None)
                f2 = v2 - v1
                sat2.append([gorunen[key], v1, v2, f2, round(f2 / abs(v1) * 100, 1) if v1 else None,
                             "Arttı" if f2 > 0 else ("Azaldı" if f2 < 0 else "Aynı")])
            if any(r[3] for r in sat2):
                sat2.sort(key=lambda r: abs(r[3]), reverse=True)
                ad2 = a["basliklar"][i2]
                t2 = tablo_yap(f"{ad2} farkları ({ad_k} bazında)", [ad_k, f"{ad2} · {etiket_a}", f"{ad2} · {etiket_b}", "Fark", "Değişim %", "Durum"], sat2)
                t2["seri_adlari"] = [etiket_a, etiket_b]
                ek_tablolar.append(t2)
                en = sat2[0]
                bulgular.append(f"{ad2}: {sum(1 for r in sat2 if r[5] == 'Arttı')} kayıtta arttı, {sum(1 for r in sat2 if r[5] == 'Azaldı')} kayıtta azaldı; "
                                f"en büyük değişim {en[0]} ({'+' if en[3] > 0 else ''}{sayi_tr(en[3])}).")
        artan = [r for r in satirlar if r[5] == "Arttı"]
        azalan = [r for r in satirlar if r[5] == "Azaldı"]
        bulgular.append(f"{len(satirlar)} {ad_k} kaydı eşleştirildi: {len(artan)} arttı, {len(azalan)} azaldı, "
                        f"{len(eklenen)} yalnız ikinci tabloda, {len(cikan)} yalnız ilk tabloda.")
        if artan:
            r = max(artan, key=lambda r: r[3])
            bulgular.append(f"En büyük artış: {r[0]} (+{sayi_tr(r[3])}).")
        if azalan:
            r = min(azalan, key=lambda r: r[3])
            bulgular.append(f"En büyük düşüş: {r[0]} ({sayi_tr(r[3])}).")
    else:
        bulgular.append("Ortak bir anahtar sütun bulunamadı; yalnız toplamlar karşılaştırıldı.")
    return {"tur": "analiz", "alt_tur": "karsilastirma", "baslik": f"{etiket_a} ↔ {etiket_b}", "bulgular": bulgular,
            "tablolar": ([fark_tablo] if fark_tablo else []) + ek_tablolar +
                        [tablo_yap("Toplamlar", ["Sütun", etiket_a, etiket_b, "Fark", "Değişim %"],
                                   [[r[0], r[1], r[2], r[3], round(r[4], 1) if r[4] is not None else None] for r in toplamlar])],
            "eklenen": eklenen[:200], "cikan": cikan[:200]}


def _hucre_karsilastir(a, b, ka, kb, etiket_a, etiket_b):
    ortak = [(i, next(j for j, bb in enumerate(b["basliklar"]) if sade(bb) == sade(ba))) for i, ba in enumerate(a["basliklar"])
             if any(sade(ba) == sade(bb) for bb in b["basliklar"])]
    if not ortak:
        raise AracHatasi("iki tablonun ortak sütunu yok; karşılaştırılamaz")

    def deger(v):
        return "" if _bos(v) else str(v).strip()
    bulgular, degisen, tek = [], [], []
    if ka is not None and kb is not None:
        ha, hb = {}, {}
        for r in a["satirlar"]:
            if not _bos(r[ka]):
                ha.setdefault(str(r[ka]).strip(), r)
        for r in b["satirlar"]:
            if not _bos(r[kb]):
                hb.setdefault(str(r[kb]).strip(), r)
        ad_k = a["basliklar"][ka]
        for k in ha:
            if k not in hb:
                tek.append([k, f"Yalnız {etiket_a}"])
                continue
            for i, j in ortak:
                if i == ka:
                    continue
                if deger(ha[k][i]) != deger(hb[k][j]):
                    degisen.append([k, a["basliklar"][i], deger(ha[k][i]), deger(hb[k][j])])
        tek += [[k, f"Yalnız {etiket_b}"] for k in hb if k not in ha]
        bulgular.append(f"{len(set(ha) & set(hb))} ortak {ad_k} kaydı karşılaştırıldı: {len(degisen)} hücre değişmiş, "
                        f"{sum(1 for x in tek if etiket_a in x[1])} kayıt yalnız {etiket_a}, {sum(1 for x in tek if etiket_b in x[1])} kayıt yalnız {etiket_b} dosyasında.")
        kolon = {}
        for d in degisen:
            kolon[d[1]] = kolon.get(d[1], 0) + 1
        if kolon:
            bulgular.append("En çok değişen sütunlar: " + ", ".join(f"{k} ({v})" for k, v in sorted(kolon.items(), key=lambda x: -x[1])[:5]) + ".")
        tablolar = [tablo_yap(f"Değişen hücreler ({ad_k} bazında)", [ad_k, "Sütun", etiket_a, etiket_b], degisen),
                    tablo_yap("Yalnız bir dosyada olan kayıtlar", [ad_k, "Durum"], tek)]
    else:  # anahtar yok: satırları ortak sütunlar üzerinden bütün olarak karşılaştır
        sa = [tuple(deger(r[i]) for i, _ in ortak) for r in a["satirlar"]]
        sb = [tuple(deger(r[j]) for _, j in ortak) for r in b["satirlar"]]
        from collections import Counter
        ca, cb = Counter(sa), Counter(sb)
        cikan = list((ca - cb).elements())
        eklenen = list((cb - ca).elements())
        bulgular.append(f"Satır bazında: {len(cikan)} satır yalnız {etiket_a}, {len(eklenen)} satır yalnız {etiket_b} dosyasında; "
                        f"{sum((ca & cb).values())} satır iki dosyada aynı.")
        bas = [a["basliklar"][i] for i, _ in ortak]
        tablolar = [tablo_yap("Farklı satırlar", ["Durum"] + bas, [[f"Yalnız {etiket_a}"] + list(r) for r in cikan] +
                              [[f"Yalnız {etiket_b}"] + list(r) for r in eklenen])]
    if not degisen and not tek and len(bulgular) == 1 and "0 hücre" in bulgular[0]:
        bulgular.append("İki dosyanın ortak sütunlarında fark bulunmadı.")
    return {"tur": "analiz", "alt_tur": "karsilastirma_hucre", "baslik": f"{etiket_a} ↔ {etiket_b}", "bulgular": bulgular, "tablolar": tablolar}


@arac("grupla_topla", "Tabloyu bir sütuna göre gruplayıp sayısal sütunu toplar/ortalar/sayar.",
      {"tablo": ("tablo", True, "tablo"), "grup": ("metin", False, "gruplama sütunu (verilmezse en uygun kategori sütunu seçilir)"),
       "deger": ("metin", False, "sayısal sütun"), "islem": ("metin", False, "toplam | ortalama | adet")}, "tablo")
def _grupla(c, tablo, grup=None, deger=None, islem="toplam"):
    tablo = tabloya(tablo)
    g = sutun_bul(tablo, grup) if grup else kategori_sutunu(tablo)
    if g is None:
        raise AracHatasi("gruplanacak kategori sütunu bulunamadı; 'grup' girdisiyle sütun belirtilmeli")
    d = sutun_bul(tablo, deger) if deger else deger_sutunu(tablo, haric=(g,))
    islem = {"topla": "toplam", "sum": "toplam", "toplama": "toplam", "ortalama": "ortalama", "mean": "ortalama", "avg": "ortalama",
             "say": "adet", "count": "adet", "sayi": "adet"}.get(str(islem or "toplam").lower(), str(islem or "toplam").lower())
    kume = {}
    for r in tablo["satirlar"]:
        k = str(r[g]).strip() if not _bos(r[g]) else "(boş)"
        kume.setdefault(k, [])
        v = sayiya(r[d]) if d is not None else None
        if v is not None or islem == "adet":
            kume[k].append(v)
    satirlar = []
    for k, vs in kume.items():
        dolu = [v for v in vs if v is not None]
        sonuc = len(vs) if islem == "adet" else (statistics.mean(dolu) if (islem.startswith("ort") and dolu) else sum(dolu))
        satirlar.append([k, sonuc])
    satirlar.sort(key=lambda r: r[1], reverse=True)
    ad_d = tablo["basliklar"][d] if d is not None else "kayıt"
    return tablo_yap(f"{tablo['basliklar'][g]} bazında {ad_d} ({islem})", [tablo["basliklar"][g], f"{ad_d} ({islem})"], satirlar, kaynak=tablo.get("kaynak"))


@arac("sirala", "Tabloyu bir sütuna göre sıralar; istenirse ilk N satırı alır.",
      {"tablo": ("tablo", True, "tablo"), "sutun": ("metin", False, "sıralama sütunu (varsayılan: ana sayısal sütun)"),
       "azalan": ("metin", False, "evet/hayır"), "ilk": ("sayi", False, "ilk N satır")}, "tablo")
def _sirala(c, tablo, sutun=None, azalan="evet", ilk=None):
    tablo = tabloya(tablo)
    j = sutun_bul(tablo, sutun) if sutun else deger_sutunu(tablo)
    if j is None:
        raise AracHatasi("sıralanacak sayısal sütun yok")
    ters = str(azalan).lower() not in ("hayir", "hayır", "false", "0", "artan")
    sayi = tablo["sutun_turleri"].get(tablo["basliklar"][j]) == "sayi"
    satirlar = sorted(tablo["satirlar"], key=lambda r: (sayiya(r[j]) if sayiya(r[j]) is not None else -math.inf) if sayi else str(r[j] or ""),
                      reverse=ters)
    if ilk:
        satirlar = satirlar[: int(ilk)]
    return tablo_yap(f"{tablo['ad']} (sıralı)", tablo["basliklar"], satirlar, kaynak=tablo.get("kaynak"))


def _tarihe(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v if isinstance(v, dt.date) and not isinstance(v, dt.datetime) else v.date()
    if not isinstance(v, str):
        return None
    m = re.match(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})", v)
    try:
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.match(r"^\s*(\d{1,2})[./](\d{1,2})[./](\d{4})\s*$", v)
        if m:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return None


@arac("filtrele", "Tabloda koşula uyan satırları seçer. islec: =, !=, >, <, >=, <=, icerir.",
      {"tablo": ("tablo", True, "tablo"), "sutun": ("metin", True, "sütun"), "islec": ("metin", True, "karşılaştırma"),
       "deger": ("metin", True, "değer")}, "tablo")
def _filtrele(c, tablo, sutun, islec, deger):
    """6.2 (B13): tarih sütunlarında tarih olarak karşılaştırır; bilinmeyen işleç hata verir (sessizce '=' sayılmaz)."""
    tablo = tabloya(tablo)
    j = sutun_bul(tablo, sutun)
    adlar = {"=": "=", "==": "=", "esit": "=", "eşit": "=", "!=": "!=", "<>": "!=", "esit degil": "!=", ">": ">", "buyuktur": ">",
             "büyüktür": ">", "<": "<", "kucuktur": "<", "küçüktür": "<", ">=": ">=", "<=": "<=", "icerir": "icerir", "içerir": "icerir",
             "contains": "icerir"}
    islec_n = adlar.get(str(islec).strip().lower())
    if islec_n is None:
        raise AracHatasi(f"bilinmeyen karşılaştırma işleci '{islec}' (=, !=, >, <, >=, <=, icerir kullanılabilir)")
    ops = {"=": operator.eq, "!=": operator.ne, ">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}
    tarih_sutunu = tablo["sutun_turleri"].get(tablo["basliklar"][j]) == "tarih" or _tarihe(deger) is not None
    sonuc = []
    for r in tablo["satirlar"]:
        v = r[j]
        if islec_n == "icerir":
            if sade(str(deger)) in sade(str(v or "")):
                sonuc.append(r)
            continue
        if tarih_sutunu:
            a, b = _tarihe(v), _tarihe(deger)
            if a is not None and b is not None and ops[islec_n](a, b):
                sonuc.append(r)
            continue
        a, b = sayiya(v), sayiya(deger)
        if a is not None and b is not None:
            if ops[islec_n](a, b):
                sonuc.append(r)
        elif ops[islec_n](_anahtar_metni(v or ""), _anahtar_metni(deger)):
            sonuc.append(r)
    return tablo_yap(f"{tablo['ad']} ({tablo['basliklar'][j]} {islec} {deger})", tablo["basliklar"], sonuc, kaynak=tablo.get("kaynak"))


_IZINLI_ISLEC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
                 ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


@arac("hesapla", "Güvenli aritmetik: + - * / ** % ve parantez; değişkenler önceki sayısal sonuçlardan verilir (kod çalıştırılmaz).",
      {"ifade": ("metin", True, "örn. (a-b)/b*100"), "degerler": ("nesne", False, "ad → sayı")}, "sayi")
def _hesapla(c, ifade, degerler=None):
    d = {str(k): sayiya(v) for k, v in (degerler or {}).items()}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if d.get(n.id) is None:
                raise AracHatasi(f"'{n.id}' için sayısal değer yok")
            return d[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _IZINLI_ISLEC:
            return _IZINLI_ISLEC[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _IZINLI_ISLEC:
            return _IZINLI_ISLEC[type(n.op)](ev(n.operand))
        raise AracHatasi("ifadede izin verilmeyen öğe")
    if len(str(ifade)) > 200:
        raise AracHatasi("ifade çok uzun")
    try:
        return ev(ast.parse(str(ifade).replace(",", "."), mode="eval"))
    except ZeroDivisionError:
        raise AracHatasi("sıfıra bölme")


# ================================================================ Satış / pazaryeri analizi (6.2)
_PARA_AD = {"TRY": "TL", "EUR": "EUR", "USD": "USD", "GBP": "GBP"}


def _satis_tablolari(d):
    """satis.analiz sonucu → rapor/Excel tabloları (Decimal değerler, kuruşa yuvarlı)."""
    from .satis import KURALLAR, ozet_satiri
    alanlar = ["Sipariş", "Satış satırı", "Brüt (KDV dahil)", "KDV", "Net (KDV hariç)", "İade", "Komisyon", "Hizmet bedeli", "Kargo",
               "Satıcıya kalan", "Kargo eksik sipariş", "İptal satır", "İptal tutarı"]

    def satir(o, ham):
        return [o["siparis"], o["satir"], o["brut"], o["kdv"], o["net"], o["iade"], o["komisyon"], o["hizmet_bedeli"], o["kargo"], o["kalan"],
                o["kargo_eksik_siparis"], ham["iptal_satir"], ham["iptal_tutar"]]
    ozet = [[_PARA_AD.get(p, p)] + satir(ozet_satiri(v), v) for p, v in sorted(d["toplam"].items())]
    magaza = [[mg, _PARA_AD.get(p, p)] + satir(ozet_satiri(v), v)
              for (mg, p), v in sorted(d["magaza"].items(), key=lambda x: (x[0][1], -x[1]["brut"]))]
    aylik = [[ay, _PARA_AD.get(p, p), v["satir"], v["brut"], v["iade"], v["komisyon"], v["brut"] - v["iade"]]
             for (ay, p), v in sorted(d["aylik"].items())]
    iadeler = [[r[0], r[1], _PARA_AD.get(r[2], r[2]), r[3], r[4], r[5], r[6]] for r in d["iadeler"]]
    iptal = [[sip, sp["magaza"], _PARA_AD.get(sp["para"], sp["para"]), sp["satir"]] for sip, sp in sorted(d["iptal_siparis"].items())]
    sorun = [[{"mukerrer": "Mükerrer satır", "gecersiz_tarih": "Geçersiz tarih", "belirsiz_tarih": "Belirsiz tarih",
               "belirsiz_sayi": "Belirsiz sayı", "tutar_uyusmaz": "Tutar ≠ adet×fiyat", "para_yok": "Para birimi yok",
               "kdv_orani_yok": "KDV oranı yok", "kdv_belirsiz": "KDV dahil/hariç yok", "siparis_yok": "Sipariş no yok",
               "tutar_yok": "Tutar okunamadı", "negatif_satis": "Negatif satış"}.get(t_, t_), h, a] for t_, h, a in d["sorunlar"]]
    sorun += [["Kargo çelişkisi", r[0], f"{r[1]}: satırlarda farklı kargo ({r[2]}); {r[3]} alındı"] for r in d["kargo_celiski"][:200]]
    mut = [[m["kontrol"], m["beklenen"], m["bulunan"], "Tutuyor" if m["tamam"] else "TUTMUYOR"] for m in d["mutabakat"]]
    kural = [[k.split(" ", 1)[0], k.split(" ", 1)[1]] for k in KURALLAR]
    sayim = d["sayim"]
    bilgi = [["Başlık satırı (Excel)", d["baslik_satiri"]], ["Okunan satır", d["sayfa_bilgi"]["satir"]],
             ["İşlenen kayıt", d["kayit"]], ["Boş satır (atlandı)", sayim.get("bos_satir", 0)],
             ["Toplam satırı (atlandı)", sayim.get("toplam_satiri", 0)], ["Mükerrer satır (bir kez sayıldı)", sayim.get("mukerrer_satir", 0)],
             ["Gizli satır (hesaba katıldı)", sayim.get("gizli_satir", 0)], ["Birleşik hücreden doldurulan", d["sayfa_bilgi"]["birlesik_dolgu"]],
             ["Metin olarak yazılmış sayı içeren satır", sayim.get("metin_sayi", 0)], ["ABD biçimli tarih", sayim.get("abd_tarih", 0)],
             ["Geçersiz/boş tarih", sayim.get("sorun_gecersiz_tarih", 0)], ["Kayıtlı sonucu olmayan formül", d["sayfa_bilgi"]["formul_degersiz"]],
             ["Ondalık ayırıcı (kanıt)", d["bicim"]["ondalik"]], ["Eğik çizgili tarih sırası", d["bicim"]["egik_tarih"]]]
    T = [tablo_yap("Özet (para birimi başına)", ["Para"] + alanlar, ozet),
         tablo_yap("Mağaza bazında", ["Mağaza", "Para"] + alanlar, magaza),
         tablo_yap("Aylık dağılım", ["Ay", "Para", "Satış satırı", "Brüt (KDV dahil)", "İade", "Komisyon", "Brüt − iade"], aylik),
         tablo_yap("İadeler", ["Sipariş", "Mağaza", "Para", "Ay", "İade tutarı", "Kaynak", "Excel satırı"], iadeler),
         tablo_yap("İptal edilen siparişler", ["Sipariş", "Mağaza", "Para", "Satır"], iptal),
         tablo_yap("Veri sorunları", ["Tür", "Hücre", "Açıklama"], sorun),
         tablo_yap("Okuma bilgisi", ["Konu", "Değer"], bilgi),
         tablo_yap("Mutabakat kontrolleri", ["Kontrol", "Beklenen", "Bulunan", "Durum"], mut),
         tablo_yap("Hesap kuralları", ["Kural", "Açıklama"], kural)]
    hizmet_var = any(v.get("hizmet") for v in d["toplam"].values())
    kisa = ["Sipariş", "Brüt (KDV dahil)", "İade", "Komisyon"] + (["Hizmet bedeli"] if hizmet_var else []) + ["Kargo", "Satıcıya kalan"]
    T[0]["rapor_sutunlari"] = ["Para"] + kisa
    T[1]["rapor_sutunlari"] = ["Mağaza", "Para"] + kisa
    T[2]["rapor_sutunlari"] = ["Ay", "Para", "Brüt (KDV dahil)", "İade", "Komisyon", "Brüt − iade"]
    for t in T[3:6]:
        t["rapor_azami"] = 25
    vergi = tablo_yap("KDV ayrımı", ["Para", "Brüt (KDV dahil)", "KDV", "Net (KDV hariç)", "Kargo eksik sipariş", "İptal satır", "İptal tutarı"],
                      [[r[0], r[3], r[4], r[5], r[11], r[12], r[13]] for r in ozet])
    T.insert(1, vergi)
    for t in T:
        t["sutun_turleri"] = sutun_turleri(t)
    return T


@arac("satis_analizi", "Satış/sipariş dökümünü (pazaryeri, e-ticaret; .xlsx/.csv) kuruş doğruluğunda inceler: mağaza bazında brüt, KDV, "
      "net, komisyon, kargo, iade, iptal; aylık dağılım ve aylık grafikler; mükerrer/gizli/boş/toplam satırları ve hücre adresli veri "
      "sorunları; para birimleri ayrı; mutabakat kontrolleri ve hesap kuralları. Satış, sipariş, komisyon, kargo, iade, mağaza, "
      "pazaryeri işlerinde tablo_ozetle/grupla yerine bu araç kullanılır.",
      {"dosya": ("dosya", True, "dosya_N (.xlsx/.xlsm/.csv)"), "sayfa": ("metin", False, "sayfa adı; yoksa satış tablosu olan sayfa"),
       "grafik": ("metin", False, "evet/hayır — aylık ve mağaza grafikleri (varsayılan evet)")}, "analiz", alternatifler=("excel_oku",))
def _satis_analizi(c, dosya, sayfa=None, grafik="evet"):
    from .grafik import grafik_uret
    from .satis import SatisHatasi, analiz
    from .tablo_oku import TabloOkumaHatasi, csv_sayfa, xlsx_sayfalar
    p = c.yol(dosya, {".xlsx", ".xlsm", ".csv", ".txt"})
    try:
        if p.suffix.lower() in (".csv", ".txt"):
            sayfalar = [csv_sayfa(p)]
        else:
            sayfalar = xlsx_sayfalar(str(p), kesin=True, sayfa=sayfa) if sayfa else xlsx_sayfalar(str(p), kesin=True)
    except TabloOkumaHatasi as e:
        raise AracHatasi(str(e))
    d, hatalar = None, []
    for s_ in sayfalar:  # satış tablosu olan ilk sayfa
        try:
            d = analiz(s_, p.name)
            break
        except SatisHatasi as e:
            hatalar.append(f"{s_['ad']}: {e}")
    if d is None:
        raise AracHatasi("Satış tablosu bulunamadı — " + " | ".join(hatalar[:3]))
    c.kaynak(p, "satış verisi", f"sayfa {d['sayfa']}, {d['kayit']} kayıt")
    from .grafik import sayi_tr
    bulgular = []
    for para, v in sorted(d["toplam"].items()):
        from .satis import ozet_satiri
        o = ozet_satiri(v)
        pa = _PARA_AD.get(para, para)
        bulgular.append(f"{pa}: {o['siparis']} sipariş, brüt {sayi_tr(o['brut'])} {pa} (KDV {sayi_tr(o['kdv'])}), iade {sayi_tr(o['iade'])}, "
                        f"komisyon {sayi_tr(o['komisyon'])}" + (f", hizmet bedeli {sayi_tr(o['hizmet_bedeli'])}" if o["hizmet_bedeli"] else "") +
                        f", kargo {sayi_tr(o['kargo'])}; satıcıya kalan {sayi_tr(o['kalan'])} {pa}.")
    if "TRY" in d["toplam"]:
        mg = sorted(((k[0], v) for k, v in d["magaza"].items() if k[1] == "TRY"), key=lambda x: -x[1]["brut"])
        if mg:
            top = d["toplam"]["TRY"]["brut"] or 1
            bulgular.append("TL brüt satışın mağaza payları: " + "; ".join(f"{a} %{sayi_tr(100 * v['brut'] / top, 1)}" for a, v in mg[:6]) + ".")
            en_kom = max(mg, key=lambda x: (x[1]["komisyon"] / x[1]["brut"]) if x[1]["brut"] else 0)
            if en_kom[1]["brut"]:
                bulgular.append(f"Komisyonun brüte oranı en yüksek mağaza: {en_kom[0]} (%{sayi_tr(100 * en_kom[1]['komisyon'] / en_kom[1]['brut'], 1)}).")
    if d["iptal_siparis"]:
        bulgular.append(f"{len(d['iptal_siparis'])} sipariş tamamen iptal; iptal satırlar hiçbir toplama girmedi.")
    sy = d["sayim"]
    veri = [f"{sy[k]} {ad}" for k, ad in (("mukerrer_satir", "mükerrer satır bir kez sayıldı"), ("gizli_satir", "gizli satır hesaba katıldı"),
                                          ("toplam_satiri", "'Toplam' satırı atlandı"), ("sorun_gecersiz_tarih", "satırın tarihi okunamadı"),
                                          ("kargo_eksik_siparis", "siparişte kargo bilgisi yok (tahmin edilmedi)")) if sy.get(k)]
    if veri:
        bulgular.append("Veri: " + "; ".join(veri) + ".")
    bulgular += d["uyarilar"]
    hata = [m for m in d["mutabakat"] if not m["tamam"]]
    bulgular.append(f"Mutabakat: {len(d['mutabakat'])} kontrolün {len(d['mutabakat']) - len(hata)} tanesi tutuyor" +
                    (f"; TUTMAYAN: {', '.join(m['kontrol'] for m in hata[:3])}." if hata else "."))
    if len(d["toplam"]) > 1:
        bulgular.append("Para birimleri ayrı raporlandı; kur verilmediği için TL'ye çevrilmedi.")
    tablolar = _satis_tablolari(d)
    grafikler = []
    if str(grafik).lower() not in ("hayir", "hayır", "false", "0", "no"):
        para = "TRY" if "TRY" in d["toplam"] else sorted(d["toplam"])[0]
        pa = _PARA_AD.get(para, para)
        aylar = sorted({ay for (ay, p_) in d["aylik"] if p_ == para and ay != "Geçersiz tarih"})
        mags = [k[0] for k, v in sorted(d["magaza"].items(), key=lambda x: -x[1]["brut"]) if k[1] == para][:6]
        if aylar:
            seriler = [(m_, [d["aylik_magaza"].get((ay, para, m_), {}).get("brut", Decimal(0)) for ay in aylar]) for m_ in mags]
            g = grafik_uret("cizgi" if len(aylar) > 2 else "cubuk", aylar, seriler, f"Aylık brüt satış — mağaza bazında ({pa}, KDV dahil)",
                            c.klasor / "grafikler", c.yeni_ad("grafik"), birim=pa)
            g["veri_tablosu"] = "Aylık brüt (mağaza)"
            gec = d["aylik"].get(("Geçersiz tarih", para))
            if gec and gec["brut"]:
                g["not"] = (f"Tarihi okunamayan satırların brütü ({sayi_tr(gec['brut'])} {pa}) aylara dağıtılamadığı için grafikte yok; "
                            "'Aylık dağılım' tablosunda 'Geçersiz tarih' satırında.")
            if len(mags) < sum(1 for k in d["magaza"] if k[1] == para):
                g["not"] = (g.get("not", "") + f" Grafikte en büyük {len(mags)} mağaza var.").strip()
            grafikler.append(g)
            tablolar.append(tablo_yap("Aylık brüt (mağaza)", ["Ay"] + mags,
                                      [[ay] + [seriler[j][1][i] for j in range(len(mags))] for i, ay in enumerate(aylar)]))
            ay_v = [d["aylik"].get((ay, para), {}) for ay in aylar]
            g2 = grafik_uret("cizgi" if len(aylar) > 4 else "cubuk", aylar, [("Brüt", [x.get("brut", Decimal(0)) for x in ay_v]), ("İade", [x.get("iade", Decimal(0)) for x in ay_v])],
                             f"Aylık brüt satış ve iade ({pa})", c.klasor / "grafikler", c.yeni_ad("grafik"), birim=pa)
            g2["veri_tablosu"] = "Aylık dağılım"
            if gec and gec["brut"]:
                g2["not"] = g["not"]
            grafikler.append(g2)
        if mags:
            mv = [d["magaza"][(m_, para)] for m_ in mags]
            from .satis import ozet_satiri
            g3 = grafik_uret("cubuk", mags, [("Komisyon", [x["komisyon"] for x in mv]), ("Kargo", [x["kargo"] for x in mv]),
                                             ("İade", [x["iade"] for x in mv])],
                             f"Mağaza bazında kesintiler ({pa})", c.klasor / "grafikler", c.yeni_ad("grafik"), birim=pa)
            g3["veri_tablosu"] = "Mağaza bazında"
            grafikler.append(g3)
        for g in grafikler:
            g.update(tur="grafik", grafik_turu=g["tur"] if g["tur"] != "grafik" else "cubuk")
    return {"tur": "analiz", "alt_tur": "satis", "baslik": f"{p.stem} — satış analizi", "bulgular": bulgular, "tablolar": tablolar,
            "grafikler": grafikler, "kesin": True, "mutabakat_hatasi": len(hata), "kaynak_dosya": str(p),
            "eslesen_sutunlar": d["eslesen_sutunlar"], "sayim": dict(sy)}


# ================================================================ Grafik
def _seri_cikar(veri, kategori=None, degerler=None, ilk=12):
    """Tablo ya da karşılaştırma analizinden (kategoriler, [(ad, değerler)], birim-ipucu)."""
    if isinstance(veri, dict) and veri.get("tur") == "analiz":
        tablolar = veri.get("tablolar") or []
        if not tablolar:
            raise AracHatasi("bu analizde grafik çizilecek tablo yok")
        istenen = [sade(str(x)).replace("_fark", "").replace(" fark", "") for x in (degerler if isinstance(degerler, list) else [degerler])
                   if x] if degerler else []
        secili = next((t for t in tablolar for d in istenen if d and t.get("basliklar") and sade(t["basliklar"][1]).startswith(d)), None)
        veri = secili or tablolar[0]
        if veri["basliklar"][-1] == "Durum" and len(veri["basliklar"]) >= 4:  # karşılaştırma fark tablosu: iki dosya iki seri
            satirlar = [r for r in veri["satirlar"] if r[1] is not None or r[2] is not None][:ilk]
            ad1, ad2 = veri.get("seri_adlari") or ["İlk tablo", "İkinci tablo"]
            return [r[0] for r in satirlar], [(ad1, [r[1] for r in satirlar]), (ad2, [r[2] for r in satirlar])], \
                veri["basliklar"][1].split(" · ")[0]
    t = veri
    if not isinstance(t, dict) or t.get("tur") != "tablo":
        raise AracHatasi("grafik için tablo ya da karşılaştırma gerekli")
    kj = sutun_bul(t, kategori) if kategori else (anahtar_sutunu(t) if anahtar_sutunu(t) is not None else 0)
    if degerler:
        dj = [sutun_bul(t, x) for x in (degerler if isinstance(degerler, list) else [degerler])]
    else:
        d0 = deger_sutunu(t, haric=(kj,))
        if d0 is None:
            raise AracHatasi("tabloda sayısal sütun yok")
        dj = [d0]
    satirlar = [r for r in t["satirlar"] if not _bos(r[kj])]
    if len(satirlar) > ilk:  # en büyük ilk N (zaman serisi değilse)
        if t["sutun_turleri"].get(t["basliklar"][kj]) != "tarih":
            satirlar = sorted(satirlar, key=lambda r: sayiya(r[dj[0]]) or 0, reverse=True)[:ilk]
        else:
            satirlar = satirlar[-ilk:]
    return [str(r[kj]) for r in satirlar], [(t["basliklar"][j], [sayiya(r[j]) for r in satirlar]) for j in dj], t["basliklar"][dj[0]]


@arac("grafik_olustur", "Tablodan ya da karşılaştırmadan grafik çizer (cubuk | cizgi | pasta). Sayılar yalnız veriden alınır.",
      {"veri": ("tablo", True, "tablo ya da karşılaştırma analizi"), "tur": ("metin", False, "cubuk | cizgi | pasta"),
       "kategori": ("metin", False, "kategori sütunu"), "degerler": ("liste", False, "sayısal sütun(lar)"),
       "baslik": ("metin", False, "grafik başlığı"), "ilk": ("sayi", False, "en fazla kaç kategori (varsayılan 12)")}, "grafik")
def _grafik(c, veri, tur="cubuk", kategori=None, degerler=None, baslik=None, ilk=12):
    from .grafik import grafik_uret
    tur = {"bar": "cubuk", "sutun": "cubuk", "line": "cizgi", "pie": "pasta"}.get(str(tur or "cubuk").lower(), str(tur or "cubuk").lower())
    kat, seriler, olcu = _seri_cikar(veri, kategori, degerler, int(ilk or 12))
    if tur == "pasta" and (len(seriler) > 1 or any((v or 0) < 0 for v in seriler[0][1])):
        tur = "cubuk"  # pasta çok seri / negatif değer gösteremez
    if not kat:
        raise AracHatasi("grafikte gösterilecek kategori yok")
    baslik = baslik or (veri.get("baslik") if veri.get("tur") == "analiz" else f"{veri.get('ad')} — {olcu}")
    g = grafik_uret(tur, kat, seriler, str(baslik)[:90], c.klasor / "grafikler", c.yeni_ad("grafik"))
    g["tur_adi"] = "grafik"
    return dict(g, tur="grafik", grafik_turu=tur)


# ================================================================ Kontrol araçları
@arac("tablo_kontrol", "Excel/CSV veri kalitesi: boş hücre, tekrarlanan kayıt, metin olarak sayı, hatalı tarih, aykırı değer, dış bağlantı.",
      {"dosya": ("dosya", True, "dosya_N")}, "analiz")
def _tablo_kontrol(c, dosya):
    from .ekran import excel_kontrol
    p = c.yol(dosya, {".xlsx", ".xlsm", ".csv"})
    r = excel_kontrol(p)
    c.kaynak(p, "denetlenen tablo")
    return {"tur": "analiz", "alt_tur": "tablo_kontrol", "baslik": f"{p.name} — veri kalitesi", "bulgular": [r["ozet"]] +
            [f"{b['baslik']}: {b['aciklama']}" for b in r["bulgular"][:12]],
            "tablolar": [tablo_yap("Bulgular", ["Seviye", "Bulgu", "Açıklama", "Yer"],
                                   [[b["seviye"], b["baslik"], b["aciklama"], b.get("kaynak") or ""] for b in r["bulgular"]])]}


@arac("yayin_kontrol", "Yayın Kontrol Kulesi: dosya(lar)ı Uygun / Kontrol gerekiyor / Kritik sorun / Kaynak eksik / Onay bekliyor olarak denetler.",
      {"dosyalar": ("dosyalar", True, "dosya_N ya da liste")}, "analiz")
def _yayin(c, dosyalar):
    from .kule import Kule
    liste = dosyalar if isinstance(dosyalar, list) else [dosyalar]
    yollar = [str(c.yol(d)) for d in liste][:150]
    sonuc = Kule(c.y).toplu(yollar, durdu=c.durdu)
    for y in yollar:
        c.kaynak(y, "denetlenen dosya")
    say = Kule.ozet(sonuc)
    return {"tur": "analiz", "alt_tur": "yayin_kontrol", "baslik": "Yayın / teslim kontrolü",
            "bulgular": [", ".join(f"{n} {d.lower()}" for d, n in say.items())] +
                        [f"{r['ad']}: {r['durum']} — " + next((f"{x['baslik']}: {x['aciklama'][:140]}" for x in r["bulgular"] if x["seviye"] != "onay"), "onay kaydı yok")
                         for r in sonuc if r["durum"] != "Uygun"][:15],
            "tablolar": [tablo_yap("Dosyalar", ["Dosya", "Durum", "En önemli bulgu"],
                                   [[r["ad"], r["durum"], next((f"{x['baslik']}: {x['aciklama'][:150]}" for x in r["bulgular"] if x["seviye"] != "onay"), "—")]
                                    for r in sonuc])]}


@arac("gorsel_bilgi", "Görselin teknik özellikleri: piksel, DPI, renk modu, oran (görsel içeriğini yorumlamaz).",
      {"dosya": ("dosya", True, "dosya_N")}, "analiz")
def _gorsel_bilgi(c, dosya):
    from .belge_oku import gorsel_bilgi
    p = c.yol(dosya, {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".bmp", ".webp", ".psd"})
    b = gorsel_bilgi(str(p))
    c.kaynak(p, "görsel")
    return {"tur": "analiz", "alt_tur": "gorsel_bilgi", "baslik": p.name, "bulgular": [f"{k}: {v}" for k, v in b.items() if v not in (None, "")][:12]}


# ================================================================ ARYA hafızası
@arac("proje_bilgisi", "Proje Beyni: projenin klasörleri (kesin/öneri), son değişen dosyaları, açık görevleri, kararları ve SON GELİŞTİRME "
      "RAPORUNUN değişen/kapanan/bekleyen maddeleri (rapor ayrıca okunmadan). Yazılım projelerinin durum/sonraki adım işleri için yeterlidir.",
      {"proje": ("metin", True, "proje adı")}, "analiz")
def _proje(c, proje):
    pb = c.y.proje_beyni
    h = pb.bul(str(proje))
    if not h:
        raise AracHatasi(f"'{proje}' adlı proje kayıtlarda yok")
    hz = pb.harita(h, dosya_azami=300, durdu=c.durdu)
    c.izin_ver([d["yol"] for d in hz["dosyalar"]])
    g = hz.get("gelistirme") or {}
    bulgular = [f"Proje: {hz['ad']} ({'kesin eşleşme' if h.get('guven') == 'kesin' else 'olası eşleşme'}); {hz['dosya_sayisi']} dosya, "
                f"{len(hz['acik_gorevler'])} açık görev, {len(hz['kararlar'])} karar."]
    if g.get("rapor"):
        bulgular.append(f"Son geliştirme raporu: {g['rapor']['ad']} ({g['rapor']['tarih']}).")
        bulgular += [f"Değişen: {x}" for x in g.get("degisen", [])[:5]] + [f"Kapanan: {x}" for x in g.get("kapanan", [])[:5]] + \
                    [f"Bekleyen: {x}" for x in g.get("bekleyen", [])[:8]]
        c.kaynak(g["rapor"]["yol"], "geliştirme raporu", g["rapor"]["tarih"])
    tablolar = [tablo_yap("Açık görevler", ["Görev", "Son tarih", "Öncelik"], [[x["baslik"], str(x.get("son_tarih") or "")[:10], x.get("oncelik")]
                                                                           for x in hz["acik_gorevler"]]),
                tablo_yap("Son değişen dosyalar", ["Dosya", "Tarih", "Bağ", "Yol"],
                          [[d["ad"], dt.datetime.fromtimestamp(d["mtime"]).strftime("%d.%m.%Y") if d.get("mtime") else "", d.get("guven"), d["yol"]]
                           for d in hz["son_degisen"][:20]])]
    if g.get("bekleyen") or g.get("kapanan"):
        tablolar.append(tablo_yap("Geliştirme raporu maddeleri", ["Durum", "Madde (rapordan aynen)"],
                                  [["Bekleyen", x] for x in g.get("bekleyen", [])] + [["Kapanan", x] for x in g.get("kapanan", [])] +
                                  [["Değişen", x] for x in g.get("degisen", [])]))
    for k in hz["klasorler"]:
        c.kaynak(k["yol"], "proje klasörü", k["guven"])
    return {"tur": "analiz", "alt_tur": "proje", "baslik": f"{hz['ad']} — proje durumu", "bulgular": bulgular, "tablolar": tablolar,
            "dosyalar": [d["yol"] for d in hz["dosyalar"][:200]], "kararlar": hz["kararlar"][:20]}


@arac("karar_defteri", "Karar Defteri'ndeki kayıtlı kararlar (isteğe bağlı proje adıyla).",
      {"proje": ("metin", False, "proje adı")}, "tablo")
def _karar(c, proje=None):
    pid = None
    if proje:
        h = c.y.proje_beyni.bul(str(proje))
        pid = h["id"] if h and h["tur"] == "proje" else None
    k = c.y.isler.kayitlar(kategori="karar", proje_id=pid, sinir=100)
    return tablo_yap("Karar Defteri", ["Karar", "Tarih"], [[x["icerik"], (x.get("olusturma") or "")[:10]] for x in k])


@arac("teknik_kaynak_bul", "Bilgi Kütüphanesi'nde ürünün teknik belgelerini onay durumuyla bulur.",
      {"urun": ("metin", True, "ürün adı")}, "tablo")
def _teknik(c, urun):
    s = sade(str(urun)).split()
    satirlar, yollar = [], []
    for r in c.y.v.sorgu("SELECT ad, yol, onay_durumu, surum FROM kutuphane WHERE silindi=0"):
        if s and s[0] in sade((r["ad"] or "") + " " + (r["yol"] or "")):
            satirlar.append([r["ad"], "Onaylı" if r.get("onay_durumu") == "kullanici_onayli" else "Onay bekliyor", r.get("surum") or "", r["yol"]])
            yollar.append(r["yol"])
    c.izin_ver(yollar)
    return tablo_yap(f"{urun} — teknik kaynaklar", ["Belge", "Onay", "Sürüm", "Yol"], satirlar)


@arac("sablon_gorevi", "ARYA 6'nın hazır iş akışlarından birini çalıştırır: proje_raporu, fuar_kontrol, icerik_takvimi, belge_kontrol, "
      "katalog_hazirlik, karsilastirma, toplanti_kararlari, claude_prompt. Çıktı dosyalarını döndürür.",
      {"sablon": ("metin", True, "şablon adı"), "talimat": ("metin", True, "şablona verilecek cümle")}, "dosyalar", yan_etki="yazar_rapor")
def _sablon(c, sablon, talimat):
    from . import gorev_yonetmeni as gm
    if sablon not in gm.ADIMLAR or sablon == "ajan":
        raise AracHatasi(f"'{sablon}' adlı şablon yok")
    kart = {"id": 0, "ad": gm.is_adi(sablon, talimat), "sablon": sablon, "talimat": talimat, "durum": "calisiyor",
            "adimlar": [{"ad": a, "durum": "bekliyor"} for a, _ in gm.ADIMLAR[sablon]], "kaynaklar": [], "ciktilar": [], "bulgular": [],
            "islemler": [], "veri": {}, "klasor": str(c.klasor / f"sablon_{sablon}")}
    Path(kart["klasor"]).mkdir(parents=True, exist_ok=True)

    class _YM:
        _dur = {}

        def __init__(s):
            s.y = c.y

        def _ilerleme_yaz(s, k, o):
            pass
    b = gm.Baglam(_YM(), kart)
    for ad, fn in gm.ADIMLAR[sablon]:
        if c.durdu():
            raise AracHatasi("durduruldu")
        fn(b)
    c.kaynaklar += [k for k in kart["kaynaklar"] if k.get("yol")]
    c.bulgular += kart["bulgular"]
    c.ciktilar += [x for x in kart["ciktilar"] if x.get("dogrulandi")]
    return [x["yol"] for x in kart["ciktilar"] if x.get("dogrulandi")]


# ================================================================ Yazıcılar
def _blok_tablo(t, azami=300):
    """Rapor (docx/pdf/html) tablosu. t["rapor_sutunlari"] verilmişse yalnız o sütunlar, t["rapor_azami"] verilmişse o kadar satır
    gösterilir (6.2: 14 sütunluk tablolar dikey sayfada sayıları bölüyordu; yüzlerce satırlık listeler raporu 30 sayfaya çıkarıyordu).
    Excel çıktısı her zaman tablonun tamamını içerir."""
    if t.get("rapor_sutunlari"):
        js = [t["basliklar"].index(b) for b in t["rapor_sutunlari"] if b in t["basliklar"]]
        t = dict(t, basliklar=[t["basliklar"][j] for j in js], satirlar=[[r[j] for j in js] for r in t["satirlar"]])
    azami = t.get("rapor_azami") or azami
    satirlar = t["satirlar"][:azami]
    from .grafik import sayi_tr
    yuzde = {j for j, b in enumerate(t["basliklar"]) if "%" in str(b)}
    bicimli = [[(sayi_tr(v, 1) if j in yuzde else sayi_tr(v, 2 if isinstance(v, Decimal) else None))
                 if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) else v
                for j, v in enumerate(r)] for r in satirlar]
    dj = next((i for i, b in enumerate(t["basliklar"]) if b in ("Durum", "Seviye")), None)
    bl = [{"t": "tablo", "basliklar": t["basliklar"], "satirlar": bicimli, "durum_sutunu": dj, "bos": "Kayıt yok."}]
    if len(t["satirlar"]) > azami:
        bl.append({"t": "not", "tur": "bilgi", "metin": f"{len(t['satirlar'])} satırın ilk {azami} tanesi gösteriliyor; tamamı Excel dosyasında "
                                                         f"('{t['ad'][:31]}' sayfası)."})
    return bl


def _excel_sayfasi(t):
    durum = next((i for i, b in enumerate(t["basliklar"]) if b in ("Durum", "Seviye")), None)
    return {"ad": re.sub(r"[\[\]:*?/\\]", "", t["ad"])[:31] or "Tablo", "basliklar": t["basliklar"], "satirlar": t["satirlar"][:50000],
            "durum_sutunu": durum}


@arac("rapor_yaz", "Profesyonel rapor yazar: kapak, özet, bulgular, tablolar, grafikler, kaynaklar ve yöntem notu. "
      "Biçimler: docx, pdf, html, xlsx, md. İçerik önceki adımların çıktılarıdır ($ad).",
      {"baslik": ("metin", True, "rapor başlığı"), "icerik": ("liste", True, "analiz/tablo/grafik/belge çıktıları"),
       "bicimler": ("liste", False, "docx, pdf, html, xlsx, md (varsayılan docx+pdf+html)"), "alt_baslik": ("metin", False, "alt başlık"),
       "giris": ("metin", False, "kısa giriş cümlesi")}, "dosyalar", yan_etki="yazar_rapor", alternatifler=("excel_yaz",))
def _rapor(c, baslik, icerik, bicimler=None, alt_baslik=None, giris=None, yz_notu=None):
    from .belge_yaz import belge_seti, guvenli_ad
    icerik = [x for x in (icerik if isinstance(icerik, list) else [icerik]) if x]
    bicimler = [str(x).lower().strip(".") for x in (bicimler or ["docx", "pdf", "html"])]
    tum_bulgu = []
    for x in icerik:
        if isinstance(x, dict) and x.get("tur") == "analiz":
            tum_bulgu += x.get("bulgular") or []
    bl = [{"t": "kapak", "baslik": str(baslik)[:120], "alt": alt_baslik, "tarih": dt.datetime.now().strftime("%d.%m.%Y %H:%M"),
           "hazirlayan": "ARYA (taslak — gözden geçir)"}]
    if giris:
        bl.append({"t": "p", "metin": str(giris)[:1500]})
    if tum_bulgu:
        bl += [{"t": "h1", "metin": "Özet"}, {"t": "madde", "ogeler": tum_bulgu[:14]}]
    excel = []
    tek_analiz = sum(1 for x in icerik if isinstance(x, dict) and x.get("tur") == "analiz") == 1
    for i, x in enumerate(icerik, 1):
        if not isinstance(x, dict):
            if isinstance(x, str) and x.strip():
                bl.append({"t": "p", "metin": x[:3000]})
            continue
        tur = x.get("tur")
        if tur == "analiz":
            bl.append({"t": "h1", "metin": x.get("baslik") or f"Bölüm {i}"})
            if x.get("bulgular") and not (tek_analiz and len(x["bulgular"]) <= 14):  # tek analizde bulgular zaten Özet'te
                bl.append({"t": "madde", "ogeler": x["bulgular"][:20]})
            tl = x.get("tablolar") or []
            on = 3 if x.get("alt_tur") == "satis" else len(tl)  # satış raporunda grafikler özet ve mağaza tablosundan hemen sonra
            for t in tl[:on]:
                bl += [{"t": "h3", "metin": t["ad"]}] + _blok_tablo(t)
                excel.append(_excel_sayfasi(t))
            for g in x.get("grafikler") or []:
                bl += [{"t": "h2", "metin": g["baslik"]}, {"t": "gorsel", "yol": g["png"], "svg": g.get("svg"),
                                                          "aciklama": f"Şekil: {g['baslik']} — değerler '{g.get('veri_tablosu') or 'kaynak'}' "
                                                                      f"tablosundan; {g.get('png_yontemi')}" + (f". {g['not']}" if g.get("not") else "")}]
            for t in tl[on:]:
                bl += [{"t": "h3", "metin": t["ad"]}] + _blok_tablo(t)
                excel.append(_excel_sayfasi(t))
        elif tur == "tablo":
            bl += [{"t": "h1", "metin": x["ad"]}] + _blok_tablo(x)
            excel.append(_excel_sayfasi(x))
        elif tur == "grafik":
            bl += [{"t": "h2", "metin": x["baslik"]}, {"t": "gorsel", "yol": x["png"], "svg": x.get("svg"),
                                                     "aciklama": f"Şekil: {x['baslik']} — değerler kaynak tablodan; {x.get('png_yontemi')}"}]
            excel.append({"ad": guvenli_ad("Grafik verisi " + x["baslik"], 31), "basliklar": ["Kategori"] + [s[0] for s in x["seriler"]],
                          "satirlar": [[k] + [s[1][j] for s in x["seriler"]] for j, k in enumerate(x["kategoriler"])]})
        elif tur == "belge":
            bl += [{"t": "h1", "metin": x["ad"]}, {"t": "madde", "ogeler": [m for _, m in x["parcalar"][:12]]}]
        elif tur == "slaytlar":
            bl.append({"t": "h1", "metin": f"{x['ad']} — {len(x['slaytlar'])} slayt"})
    if not any(b["t"] in ("tablo", "gorsel", "madde") for b in bl):
        raise AracHatasi("raporda gösterilecek içerik yok (analiz, tablo ya da grafik verilmedi)")
    if yz_notu:
        bl += [{"t": "h1", "metin": "Yöntem"}, {"t": "not", "tur": "bilgi", "metin": yz_notu}]
    bl += [{"t": "h1", "metin": "Kaynaklar"},
           {"t": "kaynaklar", "ogeler": [{"ad": k["ad"], "yol": k["yol"], "aciklama": " · ".join(x for x in (k.get("tur"), k.get("aciklama")) if x)}
                                         for k in c.kaynaklar[:100]]}]
    ad = guvenli_ad(re.sub(r"(?i)\.(docx|pdf|html|xlsx|md)$", "", str(baslik).strip()), 60)
    n_ = 2
    kok_ad = ad
    while any((c.klasor / f"{ad}.{u}").exists() for u in ("docx", "html", "pdf", "xlsx")):  # 6.2 (B18): önceki raporun üzerine yazma
        ad = f"{kok_ad} ({n_})"
        n_ += 1
    adlar = set()
    for s in excel:  # sayfa adları benzersiz
        a = s["ad"]
        n = 2
        while a in adlar:
            a = f"{s['ad'][:28]} {n}"
            n += 1
        s["ad"] = a
        adlar.add(a)
    sonuc = belge_seti(c.klasor, ad, bl, excel=excel if ("xlsx" in bicimler and excel) else None,
                       pdf="pdf" in bicimler, baslik=str(baslik)[:80], md="md" in bicimler)
    istenen = {"docx": "docx", "word": "docx", "pdf": "pdf", "html": "html", "xlsx": "xlsx", "excel": "xlsx", "md": "md"}
    isteniyor = {istenen.get(b, b) for b in bicimler} | {"html"}
    sonuc = [r for r in sonuc if r["tur"] in isteniyor or not r.get("dogrulandi")]
    c.ciktilar += sonuc
    return [r["yol"] for r in sonuc if r.get("dogrulandi")]


@arac("excel_yaz", "Tabloları biçimli bir Excel dosyasına yazar (her tablo ayrı sayfa).",
      {"ad": ("metin", True, "dosya adı"), "tablolar": ("liste", True, "tablo ya da analiz çıktıları")}, "dosyalar", yan_etki="yazar_rapor")
def _excel_yaz(c, ad, tablolar):
    from .belge_yaz import dogrula, guvenli_ad, xlsx_yaz
    sayfalar = []
    for x in (tablolar if isinstance(tablolar, list) else [tablolar]):
        if isinstance(x, dict) and x.get("tur") == "tablo":
            sayfalar.append(_excel_sayfasi(x))
        elif isinstance(x, dict) and x.get("tur") == "analiz":
            sayfalar += [_excel_sayfasi(t) for t in x.get("tablolar") or []]
        elif isinstance(x, dict) and x.get("tur") == "grafik":  # grafiğin verisi (kategori + seriler) tablo olarak
            sayfalar.append({"ad": re.sub(r"[\[\]:*?/\\]", "", "Grafik " + str(x.get("baslik") or ""))[:31],
                             "basliklar": ["Kategori"] + [s_[0] for s_ in x["seriler"]],
                             "satirlar": [[k] + [s_[1][j] for s_ in x["seriler"]] for j, k in enumerate(x["kategoriler"])]})
    if not sayfalar:
        raise AracHatasi("Excel'e yazılacak tablo yok")
    adlar = set()
    for s_ in sayfalar:  # sayfa adları benzersiz
        a_, n_ = s_["ad"], 2
        while a_ in adlar:
            a_ = f"{s_['ad'][:28]} {n_}"
            n_ += 1
        s_["ad"] = a_
        adlar.add(a_)
    yol = c.klasor / f"{guvenli_ad(re.sub(r'(?i)\.(xlsx|xls|csv)$', '', str(ad).strip()), 60)}.xlsx"
    n_ = 2
    while yol.exists():  # 6.2 (B18): önceki Excel'in üzerine yazma
        yol = yol.with_name(f"{yol.stem.rsplit(' (', 1)[0]} ({n_}).xlsx")
        n_ += 1
    xlsx_yaz(yol, sayfalar, baslik=str(ad))
    dogrula(yol)
    c.ciktilar.append({"tur": "xlsx", "yol": str(yol), "dogrulandi": True})
    return [str(yol)]


@arac("dosya_dogrula", "Üretilen dosya(lar)ı yeniden açıp doğrular (Word/Excel/PDF/HTML). rapor_yaz/excel_yaz çıktısı doğrudan verilebilir.",
      {"dosya": ("dosyalar", True, "çıktı dosyası ya da dosya listesi")}, "nesne")
def _dogrula(c, dosya):
    from .belge_yaz import dogrula
    liste = dosya if isinstance(dosya, list) else [dosya]
    sonuc = {}
    for d in liste[:30]:
        p = c.yol(d)
        sonuc[p.name] = dogrula(p)
    if not sonuc:
        raise AracHatasi("doğrulanacak dosya yok")
    return {"tur": "nesne", "dogrulanan": sonuc}
