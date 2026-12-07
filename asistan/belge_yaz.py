"""ARYA 6 — Evrak Üretim Atölyesi çekirdeği: gerçek Word (.docx), Excel (.xlsx), HTML, PDF, Markdown ve CSV yazar.

Ek kütüphane gerektirmez (Office Open XML'i doğrudan yazar). PDF, Windows'taki Microsoft Edge'in kendi
"yazdır → PDF" özelliğiyle HTML'den üretilir; Edge yoksa PDF üretilmez ve bu açıkça söylenir.
Her dosya yazıldıktan sonra GERİ OKUNARAK doğrulanır (boş ya da bozuk dosya "hazır" sayılmaz).

Belge modeli (bloklar):
  {"t": "kapak", "baslik", "alt", "tarih", "hazirlayan"}   {"t": "h1"|"h2"|"h3", "metin"}   {"t": "p", "metin"}
  {"t": "madde", "ogeler": [...]}   {"t": "not", "metin", "tur": "bilgi"|"uyari"|"kritik"}
  {"t": "tablo", "basliklar": [...], "satirlar": [[...]], "durum_sutunu": int|None}
  {"t": "kaynaklar", "ogeler": [{"ad", "yol", "aciklama"}]}   {"t": "sayfa_sonu"}
Excel modeli: [{"ad", "basliklar", "satirlar", "genislik": [..]|None, "durum_sutunu": int|None, "baglanti_sutunu": int|None}]"""

import csv
import datetime as dt
import html
import logging
import os
import re
import subprocess
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

log = logging.getLogger("arya.belge_yaz")
PENCERESIZ = 0x08000000 if os.name == "nt" else 0

# Durum sözcükleri → renk (Excel dolgusu, HTML etiketi)
DURUM_RENK = {
    "uygun": "yesil", "tamam": "yesil", "doğrulandı": "yesil", "dogrulandi": "yesil", "var": "yesil", "hazır": "yesil",
    "kontrol gerekiyor": "sari", "kontrol": "sari", "eksik": "sari", "belirsiz": "sari", "öneri": "sari",
    "onay bekliyor": "mavi", "kaynak eksik": "gri", "bilgi": "gri",
    "kritik sorun": "kirmizi", "kritik": "kirmizi", "yok": "kirmizi", "hata": "kirmizi",
}
_RENK_KOD = {"yesil": "C6EFCE", "sari": "FFEB9C", "kirmizi": "FFC7CE", "mavi": "DDEBF7", "gri": "EDEDED"}


def durum_rengi(deger):
    s = str(deger or "").strip().lower()
    if s in DURUM_RENK:
        return DURUM_RENK[s]
    for k, r in DURUM_RENK.items():
        if len(k) > 4 and s.startswith(k):
            return r
    return None


def guvenli_ad(ad, azami=70):
    """Dosya adı: Windows'ta yasak karakterler atılır, Türkçe harfler korunur."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", str(ad or "ARYA çıktısı"))
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:azami].rstrip(" .") or "ARYA çıktısı")


def _x(s):
    """XML metni: kontrol karakterleri atılır, kaçış yapılır."""
    s = "" if s is None else str(s)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return escape(s)


# ================================================================ XLSX
def _sutun(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


_XLSX_STILLER = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="4"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
<font><u/><sz val="10"/><color rgb="FF1F4E79"/><name val="Calibri"/></font><font><b/><sz val="12"/><name val="Calibri"/></font></fonts>
<fills count="8"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF2F3B52"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFC6EFCE"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFEB9C"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFC7CE"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFEDEDED"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFD0D7E2"/></left><right style="thin"><color rgb="FFD0D7E2"/></right>
<top style="thin"><color rgb="FFD0D7E2"/></top><bottom style="thin"><color rgb="FFD0D7E2"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="5" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="6" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="7" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="4" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="14" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="top"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""
_XLSX_DURUM_STIL = {"yesil": 3, "sari": 4, "kirmizi": 5, "mavi": 6, "gri": 7}


def _xlsx_hucre(ref, deger, stil, baglanti=False):
    if deger is None or deger == "":
        return f'<c r="{ref}" s="{stil}"/>'
    if isinstance(deger, bool):
        deger = "Evet" if deger else "Hayır"
    if isinstance(deger, Decimal):  # 6.2: para değerleri metin değil sayı olarak, kuruşu kaybetmeden (#.##0,00 biçimi)
        if not deger.is_finite():
            return f'<c r="{ref}" s="{stil}" t="inlineStr"><is><t>{_x(str(deger))}</t></is></c>'
        return f'<c r="{ref}" s="{9 if stil == 2 else stil}"><v>{format(deger, "f")}</v></c>'
    if isinstance(deger, (dt.date, dt.datetime)):  # tarih hücresi (seri sayı + tarih biçimi)
        taban = dt.datetime(1899, 12, 30)
        d_ = deger if isinstance(deger, dt.datetime) else dt.datetime(deger.year, deger.month, deger.day)
        seri = (d_ - taban).days + (d_ - taban).seconds / 86400
        return f'<c r="{ref}" s="{10 if stil == 2 else stil}"><v>{format(seri, ".10g")}</v></c>'
    if isinstance(deger, (int, float)) and not isinstance(deger, bool):
        s = 9 if isinstance(deger, float) and stil == 2 else stil
        return f'<c r="{ref}" s="{s}"><v>{deger!r}</v></c>' if isinstance(deger, float) else \
            f'<c r="{ref}" s="{stil}"><v>{deger}</v></c>'
    metin = str(deger)
    if baglanti and re.match(r"^[A-Za-z]:\\|^\\\\|^https?://", metin):
        hedef = metin if metin.startswith("http") else "file:///" + metin.replace("\\", "/")
        hedef = hedef.replace('"', "")[:250]
        return (f'<c r="{ref}" s="8" t="str"><f>{_x("HYPERLINK(" + chr(34) + hedef + chr(34) + "," + chr(34) + "Aç" + chr(34) + ")")}</f>'
                f'<v>Aç</v></c>')
    return f'<c r="{ref}" s="{stil}" t="inlineStr"><is><t xml:space="preserve">{_x(metin[:32000])}</t></is></c>'


def xlsx_yaz(yol, sayfalar, baslik=None):
    """Gerçek .xlsx yazar ve geri okuyarak doğrular. Döner: Path."""
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    sayfalar = [s for s in sayfalar if s] or [{"ad": "Sayfa1", "basliklar": ["Bilgi"], "satirlar": [["Veri yok"]]}]
    adlar, sayfa_xml = [], []
    for i, s in enumerate(sayfalar):
        ad = re.sub(r"[\[\]:*?/\\]", " ", str(s.get("ad") or f"Sayfa{i + 1}"))[:31].strip() or f"Sayfa{i + 1}"
        while ad in adlar:
            ad = (ad[:28] + f" {i + 1}")[:31]
        adlar.append(ad)
        basliklar = list(s.get("basliklar") or [])
        satirlar = [list(r) for r in (s.get("satirlar") or [])]
        sutun_n = max([len(basliklar)] + [len(r) for r in satirlar] + [1])
        gen = list(s.get("genislik") or [])
        if len(gen) < sutun_n:
            for j in range(len(gen), sutun_n):
                uz = max([len(str(basliklar[j])) if j < len(basliklar) else 6] +
                         [min(len(str(r[j])), 80) for r in satirlar[:300] if j < len(r) and r[j] is not None] + [6])
                gen.append(max(8, min(60, uz + 2)))
        durum_j, link_j = s.get("durum_sutunu"), s.get("baglanti_sutunu")
        satir_xml = []
        if basliklar:
            satir_xml.append('<row r="1">' + "".join(_xlsx_hucre(f"{_sutun(j)}1", b, 1) for j, b in enumerate(basliklar))
                             + "</row>")
        bas = 2 if basliklar else 1
        for i_, r in enumerate(satirlar):
            no = bas + i_
            hucreler = []
            for j in range(sutun_n):
                d = r[j] if j < len(r) else None
                stil = 2
                if durum_j is not None and j == durum_j:
                    stil = _XLSX_DURUM_STIL.get(durum_rengi(d), 2)
                hucreler.append(_xlsx_hucre(f"{_sutun(j)}{no}", d, stil, baglanti=(j == link_j)))
            satir_xml.append(f'<row r="{no}">' + "".join(hucreler) + "</row>")
        son = f"{_sutun(sutun_n - 1)}{max(1, bas - 1 + len(satirlar))}"
        panel = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
                 'state="frozen"/></sheetView></sheetViews>') if basliklar else '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        cols = "<cols>" + "".join(f'<col min="{j + 1}" max="{j + 1}" width="{w}" customWidth="1"/>' for j, w in enumerate(gen)) + "</cols>"
        filtre = f'<autoFilter ref="A1:{son}"/>' if basliklar and satirlar else ""
        sayfa_xml.append('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                         '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                         'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                         f'<dimension ref="A1:{son}"/>{panel}<sheetFormatPr defaultRowHeight="15"/>{cols}'
                         f'<sheetData>{"".join(satir_xml)}</sheetData>{filtre}'
                         '<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>'
                         '<pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/></worksheet>')
    tanimlar = "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">'
                       f"'{_x(ad)}'!$A$1:${_sutun(max(len(s.get('basliklar') or []), 1) - 1)}$"
                       f"{max(2, 1 + len(s.get('satirlar') or []))}</definedName>"
                       for i, (ad, s) in enumerate(zip(adlar, sayfalar)) if s.get("basliklar") and s.get("satirlar"))
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                + "".join(f'<sheet name="{_x(a)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, a in enumerate(adlar))
                + "</sheets>" + (f"<definedNames>{tanimlar}</definedNames>" if tanimlar else "") + "</workbook>")
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                         f'relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(adlar)))
               + f'<Relationship Id="rId{len(adlar) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                 'relationships/styles" Target="styles.xml"/></Relationships>')
    turler = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
              + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/'
                        'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(adlar)))
              + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                '</Types>')
    kok_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                '</Relationships>')
    gecici = yol.with_name(yol.name + ".yaziliyor")
    with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", turler)
        z.writestr("_rels/.rels", kok_rels)
        z.writestr("docProps/core.xml", _core(baslik or yol.stem))
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", _XLSX_STILLER)
        for i, x in enumerate(sayfa_xml):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", x)
    os.replace(gecici, yol)
    dogrula(yol)
    return yol


def _core(baslik):
    t = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_x(baslik)}</dc:title><dc:creator>ARYA</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{t}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{t}</dcterms:modified></cp:coreProperties>')


# ================================================================ DOCX
_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'

_DOCX_STILLER = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {_W}>
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial" w:eastAsia="Calibri"/>
<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="tr-TR"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/>
<w:pPr><w:spacing w:before="2400" w:after="240"/></w:pPr><w:rPr><w:b/><w:color w:val="2F3B52"/><w:sz w:val="56"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:qFormat/>
<w:rPr><w:color w:val="5B6B85"/><w:sz w:val="30"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/>
<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="7C6CFF"/></w:pBdr></w:pPr>
<w:rPr><w:b/><w:color w:val="2F3B52"/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>
<w:rPr><w:b/><w:color w:val="3A4A66"/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr>
<w:rPr><w:b/><w:color w:val="4A5A76"/><w:sz w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/>
<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:spacing w:after="60"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Kucuk"><w:name w:val="Kucuk"/><w:basedOn w:val="Normal"/>
<w:rPr><w:color w:val="6B778C"/><w:sz w:val="18"/></w:rPr></w:style>
<w:style w:type="table" w:styleId="Tablo"><w:name w:val="Tablo"/><w:tblPr><w:tblBorders>
<w:top w:val="single" w:sz="4" w:color="D0D7E2"/><w:left w:val="single" w:sz="4" w:color="D0D7E2"/>
<w:bottom w:val="single" w:sz="4" w:color="D0D7E2"/><w:right w:val="single" w:sz="4" w:color="D0D7E2"/>
<w:insideH w:val="single" w:sz="4" w:color="D0D7E2"/><w:insideV w:val="single" w:sz="4" w:color="D0D7E2"/></w:tblBorders>
<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>
</w:styles>"""

_DOCX_NUMARA = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering {_W}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>
<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>
<w:pPr><w:ind w:left="567" w:hanging="283"/></w:pPr></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>"""

_NOT_RENK = {"bilgi": "EEF3FB", "uyari": "FFF4D6", "kritik": "FDE2E2"}


def _run(metin, kalin=False, renk=None, boyut=None):
    rpr = ""
    if kalin or renk or boyut:
        rpr = "<w:rPr>" + ("<w:b/>" if kalin else "") + (f'<w:color w:val="{renk}"/>' if renk else "") + \
              (f'<w:sz w:val="{boyut}"/>' if boyut else "") + "</w:rPr>"
    parcalar = str(metin if metin is not None else "").split("\n")
    icerik = '<w:br/>'.join(f'<w:t xml:space="preserve">{_x(p)}</w:t>' for p in parcalar)
    return f"<w:r>{rpr}{icerik}</w:r>"


def _p(metin, stil=None, kalin=False, ortala=False, golge=None, renk=None, boyut=None):
    ppr = ""
    if stil or ortala or golge:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{stil}"/>' if stil else "") + \
              (f'<w:shd w:val="clear" w:color="auto" w:fill="{golge}"/>' if golge else "") + \
              ('<w:jc w:val="center"/>' if ortala else "") + "</w:pPr>"
    return f"<w:p>{ppr}{_run(metin, kalin, renk, boyut)}</w:p>"


def _tablo(basliklar, satirlar, durum_j=None, genislik_twip=9638):
    n = max([len(basliklar)] + [len(r) for r in satirlar] + [1])
    agirlik = []
    for j in range(n):
        uz = max([len(str(basliklar[j])) if j < len(basliklar) else 4] +
                 [min(len(str(r[j])), 60) for r in satirlar[:200] if j < len(r)] + [4])
        agirlik.append(max(6, uz))
    top = sum(agirlik)
    gen = [int(genislik_twip * a / top) for a in agirlik]
    x = [f'<w:tbl><w:tblPr><w:tblStyle w:val="Tablo"/><w:tblW w:w="{genislik_twip}" w:type="dxa"/>'
         '<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>' + "".join(f'<w:gridCol w:w="{g}"/>' for g in gen) + "</w:tblGrid>"]

    def hucre(metin, g, golge=None, kalin=False, renk=None):
        return (f'<w:tc><w:tcPr><w:tcW w:w="{g}" w:type="dxa"/>' +
                (f'<w:shd w:val="clear" w:color="auto" w:fill="{golge}"/>' if golge else "") +
                f'</w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{_run(metin, kalin, renk, 19)}</w:p></w:tc>')
    if basliklar:
        x.append('<w:tr><w:trPr><w:tblHeader/></w:trPr>' +
                 "".join(hucre(basliklar[j] if j < len(basliklar) else "", gen[j], "2F3B52", True, "FFFFFF") for j in range(n))
                 + "</w:tr>")
    for r in satirlar:
        h_ = []
        for j in range(n):
            d = r[j] if j < len(r) else ""
            golge = _RENK_KOD.get(durum_rengi(d)) if durum_j is not None and j == durum_j else None
            h_.append(hucre("" if d is None else d, gen[j], golge))
        x.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>" + "".join(h_) + "</w:tr>")
    x.append("</w:tbl>")
    return "".join(x) + '<w:p><w:pPr><w:spacing w:after="60"/></w:pPr></w:p>'


def docx_yaz(yol, bloklar, baslik=None):
    """Gerçek .docx yazar (kapak, başlık hiyerarşisi, madde, tablo, not kutusu, kaynaklar, sayfa numarası)."""
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    govde = []
    gorseller = []  # (rId, yol)
    for b in bloklar:
        t = b.get("t")
        if t == "gorsel":
            g_yol = b.get("yol")
            try:
                gp, yp = png_olcu(g_yol)
            except Exception:
                govde.append(_p(f"[Görsel eklenemedi: {Path(str(g_yol)).name}]", "Kucuk"))
                continue
            n = len(gorseller) + 1
            rid = f"rId{100 + n}"
            gorseller.append((rid, g_yol))
            cx = int(float(b.get("genislik_cm") or 16) * 360000)
            cy = int(cx * yp / max(gp, 1))
            govde.append(
                '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
                '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" distT="0" distB="0" distL="0" distR="0">'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Gorsel {n}"/>'
                '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:nvPicPr><pic:cNvPr id="{n}" name="gorsel{n}.png"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
            if b.get("aciklama"):
                govde.append(_p(b["aciklama"], "Kucuk", ortala=True))
            continue
        if t == "kapak":
            govde.append(_p(b.get("baslik") or "", "Title"))
            if b.get("alt"):
                govde.append(_p(b["alt"], "Subtitle"))
            satir = " · ".join(x for x in (b.get("tarih"), b.get("hazirlayan")) if x)
            if satir:
                govde.append(_p(satir, "Kucuk"))
            if b.get("aciklama"):
                govde.append(_p(b["aciklama"], "Kucuk"))
            govde.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif t in ("h1", "h2", "h3"):
            govde.append(_p(b.get("metin"), {"h1": "Heading1", "h2": "Heading2", "h3": "Heading3"}[t]))
        elif t == "p":
            govde.append(_p(b.get("metin"), kalin=b.get("kalin", False)))
        elif t == "madde":
            for o in b.get("ogeler") or []:
                govde.append(_p(o, "ListBullet"))
        elif t == "not":
            tur = b.get("tur") or "bilgi"
            on = {"bilgi": "Not: ", "uyari": "Dikkat: ", "kritik": "KRİTİK: "}.get(tur, "")
            govde.append(_p(on + str(b.get("metin") or ""), golge=_NOT_RENK.get(tur, "EEF3FB")))
        elif t == "tablo":
            satirlar = b.get("satirlar") or []
            if not satirlar:
                govde.append(_p(b.get("bos") or "Kayıt yok.", "Kucuk"))
            else:
                govde.append(_tablo(list(b.get("basliklar") or []), [list(r) for r in satirlar], b.get("durum_sutunu")))
        elif t == "kaynaklar":
            ogeler = b.get("ogeler") or []
            if not ogeler:
                govde.append(_p("Kaynak yok.", "Kucuk"))
            for i, o in enumerate(ogeler, 1):
                satir = f"[{i}] {o.get('ad') or ''}"
                if o.get("aciklama"):
                    satir += f" — {o['aciklama']}"
                govde.append(_p(satir))
                if o.get("yol"):
                    govde.append(_p(o["yol"], "Kucuk"))
        elif t == "sayfa_sonu":
            govde.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rId3"/><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
            '</w:sectPr>')
    belge = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_W}><w:body>{"".join(govde)}{sect}</w:body></w:document>'
    altbilgi = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {_W}><w:p><w:pPr><w:pStyle w:val="Kucuk"/>'
                '<w:jc w:val="right"/></w:pPr>' + _run(f"{baslik or yol.stem} · ARYA · sayfa ") +
                '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
                '</w:p></w:ftr>')
    turler = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Default Extension="png" ContentType="image/png"/>'
              '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
              '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
              '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
              '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
              '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
              '</Types>')
    kok_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                '</Relationships>')
    belge_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                  '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                  '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                  '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
                  '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>' +
                  "".join(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                          f'Target="media/gorsel{i}.png"/>' for i, (rid, _) in enumerate(gorseller, 1)) +
                  '</Relationships>')
    gecici = yol.with_name(yol.name + ".yaziliyor")
    with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (_, g_yol) in enumerate(gorseller, 1):
            z.write(g_yol, f"word/media/gorsel{i}.png")
        z.writestr("[Content_Types].xml", turler)
        z.writestr("_rels/.rels", kok_rels)
        z.writestr("docProps/core.xml", _core(baslik or yol.stem))
        z.writestr("word/document.xml", belge)
        z.writestr("word/_rels/document.xml.rels", belge_rels)
        z.writestr("word/styles.xml", _DOCX_STILLER)
        z.writestr("word/numbering.xml", _DOCX_NUMARA)
        z.writestr("word/footer1.xml", altbilgi)
    os.replace(gecici, yol)
    dogrula(yol)
    return yol


# ================================================================ HTML / Markdown / CSV
_HTML_STIL = """
:root{--mor:#5b4bd6;--koyu:#2f3b52;--soluk:#6b778c;--cizgi:#d0d7e2}
*{box-sizing:border-box}body{font:14px/1.55 "Segoe UI",Calibri,Arial,sans-serif;color:#1d2433;margin:0;background:#f4f6fa}
main{max-width:1060px;margin:24px auto;background:#fff;padding:36px 44px;border-radius:14px;box-shadow:0 2px 18px rgba(30,40,70,.08)}
.kapak{border-bottom:3px solid var(--mor);padding-bottom:18px;margin-bottom:22px}.kapak h1{font-size:30px;margin:0 0 6px;color:var(--koyu)}
.kapak .alt{font-size:17px;color:#4a5a76}.kapak .meta{color:var(--soluk);font-size:12.5px;margin-top:8px}
h1{font-size:22px;color:var(--koyu);border-bottom:2px solid #e3e0ff;padding-bottom:4px;margin-top:30px}
h2{font-size:18px;color:#3a4a66;margin-top:22px}h3{font-size:15.5px;color:#4a5a76}
table{border-collapse:collapse;width:100%;margin:10px 0 18px;font-size:12.8px}
th{background:var(--koyu);color:#fff;text-align:left;padding:7px 8px;position:sticky;top:0}
td{border:1px solid var(--cizgi);padding:6px 8px;vertical-align:top;word-break:break-word}tr:nth-child(even) td{background:#fafbfd}
.d-yesil{background:#c6efce!important}.d-sari{background:#ffeb9c!important}.d-kirmizi{background:#ffc7ce!important}
.d-mavi{background:#ddebf7!important}.d-gri{background:#ededed!important}
.not{padding:10px 14px;border-radius:9px;margin:10px 0;border-left:4px solid #7c9fd6;background:#eef3fb}
.not.uyari{background:#fff4d6;border-color:#e0b100}.not.kritik{background:#fde2e2;border-color:#d9534f}
.kaynak{font-size:12.5px;margin:4px 0}.kaynak code{color:var(--soluk);word-break:break-all}
a{color:#1f4e79}.dipnot{color:var(--soluk);font-size:12px;margin-top:30px;border-top:1px solid var(--cizgi);padding-top:10px}
@media print{body{background:#fff}main{box-shadow:none;margin:0;max-width:none;padding:0}th{position:static}}
"""


def _dosya_baglantisi(yol):
    if re.match(r"^[A-Za-z]:\\", str(yol)):
        return "file:///" + str(yol).replace("\\", "/")
    return str(yol)


def html_yaz(yol, bloklar, baslik=None, yon=None):
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    e = html.escape
    g = []
    for b in bloklar:
        t = b.get("t")
        if t == "kapak":
            g.append('<div class="kapak"><h1>' + e(b.get("baslik") or "") + "</h1>" +
                     (f'<div class="alt">{e(b["alt"])}</div>' if b.get("alt") else "") +
                     '<div class="meta">' + e(" · ".join(x for x in (b.get("tarih"), b.get("hazirlayan")) if x)) + "</div>" +
                     (f'<div class="meta">{e(b["aciklama"])}</div>' if b.get("aciklama") else "") + "</div>")
        elif t == "gorsel":
            if b.get("svg"):
                g.append('<figure style="margin:14px 0;text-align:center">' + b["svg"].replace("<svg ", '<svg style="max-width:100%;height:auto" ', 1) +
                         (f'<figcaption class="kaynak">{e(b.get("aciklama") or "")}</figcaption>' if b.get("aciklama") else "") + "</figure>")
            elif b.get("yol") and Path(b["yol"]).exists():
                import base64 as _b64
                veri = _b64.b64encode(Path(b["yol"]).read_bytes()).decode("ascii")
                g.append(f'<figure style="margin:14px 0;text-align:center"><img style="max-width:100%" alt="{e(b.get("aciklama") or "")}" '
                         f'src="data:image/png;base64,{veri}">' +
                         (f'<figcaption class="kaynak">{e(b.get("aciklama") or "")}</figcaption>' if b.get("aciklama") else "") + "</figure>")
        elif t in ("h1", "h2", "h3"):
            g.append(f"<{t}>{e(str(b.get('metin') or ''))}</{t}>")
        elif t == "p":
            g.append("<p>" + e(str(b.get("metin") or "")).replace("\n", "<br>") + "</p>")
        elif t == "madde":
            g.append("<ul>" + "".join(f"<li>{e(str(o))}</li>" for o in b.get("ogeler") or []) + "</ul>")
        elif t == "not":
            g.append(f'<div class="not {e(b.get("tur") or "bilgi")}">' + e(str(b.get("metin") or "")) + "</div>")
        elif t == "tablo":
            satirlar = b.get("satirlar") or []
            if not satirlar:
                g.append(f'<p class="kaynak">{e(b.get("bos") or "Kayıt yok.")}</p>')
                continue
            dj, lj = b.get("durum_sutunu"), b.get("baglanti_sutunu")
            g.append("<table><thead><tr>" + "".join(f"<th>{e(str(x))}</th>" for x in b.get("basliklar") or []) +
                     "</tr></thead><tbody>")
            for r in satirlar:
                hucreler = []
                for j, d in enumerate(r):
                    s = "" if d is None else str(d)
                    sinif = f' class="d-{durum_rengi(s)}"' if dj is not None and j == dj and durum_rengi(s) else ""
                    if lj is not None and j == lj and re.match(r"^[A-Za-z]:\\|^https?://", s):
                        icerik = f'<a href="{e(_dosya_baglantisi(s))}">{e(Path(s).name if not s.startswith("http") else s)}</a>'
                    else:
                        icerik = e(s).replace("\n", "<br>")
                    hucreler.append(f"<td{sinif}>{icerik}</td>")
                g.append("<tr>" + "".join(hucreler) + "</tr>")
            g.append("</tbody></table>")
        elif t == "kaynaklar":
            for i, o in enumerate(b.get("ogeler") or [], 1):
                yol_ = o.get("yol") or ""
                g.append(f'<div class="kaynak">[{i}] <b>{e(o.get("ad") or "")}</b>' +
                         (f" — {e(o['aciklama'])}" if o.get("aciklama") else "") +
                         (f'<br><code><a href="{e(_dosya_baglantisi(yol_))}">{e(yol_)}</a></code>' if yol_ else "") + "</div>")
        elif t == "sayfa_sonu":
            g.append('<div style="page-break-after:always"></div>')
    g.append(f'<div class="dipnot">ARYA tarafından {dt.datetime.now():%d.%m.%Y %H:%M} tarihinde hazırlandı. '
             "Bu bir taslaktır; kaynakları ve kontrol bulgularını gözden geçirmeden yayına ya da teslime gönderme.</div>")
    yon_attr = f' dir="{yon}"' if yon else ""
    metin = (f'<!DOCTYPE html><html lang="tr"{yon_attr}><head><meta charset="utf-8"><title>{e(baslik or yol.stem)}</title>'
             f"<style>{_HTML_STIL}</style></head><body><main>{''.join(g)}</main></body></html>")
    yol.write_text(metin, encoding="utf-8")
    dogrula(yol)
    return yol


def md_yaz(yol, bloklar):
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    s = []
    for b in bloklar:
        t = b.get("t")
        if t == "kapak":
            s += [f"# {b.get('baslik') or ''}", ""] + ([f"_{b['alt']}_", ""] if b.get("alt") else []) + \
                 [" · ".join(x for x in (b.get("tarih"), b.get("hazirlayan")) if x), ""]
        elif t in ("h1", "h2", "h3"):
            s += ["#" * (int(t[1]) + 1) + " " + str(b.get("metin") or ""), ""]
        elif t == "p":
            s += [str(b.get("metin") or ""), ""]
        elif t == "madde":
            s += [f"- {o}" for o in b.get("ogeler") or []] + [""]
        elif t == "not":
            s += [f"> **{ {'kritik': 'KRİTİK', 'uyari': 'Dikkat'}.get(b.get('tur'), 'Not') }:** {b.get('metin')}", ""]
        elif t == "tablo":
            bas = [str(x) for x in b.get("basliklar") or []]
            if bas and b.get("satirlar"):
                s += ["| " + " | ".join(bas) + " |", "|" + "---|" * len(bas)]
                s += ["| " + " | ".join(str(c if c is not None else "").replace("|", "/").replace("\n", " ") for c in r) + " |"
                      for r in b["satirlar"]]
                s.append("")
        elif t == "kaynaklar":
            s += [f"{i}. {o.get('ad')}" + (f" — `{o['yol']}`" if o.get("yol") else "") for i, o in
                  enumerate(b.get("ogeler") or [], 1)] + [""]
    yol.write_text("\n".join(s), encoding="utf-8")
    return yol


def csv_yaz(yol, basliklar, satirlar):
    """Excel'in Türkçe ayarıyla doğru açılması için noktalı virgül ve UTF-8 BOM."""
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    with open(yol, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if basliklar:
            w.writerow(basliklar)
        w.writerows(satirlar)
    return yol


# ================================================================ PDF (Edge ile)
def edge_yolu():
    if os.name != "nt":
        return None
    for kok in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if kok:
            p = Path(kok) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return p
    return None


def tarayici_yolu():
    """PDF ve grafik PNG'si için başsız tarayıcı: Windows'ta Edge; testlerde ARYA_TARAYICI ortam değişkeni."""
    e = edge_yolu()
    if e:
        return e
    t = os.environ.get("ARYA_TARAYICI")
    return Path(t) if t and Path(t).exists() else None


def png_olcu(yol):
    v = Path(yol).read_bytes()[:32]
    if v[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG değil")
    import struct as _s
    return _s.unpack(">II", v[16:24])


def pdf_yaz(html_yol, pdf_yol, zaman_asimi=90):
    """HTML'i Microsoft Edge'in kendi PDF yazdırmasıyla PDF'e çevirir (internet gerekmez, dosya bilgisayarda kalır).
    Döner: Path ya da None (Edge yok / başarısız — sebebi günlükte)."""
    edge = tarayici_yolu()
    if not edge:
        return None
    pdf_yol = Path(pdf_yol)
    import tempfile
    profil = tempfile.mkdtemp(prefix="arya_pdf_")
    komut = [str(edge), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
             f"--user-data-dir={profil}", "--no-pdf-header-footer", f"--print-to-pdf={pdf_yol}",
             Path(html_yol).resolve().as_uri()]
    if os.name != "nt":
        komut.insert(1, "--no-sandbox")
    try:
        subprocess.run(komut, capture_output=True, timeout=zaman_asimi, creationflags=PENCERESIZ)
    except Exception as ex:
        log.warning("PDF üretilemedi: %s", type(ex).__name__)
        return None
    finally:
        import shutil
        shutil.rmtree(profil, ignore_errors=True)
    try:
        dogrula(pdf_yol)
        return pdf_yol
    except Exception as ex:
        log.warning("PDF doğrulanamadı: %s", ex)
        return None


# ================================================================ Doğrulama
class BozukCikti(Exception):
    pass


def dogrula(yol):
    """Dosya gerçekten açılabilir ve boş değil mi? Değilse BozukCikti. Döner: kısa bilgi sözlüğü."""
    yol = Path(yol)
    if not yol.exists() or yol.stat().st_size == 0:
        raise BozukCikti(f"{yol.name} oluşmadı ya da boş")
    uz = yol.suffix.lower()
    if uz in (".docx", ".xlsx"):
        try:
            with zipfile.ZipFile(yol) as z:
                if z.testzip() is not None:
                    raise BozukCikti(f"{yol.name} bozuk (zip)")
                import xml.dom.minidom as mx
                for ad in z.namelist():
                    if ad.endswith(".xml") or ad.endswith(".rels"):
                        mx.parseString(z.read(ad))  # her XML parçası geçerli mi
                if uz == ".docx":
                    metin = re.sub(r"<[^>]+>", " ", z.read("word/document.xml").decode("utf-8"))
                    if len(metin.split()) < 3:
                        raise BozukCikti(f"{yol.name} içerik yok")
                    return {"tur": "docx", "sozcuk": len(metin.split())}
                sayfa = [a for a in z.namelist() if a.startswith("xl/worksheets/")]
                if not sayfa:
                    raise BozukCikti(f"{yol.name} sayfa yok")
                return {"tur": "xlsx", "sayfa": len(sayfa)}
        except zipfile.BadZipFile:
            raise BozukCikti(f"{yol.name} bozuk")
    if uz == ".pdf":
        bas = yol.read_bytes()[:5]
        if bas != b"%PDF-":
            raise BozukCikti(f"{yol.name} PDF değil")
        try:
            from .icerik import VENDOR  # noqa: F401  (pypdf'i sys.path'e ekler)
            import pypdf
            n = len(pypdf.PdfReader(str(yol)).pages)
            if n < 1:
                raise BozukCikti(f"{yol.name} sayfa yok")
            return {"tur": "pdf", "sayfa": n}
        except BozukCikti:
            raise
        except Exception:
            return {"tur": "pdf", "sayfa": None}
    if uz in (".html", ".htm", ".md", ".csv", ".txt"):
        if len(yol.read_text(encoding="utf-8-sig", errors="ignore").strip()) < 10:
            raise BozukCikti(f"{yol.name} boş")
        return {"tur": uz[1:]}
    return {"tur": uz[1:]}


def belge_seti(klasor, ad, bloklar, excel=None, pdf=True, baslik=None, yon=None, md=False):
    """Aynı içerikten HTML (+ istenirse PDF), Word ve (verildiyse) Excel üretir.
    Döner: [{"tur", "yol", "dogrulandi": bool, "not"}] — üretilemeyen biçim de "not" ile listelenir."""
    klasor = Path(klasor)
    ad = guvenli_ad(ad)
    sonuc = []

    def dene(tur, fn):
        try:
            y = fn()
            if y is None:
                sonuc.append({"tur": tur, "yol": None, "dogrulandi": False,
                              "not": "Microsoft Edge bulunamadığı için PDF üretilemedi" if tur == "pdf" else "üretilemedi"})
            else:
                sonuc.append({"tur": tur, "yol": str(y), "dogrulandi": True})
        except Exception as ex:
            log.warning("%s üretilemedi: %s", tur, ex)
            sonuc.append({"tur": tur, "yol": None, "dogrulandi": False, "not": str(ex)[:160]})
    html_yolu = klasor / f"{ad}.html"
    dene("html", lambda: html_yaz(html_yolu, bloklar, baslik=baslik or ad, yon=yon))
    dene("docx", lambda: docx_yaz(klasor / f"{ad}.docx", bloklar, baslik=baslik or ad))
    if excel:
        dene("xlsx", lambda: xlsx_yaz(klasor / f"{ad}.xlsx", excel, baslik=baslik or ad))
    if md:
        dene("md", lambda: md_yaz(klasor / f"{ad}.md", bloklar))
    if pdf and tarayici_yolu() and html_yolu.exists():
        dene("pdf", lambda: pdf_yaz(html_yolu, klasor / f"{ad}.pdf"))
    return sonuc
