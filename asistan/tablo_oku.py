"""ARYA 6.2 — Akışlı (bellek dostu) ve eksiksiz Excel/CSV tablo okuyucu.

ARYA 6.1'deki xlsx_oku 250.000 hücrede SESSİZCE kesiyordu (50.000 satırlık dosyanın yalnız ~18.000 satırı okunuyordu),
gizli satırları ve birleşik hücreleri bilmiyordu, tarih hücrelerini seri sayı (46096) olarak veriyordu. Bu okuyucu:
 * sheet XML'ini iterparse ile satır satır okur (8 GB RAM'li makinede 50.000+ satır),
 * hiçbir zaman sessizce kesmez: sınır aşılırsa açık hata verir,
 * tarih biçimli sayıları date'e çevirir, sayıları istenirse Decimal olarak (kuruş kaybı olmadan) verir,
 * gizli satırları, birleşik hücreleri (değer sol üstten aralığa doldurulur), değeri kayıtlı olmayan formülleri sayar,
 * her satırın Excel satır numarasını tutar (bulgularda "Satışlar!A1234" gösterebilmek için)."""

import csv
import datetime as dt
import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import iterparse

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_TARIH_YERLESIK = set(range(14, 23))
AZAMI_HUCRE = 6_000_000


class TabloOkumaHatasi(Exception):
    pass


def _sutun_no(harf):
    n = 0
    for c in harf:
        n = n * 26 + (ord(c) - 64)
    return n


def _ref(ref):
    m = re.match(r"([A-Z]+)(\d+)$", ref or "")
    return (int(m.group(2)), _sutun_no(m.group(1))) if m else (None, None)


def seri_tarih(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if not (1 <= x < 2958466):
        return None
    d = dt.datetime(1899, 12, 30) + dt.timedelta(days=x)
    return d.date() if d.time() == dt.time(0) else d


def _metin(el):
    parca = []
    for cocuk in el:
        if cocuk.tag == NS + "t":
            parca.append(cocuk.text or "")
        elif cocuk.tag == NS + "r":  # zengin metin parçaları (fonetik rPh katılmaz)
            parca += [t.text or "" for t in cocuk.iter(NS + "t")]
    return "".join(parca)


def _paylasilan(z):
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    liste = []
    with z.open("xl/sharedStrings.xml") as f:
        for olay, el in iterparse(f, events=("end",)):
            if el.tag == NS + "si":
                parca = []
                for cocuk in el:
                    if cocuk.tag == NS + "t":
                        parca.append(cocuk.text or "")
                    elif cocuk.tag == NS + "r":
                        parca += [t.text or "" for t in cocuk.iter(NS + "t")]
                liste.append("".join(parca))
                el.clear()
    return liste


def _tarih_stilleri(z):
    if "xl/styles.xml" not in z.namelist():
        return set()
    st = z.read("xl/styles.xml").decode("utf-8", "ignore")
    import html as _h
    ozel = {int(m.group(1)): _h.unescape(m.group(2)) for m in re.finditer(r'<numFmt numFmtId="(\d+)" formatCode="([^"]*)"', st)}
    sonuc = set()
    xfs = re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", st, re.S)
    if xfs:
        for i, xf in enumerate(re.findall(r"<xf\b[^>]*", xfs.group(1))):
            m = re.search(r'numFmtId="(\d+)"', xf)
            nf = int(m.group(1)) if m else 0
            kod = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", ozel.get(nf, "")).lower()
            if nf in _TARIH_YERLESIK or (nf in ozel and re.search(r"(d|y|aa|gg)", kod) and not re.search(r"0[.,]0|#", kod)):
                sonuc.add(i)
    return sonuc


def _sayfa_listesi(z):
    adlar = z.namelist()
    sonuc = []
    if "xl/workbook.xml" in adlar:
        import html as _h
        wb = z.read("xl/workbook.xml").decode("utf-8", "ignore")
        rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "ignore") if "xl/_rels/workbook.xml.rels" in adlar else ""
        hedef = {}
        for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
            i = re.search(r'Id="([^"]+)"', m.group(1))
            t = re.search(r'Target="([^"]+)"', m.group(1))
            if i and t:
                hedef[i.group(1)] = t.group(1)
        for m in re.finditer(r"<sheet\b([^>]*)/?>", wb):
            ad = re.search(r'name="([^"]*)"', m.group(1))
            rid = re.search(r'r:id="([^"]*)"', m.group(1))
            durum = re.search(r'state="([^"]*)"', m.group(1))
            t = hedef.get(rid.group(1)) if rid else None
            if ad and t:
                t = t.lstrip("/")
                sonuc.append((_h.unescape(ad.group(1)), t if t.startswith("xl/") else "xl/" + t, (durum.group(1) if durum else "visible")))
    if not sonuc:
        sonuc = [(f"Sayfa{i}", n, "visible") for i, n in enumerate(sorted(a for a in adlar if re.match(r"xl/worksheets/sheet\d+\.xml", a)), 1)]
    return sonuc


def _sayi(metin, kesin):
    if kesin:
        try:
            return Decimal(metin)
        except InvalidOperation:
            return metin
    try:
        f = float(metin)
    except ValueError:
        return metin
    return int(f) if f.is_integer() and abs(f) < 1e15 else f


def xlsx_sayfalar(yol, kesin=False, sayfa=None, azami_hucre=AZAMI_HUCRE):
    """Döner: [{"ad", "durum", "satirlar": [[değer…]], "satir_no": [excel satır no], "gizli": {indeks},
    "birlesik_dolgu": n, "formul_degersiz": n, "formul": n, "tarih_hucre": n, "hucre": n}]
    sayfa verilirse yalnız o sayfa (ad ya da 0'dan sıra). Değerler: str | int/float (ya da kesin=True ise Decimal) | date | bool."""
    yol = Path(yol)
    try:
        z = zipfile.ZipFile(yol)
    except zipfile.BadZipFile:
        raise TabloOkumaHatasi("Bu Excel dosyası açılamadı (eski .xls biçimi ya da bozuk dosya olabilir).")
    with z:
        paylasilan = _paylasilan(z)
        tarih_stil = _tarih_stilleri(z)
        sayfalar = _sayfa_listesi(z)
        if sayfa is not None:
            sec = [s for s in sayfalar if s[0].lower() == str(sayfa).lower()] or \
                  ([sayfalar[int(sayfa)]] if str(sayfa).isdigit() and int(sayfa) < len(sayfalar) else [])
            if not sec:
                raise TabloOkumaHatasi(f"'{sayfa}' sayfası yok: {', '.join(s[0] for s in sayfalar)}")
            sayfalar = sec
        sonuc = []
        toplam = 0
        for ad, parca, durum in sayfalar:
            if parca not in z.namelist():
                continue
            satirlar, satir_no, gizli = [], [], set()
            birlesik = []
            say = {"formul_degersiz": 0, "formul": 0, "tarih_hucre": 0, "hucre": 0}
            with z.open(parca) as f:
                satir_sayac = 0
                for olay, el in iterparse(f, events=("end",)):
                    tag = el.tag
                    if tag == NS + "row":
                        r_no = int(el.get("r")) if el.get("r") else satir_sayac + 1
                        satir_sayac = r_no
                        hucreler = {}
                        sira = 0
                        for c in el.findall(NS + "c"):
                            ref = c.get("r")
                            if ref:
                                _, sutun = _ref(ref)
                            else:
                                sutun = sira + 1
                            sira = sutun
                            t = c.get("t", "n")
                            v_el = c.find(NS + "v")
                            f_el = c.find(NS + "f")
                            v = v_el.text if v_el is not None else None
                            deger = None
                            if f_el is not None:
                                say["formul"] += 1
                                if v is None:
                                    say["formul_degersiz"] += 1
                            if t == "s" and v is not None:
                                try:
                                    deger = paylasilan[int(v)]
                                except (ValueError, IndexError):
                                    deger = v
                            elif t == "inlineStr":
                                is_el = c.find(NS + "is")
                                deger = _metin(is_el) if is_el is not None else ""
                            elif t == "str":
                                deger = v or ""
                            elif t == "b":
                                deger = (v == "1") if v is not None else None
                            elif t == "e":
                                deger = v or "#HATA"
                            elif t == "d" and v:
                                try:
                                    deger = dt.date.fromisoformat(v[:10])
                                except ValueError:
                                    deger = v
                            elif v is not None:
                                s = int(c.get("s", "0") or 0)
                                if s in tarih_stil:
                                    deger = seri_tarih(v)
                                    say["tarih_hucre"] += 1
                                    if deger is None:
                                        deger = _sayi(v, kesin)
                                else:
                                    deger = _sayi(v, kesin)
                            if deger is not None and deger != "":
                                hucreler[sutun] = deger
                                say["hucre"] += 1
                        if el.get("hidden") in ("1", "true"):
                            gizli.add(len(satirlar))
                        mx = max(hucreler) if hucreler else 0
                        satirlar.append([hucreler.get(j) for j in range(1, mx + 1)])
                        satir_no.append(r_no)
                        toplam += len(hucreler)
                        if toplam > azami_hucre:
                            raise TabloOkumaHatasi(f"Dosya çok büyük ({azami_hucre:,} hücreden fazla); eksik okumak yerine durdum.")
                        el.clear()
                    elif tag == NS + "mergeCell":
                        birlesik.append(el.get("ref"))
                    elif tag == NS + "sheetData":
                        el.clear()
            # birleşik hücreler: sol üstteki değer aralığın tamamına (yalnız veri satırlarında)
            indeks = {no: i for i, no in enumerate(satir_no)}
            dolgu = 0
            for ref in birlesik:
                if ":" not in (ref or ""):
                    continue
                a, b = ref.split(":")
                (r1, c1), (r2, c2) = _ref(a), _ref(b)
                if None in (r1, c1, r2, c2) or r1 not in indeks:
                    continue
                kaynak = satirlar[indeks[r1]]
                deger = kaynak[c1 - 1] if c1 - 1 < len(kaynak) else None
                if deger is None:
                    continue
                for rr in range(r1, r2 + 1):
                    if rr not in indeks:
                        continue
                    s_ = satirlar[indeks[rr]]
                    for cc in range(c1, c2 + 1):
                        if rr == r1 and cc == c1:
                            continue
                        while len(s_) < cc:
                            s_.append(None)
                        if s_[cc - 1] is None:
                            s_[cc - 1] = deger
                            dolgu += 1
            sonuc.append({"ad": ad, "durum": durum, "satirlar": satirlar, "satir_no": satir_no, "gizli": gizli,
                          "birlesik_dolgu": dolgu, "birlesik_aralik": len(birlesik), **say})
    return sonuc


def csv_sayfa(yol):
    ham = Path(yol).read_bytes()
    kodlama = None
    for kod in ("utf-8-sig", "cp1254", "latin-1"):
        try:
            metin = ham.decode(kod)
            kodlama = kod
            break
        except UnicodeDecodeError:
            continue
    try:
        dial = csv.Sniffer().sniff(metin[:5000], delimiters=";,\t|")
    except csv.Error:  # csv.excel sınıfının kendisini değiştirmemek için alt sınıf
        dial = type("ArayaCsv", (csv.excel,), {"delimiter": ";" if metin.count(";") > metin.count(",") else ","})
    satirlar = [list(r) for r in csv.reader(io.StringIO(metin), dial)]
    return {"ad": Path(yol).stem, "durum": "visible", "kodlama": kodlama, "satirlar": [[x if x != "" else None for x in r] for r in satirlar],
            "satir_no": list(range(1, len(satirlar) + 1)), "gizli": set(), "birlesik_dolgu": 0, "birlesik_aralik": 0,
            "formul_degersiz": 0, "formul": 0, "tarih_hucre": 0, "hucre": sum(len(r) for r in satirlar)}


def hucre_adresi(sutun_indeksi, satir_no):
    s, n = "", sutun_indeksi + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return f"{s}{satir_no}"
