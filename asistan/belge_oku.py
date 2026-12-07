"""ARYA 6 — belgelerin YAPISINI okur (yalnız okur, hiçbir dosyayı değiştirmez):
Excel hücreleri (tür, formül, tarih), PowerPoint slaytları (başlık, metin, tablo, not), Word paragrafları (başlık
düzeyi) ve tabloları, PDF sayfaları (metin, sayfa/kesim kutuları, metin konumları, gömülü görseller),
görsel dosya başlıkları (piksel, DPI, renk modu) ve video bilgileri (süre, çözünürlük, kare hızı, ses).
Ek kütüphane: yalnız ARYA'nın zaten taşıdığı pypdf (vendor) ve faster-whisper ile gelen PyAV."""

import datetime as dt
import html as _html
import logging
import re
import struct
import zipfile
from pathlib import Path

from . import icerik as _icerik  # noqa: F401  (pypdf yolunu sys.path'e ekler)

log = logging.getLogger("arya.belge_oku")


class OkunamadiHatasi(Exception):
    pass


def _xml_metin(parca):
    return _html.unescape("".join(re.findall(r"<(?:a|w):t(?:\s[^>]*)?>(.*?)</(?:a|w):t>", parca, re.S)))


# ================================================================ Excel
_TARIH_YERLESIK = set(range(14, 23)) | {45, 46, 47}


def _sutun_no(harf):
    n = 0
    for c in harf:
        n = n * 26 + (ord(c) - 64)
    return n


def sutun_harf(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _seri_tarih(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if not (1 <= x < 2958466):
        return None
    return dt.datetime(1899, 12, 30) + dt.timedelta(days=x)


def xlsx_oku(yol, azami_hucre=250_000):
    """Döner: {"sayfalar": [{"ad", "hucreler": {(satir, sutun): {"v", "t", "f", "tarih"}}, "maks_satir",
    "maks_sutun", "kesildi"}]}. t: s (metin) | n (sayı) | b (mantık) | e (hata) | d (tarih)."""
    yol = Path(yol)
    try:
        z = zipfile.ZipFile(yol)
    except zipfile.BadZipFile:
        raise OkunamadiHatasi("Bu Excel dosyası açılamadı (eski .xls biçimi ya da bozuk dosya olabilir).")
    with z:
        adlar = z.namelist()
        paylasilan = []
        if "xl/sharedStrings.xml" in adlar:
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", "ignore")
            for si in re.findall(r"<si>(.*?)</si>", xml, re.S):
                paylasilan.append(_html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))))
        # Tarih biçimli stiller
        tarih_stil = set()
        if "xl/styles.xml" in adlar:
            st = z.read("xl/styles.xml").decode("utf-8", "ignore")
            ozel = {int(m.group(1)): _html.unescape(m.group(2)) for m in
                    re.finditer(r'<numFmt numFmtId="(\d+)" formatCode="([^"]*)"', st)}
            xfs = re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", st, re.S)
            if xfs:
                for i, xf in enumerate(re.findall(r"<xf\b[^>]*", xfs.group(1))):
                    m = re.search(r'numFmtId="(\d+)"', xf)
                    nf = int(m.group(1)) if m else 0
                    kod = re.sub(r'"[^"]*"|\[[^\]]*\]', "", ozel.get(nf, "")).lower()
                    if nf in _TARIH_YERLESIK or (nf in ozel and re.search(r"[dy]", kod) and "0" not in kod.replace("00", "")):
                        tarih_stil.add(i)
        sayfa_adlari = []
        if "xl/workbook.xml" in adlar:
            wb = z.read("xl/workbook.xml").decode("utf-8", "ignore")
            rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "ignore") if "xl/_rels/workbook.xml.rels" in adlar else ""
            hedef = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship [^>]*Id="([^"]+)"[^>]*Target="([^"]+)"', rels)}
            hedef.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship [^>]*Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
            for m in re.finditer(r"<sheet\b([^>]*)/?>", wb):
                ad = re.search(r'name="([^"]*)"', m.group(1))
                rid = re.search(r'r:id="([^"]*)"', m.group(1))
                t = hedef.get(rid.group(1)) if rid else None
                if ad and t:
                    t = t.lstrip("/")
                    sayfa_adlari.append((_html.unescape(ad.group(1)), t if t.startswith("xl/") else "xl/" + t))
        if not sayfa_adlari:
            sayfa_adlari = [(f"Sayfa{i}", n) for i, n in enumerate(sorted(a for a in adlar if re.match(r"xl/worksheets/sheet\d+\.xml", a)), 1)]
        sonuc = []
        toplam = 0
        for ad, parca in sayfa_adlari:
            if parca not in adlar:
                continue
            xml = z.read(parca).decode("utf-8", "ignore")
            hucreler, kesildi = {}, False
            for m in re.finditer(r'<c r="([A-Z]+)(\d+)"([^>]*?)(?:/>|>(.*?)</c>)', xml, re.S):
                if toplam >= azami_hucre:
                    kesildi = True
                    break
                sutun, satir, nit, govde = _sutun_no(m.group(1)), int(m.group(2)), m.group(3), m.group(4) or ""
                t = re.search(r'\bt="(\w+)"', nit)
                t = t.group(1) if t else "n"
                s = re.search(r'\bs="(\d+)"', nit)
                stil = int(s.group(1)) if s else 0
                f = re.search(r"<f[^>]*>(.*?)</f>", govde, re.S)
                f_paylasim = re.search(r"<f[^>]*/>", govde)
                v = re.search(r"<v>(.*?)</v>", govde, re.S)
                ic = re.search(r"<is>(.*?)</is>", govde, re.S)
                deger = None
                if t == "s" and v:
                    try:
                        deger = paylasilan[int(v.group(1))]
                    except (ValueError, IndexError):
                        deger = v.group(1)
                    t = "s"
                elif t == "inlineStr" and ic:
                    deger, t = _html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", ic.group(1), re.S))), "s"
                elif t == "str":
                    deger, t = (_html.unescape(v.group(1)) if v else ""), "s"
                elif t == "b":
                    deger = (v.group(1) == "1") if v else None
                elif t == "e":
                    deger = _html.unescape(v.group(1)) if v else "#HATA"
                elif v:
                    try:
                        deger = float(v.group(1))
                        if deger.is_integer() and abs(deger) < 1e15:
                            deger = int(deger)
                    except ValueError:
                        deger = v.group(1)
                tarih = None
                if t == "n" and stil in tarih_stil and isinstance(deger, (int, float)):
                    tarih = _seri_tarih(deger)
                    if tarih:
                        t = "d"
                formul = _html.unescape(f.group(1)) if f else ("(paylaşılan formül)" if f_paylasim else None)
                if deger in (None, "") and not formul:
                    continue
                hucreler[(satir, sutun)] = {"v": deger, "t": t, "f": formul, "tarih": tarih}
                toplam += 1
            ms = max((k[0] for k in hucreler), default=0)
            mc = max((k[1] for k in hucreler), default=0)
            sonuc.append({"ad": ad, "hucreler": hucreler, "maks_satir": ms, "maks_sutun": mc, "kesildi": kesildi})
    return {"sayfalar": sonuc}


# ================================================================ PowerPoint
def pptx_oku(yol):
    """[{"no", "baslik", "metinler": [paragraf], "tablolar": [[[hücre]]], "notlar", "gorsel_sayisi"}] — sunumdaki sırayla."""
    try:
        z = zipfile.ZipFile(yol)
    except zipfile.BadZipFile:
        raise OkunamadiHatasi("Bu sunum açılamadı (eski .ppt biçimi ya da bozuk dosya olabilir).")
    with z:
        adlar = z.namelist()
        sira = []
        if "ppt/presentation.xml" in adlar and "ppt/_rels/presentation.xml.rels" in adlar:
            pr = z.read("ppt/presentation.xml").decode("utf-8", "ignore")
            rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "ignore")
            hedef = {}
            for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
                i = re.search(r'Id="([^"]+)"', m.group(1))
                t = re.search(r'Target="([^"]+)"', m.group(1))
                if i and t:
                    hedef[i.group(1)] = "ppt/" + t.group(1).lstrip("/").replace("../", "")
            for m in re.finditer(r"<p:sldId\b[^>]*r:id=\"([^\"]+)\"", pr):
                if hedef.get(m.group(1)) in adlar:
                    sira.append(hedef[m.group(1)])
        if not sira:
            sira = sorted((n for n in adlar if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                          key=lambda n: int(re.findall(r"\d+", n)[-1]))
        sonuc = []
        for no, ad in enumerate(sira, 1):
            xml = z.read(ad).decode("utf-8", "ignore")
            baslik = ""
            for sp in re.findall(r"<p:sp>(.*?)</p:sp>", xml, re.S):
                if re.search(r'<p:ph[^>]*type="(title|ctrTitle)"', sp):
                    baslik = " ".join(_xml_metin(p) for p in re.findall(r"<a:p>(.*?)</a:p>", sp, re.S)).strip()
                    break
            tablolar = []
            for tb in re.findall(r"<a:tbl>(.*?)</a:tbl>", xml, re.S):
                tablolar.append([[_xml_metin(tc).strip() for tc in re.findall(r"<a:tc\b[^>]*>(.*?)</a:tc>", tr, re.S)]
                                 for tr in re.findall(r"<a:tr\b[^>]*>(.*?)</a:tr>", tb, re.S)])
            tablosuz = re.sub(r"<a:tbl>.*?</a:tbl>", "", xml, flags=re.S)
            metinler = [t for t in (_xml_metin(p).strip() for p in re.findall(r"<a:p>(.*?)</a:p>", tablosuz, re.S)) if t]
            notlar = ""
            rel = ad.replace("slides/", "slides/_rels/") + ".rels"
            if rel in adlar:
                r = z.read(rel).decode("utf-8", "ignore")
                m = re.search(r'Target="\.\./notesSlides/(notesSlide\d+\.xml)"', r)
                if m and f"ppt/notesSlides/{m.group(1)}" in adlar:
                    nx = z.read(f"ppt/notesSlides/{m.group(1)}").decode("utf-8", "ignore")
                    gövde = [sp for sp in re.findall(r"<p:sp>(.*?)</p:sp>", nx, re.S) if 'type="body"' in sp]
                    notlar = "\n".join(_xml_metin(p).strip() for sp in gövde for p in re.findall(r"<a:p>(.*?)</a:p>", sp, re.S)).strip()
            # 6.2 (B27): grafik verisi (başlık, kategoriler, seriler), gizli slayt, görsel alternatif metni
            grafikler = []
            if rel in adlar:
                r = z.read(rel).decode("utf-8", "ignore")
                rid_hedef = {m.group(1): m.group(2) for m in re.finditer(r'Id="([^"]+)"[^>]*Target="\.\./charts/(chart\d+\.xml)"', r)}
                rid_hedef.update({m.group(2): m.group(1) for m in re.finditer(r'Target="\.\./charts/(chart\d+\.xml)"[^>]*Id="([^"]+)"', r)})
                for rid in re.findall(r'<c:chart\b[^>]*r:id="([^"]+)"', xml):
                    hedef = f"ppt/charts/{rid_hedef.get(rid, '')}"
                    if hedef in adlar:
                        grafikler.append(_pptx_grafik(z.read(hedef).decode("utf-8", "ignore")))
            gorseller = []
            for pic in re.findall(r"<p:pic>(.*?)</p:pic>", xml, re.S):
                m = re.search(r'<p:cNvPr\b[^>]*?(?:descr="([^"]*)")?[^>]*?/?>', pic)
                d = re.search(r'descr="([^"]*)"', pic)
                gorseller.append(_html.unescape(d.group(1)).strip() if d else "")
            sonuc.append({"no": no, "baslik": baslik, "metinler": metinler, "tablolar": tablolar, "notlar": notlar,
                          "gorsel_sayisi": len(re.findall(r"<p:pic>", xml)), "grafikler": grafikler, "gorsel_aciklamalari": gorseller,
                          "gizli": bool(re.search(r'<p:sld\b[^>]*\bshow="(0|false)"', xml))})
    return sonuc


def _pptx_grafik(cx):
    """Grafik XML'i → {"tur", "baslik", "kategoriler", "seriler": [(ad, [değer])]} (değerler önbellekten; hesaplanmaz)."""
    tur = next((t for t in ("barChart", "bar3DChart", "lineChart", "pieChart", "doughnutChart", "areaChart", "scatterChart")
                if f"<c:{t}>" in cx or f"<c:{t} " in cx), "grafik")
    baslik = ""
    m = re.search(r"<c:title>(.*?)</c:title>", cx, re.S)
    if m:
        baslik = _xml_metin(m.group(1)).strip()
    seriler, kategoriler = [], []
    for ser in re.findall(r"<c:ser>(.*?)</c:ser>", cx, re.S):
        ad = ""
        mt = re.search(r"<c:tx>(.*?)</c:tx>", ser, re.S)
        if mt:
            v = re.findall(r"<c:v>(.*?)</c:v>", mt.group(1), re.S)
            ad = _html.unescape(v[0]) if v else _xml_metin(mt.group(1))
        mc = re.search(r"<c:cat>(.*?)</c:cat>", ser, re.S)
        if mc and not kategoriler:
            kategoriler = [_html.unescape(x) for x in re.findall(r"<c:pt\b[^>]*>\s*<c:v>(.*?)</c:v>", mc.group(1), re.S)]
        mv = re.search(r"<c:val>(.*?)</c:val>", ser, re.S)
        degerler = []
        if mv:
            for x in re.findall(r"<c:pt\b[^>]*>\s*<c:v>(.*?)</c:v>", mv.group(1), re.S):
                try:
                    degerler.append(float(x))
                except ValueError:
                    degerler.append(None)
        seriler.append((ad, degerler))
    return {"tur": tur.replace("Chart", "").replace("3D", ""), "baslik": baslik, "kategoriler": kategoriler, "seriler": seriler}


# ================================================================ Word
def docx_oku(yol):
    """{"paragraflar": [{"metin", "seviye": 0 (gövde) | 1..3 (başlık), "stil"}], "tablolar": [[[hücre]]]}"""
    try:
        z = zipfile.ZipFile(yol)
    except zipfile.BadZipFile:
        raise OkunamadiHatasi("Bu Word dosyası açılamadı (eski .doc biçimi ya da bozuk dosya olabilir).")
    with z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
        stil_ad = {}
        if "word/styles.xml" in z.namelist():
            st = z.read("word/styles.xml").decode("utf-8", "ignore")
            for m in re.finditer(r'<w:style\b[^>]*w:styleId="([^"]+)"[^>]*>(.*?)</w:style>', st, re.S):
                ad = re.search(r'<w:name w:val="([^"]+)"', m.group(2))
                lvl = re.search(r'<w:outlineLvl w:val="(\d)"', m.group(2))
                stil_ad[m.group(1)] = ((ad.group(1) if ad else m.group(1)), int(lvl.group(1)) + 1 if lvl else 0)
    tablolar = []
    for tb in re.findall(r"<w:tbl>(.*?)</w:tbl>", xml, re.S):
        tablolar.append([[" ".join(_xml_metin(p) for p in re.findall(r"<w:p\b[^>]*>(.*?)</w:p>", tc, re.S)).strip()
                          for tc in re.findall(r"<w:tc>(.*?)</w:tc>", tr, re.S)]
                         for tr in re.findall(r"<w:tr\b[^>]*>(.*?)</w:tr>", tb, re.S)])
    govde = re.sub(r"<w:tbl>.*?</w:tbl>", "", xml, flags=re.S)
    paragraflar = []
    for p in re.findall(r"<w:p\b[^>]*>(.*?)</w:p>", govde, re.S):
        metin = _html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", re.sub(r"<w:tab/>", "\t", p), re.S))).strip()
        if not metin:
            continue
        sid = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        ad, seviye = stil_ad.get(sid.group(1), (sid.group(1), 0)) if sid else ("Normal", 0)
        m = re.search(r"(?:heading|başlık|baslik)\s*(\d)", ad, re.I)
        if m:
            seviye = int(m.group(1))
        ol = re.search(r'<w:outlineLvl w:val="(\d)"', p)
        if ol:
            seviye = int(ol.group(1)) + 1
        if ad.lower() == "title":
            seviye = 1
        paragraflar.append({"metin": metin, "seviye": seviye if seviye <= 9 else 0, "stil": ad})
    return {"paragraflar": paragraflar, "tablolar": tablolar}


# ================================================================ PDF
def _pypdf():
    try:
        import pypdf
        return pypdf
    except Exception:
        raise OkunamadiHatasi("PDF okuyucu (pypdf) yüklenemedi.")


def _kutu(sayfa, ad):
    try:
        k = getattr(sayfa, ad)
        return (float(k.left), float(k.bottom), float(k.right), float(k.top))
    except Exception:
        return None


def pdf_oku(yol, azami_sayfa=300, konumlar=False, gorseller=False):
    """[{"no", "metin", "mediabox", "trimbox", "bleedbox", "konumlar": [(x, y, metin)], "gorseller": [{"genislik", "yukseklik"}]}]
    Kutular PDF noktası (1 pt = 1/72 inç). Kutu belgede tanımlı değilse pypdf MediaBox'ı döndürür; bu ayrıca işaretlenir."""
    pypdf = _pypdf()
    try:
        r = pypdf.PdfReader(str(yol))
    except Exception as ex:
        raise OkunamadiHatasi(f"PDF açılamadı: {type(ex).__name__}")
    if r.is_encrypted:
        try:
            r.decrypt("")
        except Exception:
            raise OkunamadiHatasi("PDF parolalı; içeriğini okuyamıyorum.")
    sonuc = []
    for i, s in enumerate(r.pages[:azami_sayfa], 1):
        kay = {"no": i, "mediabox": _kutu(s, "mediabox"), "trimbox": _kutu(s, "trimbox"), "bleedbox": _kutu(s, "bleedbox"),
               "trim_tanimli": "/TrimBox" in s, "bleed_tanimli": "/BleedBox" in s, "konumlar": [], "gorseller": []}
        try:
            if konumlar:
                parca = []

                def ziyaret(metin, cm, tm, *_):
                    if metin and metin.strip():
                        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                        parca.append((round(x, 1), round(y, 1), metin.strip()))
                kay["metin"] = s.extract_text(visitor_text=ziyaret) or ""
                kay["konumlar"] = parca
            else:
                kay["metin"] = s.extract_text() or ""
        except Exception:
            kay["metin"] = ""
        if gorseller:
            try:
                for im in s.images:
                    try:
                        o = im.indirect_reference.get_object() if im.indirect_reference else None
                        w = int(o.get("/Width")) if o is not None else None
                        h = int(o.get("/Height")) if o is not None else None
                    except Exception:
                        w = h = None
                    kay["gorseller"].append({"ad": im.name, "genislik": w, "yukseklik": h})
            except Exception:
                pass
        sonuc.append(kay)
    return sonuc


# ================================================================ Görsel dosyalar (başlık okuma)
def gorsel_bilgi(yol):
    """{"tur", "genislik", "yukseklik", "dpi": (x, y) | None, "renk"} — dosyanın başlığından; görsel ÇÖZÜLMEZ."""
    yol = Path(yol)
    with open(yol, "rb") as f:
        bas = f.read(64)
        f.seek(0)
        veri = f.read(4_000_000)
    b = {"tur": yol.suffix.lower().lstrip("."), "genislik": None, "yukseklik": None, "dpi": None, "renk": None}
    if bas[:8] == b"\x89PNG\r\n\x1a\n":
        w, h, derinlik, renk = struct.unpack(">IIBB", veri[16:26])
        b.update(tur="png", genislik=w, yukseklik=h, renk={0: "gri", 2: "RGB", 3: "palet", 4: "gri+alfa", 6: "RGBA"}.get(renk))
        i = veri.find(b"pHYs")
        if i > 0:
            px, py, birim = struct.unpack(">IIB", veri[i + 4:i + 13])
            if birim == 1:
                b["dpi"] = (round(px * 0.0254), round(py * 0.0254))
        return b
    if bas[:2] == b"\xff\xd8":
        b["tur"] = "jpg"
        i = 2
        while i < len(veri) - 9:
            if veri[i] != 0xFF:
                i += 1
                continue
            isaret = veri[i + 1]
            if isaret in (0xD8, 0x01) or 0xD0 <= isaret <= 0xD7:
                i += 2
                continue
            uz = struct.unpack(">H", veri[i + 2:i + 4])[0]
            if isaret == 0xE0 and veri[i + 4:i + 9] == b"JFIF\x00":
                birim, xd, yd = struct.unpack(">BHH", veri[i + 11:i + 16])
                if birim == 1 and xd > 1:
                    b["dpi"] = (xd, yd)
                elif birim == 2 and xd > 1:
                    b["dpi"] = (round(xd * 2.54), round(yd * 2.54))
            if isaret == 0xE1 and veri[i + 4:i + 10] == b"Exif\x00\x00" and not b["dpi"]:
                dpi = _exif_dpi(veri[i + 10:i + 2 + uz])
                if dpi:
                    b["dpi"] = dpi
            if 0xC0 <= isaret <= 0xCF and isaret not in (0xC4, 0xC8, 0xCC):
                h, w, kanal = struct.unpack(">HHB", veri[i + 5:i + 10])
                b.update(genislik=w, yukseklik=h, renk={1: "gri", 3: "RGB", 4: "CMYK"}.get(kanal, str(kanal)))
                break
            i += 2 + uz
        return b
    if bas[:4] in (b"II*\x00", b"MM\x00*"):
        b["tur"] = "tif"
        t = _tiff_etiketler(veri)
        b.update(genislik=t.get(256), yukseklik=t.get(257))
        if t.get(282):
            carpan = 2.54 if t.get(296) == 3 else 1
            b["dpi"] = (round(t[282] * carpan), round((t.get(283) or t[282]) * carpan))
        b["renk"] = {1: "gri", 2: "RGB", 5: "CMYK", 6: "YCbCr"}.get(t.get(262))
        return b
    if bas[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", veri[6:10])
        b.update(tur="gif", genislik=w, yukseklik=h, renk="palet")
        return b
    if bas[:2] == b"BM":
        w, h = struct.unpack("<ii", veri[18:26])
        ppm = struct.unpack("<ii", veri[38:46])
        b.update(tur="bmp", genislik=w, yukseklik=abs(h), renk="RGB")
        if ppm[0] > 0:
            b["dpi"] = (round(ppm[0] * 0.0254), round(ppm[1] * 0.0254))
        return b
    if bas[:4] == b"RIFF" and bas[8:12] == b"WEBP":
        b["tur"] = "webp"
        if veri[12:16] == b"VP8X":
            w = int.from_bytes(veri[24:27], "little") + 1
            h = int.from_bytes(veri[27:30], "little") + 1
            b.update(genislik=w, yukseklik=h)
        elif veri[12:16] == b"VP8 ":
            w, h = struct.unpack("<HH", veri[26:30])
            b.update(genislik=w & 0x3FFF, yukseklik=h & 0x3FFF)
        elif veri[12:16] == b"VP8L":
            bits = int.from_bytes(veri[21:25], "little")
            b.update(genislik=(bits & 0x3FFF) + 1, yukseklik=((bits >> 14) & 0x3FFF) + 1)
        b["renk"] = "RGB"
        return b
    if bas[:4] == b"8BPS":
        _, h, w, _, mod = struct.unpack(">HIIHH", veri[12:26])
        b.update(tur="psd", genislik=w, yukseklik=h, renk={1: "gri", 3: "RGB", 4: "CMYK", 9: "Lab"}.get(mod, str(mod)))
        return b
    raise OkunamadiHatasi("Bu görsel türünün başlığını okuyamıyorum.")


def _tiff_etiketler(veri):
    son = "<" if veri[:2] == b"II" else ">"
    try:
        ofs = struct.unpack(son + "I", veri[4:8])[0]
        n = struct.unpack(son + "H", veri[ofs:ofs + 2])[0]
    except struct.error:
        return {}
    t = {}
    for k in range(n):
        e = veri[ofs + 2 + 12 * k: ofs + 14 + 12 * k]
        if len(e) < 12:
            break
        etiket, tur, sayi = struct.unpack(son + "HHI", e[:8])
        if tur == 3:
            t[etiket] = struct.unpack(son + "H", e[8:10])[0]
        elif tur == 4:
            t[etiket] = struct.unpack(son + "I", e[8:12])[0]
        elif tur == 5:
            o = struct.unpack(son + "I", e[8:12])[0]
            try:
                p, q = struct.unpack(son + "II", veri[o:o + 8])
                t[etiket] = p / q if q else None
            except struct.error:
                pass
    return t


def _exif_dpi(tiff):
    t = _tiff_etiketler(tiff)
    if t.get(282):
        carpan = 2.54 if t.get(296) == 3 else 1
        return (round(t[282] * carpan), round((t.get(283) or t[282]) * carpan))
    return None


# ================================================================ Video
def video_bilgi(yol):
    """{"sure_sn", "genislik", "yukseklik", "kare_hizi", "kodek", "ses": [{"kodek", "kanal", "ornek_hizi"}],
    "altyazi_akisi": n, "kapsayici"} — PyAV ile yalnız başlık okunur, görüntü çözülmez."""
    try:
        import av
    except Exception:
        av = None
    if av is not None:
        try:
            with av.open(str(yol)) as k:
                v = next((s for s in k.streams if s.type == "video"), None)
                sure = float(k.duration / 1_000_000) if k.duration else (float(v.duration * v.time_base) if v and v.duration else None)
                kh = None
                if v is not None:
                    try:
                        kh = float(v.average_rate) if v.average_rate else None
                    except Exception:
                        kh = None
                return {"sure_sn": round(sure, 2) if sure else None,
                        "genislik": v.codec_context.width if v else None, "yukseklik": v.codec_context.height if v else None,
                        "kare_hizi": round(kh, 3) if kh else None, "kodek": v.codec_context.name if v else None,
                        "ses": [{"kodek": s.codec_context.name, "kanal": getattr(s.codec_context, "channels", None),
                                 "ornek_hizi": s.codec_context.sample_rate} for s in k.streams if s.type == "audio"],
                        "altyazi_akisi": sum(1 for s in k.streams if s.type == "subtitle"),
                        "kapsayici": k.format.name}
        except Exception as ex:
            log.debug("PyAV video okuyamadı: %s", ex)
    from .kesif import mp4_boyut, mp4_sure
    b = mp4_boyut(yol) or (None, None)
    return {"sure_sn": mp4_sure(yol), "genislik": b[0], "yukseklik": b[1], "kare_hizi": None, "kodek": None, "ses": None,
            "altyazi_akisi": None, "kapsayici": Path(yol).suffix.lower().lstrip(".")}
