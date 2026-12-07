"""ARYA 6 — Ekran Arkadaşım: açık programdaki BELGEYİ anlayıp inceler.

Yalnız kullanıcı istediğinde çalışır ("şu ekrana bir bak", "şu tablodaki eksikleri kontrol et"). Sürekli ekran
kaydı, gizli ekran izleme ya da klavye kaydı YOKTUR. Ekran görüntüsü alınmaz: ön plandaki pencerenin başlığından
dosya adı çıkarılır, dosyanın yeri (Windows "Son kullanılanlar" kısayolu, ARYA dizini, yaygın klasörler) bulunur ve
dosyanın GERÇEK içeriği okunur. Kaynak dosya değiştirilmez; raporlar ayrı dosya olarak yazılır.
Bu bilgisayarda yerel görsel anlama modeli yok: görsel/taranmış içerik için yalnız teknik bilgiler (piksel, DPI,
renk modu, sayfa ölçüsü) verilir; "görsel uygun" gibi yorum yapılmaz."""

import datetime as dt
import difflib
import logging
import os
import re
import struct
from collections import Counter, defaultdict
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.ekran")

DOSYA_ADI = re.compile(r"([^\\/:*?\"<>|]+?\.(xlsx|xlsm|xls|csv|docx|doc|pptx|ppt|pdf|ai|psd|png|jpe?g|tiff?|webp|mp4|mov|"
                       r"indd|txt|md))(?=$|[\s@\-—|(\[])", re.I)
UYGULAMA = {"excel.exe": "Excel", "winword.exe": "Word", "powerpnt.exe": "PowerPoint", "acrord32.exe": "Acrobat",
            "acrobat.exe": "Acrobat", "foxitpdfreader.exe": "Foxit", "foxitreader.exe": "Foxit", "sumatrapdf.exe": "PDF",
            "illustrator.exe": "Illustrator", "photoshop.exe": "Photoshop", "indesign.exe": "InDesign",
            "msedge.exe": "Edge", "chrome.exe": "Chrome", "firefox.exe": "Firefox", "soffice.bin": "LibreOffice",
            "vlc.exe": "VLC", "photos.exe": "Fotoğraflar", "notepad.exe": "Not Defteri"}
HASSAS_AD = re.compile(r"(sifre|şifre|parola|password|vault|\.kdbx|\.key$|\.pem$|\.pfx$|anahtar|keepass|bitwarden)", re.I)


# ================================================================ Pencereden belgeye
def lnk_hedef(yol):
    """Windows .lnk kısayolunun hedef yolu (LocalBasePath). Okunamazsa None."""
    try:
        d = Path(yol).read_bytes()[:65536]
        if d[:4] != b"\x4c\x00\x00\x00":
            return None
        bayrak = struct.unpack("<I", d[20:24])[0]
        i = 76
        if bayrak & 0x1:  # HasLinkTargetIDList
            i += 2 + struct.unpack("<H", d[i:i + 2])[0]
        if not bayrak & 0x2:  # HasLinkInfo
            return None
        li = d[i:]
        bas_boy = struct.unpack("<I", li[4:8])[0]
        li_bayrak = struct.unpack("<I", li[8:12])[0]
        if not li_bayrak & 0x1:
            return None
        if bas_boy >= 0x24:
            o = struct.unpack("<I", li[28:32])[0]
            if o:
                son = li.find(b"\x00\x00", o)
                while son != -1 and (son - o) % 2:
                    son = li.find(b"\x00\x00", son + 1)
                return li[o:son].decode("utf-16-le", "ignore") or None
        o = struct.unpack("<I", li[16:20])[0]
        return li[o:li.find(b"\x00", o)].decode("mbcs" if os.name == "nt" else "latin-1", "ignore") or None
    except Exception:
        return None


def _yolu_bul(y, ad):
    """Dosya adından diskteki yol: Son kullanılanlar → ARYA dizini → yaygın klasörler. (yol, nereden) ya da (None, None)."""
    if not ad:
        return None, None
    ad_k = ad.lower()
    try:
        from .ozellik53 import son_kullanilanlar
        for lad, lnk, tur in son_kullanilanlar("dosya", n=60):
            if lad.lower() in (ad_k, Path(ad_k).stem) or Path(lad).stem.lower() == Path(ad_k).stem:
                h = lnk_hedef(lnk)
                if h and Path(h).exists() and (not Path(ad).suffix or Path(h).name.lower() == ad_k):
                    return h, "Son kullanılanlar"
    except Exception:
        pass
    try:
        for r in y.dizin.ara(Path(ad).stem, sinir=8, icerik_ile=False):
            if r["ad"].lower() == ad_k or (not Path(ad).suffix and Path(r["ad"]).stem.lower() == ad_k):
                if Path(r["yol"]).exists():
                    return r["yol"], "ARYA dosya dizini"
    except Exception:
        pass
    for kok in ("~/Desktop", "~/Documents", "~/Downloads", "~/OneDrive"):
        k = Path(os.path.expanduser(kok))
        try:
            for p in list(k.glob(ad))[:1] + list(k.glob(f"*/{ad}"))[:1]:
                return str(p), "yaygın klasörler"
        except Exception:
            continue
    return None, None


def acik_belgeler(y, azami=12):
    """Açık pencerelerdeki belgeler (en öndeki ilk): [{"baslik", "uygulama", "ad", "yol", "nereden", "kaydedilmemis"}]."""
    try:
        from .yonetici4 import acik_pencereler
        pencereler = acik_pencereler()
    except Exception:
        pencereler = []
    sonuc = []
    for baslik, surec in pencereler:
        if "ARYA" in baslik or surec in ("pythonw.exe", "python.exe"):
            continue
        uyg = UYGULAMA.get((surec or "").lower())
        m = DOSYA_ADI.search(baslik)
        ad = m.group(1).strip().lstrip("* ") if m else None
        if not ad and uyg in ("Excel", "Word", "PowerPoint"):
            ad = re.split(r"\s[-—]\s", baslik)[0].strip().lstrip("* ")
        if not ad or HASSAS_AD.search(ad) or HASSAS_AD.search(baslik):
            continue
        yol, nereden = _yolu_bul(y, ad)
        sonuc.append({"baslik": baslik, "uygulama": uyg or surec, "ad": ad, "yol": yol, "nereden": nereden,
                      "kaydedilmemis": baslik.startswith("*") or "kaydedilmedi" in baslik.lower()})
        if len(sonuc) >= azami:
            break
    return sonuc


# ================================================================ Excel kontrolü
_BIRIM = re.compile(r"(?i)\b\d+(?:[.,]\d+)?\s*(mm|cm|m|kg|g|gr|lt|l|ml|adet|m2|m²|m3|m³|tl|₺|usd|\$|eur|€)\b")
_TARIH_METIN = re.compile(r"^\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\s*$")


def excel_kontrol(yol, azami_satir=20000):
    """Kaynak dosyayı DEĞİŞTİRMEDEN Excel denetimi: başlıklar, boş alanlar, tekrar eden kayıtlar, formüller ve hata
    değerleri, metin olarak girilmiş sayılar, sayısal aykırılar, tarih biçimleri, birim karışıklığı.
    Döner: {"sayfalar": [...], "bulgular": [{"seviye", "baslik", "aciklama", "kaynak"}], "ozet"}"""
    from .belge_oku import sutun_harf, xlsx_oku
    yol = Path(yol)
    if yol.suffix.lower() == ".csv":
        return _csv_kontrol(yol)
    veri = xlsx_oku(yol)
    bulgular = []

    def ekle(seviye, baslik, aciklama, kaynak):
        bulgular.append({"seviye": seviye, "baslik": baslik, "aciklama": aciklama, "kaynak": kaynak})
    ozet_sayfa = []
    for s in veri["sayfalar"]:
        H = s["hucreler"]
        ad = s["ad"]
        if not H:
            ozet_sayfa.append({"ad": ad, "satir": 0, "sutun": 0})
            continue
        if s.get("kesildi"):
            ekle("bilgi", "Kısmi denetim", "Sayfa çok büyük; ilk hücreler denetlendi.", ad)
        # Başlık satırı: ilk 10 satırda metin hücresi en çok olan satır
        aday = max(range(1, min(10, s["maks_satir"]) + 1),
                   key=lambda r: sum(1 for c in range(1, s["maks_sutun"] + 1) if (H.get((r, c)) or {}).get("t") == "s"))
        basliklar = {c: str(H[(aday, c)]["v"]).strip() for c in range(1, s["maks_sutun"] + 1)
                     if (aday, c) in H and H[(aday, c)]["t"] == "s"}
        veri_sutunlari = sorted({c for (r, c) in H if r > aday})
        son_satir = min(s["maks_satir"], aday + azami_satir)
        satirlar = range(aday + 1, son_satir + 1)
        dolu_satirlar = [r for r in satirlar if any((r, c) in H for c in veri_sutunlari)]
        ozet_sayfa.append({"ad": ad, "baslik_satiri": aday, "satir": len(dolu_satirlar), "sutun": len(veri_sutunlari),
                           "basliklar": list(basliklar.values())[:30]})
        if not basliklar:
            ekle("uyari", "Başlık satırı yok", "İlk satırlarda sütun başlığı bulamadım; sütunların anlamı belirsiz.", ad)
        for c in veri_sutunlari:
            if c not in basliklar and sum(1 for r in dolu_satirlar if (r, c) in H) >= 3:
                ekle("uyari", "Başlıksız sütun", f"{sutun_harf(c)} sütununda veri var ama başlığı yok.", f"{ad}!{sutun_harf(c)}{aday}")
        sayac = Counter(sade(v) for v in basliklar.values() if v)
        for b, n in sayac.items():
            if n > 1:
                ekle("uyari", "Tekrarlanan başlık", f"'{b}' başlığı {n} kez geçiyor.", f"{ad}!{aday}. satır")
        # Sütun bazlı denetimler
        for c in veri_sutunlari:
            b = basliklar.get(c) or sutun_harf(c)
            hucreler = [(r, H[(r, c)]) for r in dolu_satirlar if (r, c) in H]
            bos = [r for r in dolu_satirlar if (r, c) not in H or H[(r, c)]["v"] in (None, "")]
            if hucreler and bos and len(bos) <= len(dolu_satirlar) * 0.5:
                ornek = ", ".join(f"{sutun_harf(c)}{r}" for r in bos[:6])
                ekle("uyari", "Boş hücre", f"'{b}' sütununda {len(bos)} boş hücre var (ör. {ornek}).", f"{ad}!{sutun_harf(c)}")
            turler = Counter(h["t"] for _, h in hucreler)
            sayilar = [(r, h["v"]) for r, h in hucreler if h["t"] == "n" and isinstance(h["v"], (int, float))]
            metin_sayi = [(r, h["v"]) for r, h in hucreler if h["t"] == "s" and re.fullmatch(r"\s*-?[\d.]+(,\d+)?\s*", str(h["v"]))]
            if sayilar and metin_sayi:
                ekle("uyari", "Metin olarak girilmiş sayı", f"'{b}' sütununda {len(metin_sayi)} sayı metin olarak yazılmış "
                     f"(ör. {sutun_harf(c)}{metin_sayi[0][0]} = '{metin_sayi[0][1]}'); toplamlara katılmaz.", f"{ad}!{sutun_harf(c)}")
            if turler.get("e"):
                hata = [(r, h["v"]) for r, h in hucreler if h["t"] == "e"]
                ekle("kritik", "Formül hatası", f"'{b}' sütununda {len(hata)} hata değeri var (ör. {sutun_harf(c)}{hata[0][0]} = "
                     f"{hata[0][1]}).", f"{ad}!{sutun_harf(c)}{hata[0][0]}")
            if len(sayilar) >= 8:
                degerler = sorted(v for _, v in sayilar)
                q1, q3 = degerler[len(degerler) // 4], degerler[3 * len(degerler) // 4]
                aralik = q3 - q1
                if aralik > 0:
                    aykiri = [(r, v) for r, v in sayilar if v > q3 + 6 * aralik or v < q1 - 6 * aralik]
                    if aykiri and len(aykiri) <= max(1, len(sayilar) // 20):
                        ekle("uyari", "Aykırı değer", f"'{b}' sütununda diğerlerinden çok farklı değer: "
                             + ", ".join(f"{sutun_harf(c)}{r} = {v:g}" for r, v in aykiri[:4]) + " (birim ya da basamak hatası olabilir).",
                             f"{ad}!{sutun_harf(c)}")
                negatif = [(r, v) for r, v in sayilar if v < 0]
                if negatif and len(negatif) <= 2 and re.search(r"(?i)fiyat|tutar|adet|miktar|kalınlık|kalinlik|ölçü|olcu|stok",
                                                               b):
                    ekle("uyari", "Negatif değer", f"'{b}' sütununda negatif değer: {sutun_harf(c)}{negatif[0][0]} = "
                         f"{negatif[0][1]:g}.", f"{ad}!{sutun_harf(c)}{negatif[0][0]}")
            # Tarihler
            tarihler = [(r, h) for r, h in hucreler if h["t"] == "d"]
            metin_tarih = [(r, h["v"]) for r, h in hucreler if h["t"] == "s" and _TARIH_METIN.match(str(h["v"]))]
            if tarihler and metin_tarih:
                ekle("uyari", "Karışık tarih biçimi", f"'{b}' sütununda {len(metin_tarih)} tarih metin olarak yazılmış "
                     f"(ör. {sutun_harf(c)}{metin_tarih[0][0]} = '{metin_tarih[0][1]}'); sıralama ve filtre bozulur.",
                     f"{ad}!{sutun_harf(c)}")
            for r, v in metin_tarih[:50]:
                mm = _TARIH_METIN.match(str(v))
                g, a = int(mm.group(1)), int(mm.group(2))
                if a > 12 or g > 31 or g == 0 or a == 0:
                    ekle("uyari", "Geçersiz tarih", f"{sutun_harf(c)}{r} = '{v}' geçerli bir gün.ay.yıl değil "
                         "(gün/ay yer değiştirmiş olabilir).", f"{ad}!{sutun_harf(c)}{r}")
                    break
            gelecek = [(r, h) for r, h in tarihler if h["tarih"] and h["tarih"].year > dt.date.today().year + 5]
            if gelecek:
                ekle("uyari", "Şüpheli tarih", f"{sutun_harf(c)}{gelecek[0][0]} tarihi {gelecek[0][1]['tarih']:%d.%m.%Y}.",
                     f"{ad}!{sutun_harf(c)}{gelecek[0][0]}")
            # Birim karışıklığı
            birimler = Counter(m.group(1).lower().replace("²", "2").replace("³", "3").replace("gr", "g")
                               for _, h in hucreler if h["t"] == "s" for m in _BIRIM.finditer(str(h["v"])))
            if len(birimler) >= 2 and sum(birimler.values()) >= 3:
                ekle("uyari", "Birim karışıklığı", f"'{b}' sütununda farklı birimler: " +
                     ", ".join(f"{k} ({n})" for k, n in birimler.most_common(4)) + ".", f"{ad}!{sutun_harf(c)}")
        # Tekrarlanan kayıtlar (bütün satır)
        imzalar = defaultdict(list)
        for r in dolu_satirlar:
            imza = tuple(str((H.get((r, c)) or {}).get("v", "")).strip().lower() for c in veri_sutunlari)
            if sum(1 for x in imza if x) >= 2:
                imzalar[imza].append(r)
        tekrar = [rs for rs in imzalar.values() if len(rs) > 1]
        if tekrar:
            ekle("uyari", "Tekrarlanan kayıt", f"{len(tekrar)} kayıt birden çok kez var (ör. satır " +
                 ", ".join(str(x) for x in tekrar[0][:4]) + ").", f"{ad}")
        # Formüller
        formuller = [(k, h) for k, h in H.items() if h.get("f")]
        if formuller:
            ozet_sayfa[-1]["formul"] = len(formuller)
            bos_sonuc = [(k, h) for k, h in formuller if h["v"] in (None, "")]
            if bos_sonuc and len(bos_sonuc) == len(formuller):
                ekle("bilgi", "Formül sonuçları kayıtlı değil", "Formüllerin hesaplanmış değerleri dosyada yok (dosya Excel'de "
                     "açılıp kaydedilmemiş olabilir); formül sonuçlarını kontrol edemedim.", ad)
            dis = [(k, h) for k, h in formuller if re.search(r"\[\d+\]|\.xls", h["f"] or "")]
            if dis:
                (r, c), h = dis[0]
                ekle("uyari", "Dış dosyaya bağlantı", f"{len(dis)} formül başka bir dosyaya bağlı (ör. {sutun_harf(c)}{r}); "
                     "dosya taşınınca değerler bozulabilir.", f"{ad}!{sutun_harf(c)}{r}")
    say = Counter(b["seviye"] for b in bulgular)
    ozet = (f"{yol.name}: {len(veri['sayfalar'])} sayfa denetlendi; " +
            (", ".join(f"{n} {ad}" for ad, n in (("kritik", say.get("kritik", 0)), ("kontrol", say.get("uyari", 0)),
                                                 ("bilgi", say.get("bilgi", 0))) if n) or "belirgin bir sorun bulmadım") +
            ". Kaynak dosyayı değiştirmedim.")
    return {"sayfalar": ozet_sayfa, "bulgular": bulgular, "ozet": ozet}


def _csv_kontrol(yol):
    import csv
    ham = Path(yol).read_bytes()[:20_000_000]
    for kod in ("utf-8-sig", "cp1254", "latin-1"):
        try:
            metin = ham.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    ayrac = ";" if metin.count(";") > metin.count(",") else ","
    satirlar = list(csv.reader(metin.splitlines(), delimiter=ayrac))
    bulgular = []
    if not satirlar:
        return {"sayfalar": [], "bulgular": [], "ozet": "CSV boş."}
    n = len(satirlar[0])
    bozuk = [i + 1 for i, s in enumerate(satirlar) if s and len(s) != n]
    if bozuk:
        bulgular.append({"seviye": "uyari", "baslik": "Sütun sayısı tutarsız", "aciklama": f"{len(bozuk)} satırda sütun sayısı "
                         f"başlıktan farklı (ör. satır {bozuk[0]}).", "kaynak": Path(yol).name})
    tekrar = Counter(tuple(s) for s in satirlar[1:] if any(s))
    t = [k for k, v in tekrar.items() if v > 1]
    if t:
        bulgular.append({"seviye": "uyari", "baslik": "Tekrarlanan kayıt", "aciklama": f"{len(t)} satır birden çok kez var.",
                         "kaynak": Path(yol).name})
    return {"sayfalar": [{"ad": Path(yol).name, "satir": len(satirlar) - 1, "sutun": n, "basliklar": satirlar[0][:30]}],
            "bulgular": bulgular, "ozet": f"{Path(yol).name}: {len(satirlar) - 1} satır; {len(bulgular)} bulgu."}


# ================================================================ Word / PDF: özet, kararlar, karşılaştırma
_ISLEV_SOZ = {"ve", "ile", "bu", "şu", "o", "da", "de", "ki", "için", "gibi", "daha", "en", "çok", "her", "bir", "veya", "ya", "ama",
              "ancak", "hem", "ne", "mi", "olan", "yeni", "tüm", "bütün", "bazı", "sonra", "önce", "kadar", "göre"}


def turkce_harf_birlestir(p):
    """Bazı PDF'lerde Türkçe harfler ayrı glif olarak çıkar: 'de ğ erler', 'Yeni ü rün', 'ölçülmü ş tür'.
    6.2 (B28): eskiden harf her iki yana birleştiriliyordu ('ve ş irket' → 'veşirket'). Şimdi: ğ sözcük başında olmadığından
    iki yana; diğer harfler, soldaki parça bir işlev sözcüğü (ve, bu, ile…) ya da büyük harfle başlayan tam sözcükse yalnız sağa,
    değilse iki yana birleştirilir. Büyük harfli yazım ('DE Ğ ERLER') da düzeltilir. Sözlük olmadan her durum çözülemez."""
    p = re.sub(r"(?<=[A-ZÇĞİÖŞÜ]) ([ĞŞİÇÖÜ]) (?=[A-ZÇĞİÖŞÜ]{2})", r"\1", p)
    p = re.sub(r"(?<=[a-zçğıöşü]) ([ğĞ]) (?=[a-zçğıöşü])", r"\1", p)

    def bir(m):
        sol, harf, sag = m.group(1), m.group(2), m.group(3)
        if sol.lower() in _ISLEV_SOZ or sol[:1].isupper() or "'" in sol:
            return f"{sol} {harf}{sag}"
        return f"{sol}{harf}{sag}"
    onceki = None
    while onceki != p:
        onceki = p
        p = re.sub(r"(\b[\wçğıöşüÇĞİÖŞÜ']+) ([şıçöüŞÇÖÜ]) ([a-zçğıöşü]+)", bir, p, count=1)
    return p


def belge_metni(yol):
    """[(bolum_basligi_ya_da_sayfa, paragraf)] ve başlık listesi."""
    yol = Path(yol)
    uz = yol.suffix.lower()
    if uz == ".docx":
        from .belge_oku import docx_oku
        d = docx_oku(yol)
        bolum, sonuc, basliklar = "", [], []
        for p in d["paragraflar"]:
            if p["seviye"]:
                bolum = p["metin"]
                basliklar.append((p["seviye"], p["metin"]))
            else:
                sonuc.append((bolum or "Giriş", p["metin"]))
        for t in d["tablolar"]:
            for r in t:
                if any(r):
                    sonuc.append((bolum or "Tablo", " | ".join(r)))
        return sonuc, basliklar
    if uz == ".pptx":
        from .belge_oku import pptx_oku
        sonuc, basliklar = [], []
        for s in pptx_oku(yol):
            basliklar.append((1, f"Slayt {s['no']}: {s['baslik']}"))
            for m in s["metinler"]:
                sonuc.append((f"Slayt {s['no']}", m))
        return sonuc, basliklar
    from .icerik import cikar
    sonuc = []
    for no, m in cikar(yol):
        for p in re.split(r"\n\s*\n|(?<=[.!?])\s*\n", m or ""):
            p = re.sub(r"\s+", " ", p).strip()
            # Bazı PDF'lerde Türkçe harfler ayrı glif olarak çıkar: "de ğ erler" → "değerler" (6.1 gerçek katalog bulgusu).
            # Tek başına ğ/ş/ı/ç/ö/ü Türkçede sözcük olmadığından iki harf arasındaki bu boşluklar güvenle birleştirilir.
            p = turkce_harf_birlestir(p)
            if len(p) > 3:
                sonuc.append((f"Sayfa {no}", p))
    return sonuc, []


_KARAR = re.compile(r"(?i)\b(karar|kararlaştır|onaylan|onaylandı|kabul edil|reddedil|benimsen|yapılacak|yapılmasına|"
                    r"sorumlu|teslim|son tarih|termin|hedef|bütçe|ertelen|iptal|seçildi|uygulanacak|başlatılacak|"
                    r"tamamlanacak|gönderilecek|hazırlanacak|decided|agreed|approved|action item|deadline)\w*")
_GOREV_AKTIF = re.compile(r"(?i)\b\w{3,}(ecek|acak)(tir|tır|ler|lar|lerdir|lardır)?\b")
_TERMIN = re.compile(r"(?i)\bkadar\b|\b(pazartesi|salı|çarşamba|perşembe|cuma|cumartesi|pazar)\w*|\b(bu|gelecek|önümüzdeki) (hafta|ay)\w*")
_TARIH = re.compile(r"(?i)\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b|\b\d{1,2}\s+(ocak|şubat|mart|nisan|mayıs|haziran|temmuz|"
                    r"ağustos|eylül|ekim|kasım|aralık)\b")


def cumlelere_bol(metin):
    return [c.strip() for c in re.split(r"(?<=[.!?…])\s+(?=[A-ZÇĞİÖŞÜ0-9\"“(])", metin or "") if len(c.strip()) > 2]


def kararlari_cikar(parcalar, azami=40):
    """Karar / görev / tarih içeren cümleler — AYNEN alıntılanır (yeniden yazılmaz). [{"cumle", "kaynak", "tarih", "tur"}]"""
    sonuc, goruldu = [], set()
    for kaynak, p in parcalar:
        for c in cumlelere_bol(p):
            aktif_gorev = bool(_GOREV_AKTIF.search(c) and (_TERMIN.search(c) or _TARIH.search(c)))  # "X cumaya kadar gönderecek"
            if (_KARAR.search(c) or aktif_gorev) and sade(c) not in goruldu and len(c) < 400:
                goruldu.add(sade(c))
                tur = "Görev / sorumluluk" if aktif_gorev or re.search(r"(?i)sorumlu|yapılacak|hazırlanacak|gönderilecek|tamamlanacak|"
                                                                       r"başlatılacak|action", c) else \
                    "Tarih / termin" if re.search(r"(?i)teslim|son tarih|termin|deadline", c) else "Karar"
                sonuc.append({"cumle": c, "kaynak": kaynak, "tarih": ", ".join(m.group(0) for m in _TARIH.finditer(c)) or "",
                              "tur": tur})
                if len(sonuc) >= azami:
                    return sonuc
    return sonuc


def ozetle(parcalar, basliklar=(), cumle_sayisi=7):
    """Yönetici özeti — ÇIKARIMSAL: belgenin kendi cümlelerinden puanla seçilir (yeni bilgi üretilmez, sayı uydurulmaz).
    Döner: {"ozet": [cümle], "anahtar_sayilar": [(cümle parçası)], "bolumler": [başlık]}"""
    cumleler = []
    for i, (kaynak, p) in enumerate(parcalar):
        for c in cumlelere_bol(p):
            if 25 <= len(c) <= 320:
                cumleler.append((i, kaynak, c))
    if not cumleler:
        return {"ozet": [], "anahtar_sayilar": [], "bolumler": [b for _, b in basliklar]}
    sozcuk = Counter(w for _, _, c in cumleler for w in re.findall(r"[a-zçğıöşü]{4,}", c.lower()))
    yaygin = {w for w, _ in sozcuk.most_common(8)}

    def puan(item):
        i, _, c = item
        p = sum(sozcuk[w] for w in set(re.findall(r"[a-zçğıöşü]{4,}", c.lower())) if w not in yaygin) / (1 + len(c) / 120)
        if re.search(r"\d", c):
            p *= 1.3
        if _KARAR.search(c):
            p *= 1.5
        if re.search(r"(?i)sonuç|özet|amaç|hedef|öneri|risk|sorun|eksik|tamamlan", c):
            p *= 1.4
        if i < 3:
            p *= 1.2
        return p
    secilen = sorted(sorted(cumleler, key=puan, reverse=True)[:cumle_sayisi], key=lambda x: x[0])
    sayilar = [c for _, _, c in cumleler if re.search(r"\d+(?:[.,]\d+)?\s*(%|tl|₺|usd|eur|adet|gün|ay|kg|m2|m²|mm|cm)", c.lower())][:8]
    return {"ozet": [f"{c} ({k})" for _, k, c in secilen], "anahtar_sayilar": sayilar,
            "bolumler": [b for _, b in basliklar][:25]}


def surum_karsilastir(eski, yeni):
    """İki belge sürümü: eklenen / çıkarılan / değişen paragraflar ve DEĞİŞEN SAYILAR. Kaynaklar değiştirilmez."""
    a, _ = belge_metni(eski)
    b, _ = belge_metni(yeni)
    A = [p for _, p in a]
    B = [p for _, p in b]
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
    eklenen, cikan, degisen = [], [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "insert":
            eklenen += B[j1:j2]
        elif op == "delete":
            cikan += A[i1:i2]
        elif op == "replace":
            for k in range(max(i2 - i1, j2 - j1)):
                e = A[i1 + k] if i1 + k < i2 else None
                y_ = B[j1 + k] if j1 + k < j2 else None
                if e and y_ and difflib.SequenceMatcher(None, e, y_).ratio() > 0.5:
                    degisen.append((e, y_))
                    continue
                if e:
                    cikan.append(e)
                if y_:
                    eklenen.append(y_)
    sayi_degisim = []
    for e, y_ in degisen:
        se = re.findall(r"\d+(?:[.,]\d+)?", e)
        sy = re.findall(r"\d+(?:[.,]\d+)?", y_)
        if se != sy:
            sayi_degisim.append({"eski": e[:300], "yeni": y_[:300], "eski_sayilar": se[:10], "yeni_sayilar": sy[:10]})
    return {"eklenen": eklenen, "cikan": cikan, "degisen": degisen, "sayi_degisimi": sayi_degisim,
            "benzerlik": round(sm.ratio(), 3)}


# ================================================================ PowerPoint
_ETIKET_SAYI = re.compile(r"([A-Za-zÇĞİÖŞÜçğıöşü][\wÇĞİÖŞÜçğıöşü .\-/()]{2,40}?)\s*[:=–-]\s*(-?\d+(?:[.,]\d+)*)\s*"
                          r"(%|tl|₺|usd|\$|eur|€|adet|m2|m²|kg|ton|mm|cm|m|gün|yıl|ülke|bayi|kişi|milyon|bin)?", re.I)


def sunum_tutarlilik(slaytlar):
    """Aynı etiketle (ör. 'İhracat ülke sayısı: 45') farklı slaytlarda farklı değer verilmiş mi?
    Döner: {"celiskiler": [{"etiket", "degerler", "aciklama", "kaynak"}], "sayili_etiket": n}"""
    gorulen = defaultdict(list)
    ozgun = {}
    for s in slaytlar:
        parcalar = [s.get("baslik") or ""] + s.get("metinler", []) + [" : ".join(r) for t in s.get("tablolar", []) for r in t if len(r) >= 2]
        for p in parcalar:
            for m in _ETIKET_SAYI.finditer(p):
                etiket = sade(m.group(1)).strip()
                if len(etiket) < 4 or re.fullmatch(r"(slayt|sayfa|madde|adim|bolum)\s*\d*", etiket):
                    continue
                ozgun.setdefault(etiket, m.group(1).strip())
                deger = m.group(2).replace(".", "").replace(",", ".") if re.search(r"\d\.\d{3}", m.group(2)) else m.group(2).replace(",", ".")
                gorulen[etiket].append((s["no"], deger, (m.group(3) or "").lower()))
    celiski = []
    for etiket, liste in gorulen.items():
        degerler = {(d, b) for _, d, b in liste}
        if len({d for d, _ in degerler}) > 1:
            celiski.append({"etiket": ozgun.get(etiket, etiket), "degerler": liste,
                            "aciklama": f"'{ozgun.get(etiket, etiket)}' için farklı değerler: " + "; ".join(f"slayt {n}: {d} {b}".strip() for n, d, b in liste[:6]),
                            "kaynak": "Slaytlar " + ", ".join(str(n) for n in sorted({n for n, _, _ in liste}))})
    return {"celiskiler": celiski, "sayili_etiket": len(gorulen)}


def sunum_notlari(slaytlar):
    """Sayfa sayfa anlatım notu TASLAĞI — yalnız slaytın kendi metninden; slayttaki sayılar aynen korunur, yeni sayı
    ya da iddia eklenmez. [{"no", "baslik", "not", "sayilar", "mevcut_not"}]"""
    sonuc = []
    for s in slaytlar:
        maddeler = [m for m in s.get("metinler", []) if m and m != s.get("baslik")]
        sayilar = sorted({m.group(0).strip() for t in maddeler for m in re.finditer(r"-?\d+(?:[.,]\d+)*\s*(%|tl|₺|adet|m2|m²|kg|"
                                                                                        r"mm|cm|yıl|ülke|bayi)?", t, re.I)
                          if m.group(0).strip()})
        baslik = s.get("baslik") or (maddeler[0] if maddeler else f"Slayt {s['no']}")
        govde = [f"Bu slaytta “{baslik}” konusunu anlatıyorum."]
        if maddeler:
            govde.append("Öne çıkaracağım noktalar: " + "; ".join(m.rstrip(".") for m in maddeler[:5]) + ".")
        if s.get("tablolar"):
            govde.append("Tablodaki değerleri slayttaki gibi okuyorum; yorum katmıyorum.")
        if sayilar:
            govde.append("Söylenecek sayılar (slayttaki gibi): " + ", ".join(sayilar[:8]) + ".")
        if s.get("gorsel_sayisi") and not maddeler:
            govde.append("Bu slayt görsel ağırlıklı; görselin ne gösterdiğini kendin anlat (ARYA görseli yorumlamadı).")
        sonuc.append({"no": s["no"], "baslik": baslik, "not": " ".join(govde), "sayilar": sayilar, "mevcut_not": s.get("notlar") or ""})
    return sonuc


# ================================================================ Rapor üretimi (Evrak Üretim Atölyesi ile)
def rapor_klasoru(y=None):
    from .yollar import KOK
    k = KOK / "raporlar" / "ekran_arkadasim" / dt.datetime.now().strftime("%Y-%m-%d")
    k.mkdir(parents=True, exist_ok=True)
    return k


def rapor_uret(baslik, alt, bolumler, excel=None, ad=None, pdf=False):
    """bolumler: belge blokları listesi. Döner: belge_seti sonucu."""
    from .belge_yaz import belge_seti
    bloklar = [{"t": "kapak", "baslik": baslik, "alt": alt, "tarih": dt.datetime.now().strftime("%d.%m.%Y %H:%M"),
                "hazirlayan": "ARYA Ekran Arkadaşım", "aciklama": "Kaynak dosya değiştirilmedi; bu rapor ayrı bir dosyadır."}]
    bloklar += bolumler
    return belge_seti(rapor_klasoru(), ad or baslik, bloklar, excel=excel, pdf=pdf, baslik=baslik)


def excel_raporu(yol):
    r = excel_kontrol(yol)
    sev = {"kritik": "Kritik sorun", "uyari": "Kontrol gerekiyor", "bilgi": "Bilgi"}
    satirlar = [[sev.get(b["seviye"], b["seviye"]), b["baslik"], b["aciklama"], b["kaynak"]] for b in r["bulgular"]]
    bloklar = [{"t": "h1", "metin": "Özet"}, {"t": "p", "metin": r["ozet"]},
               {"t": "tablo", "basliklar": ["Sayfa", "Başlık satırı", "Kayıt", "Sütun", "Formül"],
                "satirlar": [[s["ad"], s.get("baslik_satiri", ""), s.get("satir", 0), s.get("sutun", 0), s.get("formul", 0)]
                             for s in r["sayfalar"]]},
               {"t": "h1", "metin": "Bulgular"},
               {"t": "tablo", "basliklar": ["Durum", "Bulgu", "Açıklama", "Konum"], "satirlar": satirlar, "durum_sutunu": 0,
                "bos": "Belirgin bir sorun bulmadım."},
               {"t": "kaynaklar", "ogeler": [{"ad": Path(yol).name, "yol": str(yol), "aciklama": "denetlenen dosya (değiştirilmedi)"}]}]
    excel = [{"ad": "Bulgular", "basliklar": ["Durum", "Bulgu", "Açıklama", "Konum"], "satirlar": satirlar, "durum_sutunu": 0,
              "genislik": [18, 26, 90, 22]}]
    return r, rapor_uret(f"Tablo kontrolü: {Path(yol).stem}", Path(yol).name, bloklar, excel=excel)


def belge_raporu(yol, kip="ozet"):
    """kip: 'ozet' (yönetici özeti + kararlar) | 'karar' (yalnız kararlar)."""
    parcalar, basliklar = belge_metni(yol)
    if not parcalar:
        return {"ozet": f"{Path(yol).name} içinde okunabilir metin bulamadım (taranmış PDF olabilir; bu bilgisayarda metin "
                        "tanıma yok)."}, []
    oz = ozetle(parcalar, basliklar)
    kararlar = kararlari_cikar(parcalar)
    bloklar = []
    if kip == "ozet":
        bloklar += [{"t": "h1", "metin": "Yönetici özeti"},
                    {"t": "not", "tur": "bilgi", "metin": "Bu özet belgenin KENDİ cümlelerinden seçildi; yeni bilgi ya da sayı "
                                                          "eklenmedi. Parantez içi, cümlenin geçtiği bölüm/sayfadır."},
                    {"t": "madde", "ogeler": oz["ozet"]}]
        if oz["anahtar_sayilar"]:
            bloklar += [{"t": "h2", "metin": "Belgedeki önemli sayılar (aynen)"}, {"t": "madde", "ogeler": oz["anahtar_sayilar"]}]
        if oz["bolumler"]:
            bloklar += [{"t": "h2", "metin": "Belgenin bölümleri"}, {"t": "madde", "ogeler": oz["bolumler"]}]
    bloklar += [{"t": "h1", "metin": "Kararlar, görevler ve tarihler"},
                {"t": "tablo", "basliklar": ["Tür", "Cümle (aynen)", "Tarih", "Kaynak"],
                 "satirlar": [[k["tur"], k["cumle"], k["tarih"], k["kaynak"]] for k in kararlar],
                 "bos": "Karar ya da görev ifadesi bulamadım."},
                {"t": "kaynaklar", "ogeler": [{"ad": Path(yol).name, "yol": str(yol), "aciklama": "incelenen belge (değiştirilmedi)"}]}]
    excel = [{"ad": "Kararlar", "basliklar": ["Tür", "Cümle", "Tarih", "Kaynak"],
              "satirlar": [[k["tur"], k["cumle"], k["tarih"], k["kaynak"]] for k in kararlar], "genislik": [20, 100, 18, 18]}]
    baslik = ("Yönetici özeti: " if kip == "ozet" else "Kararlar: ") + Path(yol).stem
    return {"ozet": oz, "kararlar": kararlar}, rapor_uret(baslik, Path(yol).name, bloklar, excel=excel)


def karsilastirma_raporu(eski, yeni):
    f = surum_karsilastir(eski, yeni)
    bloklar = [{"t": "h1", "metin": "Özet"},
               {"t": "p", "metin": f"Benzerlik %{f['benzerlik'] * 100:.0f}. {len(f['eklenen'])} paragraf eklenmiş, {len(f['cikan'])} "
                                   f"çıkarılmış, {len(f['degisen'])} değişmiş; {len(f['sayi_degisimi'])} paragrafta SAYI değişmiş."}]
    if f["sayi_degisimi"]:
        bloklar += [{"t": "not", "tur": "uyari", "metin": "Sayı değişikliklerini kaynağıyla tek tek kontrol et."},
                    {"t": "h1", "metin": "Sayısı değişen paragraflar"},
                    {"t": "tablo", "basliklar": ["Eski", "Yeni"], "satirlar": [[x["eski"], x["yeni"]] for x in f["sayi_degisimi"]]}]
    bloklar += [{"t": "h1", "metin": "Değişen paragraflar"},
                {"t": "tablo", "basliklar": ["Eski", "Yeni"], "satirlar": [[e[:400], y_[:400]] for e, y_ in f["degisen"][:150]],
                 "bos": "Değişen paragraf yok."},
                {"t": "h1", "metin": "Eklenenler"}, {"t": "madde", "ogeler": [x[:400] for x in f["eklenen"][:150]] or ["Yok."]},
                {"t": "h1", "metin": "Çıkarılanlar"}, {"t": "madde", "ogeler": [x[:400] for x in f["cikan"][:150]] or ["Yok."]},
                {"t": "kaynaklar", "ogeler": [{"ad": Path(eski).name, "yol": str(eski), "aciklama": "eski sürüm"},
                                              {"ad": Path(yeni).name, "yol": str(yeni), "aciklama": "yeni sürüm"}]}]
    return f, rapor_uret(f"Sürüm karşılaştırması: {Path(yeni).stem}", f"{Path(eski).name} → {Path(yeni).name}", bloklar)


def sunum_raporu(yol, kip="tutarlilik"):
    from .belge_oku import pptx_oku
    sl = pptx_oku(yol)
    if kip == "notlar":
        notlar = sunum_notlari(sl)
        bloklar = [{"t": "not", "tur": "bilgi", "metin": "Notlar yalnız slaytların kendi metninden hazırlandı; sayılar slayttaki gibi. "
                                                         "Sunumun kendisi değiştirilmedi."}]
        for n in notlar:
            bloklar += [{"t": "h2", "metin": f"Slayt {n['no']}: {n['baslik']}"}, {"t": "p", "metin": n["not"]}]
            if n["mevcut_not"]:
                bloklar.append({"t": "p", "metin": "Sunumdaki mevcut not: " + n["mevcut_not"]})
        bloklar.append({"t": "kaynaklar", "ogeler": [{"ad": Path(yol).name, "yol": str(yol), "aciklama": "sunum (değiştirilmedi)"}]})
        return notlar, rapor_uret(f"Anlatım notları: {Path(yol).stem}", f"{len(sl)} slayt", bloklar)
    t = sunum_tutarlilik(sl)
    bloklar = [{"t": "h1", "metin": "Veri tutarlılığı"},
               {"t": "p", "metin": f"{len(sl)} slayt, sayı içeren {t['sayili_etiket']} etiket incelendi; {len(t['celiskiler'])} "
                                   "etikette farklı değer bulundu."},
               {"t": "tablo", "basliklar": ["Etiket", "Değerler", "Slaytlar"], "satirlar":
                   [[c["etiket"], "; ".join(f"{d} {b}".strip() for _, d, b in c["degerler"]), c["kaynak"]] for c in t["celiskiler"]],
                "bos": "Aynı etikete farklı değer verilen bir yer bulmadım. (Yalnız 'etiket: sayı' biçimindeki ifadeler karşılaştırıldı.)"},
               {"t": "kaynaklar", "ogeler": [{"ad": Path(yol).name, "yol": str(yol), "aciklama": "sunum (değiştirilmedi)"}]}]
    return t, rapor_uret(f"Sunum veri kontrolü: {Path(yol).stem}", f"{len(sl)} slayt", bloklar)
