"""ARYA 6.1 — Yapay zekâ ajanı: serbest görev planlama ve yürütme.

İşleyiş (Görev Yönetmeni kartı içinde, her adım kalıcı kaydedilir):
 1. ANLA      : isteğin amacı, istenen çıktılar (Word/Excel/PDF/grafik…) ve dosyalar çözülür
                (açık pencereler, adı geçen dosyalar, son incelenen dosya, proje). Çözülemeyen dosya uydurulmaz.
 2. PLANLA    : araç kataloğu + ANONİMLEŞTİRİLMİŞ istek + dosya YAPISI (sayfa/sütun adı, satır sayısı; değer YOK) güçlü
                modele verilir; model yapılandırılmış JSON iş planı döndürür. Sıra: Groq → NVIDIA → Gemini → OpenRouter →
                yerel model → kural tabanlı planlayıcı. Plan doğrulanır (araç var mı, girdiler tam mı, dosya türü uygun mu,
                referanslar çözülüyor mu); hatalıysa modele hata listesiyle BİR kez düzelttirilir, olmazsa sıradaki planlayıcı.
 3. YÜRÜT     : her plan adımı ortak araç arabirimiyle çalıştırılır; ara sonuçlar karta yazılır. Araç hata verirse önce
                alternatif araç, sonra (bulut açıksa) kalan adımlar için bir kez yeniden planlama; olmazsa bağımlı adımlar atlanır
                ve bu raporda açıkça yazılır.
 4. DOĞRULA   : üretilen her dosya yeniden açılır; doğrulanamayan dosya "üretildi" sayılmaz.

Gizlilik: buluta gönderilen tek şey anonimleştirilmiş istek cümlesi, araç kataloğu ve dosya yapısıdır. Dosya içeriği,
hücre değerleri, belge metni, proje/şirket/kişi adları, e-posta/telefon gönderilmez. Bulut modu "kapalı"ysa plan yerelde yapılır.
Model tarafından üretilen metin hiçbir zaman komut olarak çalıştırılmaz; yalnız katalogdaki Python araçları çağrılır."""

import datetime as dt
import json
import logging
import re
import time
from pathlib import Path

from .araclar import ARACLAR, AracBaglami, AracHatasi, katalog
from .turkce import sade

log = logging.getLogger("arya.ajan")
AZAMI_ADIM = 16
DOSYA_UZ = {".xlsx": "excel", ".xlsm": "excel", ".csv": "csv", ".docx": "word", ".pdf": "pdf", ".pptx": "sunum",
            ".md": "metin", ".txt": "metin", ".png": "gorsel", ".jpg": "gorsel", ".jpeg": "gorsel", ".tif": "gorsel",
            ".tiff": "gorsel", ".webp": "gorsel", ".psd": "gorsel", ".mp4": "video", ".mov": "video"}
OKUYUCU = {"excel": "excel_oku", "csv": "csv_oku", "word": "word_oku", "pdf": "pdf_oku", "sunum": "pptx_oku", "metin": "metin_oku"}


# ================================================================ 1) Anla
def istenen_ciktilar(talimat):
    s = " " + sade(talimat) + " "
    c = set()
    if re.search(r"\bword\w*|\bdocx|\brapor\w*|\bbelge\w*|\bdokuman\w*|\bmetn\w*|\bmetin\w*", s):
        c.add("docx")
    if re.search(r"\bexcel\w*|\bxlsx|\btablo\w* (yap|olustur|hazirla|cikar)|\btabloya|\bliste\w* olarak excel|\bexcele", s):
        c.add("xlsx")
    if re.search(r"\bpdf\w*", s) and re.search(r"(olustur|hazirla|cikar|yap|uret|donustur|kaydet)", s):
        c.add("pdf")
    if re.search(r"\bgrafik\w*|\bchart|\bdiyagram|\bgorsellestir", s):
        c.add("grafik")
    if re.search(r"\bhtml|\bweb sayfa", s):
        c.add("html")
    if not c & {"docx", "xlsx", "pdf", "html"}:
        c.add("docx")
    return sorted(c)


def _sayi_kelime(s):
    m = re.search(r"\b(iki|uc|dort|bes|2|3|4|5)\b", s)
    return {"iki": 2, "uc": 3, "dort": 4, "bes": 5}.get(m.group(1), int(m.group(1)) if m and m.group(1).isdigit() else 1) if m else 1


def dosyalari_coz(y, talimat):
    """[(yol, nereden)] — sıra: metindeki tam yol / dosya adı → açık pencereler → son incelenen dosya → Evrak Masası."""
    from .ekran import HASSAS_AD
    s = sade(talimat)
    bulunan = []

    def ekle(yol, nereden):
        if yol and Path(yol).exists() and Path(yol).is_file() and not HASSAS_AD.search(str(yol)) and \
                all(str(Path(yol)) != str(Path(b[0])) for b in bulunan):
            bulunan.append((str(Path(yol)), nereden))
    for m in re.findall(r"[A-Za-z]:\\[^\"'<>|?*\n]+?\.(?:xlsx|xlsm|csv|docx|pdf|pptx|md|txt|png|jpe?g)", talimat, re.I):
        ekle(m, "istekteki yol")
    for ad in re.findall(r"[\w\-. ()ğüşıöçĞÜŞİÖÇ]+?\.(?:xlsx|xlsm|csv|docx|pdf|pptx|md|txt)", talimat, re.I):
        try:
            for r in y.dizin.ara(ad.strip(), sinir=5, icerik_ile=False):
                if sade(r["ad"]) == sade(Path(ad.strip()).name):
                    ekle(r["yol"], "istekte adı geçen dosya")
                    break
        except Exception:
            pass
    tur_ist = []
    for anahtar, uzlar in (("excel|tablo|xlsx|satis verisi|veri", {".xlsx", ".xlsm", ".csv"}), ("sunum|powerpoint|pptx|slayt", {".pptx"}),
                           ("word|docx|belge|tutanak|toplanti not|metin", {".docx", ".pdf", ".md", ".txt"}), ("pdf", {".pdf"}),
                           ("gorsel|resim|fotograf|afis|panel", {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".psd"})):
        if re.search(rf"\b({anahtar})", s):
            tur_ist.append(uzlar)
    istenen_adet = _sayi_kelime(s) if re.search(r"\b(iki|uc|dort|2|3|4)\b.{0,25}(dosya|excel|tablo|belge|sunum|surum|pdf|word)", s) else 1
    # 6.2 (B20): açık pencereye ancak istek bir belgeyi gösteriyorsa bakılır ("bu hafta için rapor" bir dosyayı göstermez)
    belge_gosterir = re.search(r"\b(bu|su|acik|ekrandaki|bunlar\w*|bunu|sunu|bunun|sunun|iki|surum)\b"
                               r"(?!\s+(hafta|ay|yil|sene|gun|sabah|aksam|gece|an|donem|ceyrek|saat|dakika|sefer|kez)\w*\b)"
                               r".{0,30}\b(excel|tablo|dosya|belge|sunum|pdf|word|veri|liste|not|tutanak|surum|csv|rapor|slayt|"
                               r"gorsel|resim|afis|panel|katalog|tds|foy)\w*|\b(bunu|sunu|bunlari|sunlari|ekrandaki|acik olan)\b", s)
    if belge_gosterir and len(bulunan) < istenen_adet:
        try:
            from .ekran import acik_belgeler
            for a in acik_belgeler(y):
                if not a.get("yol") and hasattr(y, "_ada_gore_yol"):
                    try:
                        a["yol"] = y._ada_gore_yol(a["ad"])
                    except Exception:
                        pass
                if a.get("yol") and (not tur_ist or any(Path(a["yol"]).suffix.lower() in u for u in tur_ist)):
                    ekle(a["yol"], f"açık pencere ({a.get('uygulama')})")
        except Exception:
            log.debug("açık belgeler okunamadı", exc_info=True)
        if len(bulunan) < istenen_adet and re.search(r"\b(iki|surum)\b", s) and bulunan:
            try:  # "iki sürüm": aynı ailenin önceki sürümü
                from .yonetici6 import onceki_surum
                eski = onceki_surum(bulunan[0][0])
                if eski:
                    ekle(eski, "aynı klasördeki önceki sürüm")
            except Exception:
                pass
        d = (getattr(y, "isler", None) and y.isler.baglam.get("dosya")) or None
        if d and len(bulunan) < istenen_adet and (not tur_ist or any(Path(d).suffix.lower() in u for u in tur_ist)):
            ekle(d, "son incelenen dosya")
    if len(bulunan) >= 2:  # sürüm/yıl karşılaştırmalarında dosya_1 = eski, dosya_2 = yeni olsun
        def anahtar(b):
            yil = re.findall(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", Path(b[0]).stem)
            surum = re.findall(r"(?i)(?:v|sürüm|surum|rev)[ _-]?(\d+)", Path(b[0]).stem)
            try:
                mt = Path(b[0]).stat().st_mtime
            except OSError:
                mt = 0
            return (int(yil[-1]) if yil else 0, int(surum[-1]) if surum else 0, mt)
        ilkler = sorted(bulunan[:max(2, istenen_adet)], key=anahtar)
        bulunan = ilkler + bulunan[len(ilkler):]
    return bulunan[:8], istenen_adet


def proje_coz(y, talimat):
    if not re.search(r"(?i)proje|katalog|fuar|ajanda|rehber|atlas|arya|film", talimat):
        return None
    # Proje Beyni puanı sorgunun ayırt edici sözcük sayısına bölünür: uzun bir talimatta proje adı kaybolur.
    # Önce "X projesi/projesinin…" ve "X için" kalıplarındaki kısa ifade denenir, sonra tüm cümle. (6.1 gerçek test bulgusu)
    adaylar = []
    for m in re.finditer(r"((?:[\wçğıöşüÇĞİÖŞÜ'.-]+\s+){0,3}[\wçğıöşüÇĞİÖŞÜ'.-]+)\s+proje\w*", talimat, re.I):
        adaylar.append(m.group(1))
    for m in re.finditer(r"((?:[\wçğıöşüÇĞİÖŞÜ'.-]+\s+){0,3}[\wçğıöşüÇĞİÖŞÜ'.-]+)\s+için\b", talimat, re.I):
        adaylar.append(re.sub(r"(?i)\bproje\w*\b", "", m.group(1)).strip())
    adaylar.append(talimat)
    for ifade in adaylar:
        ifade = re.sub(r"(?i)^(bu|şu|su|benim|bizim)\s+", "", ifade.strip())
        if len(ifade) < 3:
            continue
        try:
            h = y.proje_beyni.bul(ifade)
        except Exception:
            h = None
        if h:
            return {k: v for k, v in h.items() if k != "kayit"}
    return None


# ================================================================ Gizlilik: planlayıcıya giden metnin anonimleştirilmesi
_ADLAR = ["ahmet", "mehmet", "mustafa", "ali", "hüseyin", "huseyin", "hasan", "ibrahim", "ismail", "osman", "yusuf", "murat", "ömer",
          "omer", "ramazan", "halil", "süleyman", "suleyman", "abdullah", "mahmut", "recep", "salih", "fatih", "kadir", "emre", "hakan",
          "adem", "kemal", "yaşar", "yasar", "orhan", "bayram", "serkan", "burak", "cem", "can", "volkan", "tolga", "onur",
          "erkan", "selim", "kerem", "barış", "baris", "deniz", "emine", "fatma", "ayşe", "ayse", "hatice", "zeynep", "elif", "meryem",
          "şerife", "zehra", "sultan", "hanife", "merve", "özlem", "ozlem", "esra", "yasemin", "ebru", "gül", "derya", "sibel", "seda",
          "aslı", "asli", "büşra", "busra", "gizem", "tuğba", "tugba", "pınar", "pinar", "aylin", "selin", "ceren", "ece", "irem", "melis",
          "turan", "erdem", "sinan", "levent", "tuncay", "gökhan", "gokhan", "oğuz", "oguz", "berk", "kaan", "arda", "efe", "umut"]
_GENEL_SOZ = re.compile(r"(?i)^(excel|word|pdf|powerpoint|pptx|xlsx|docx|csv|html|grafik|rapor|tablo|sunum|dosya|belge|ocak|şubat|subat|"
                        r"mart|nisan|mayıs|mayis|haziran|temmuz|ağustos|agustos|eylül|eylul|ekim|kasım|kasim|aralık|aralik|pazartesi|"
                        r"salı|sali|çarşamba|carsamba|perşembe|persembe|cuma|cumartesi|pazar|türkçe|turkce|ingilizce|türkiye|turkiye|"
                        r"arya|bey|hanım|hanim|bu|şu|su|ve|ile|için|icin|bey'?\w*|hanım'?\w*|kdv|tl|eur|usd|toplam|özet|ozet|"
                        r"yönetici|yonetici|satış|satis|komisyon|kargo|iade|mağaza|magaza|ürün|urun|bölge|bolge|ay|yıl|yil|"
                        r"teknik|katalog|fuar|web|sosyal|medya|proje|görev|gorev|toplantı|toplanti|karar|liste|word'?e?|excel'?e?)$")
_KISALTMA = {"PDF", "XLSX", "DOCX", "PPTX", "CSV", "HTML", "KDV", "TL", "EUR", "USD", "TDS", "EN", "ISO", "TR", "ARYA", "SKU", "OK",
             "PNG", "JPG", "AI", "API", "URL", "WEB"}
_ILLER = set("""adana adıyaman afyonkarahisar afyon ağrı amasya ankara antalya artvin aydın balıkesir bilecik bingöl bitlis bolu burdur bursa çanakkale çankırı çorum denizli diyarbakır edirne elazığ erzincan erzurum eskişehir gaziantep giresun gümüşhane hakkari hatay ısparta isparta mersin istanbul izmir kars kastamonu kayseri kırklareli kırşehir kocaeli konya kütahya malatya manisa kahramanmaraş mardin muğla muş nevşehir niğde ordu rize sakarya samsun siirt sinop sivas tekirdağ tokat trabzon tunceli şanlıurfa urfa uşak van yozgat zonguldak aksaray bayburt karaman kırıkkale batman şırnak bartın ardahan ığdır yalova karabük kilis osmaniye düzce""".split()) | {"i̇stanbul", "i̇zmir", "türkiye", "avrupa", "yunanistan", "almanya"}  # il adı kişisel veri değil


class Maskeleyici:
    """Kimlik, ad ve iletişim bilgisini yer tutucuyla değiştirir; eşleme yalnız bilgisayarda kalır."""

    def __init__(self, adlar=()):
        from .bulut_yz import _KURUMSAL
        terimler = [a for a in adlar if a and len(a.strip()) >= 4] + [k for k in _KURUMSAL if k not in
                                                                         ("müşteri", "musteri", "bayi", "teklif", "fiyat listesi", "sözleşme",
                                                                          "sozlesme", "ciro", "satış rakam", "gizli", "şirket içi")]
        self.terimler = sorted({t.strip() for t in terimler}, key=len, reverse=True)
        self.harita = {}

    def _yer(self, tur, deger):
        for k, v in self.harita.items():
            if v == deger:
                return k
        k = f"[{tur}_{sum(1 for x in self.harita if x.startswith('[' + tur)) + 1}]"
        self.harita[k] = deger
        return k

    def maskele(self, metin, ozel_ad=True):
        """6.2 denetimi (B04): sabit hat / parantezli cep, boşluklu TC no, küçük harfli IBAN, para tutarı, kayıtlı olmayan kişi ve
        firma adları da maskelenir. Yer tutucular [TÜR_n] biçimindedir ve iç içe girmez (önce uzun/kapsayıcı desenler)."""
        m = str(metin or "")
        m = re.sub(r"[A-Za-z]:\\[^\s\"']+|\\\\[^\s\"']+", lambda x: self._yer("YOL", x.group(0)), m)
        m = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", lambda x: self._yer("EPOSTA", x.group(0)), m)
        m = re.sub(r"(?i)\bTR\s?\d{2}(?:\s?\d){20,24}\b", lambda x: self._yer("IBAN", x.group(0)), m)
        m = re.sub(r"(?<![\w.])(?:\+?90[\s-]?)?\(?0?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}(?![\w.])",
                   lambda x: self._yer("TELEFON", x.group(0)) if len(re.sub(r"\D", "", x.group(0))) >= 10 else x.group(0), m)
        m = re.sub(r"(?<![\w.])\d{3}\s?\d{3}\s?\d{3}\s?\d{2}(?![\w.])", lambda x: self._yer("KIMLIK", x.group(0)), m)
        m = re.sub(r"(?i)(?:₺|\$|€)\s?\d[\d.,]*|\b\d[\d.,]*\s?(?:tl|try|₺|eur|euro|€|usd|\$|dolar|lira|bin tl|milyon)\b",
                   lambda x: self._yer("TUTAR", x.group(0)), m)
        m = re.sub(r"\b\d{1,3}(?:[.,]\d{3}){1,}(?:[.,]\d+)?\b|\b\d{5,}\b", lambda x: self._yer("SAYI", x.group(0)), m)
        for t in self.terimler:
            m = re.sub(r"(?i)(?<![\wçğıöşü\[])" + re.escape(t) + r"[\wçğıöşü']*", lambda x: self._yer("AD", x.group(0)), m)
        # kişi adı: bilinen Türkçe ad + (soyadı); büyük harfli özel adlar (cümle başı ve genel sözcükler hariç)
        m = re.sub(r"(?i)\b(" + "|".join(_ADLAR) + r")(?:\s+[A-ZÇĞİÖŞÜa-zçğıöşü][\wçğıöşü]+)?(?:'[\wçğıöşü]+)?\b",
                   lambda x: self._yer("KISI", x.group(0)) if not _GENEL_SOZ.match(x.group(0).split()[-1].split("'")[0]) or
                   len(x.group(0).split()) == 1 else self._yer("KISI", x.group(0).rsplit(" ", 1)[0]) + " " + x.group(0).rsplit(" ", 1)[1], m)

        if not ozel_ad:  # sütun/sayfa adı: büyük harfli genel sözcükler (Order ID, Commission Fee) maskelenmez
            return m

        def ozel(x):
            sozcuk = x.group(0)
            kok = sozcuk.split("'")[0].rstrip(".,;:!?")
            if _GENEL_SOZ.match(kok) or kok.upper() in _KISALTMA or len(kok) < 3 or kok.lower() in _ILLER:
                return sozcuk
            if "'" in sozcuk:  # 6.2: "Ankara'da" → "[AD_1]'da" (ek açıkta kalsın; anlam bozulmasın)
                ad_, ek_ = sozcuk.split("'", 1)
                return self._yer("AD", ad_) + "'" + ek_
            return self._yer("AD", sozcuk)
        parcalar = re.split(r"(?<=[.!?:])\s+|\n", m)
        cikti = []
        for parca in parcalar:
            # ilk sözcük dışındaki büyük harfle başlayan sözcükler (ve 3+ harfli BÜYÜK HARF sözcükler)
            ilk = re.match(r"\s*\S+", parca)
            bas = ilk.end() if ilk else 0
            govde = re.sub(r"(?<![\w\[])[A-ZÇĞİÖŞÜ][\wçğıöşüÇĞİÖŞÜ.&-]*(?:'[\wçğıöşü]+)?", ozel, parca[bas:])
            ilk_s = parca[:bas]
            ik = ilk_s.strip().rstrip(".,;:!?").split("'")[0]
            if ik and not ik.startswith("[") and ik.isupper() and len(ik) >= 3 and ik.upper() not in _KISALTMA and not _GENEL_SOZ.match(ik) :
                ilk_s = re.sub(r"\S+", lambda x: self._yer("AD", x.group(0)), ilk_s, count=1)
            cikti.append(ilk_s + govde)
        ayrac = re.findall(r"(?<=[.!?:])\s+|\n", m)
        m = "".join(c_ + (ayrac[i] if i < len(ayrac) else "") for i, c_ in enumerate(cikti))
        return m

    def guvenli_mi(self, metin):
        """Maskeden sonra bile dışarı gitmemesi gereken iz kaldı mı? (e-posta, 7+ haneli sayı dizisi, IBAN)"""
        if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", metin or ""):
            return False
        sade_rakam = re.sub(r"(?<=\d)[\s.-](?=\d)", "", re.sub(r"\[[A-Z]+_\d+\]", " ", metin or ""))
        return not re.search(r"\d{7,}", sade_rakam)

    def etiket(self, ad, tur="SUTUN"):
        """Dosya yapısındaki sütun/sayfa adı: genel bir ad ise (Ürün, Tutar, Tarih) olduğu gibi; şirket/kişi/iletişim/uzun
        ya da sayılı bir ifade ise yer tutucu. Böylece planlayıcı sütun anlamını görür, kimlik bilgisini görmez."""
        from .bulut_yz import gizlilik_denetimi
        a = str(ad or "").strip()
        m = self.maskele(a, ozel_ad=False)
        if m != a or len(a) > 32 or re.search(r"\d{3,}", a) or not gizlilik_denetimi(a)[0] or len(a.split()) > 4:
            return self._yer(tur, a)
        return a

    def ac(self, metin):
        """Yer tutucuları yerelde geri açar; planlayıcı köşeli ayracı düşürse de ('AD_2') tanınır."""
        if not isinstance(metin, str):
            return metin
        for _ in range(3):  # iç içe (yol içinde sayı) yer tutucular için birkaç tur
            onceki = metin
            for k, v in sorted(self.harita.items(), key=lambda x: -len(x[0])):
                ic = k.strip("[]")
                metin = re.sub(r"\[" + re.escape(ic) + r"\]|(?<![\w\[])" + re.escape(ic) + r"(?![\w\]])", lambda _m: v, metin)
            if metin == onceki:
                break
        return metin


def _kayitli_adlar(y):
    adlar = []
    try:
        adlar += [r["ad"] for r in y.v.sorgu("SELECT ad FROM projeler WHERE silindi=0")]
    except Exception:
        pass
    try:
        adlar += [r["ad"] for r in y.v.sorgu("SELECT ad FROM kisiler")]
    except Exception:
        pass
    for a in list(adlar):  # "Örnek Yönetici Ajandası" → ayırt edici sözcükler de
        adlar += [w for w in re.split(r"[\s\-_/]+", a) if len(w) >= 5 and sade(w) not in ("proje", "projesi", "katalog", "rapor", "yonetici")]
    return adlar


def dosya_yapisi(yol, kimlik, mask):
    """Planlayıcıya verilecek YAPI: tür, sayfa/sütun adları (maskeli), satır sayısı. Hücre değeri ve metin YOK."""
    p = Path(yol)
    tur = DOSYA_UZ.get(p.suffix.lower(), "diger")
    oz = {"kimlik": kimlik, "tur": tur, "uzanti": p.suffix.lower(), "ad": mask.etiket(p.stem, "DOSYA")}
    try:
        if tur == "excel":
            from .araclar import _excel_tablosu
            t, sayfalar = _excel_tablosu(p)
            oz.update(sayfalar=[mask.etiket(s, "SAYFA") for s in sayfalar][:12], ana_sayfa=mask.etiket(t["sayfa"], "SAYFA"), satir=len(t["satirlar"]),
                      sutunlar=[{"ad": mask.etiket(b), "tur": t["sutun_turleri"].get(b)} for b in t["basliklar"]][:40])
            oz["siparis_dokumu"] = _siparis_basliklari(t["basliklar"])  # yerelde, gerçek adlarla (dışarı yalnız evet/hayır gider)
        elif tur == "csv":
            from .tablo_oku import csv_sayfa
            from .satis import SatisHatasi, baslik_satiri_bul
            cs = csv_sayfa(p)
            oz["not"] = "CSV tablo"
            oz["satir"] = len(cs["satirlar"])
            try:
                b = cs["satirlar"][baslik_satiri_bul(cs["satirlar"])]
            except SatisHatasi:
                b = cs["satirlar"][0] if cs["satirlar"] else []
            oz["sutunlar"] = [{"ad": mask.etiket(x)} for x in b if x][:40]
            oz["siparis_dokumu"] = _siparis_basliklari(b)
        elif tur == "sunum":
            from .belge_oku import pptx_oku
            oz["slayt"] = len(pptx_oku(str(p)))
        elif tur in ("word", "pdf", "metin"):
            from .ekran import belge_metni
            parca, bas = belge_metni(p)
            oz.update(paragraf=len(parca), baslik_sayisi=len(bas))
    except Exception as e:
        oz["okuma_notu"] = f"yapı okunamadı ({type(e).__name__})"
    return oz


def ornek_dosya_ozeti():
    """Gerçek API denemesi için anonim örnek yapı (gerçek dosya yok)."""
    return [{"kimlik": "dosya_1", "tur": "excel", "uzanti": ".xlsx", "ad": "[AD_1] 2025", "satir": 120, "ana_sayfa": "Satış",
             "sutunlar": [{"ad": "Ürün", "tur": "metin"}, {"ad": "Bölge", "tur": "metin"}, {"ad": "Adet", "tur": "sayi"}, {"ad": "Tutar", "tur": "sayi"}]},
            {"kimlik": "dosya_2", "tur": "excel", "uzanti": ".xlsx", "ad": "[AD_1] 2026", "satir": 131, "ana_sayfa": "Satış",
             "sutunlar": [{"ad": "Ürün", "tur": "metin"}, {"ad": "Bölge", "tur": "metin"}, {"ad": "Adet", "tur": "sayi"}, {"ad": "Tutar", "tur": "sayi"}]}]


# ================================================================ 2) Planla
PLAN_SISTEM = """Sen ARYA adlı Türkçe kişisel asistanın İŞ PLANLAYICISISIN. Görevin: kullanıcının isteğini, yalnız aşağıdaki
araç kataloğundaki araçlarla adım adım yürütülebilir bir plana çevirmek. Kod yazma, araç uydurma, veri uydurma.

KURALLAR
- Yalnız JSON döndür. Biçim:
  {"amac": "...", "adimlar": [{"arac": "<katalogdaki ad>", "girdi": {...}, "cikti": "<kısa_ad>", "neden": "..."}], "eksik_bilgi": []}
- Dosyalara kimlikleriyle başvur: "dosya_1", "dosya_2" (YALNIZ verilen girdi dosyaları). Önceki adımın çıktısına "$<cikti adı>" ile başvur
  (ör. "$tablo_a"); ürettiğin raporu doğrulatmak istersen dosya_dogrula'ya "$rapor" gibi çıktı adını ver, yeni dosya_N uydurma.
- Her dosyayı önce türüne uygun okuma aracıyla oku (excel→excel_oku, word→word_oku, pdf→pdf_oku, sunum→pptx_oku).
- Sütun seçerken dosya yapısındaki türlere uy: "deger"/"degerler" yalnız "sayi" türünde, "anahtar"/"grup"/"kategori" "metin" ya da
  "tarih" türünde sütun olur. Emin değilsen bu girdileri boş bırak; araçlar uygun sütunu kendisi seçer.
- Sayıları sen hesaplama; hesaplamayı araçlar yapar. Grafik ve belge YALNIZ önceki adımların çıktılarından üretilir.
- İstenen çıktı (Word/Excel/PDF/grafik) son adımlarda mutlaka üretilsin: rapor_yaz (bicimler listesiyle) ya da excel_yaz.
- rapor_yaz'ın "icerik" girdisi ilgili analiz, tablo ve grafik çıktılarının listesidir.
- Gerekli dosya verilmemişse uydurma; "eksik_bilgi" listesine yaz ve yine de yapılabilenleri planla.
- Satış/sipariş/pazaryeri dökümlerinde (komisyon, kargo, iade, mağaza, Trendyol/Hepsiburada/N11 gibi) satis_analizi kullan: dosyayı
  kendisi okur (excel_oku gerekmez), kuruş doğruluğunda tabloları, mutabakatı ve aylık grafikleri üretir; çıktısını doğrudan
  rapor_yaz'a ver. Bu dosyalarda toplamları tablo_ozetle/grupla_topla ile hesaplama.
- En fazla 14 adım. "neden" alanı kısa Türkçe olsun."""

_SATIS_ISI = re.compile(r"satis|siparis|komisyon|kargo|iade|magaza|pazar ?yeri|trendyol|hepsiburada|\bn11\b|amazon|e-?ticaret|"
                        r"ciro|hasilat")


def _siparis_basliklari(basliklar):
    from .satis import baslik_esle
    e = baslik_esle([str(b or "") for b in basliklar])
    return "siparis" in e and ("tutar" in e or ("adet" in e and "birim_fiyat" in e))


def siparis_dokumu_mu(d):
    """Dosya yapısı (sütun adları) sipariş dökümüne benziyor mu: sipariş no + tutar (ya da adet ve birim fiyat).
    Sütun bilgisi yoksa (okunamadıysa) None."""
    if d.get("tur") not in ("excel", "csv"):
        return False
    if "siparis_dokumu" in d:
        return bool(d["siparis_dokumu"])
    sut = [x.get("ad") if isinstance(x, dict) else x for x in (d.get("sutunlar") or [])]
    if not sut:
        return None
    return _siparis_basliklari(sut)


def satis_isi_mi(talimat, dosyalar):
    """Talimat satış/sipariş analizi istiyor ve sipariş dökümü olan (ya da yapısı bilinmeyen) bir tablo dosyası var mı?
    Ürün/bölge/tutar gibi özet tablolarda (sipariş no yok) genel tablo araçları kullanılır."""
    return bool(_SATIS_ISI.search(sade(talimat))) and any(siparis_dokumu_mu(d) is not False and d.get("tur") in ("excel", "csv")
                                                          for d in dosyalar)


def _json_ayikla(metin):
    m = (metin or "").strip()
    m = re.sub(r"(?s)^```(?:json)?\s*|\s*```$", "", m)
    i, j = m.find("{"), m.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("JSON bulunamadı")
    return json.loads(m[i:j + 1])


def plan_dogrula(plan, dosyalar, istenen, mevcut=None):
    """Döner: (temizlenmiş_plan, hatalar). dosyalar: [{"kimlik", "tur"}]; mevcut: yeniden planlamada eldeki çıktı adları."""
    hatalar = []
    if not isinstance(plan, dict) or not isinstance(plan.get("adimlar"), list) or not plan["adimlar"]:
        return plan, ["'adimlar' listesi yok ya da boş"]
    turler = {d["kimlik"]: d["tur"] for d in dosyalar}
    # dosya_dogrula yalnız ek bir güvencedir (ARYA her çıktıyı zaten yeniden açar): geçersiz başvurulu olanı hata saymadan çıkar
    plan["adimlar"] = [a for a in plan["adimlar"] if not (isinstance(a, dict) and a.get("arac") == "dosya_dogrula" and
                                                         any(re.fullmatch(r"dosya_\d+", str(x)) and str(x) not in turler
                                                             for x in ((a.get("girdi") or {}).get("dosya") if isinstance((a.get("girdi") or {}).get("dosya"), list)
                                                                       else [(a.get("girdi") or {}).get("dosya")])))]
    uygun_okuyucu = {v: k for k, v in OKUYUCU.items()}
    tanimli = set(mevcut or ())
    temiz = []
    if len(plan["adimlar"]) > AZAMI_ADIM:  # 6.2 (B24): fazla adım sessizce kesilmez
        hatalar.append(f"plan {len(plan['adimlar'])} adım; en fazla {AZAMI_ADIM} adım olmalı")
    gorulen_adim, uyari = set(), []
    for n, a in enumerate(plan["adimlar"][:AZAMI_ADIM], 1):
        if not isinstance(a, dict):
            hatalar.append(f"adım {n}: nesne değil")
            continue
        ad = a.get("arac")
        if not isinstance(ad, str):  # 6.2 (B16): araç adı nesne/liste gelirse çökme değil düzeltme isteği
            hatalar.append(f"adım {n}: 'arac' alanı metin olmalı (geldi: {type(ad).__name__})")
            continue
        if ad not in ARACLAR:
            hatalar.append(f"adım {n}: '{ad}' katalogda yok")
            continue
        imza = json.dumps([ad, a.get("girdi")], sort_keys=True, ensure_ascii=False, default=str)
        if imza in gorulen_adim:  # 6.2 (B24): aynı araç + aynı girdi ikinci kez → çift dosya/çift kayıt olmasın
            uyari.append(f"adım {n} ({ad}) önceki bir adımın birebir tekrarıydı; çıkarıldı")
            continue
        gorulen_adim.add(imza)
        g = dict(a.get("girdi")) if isinstance(a.get("girdi"), dict) else {}
        tanim = ARACLAR[ad].girdiler
        for k in list(g):
            if k not in tanim:  # 6.2 (B24): yanlış girdi adı sessizce atılmaz (kullanıcının sütun isteği kayboluyordu)
                g.pop(k)
                hatalar.append(f"adım {n} ({ad}): '{k}' diye bir girdi yok (girdiler: {', '.join(tanim)})")
        for k, (tur, _, _) in tanim.items():  # 6.2 (B24): tablo/belge bekleyen girdiye dosya kimliği verilemez
            if tur in ("tablo", "belge", "slaytlar", "analiz") and isinstance(g.get(k), str) and re.fullmatch(r"dosya_\d+", g[k]):
                hatalar.append(f"adım {n} ({ad}): '{k}' bir {tur} bekliyor; {g[k]} önce okuma aracıyla okunmalı")
        for k, (tur, zorunlu, _) in tanim.items():
            if zorunlu and (k not in g or g[k] in (None, "", [])):
                hatalar.append(f"adım {n} ({ad}): zorunlu girdi '{k}' eksik")
            if k in g and tur == "sayi" and g[k] not in (None, "") and not isinstance(g[k], (int, float)) and \
                    not re.fullmatch(r"\s*\d+([.,]\d+)?\s*", str(g[k])):
                hatalar.append(f"adım {n} ({ad}): '{k}' sayı olmalı (geldi: {str(g[k])[:20]})")
        def refler(v):
            if isinstance(v, str):
                return [v]
            if isinstance(v, list):
                return [x for i in v for x in refler(i)]
            if isinstance(v, dict):
                return [x for i in v.values() for x in refler(i)]
            return []
        for r in refler(g):
            if r.startswith("$") and r[1:] not in tanimli:
                hatalar.append(f"adım {n} ({ad}): '{r}' daha önce üretilmedi")
            if re.fullmatch(r"dosya_\d+", r):
                if r not in turler:
                    hatalar.append(f"adım {n} ({ad}): '{r}' diye bir dosya yok")
                elif ad in uygun_okuyucu and uygun_okuyucu[ad] != turler[r] and not (ad == "excel_oku" and turler[r] == "csv"):
                    hatalar.append(f"adım {n}: {r} bir {turler[r]} dosyası; '{ad}' ile okunamaz (doğrusu {OKUYUCU.get(turler[r], 'uygun okuyucu')})")
        cikti = str(a.get("cikti") or f"adim{n}").strip().lstrip("$") or f"adim{n}"
        tanimli.add(cikti)
        temiz.append({"arac": ad, "girdi": g, "cikti": cikti, "neden": str(a.get("neden") or "")[:200]})
    yazar = [a for a in temiz if a["arac"] in ("rapor_yaz", "excel_yaz", "sablon_gorevi")]
    if not yazar and temiz and not mevcut:
        hatalar.append("istenen çıktıyı üreten bir adım (rapor_yaz / excel_yaz) yok")
    if "grafik" in istenen and not mevcut and not any(a["arac"] in ("grafik_olustur", "sablon_gorevi", "satis_analizi") for a in temiz):
        hatalar.append("istekte grafik var ama planda grafik_olustur yok")
    plan = dict(plan, adimlar=temiz, uyarilar=uyari)
    return plan, hatalar


def kural_plani(talimat, dosyalar, istenen, proje=None):
    """Bulut/yerel model yoksa ya da geçersiz plan verirse: deterministik planlayıcı (ARYA'nın kendi kuralları)."""
    s = sade(talimat)
    adim = []
    okunan = {}
    satis = satis_isi_mi(talimat, dosyalar)
    satis_icerik = []
    for d in dosyalar:
        if satis and siparis_dokumu_mu(d) is not False:  # 6.2: satış dökümü kuruş doğruluğunda ayrı motorla (dosyayı kendisi okur)
            ad = f"satis_{d['kimlik']}"
            adim.append({"arac": "satis_analizi", "girdi": {"dosya": d["kimlik"]}, "cikti": ad,
                         "neden": "mağaza, komisyon, kargo, iade ve aylık analiz (kuruş doğruluğunda)"})
            satis_icerik.append(f"${ad}")
            continue
        okuyucu = OKUYUCU.get(d["tur"])
        if okuyucu:
            ad = f"oku_{d['kimlik']}"
            adim.append({"arac": okuyucu, "girdi": {"dosya": d["kimlik"]}, "cikti": ad, "neden": "dosyayı oku"})
            okunan[d["kimlik"]] = (d["tur"], ad)
    tablolar = [v[1] for v in okunan.values() if v[0] in ("excel", "csv")]
    belgeler = [v[1] for v in okunan.values() if v[0] in ("word", "pdf", "metin")]
    sunumlar = [v[1] for v in okunan.values() if v[0] == "sunum"]
    icerik = list(satis_icerik)
    if len(tablolar) >= 2 and re.search(r"karsilastir|fark|degisim|kiyasla", s):
        adim.append({"arac": "tablo_karsilastir", "girdi": {"a": f"${tablolar[0]}", "b": f"${tablolar[1]}"}, "cikti": "fark", "neden": "farkları bul"})
        icerik.append("$fark")
    ilk_n = re.search(r"\bilk (\d{1,2})\b|\b(\d{1,2}) (urun|kalem|kayit|bolge|musteri|grup)", s)
    ilk_n = int(ilk_n.group(1) or ilk_n.group(2)) if ilk_n else None
    if tablolar and re.search(r"grupla|kategori|bazinda|gore (topla|grupla|ayir)|dagilim", s):
        adim.append({"arac": "grupla_topla", "girdi": {"tablo": f"${tablolar[0]}"}, "cikti": "grup", "neden": "kategoriye göre topla"})
        adim.append({"arac": "sirala", "girdi": {"tablo": "$grup", "ilk": ilk_n} if ilk_n else {"tablo": "$grup"}, "cikti": "grup_sirali",
                     "neden": "büyükten küçüğe"})
        icerik.append("$grup_sirali")
        tablolar_ozet = False
    else:
        tablolar_ozet = True
    for t in tablolar[:2] if tablolar_ozet else []:
        if re.search(r"incele|ozet|analiz|degerlendir|onemli|rapor|satis|grafik", s) or len(tablolar) == 1:
            adim.append({"arac": "tablo_ozetle", "girdi": {"tablo": f"${t}"}, "cikti": f"ozet_{t}", "neden": "özet ve bulgular"})
            icerik.append(f"$ozet_{t}")
    if re.search(r"kontrol|eksik|hata|kalite", s):
        for d in dosyalar:
            if d["tur"] in ("excel", "csv"):
                adim.append({"arac": "tablo_kontrol", "girdi": {"dosya": d["kimlik"]}, "cikti": f"kontrol_{d['kimlik']}", "neden": "veri kalitesi"})
                icerik.append(f"$kontrol_{d['kimlik']}")
    if re.search(r"yayin|yayina|baski|teslim", s) and re.search(r"kontrol|uygun|denetle|hazir mi", s) and dosyalar:
        adim.append({"arac": "yayin_kontrol", "girdi": {"dosyalar": [d["kimlik"] for d in dosyalar]}, "cikti": "yayin", "neden": "yayın kontrolü"})
        icerik.insert(0, "$yayin")
    if "grafik" in istenen and tablolar and not satis_icerik:
        kaynak = "$fark" if "$fark" in icerik else ("$grup_sirali" if "$grup_sirali" in icerik else f"${tablolar[0]}")
        adim.append({"arac": "grafik_olustur", "girdi": {"veri": kaynak, "tur": "cubuk"}, "cikti": "grafik_1", "neden": "grafik"})
        icerik.append("$grafik_1")
        if re.search(r"\b(iki|2)\s+grafik", s):
            adim.append({"arac": "grafik_olustur", "girdi": {"veri": f"${tablolar[-1]}", "tur": "pasta"}, "cikti": "grafik_2", "neden": "ikinci grafik"})
            icerik.append("$grafik_2")
    for b in belgeler:
        if re.search(r"karar|gorev|aksiyon|eylem", s):
            adim.append({"arac": "kararlari_cikar", "girdi": {"belge": f"${b}"}, "cikti": f"kararlar_{b}", "neden": "kararları çıkar"})
            icerik.append(f"$kararlar_{b}")
        else:
            adim.append({"arac": "belge_ozetle", "girdi": {"belge": f"${b}"}, "cikti": f"ozet_{b}", "neden": "özet"})
            icerik.append(f"$ozet_{b}")
    if len(belgeler) >= 2 and re.search(r"karsilastir|fark", s):
        k = [d["kimlik"] for d in dosyalar if d["tur"] in ("word", "pdf", "metin")]
        adim.append({"arac": "metin_karsilastir", "girdi": {"a": k[0], "b": k[1]}, "cikti": "belge_farki", "neden": "sürüm farkı"})
        icerik.append("$belge_farki")
    for sn in sunumlar:
        adim.append({"arac": "sunum_anlatim", "girdi": {"slaytlar": f"${sn}"}, "cikti": f"anlatim_{sn}", "neden": "sayfa sayfa anlatım"})
        icerik.append(f"$anlatim_{sn}")
    if not dosyalar and proje:
        adim.append({"arac": "proje_bilgisi", "girdi": {"proje": proje["ad"]}, "cikti": "proje", "neden": "proje durumu"})
        icerik.append("$proje")
    if not icerik:
        return None
    bicim = [b for b in istenen if b in ("docx", "pdf", "html", "xlsx")] or ["docx"]
    if satis_icerik and bicim != ["xlsx"]:
        bicim = sorted(set(bicim) | {"xlsx", "pdf"})  # satış raporu: tabloların tamamı Excel'de, rapor ve Excel aynı veriden
    if bicim == ["xlsx"]:
        adim.append({"arac": "excel_yaz", "girdi": {"ad": talimat[:60], "tablolar": icerik}, "cikti": "excel", "neden": "Excel"})
    else:
        adim.append({"arac": "rapor_yaz", "girdi": {"baslik": _baslik(talimat, proje), "icerik": icerik,
                                                   "bicimler": sorted(set(bicim) | ({"xlsx"} if "xlsx" in istenen else set()))},
                     "cikti": "rapor", "neden": "rapor dosyaları"})
    return {"amac": talimat[:200], "adimlar": adim, "eksik_bilgi": []}


def _baslik(talimat, proje=None):
    s = sade(talimat)
    if proje:
        return f"{proje['ad']} — durum raporu"
    if _SATIS_ISI.search(s):
        return "Satış analizi — yönetici raporu"
    if "karsilastir" in s or "fark" in s:
        return "Karşılaştırma raporu"
    if "anlatim" in s:
        return "Sunum anlatım metni"
    if "karar" in s:
        return "Karar listesi"
    if "grafik" in s:
        return "Veri grafikleri"
    return "Yönetici raporu"


def _istem(talimat_m, dosya_ozet, istenen, proje_m, hatalar=None, onceki=None, mevcut=None, ek_not=None):
    parca = [f"İSTEK (anonimleştirilmiş): {talimat_m}",
             f"İSTENEN ÇIKTILAR: {', '.join(istenen)}",
             "DOSYALAR (yalnız yapı; içerik gönderilmedi): " + json.dumps(dosya_ozet, ensure_ascii=False),
             "PROJE: " + (json.dumps(proje_m, ensure_ascii=False) if proje_m else "yok"),
             "ARAÇ KATALOĞU: " + json.dumps(katalog(kisa=True), ensure_ascii=False)]
    if mevcut:
        parca.append("ELDEKİ ÇIKTILAR (yeniden planlama; $ad ile kullanılabilir): " + json.dumps(mevcut, ensure_ascii=False))
    if ek_not:
        parca.append(ek_not)
    if hatalar:
        parca += ["ÖNCEKİ PLANINDA ŞU HATALAR VAR, DÜZELTİLMİŞ PLANIN TAMAMINI YALNIZ JSON OLARAK VER:", "- " + "\n- ".join(hatalar),
                  "ÖNCEKİ PLAN: " + json.dumps(onceki, ensure_ascii=False)[:4000]]
    return "\n\n".join(parca)


def plan_uret(bulut, talimat, dosya_ozet, yerel=None, istenen=None, proje=None, maske=None, kural=True, mevcut=None, ek_not=None):
    """Döner: plan sözlüğü + {"kaynak", "model", "sure", "gecerli", "duzeltme", "denemeler"}.
    yerel: istem → (metin, süre|hata) döndüren yerel model çağrısı (isteğe bağlı)."""
    from .bulut_yz import BulutKapali
    istenen = istenen or istenen_ciktilar(talimat)
    maske = maske or Maskeleyici()
    talimat_m = maske.maskele(talimat)[:1200]
    proje_m = {"ad": maske.maskele(proje["ad"]), "tur": proje.get("tur")} if proje else None
    denemeler = []
    if not maske.guvenli_mi(talimat_m) or not maske.guvenli_mi(ek_not or "") or not maske.guvenli_mi(json.dumps(dosya_ozet, ensure_ascii=False)):
        bulut = None  # 6.2 (B04): maskeden sonra bile e-posta/uzun sayı izi kalırsa plan dışarı gitmez
        denemeler.append({"saglayici": "bulut", "hata": "maskelemeden sonra da kişisel veri izi kaldı; bulut kullanılmadı"})
    try:
        from .ozellik53 import hassas_gibi
        if hassas_gibi(talimat_m) or hassas_gibi(json.dumps(dosya_ozet, ensure_ascii=False)):
            bulut = None  # şifre/IBAN/kart benzeri bir şey varsa plan bile dışarı gitmez
            denemeler.append({"saglayici": "bulut", "hata": "istekte hassas bilgi benzeri ifade var; bulut kullanılmadı"})
    except Exception:
        pass
    if bulut is not None and bulut.mod() != "kapali":
        try:  # Groq dakikalık sınırda ve birkaç saniyede açılacaksa beklemek, yavaş sağlayıcıya geçmekten iyidir
            kalan = (bulut._s("groq").get("bekle_bitis") or 0) - time.time()
            if 0 < kalan <= 20:
                time.sleep(kalan + 0.5)
        except Exception:
            pass
        satis_vazgec = False
        for ad in bulut.sirali():
            if satis_vazgec:
                break
            istem = _istem(talimat_m, dosya_ozet, istenen, proje_m, mevcut=mevcut, ek_not=ek_not)
            onceki, hatalar = None, None
            for tur in range(2):  # ilk plan + bir düzeltme
                try:
                    bas = time.time()
                    # Groq: dakikalık token sınırı için ölçülü bütçe; düşünen yavaş modellerde (NVIDIA) 1800 token planı kesiyordu
                    r = bulut.sor(istem, sistem=PLAN_SISTEM, azami=1500 if ad == "groq" else 3200, sicaklik=0.1, saglayici=ad,
                                  gizlilik_onayli=True)
                    plan = _json_ayikla(r["metin"])
                except BulutKapali as e:
                    denemeler.append({"saglayici": ad, "hata": str(e)[:120]})
                    break
                except (ValueError, json.JSONDecodeError) as e:
                    denemeler.append({"saglayici": ad, "hata": f"JSON okunamadı: {str(e)[:80]}"})
                    hatalar, onceki = ["yalnız geçerli JSON döndür"], None
                    istem = _istem(talimat_m, dosya_ozet, istenen, proje_m, hatalar, onceki, mevcut, ek_not)
                    continue
                except Exception as e:  # 6.2 (B16/B23): beklenmeyen yanıt biçimi planlamayı düşürmez; sıradaki sağlayıcı
                    log.warning("Planlayıcı %s beklenmeyen hata: %s", ad, type(e).__name__)
                    denemeler.append({"saglayici": ad, "hata": f"beklenmeyen yanıt: {type(e).__name__}"})
                    break
                try:
                    plan, hatalar = plan_dogrula(plan, dosya_ozet, istenen, mevcut)
                except Exception as e:
                    denemeler.append({"saglayici": ad, "hata": f"plan doğrulanamadı: {type(e).__name__}"})
                    break
                satis_eksik = (satis_isi_mi(talimat, dosya_ozet) and mevcut is None and
                               not any(a_.get("arac") == "satis_analizi" for a_ in plan.get("adimlar") or []))
                if satis_eksik:  # 6.2: satış dökümü genel tablo araçlarıyla toplanmaz (6.1'de 'KDV Dahil' sütununa göre gruplamıştı)
                    hatalar = ["Satış/sipariş dökümü: toplamlar için satis_analizi aracını kullan (dosya girdisiyle); "
                               "tablo_ozetle/grupla_topla ile satış toplamı hesaplama."] + list(hatalar)
                denemeler.append({"saglayici": ad, "model": r["model"], "sure": round(time.time() - bas, 2), "hatalar": hatalar[:6]})
                if satis_eksik and tur == 1:
                    satis_vazgec = True  # ikinci kez de kullanmadıysa diğer sağlayıcıları beklemeden kural planına geç
                    break

                if not hatalar:
                    return dict(plan, kaynak=ad, model=r["model"], sure=round(time.time() - bas, 2), gecerli=True, duzeltme=tur,
                                denemeler=denemeler)
                onceki = plan
                istem = _istem(talimat_m, dosya_ozet, istenen, proje_m, hatalar, onceki, mevcut, ek_not)
    if yerel is not None:
        try:
            bas = time.time()
            metin, _ = yerel(PLAN_SISTEM + "\n\n" + _istem(talimat_m, dosya_ozet, istenen, proje_m, mevcut=mevcut, ek_not=ek_not) +
                             "\n\nYalnız JSON yaz.")
            if not metin:
                raise ValueError("yerel model cevap vermedi")
            plan, hatalar = plan_dogrula(_json_ayikla(metin), dosya_ozet, istenen, mevcut)
            denemeler.append({"saglayici": "yerel", "sure": round(time.time() - bas, 2), "hatalar": hatalar[:6]})
            if not hatalar:
                return dict(plan, kaynak="yerel", model="Qwen (yerel)", sure=round(time.time() - bas, 2), gecerli=True, duzeltme=0, denemeler=denemeler)
        except Exception as e:
            denemeler.append({"saglayici": "yerel", "hata": f"{type(e).__name__}"})
    if kural:
        plan = kural_plani(talimat, dosya_ozet, istenen, proje)
        if plan:
            plan, hatalar = plan_dogrula(plan, dosya_ozet, istenen)
            return dict(plan, kaynak="kural", model="ARYA kural tabanlı planlayıcı", sure=0, gecerli=not hatalar, duzeltme=0,
                        denemeler=denemeler, kural_hatalari=hatalar)
    return {"amac": talimat, "adimlar": [], "kaynak": None, "gecerli": False, "denemeler": denemeler}


# ================================================================ 3) Yürüt
def _coz(deger, degerler, maske):
    if isinstance(deger, str):
        if deger.startswith("$"):
            ad = deger[1:]
            if ad not in degerler:
                raise AracHatasi(f"'{deger}' üretilmedi (önceki adım başarısız olmuş olabilir)")
            return degerler[ad]
        return maske.ac(deger) if maske else deger
    if isinstance(deger, list):
        return [_coz(x, degerler, maske) for x in deger]
    if isinstance(deger, dict):
        return {k: _coz(v, degerler, maske) for k, v in deger.items()}
    return deger


def _ozet(cikti):
    if isinstance(cikti, dict):
        t = cikti.get("tur")
        if t == "tablo":
            return f"tablo: {len(cikti['satirlar'])} satır × {len(cikti['basliklar'])} sütun"
        if t == "analiz":
            return (cikti.get("bulgular") or ["analiz"])[0][:160]
        if t == "grafik":
            return f"grafik: {cikti['baslik'][:80]} ({cikti.get('grafik_turu')})"
        if t == "belge":
            return f"belge: {len(cikti['parcalar'])} paragraf"
        if t == "slaytlar":
            return f"sunum: {len(cikti['slaytlar'])} slayt"
    if isinstance(cikti, list):
        return f"{len(cikti)} dosya: " + ", ".join(Path(str(x)).name for x in cikti[:4])
    return str(cikti)[:160]


def adimi_calistir(c, adim, degerler, maske=None):
    a = ARACLAR[adim["arac"]]
    girdi = _coz(adim.get("girdi") or {}, degerler, maske)
    try:
        return a.fn(c, **girdi), a.ad
    except AracHatasi:
        raise
    except TypeError as e:
        raise AracHatasi(f"girdi uyumsuz: {str(e)[:120]}")
    except Exception as e:
        raise AracHatasi(f"{type(e).__name__}: {str(e)[:160]}")
