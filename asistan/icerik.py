"""Belgelerden metin çıkarma (ek program gerektirmez): docx, xlsx, pptx, pdf, txt, md, csv, html.
PDF için hafif, saf Python 'pypdf' kütüphanesi ARYA klasöründe hazır gelir (vendor/)."""

import html as _html
import logging
import re
import sys
import zipfile
from pathlib import Path

log = logging.getLogger("arya.icerik")

VENDOR = Path(__file__).resolve().parent / "vendor"
for whl in VENDOR.glob("*.whl"):
    if str(whl) not in sys.path:
        sys.path.append(str(whl))

METIN_UZANTI = {".txt", ".md", ".csv", ".html", ".htm", ".json", ".xml", ".rtf"}
BELGE_UZANTI = {".docx", ".xlsx", ".xlsm", ".pptx", ".pdf"} | METIN_UZANTI
AZAMI_BOYUT = {".pdf": 80_000_000, ".pptx": 120_000_000}
VARSAYILAN_AZAMI = 30_000_000


def _xml_metin(xml):
    xml = re.sub(r"<w:tab/>|<a:tab/>", " ", xml)
    xml = re.sub(r"</w:p>|</a:p>|<w:br/>|<a:br/>", "\n", xml)
    return _html.unescape(re.sub(r"<[^>]+>", "", xml))


def docx(yol):
    with zipfile.ZipFile(yol) as z:
        parcalar = [z.read("word/document.xml").decode("utf-8", "ignore")]
        for ad in z.namelist():
            if re.match(r"word/(header|footer)\d*\.xml", ad):
                parcalar.append(z.read(ad).decode("utf-8", "ignore"))
    return [(1, _xml_metin("\n".join(parcalar)))]


def _sutun_harf(ref):
    return re.match(r"([A-Z]+)", ref).group(1) if ref else ""


def xlsx_hucreler(yol):
    """{ 'Sayfa1!B3': 'değer', ... } — kilitli sürüm karşılaştırması için."""
    hucreler = {}
    with zipfile.ZipFile(yol) as z:
        paylasilan = []
        if "xl/sharedStrings.xml" in z.namelist():
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", "ignore")
            for si in re.findall(r"<si>(.*?)</si>", xml, re.S):
                paylasilan.append(_html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))))
        adlar = {}
        if "xl/workbook.xml" in z.namelist():
            wb = z.read("xl/workbook.xml").decode("utf-8", "ignore")
            for i, m in enumerate(re.finditer(r'<sheet [^>]*name="([^"]+)"', wb), 1):
                adlar[i] = _html.unescape(m.group(1))
        sayfalar = sorted((n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml", n)),
                          key=lambda n: int(re.findall(r"\d+", n)[-1]))
        for ad in sayfalar:
            no = int(re.findall(r"\d+", ad)[-1])
            sayfa = adlar.get(no, f"Sayfa{no}")
            xml = z.read(ad).decode("utf-8", "ignore")
            for m in re.finditer(r'<c r="([A-Z]+\d+)"([^>]*?)(?:/>|>(.*?)</c>)', xml, re.S):
                ref, nitelik, govde = m.group(1), m.group(2), m.group(3) or ""
                v = re.search(r"<v>(.*?)</v>", govde, re.S)
                ic = re.search(r"<is>(.*?)</is>", govde, re.S)
                deger = None
                if 't="s"' in nitelik and v:
                    try:
                        deger = paylasilan[int(v.group(1))]
                    except (ValueError, IndexError):
                        deger = v.group(1)
                elif ic:
                    deger = _html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", ic.group(1), re.S)))
                elif v:
                    deger = _html.unescape(v.group(1))
                if deger not in (None, ""):
                    hucreler[f"{sayfa}!{ref}"] = deger
    return hucreler


def xlsx(yol):
    satirlar = {}
    for anahtar, deger in xlsx_hucreler(yol).items():
        sayfa, ref = anahtar.split("!", 1)
        satir = int(re.sub(r"[A-Z]", "", ref))
        satirlar.setdefault((sayfa, satir), []).append(str(deger))
    sayfa_no = {}
    sonuc = {}
    for (sayfa, satir), degerler in sorted(satirlar.items(), key=lambda x: (x[0][0], x[0][1])):
        no = sayfa_no.setdefault(sayfa, len(sayfa_no) + 1)
        sonuc.setdefault(no, []).append(" | ".join(degerler))
    return [(no, "\n".join(s)) for no, s in sonuc.items()]


def pptx(yol):
    with zipfile.ZipFile(yol) as z:
        slaytlar = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml", n)),
                          key=lambda n: int(re.findall(r"\d+", n)[-1]))
        sonuc = []
        for ad in slaytlar:
            no = int(re.findall(r"\d+", ad)[-1])
            xml = z.read(ad).decode("utf-8", "ignore")
            metin = "\n".join(_html.unescape(t) for t in re.findall(r"<a:t>(.*?)</a:t>", xml, re.S))
            notlar = f"ppt/notesSlides/notesSlide{no}.xml"
            if notlar in z.namelist():
                nxml = z.read(notlar).decode("utf-8", "ignore")
                metin += "\n" + "\n".join(_html.unescape(t) for t in re.findall(r"<a:t>(.*?)</a:t>", nxml, re.S))
            sonuc.append((no, metin))
    return sonuc


def pdf(yol, azami_sayfa=400):
    try:
        from pypdf import PdfReader
    except Exception:
        log.warning("pypdf yok; PDF içeriği okunamıyor")
        return []
    okuyucu = PdfReader(str(yol))
    if okuyucu.is_encrypted:
        try:
            okuyucu.decrypt("")
        except Exception:
            return []
    sonuc = []
    for i, sayfa in enumerate(okuyucu.pages[:azami_sayfa], 1):
        try:
            sonuc.append((i, sayfa.extract_text() or ""))
        except Exception:
            sonuc.append((i, ""))
    return sonuc


def duz_metin(yol):
    veri = Path(yol).read_bytes()[:5_000_000]
    for kod in ("utf-8", "cp1254", "latin-1"):
        try:
            metin = veri.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    if Path(yol).suffix.lower() in (".html", ".htm", ".xml"):
        metin = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", metin)
        metin = _html.unescape(re.sub(r"<[^>]+>", " ", metin))
    return [(1, metin)]


def cikar(yol):
    """[(sayfa_no, metin), ...] döner; desteklenmiyorsa []."""
    yol = Path(yol)
    uz = yol.suffix.lower()
    if uz not in BELGE_UZANTI:
        return []
    if yol.stat().st_size > AZAMI_BOYUT.get(uz, VARSAYILAN_AZAMI):
        raise ValueError("buyuk")
    if uz == ".docx":
        return docx(yol)
    if uz in (".xlsx", ".xlsm"):
        return xlsx(yol)
    if uz == ".pptx":
        return pptx(yol)
    if uz == ".pdf":
        return pdf(yol)
    return duz_metin(yol)


def parcala(sayfalar, boyut=700):
    """Metni arama için ~700 karakterlik parçalara böler: [(sayfa, parça), ...]."""
    sonuc = []
    for no, metin in sayfalar:
        metin = re.sub(r"[ \t\r\f\v]+", " ", metin or "").strip()
        if not metin:
            continue
        tampon = ""
        for satir in metin.split("\n"):
            satir = satir.strip()
            if not satir:
                continue
            if len(tampon) + len(satir) > boyut and tampon:
                sonuc.append((no, tampon))
                tampon = ""
            tampon = (tampon + "\n" + satir).strip()
        if tampon:
            sonuc.append((no, tampon))
    return sonuc
