"""ARYA 6.2 — Kalite Denetçisi: görev bittikten sonra çıktıları AYRI bir aşamada denetler.

Yapay zekâya "doğru mu?" diye sorulmaz. Denetim yalnız Python ile yapılır:
 * çıktı dosyaları var mı, yeniden açılıyor mu, içinde gerçek içerik var mı (boş kapak değil),
 * Excel'e yazılan her sayı, analizdeki değerle (Decimal, kuruşu kuruşuna) aynı mı — dosya openpyxl ile bağımsız okunur,
 * çapraz toplamlar: mağazalar toplamı = genel toplam, aylar toplamı = genel toplam (Excel'den yeniden toplanır),
 * tablo_ozetle / grupla_topla sonuçları kaynak tablodan yeniden toplanır,
 * grafikteki her değer, grafiğin dayandığı tabloda aynı kategori için var mı,
 * raporun özet bölümündeki sayılar Excel'de ya da analiz tablolarında karşılığı olan sayılar mı (uydurma sayı denetimi),
 * kaynak dosyalar hâlâ bulunabiliyor mu, istenen bölümler (Özet, Kaynaklar) var mı.

Sonuç etiketi (kullanıcıya gösterilen):
  "Tamamlandı ve doğrulandı"         — bütün adımlar yapıldı, bütün denetimler geçti
  "Tamamlandı ama bazı kontroller eksik" — adımlar yapıldı, geçemeyen denetim yok ama bazıları yapılamadı
  "Kısmen tamamlandı"                — bir adım atlandı ya da istenen bir çıktı eksik (yanlış sayı yok)
  "Başarısız"                        — çıktı yok ya da bir hesap/tutarlılık denetimi KALDI (yanlış sonuç başarı sayılmaz)
"""

import logging
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

log = logging.getLogger("arya.kalite")

ETIKETLER = ("Tamamlandı ve doğrulandı", "Tamamlandı ama bazı kontroller eksik", "Kısmen tamamlandı", "Başarısız")
K = Decimal("0.01")


class Denetim:
    def __init__(self):
        self.kontroller = []

    def ekle(self, ad, sonuc, ayrinti="", kritik=False):
        """sonuc: 'gecti' | 'kaldi' | 'yapilamadi'."""
        self.kontroller.append({"ad": ad, "sonuc": sonuc, "ayrinti": str(ayrinti)[:400], "kritik": kritik})

    def say(self, sonuc):
        return sum(1 for k in self.kontroller if k["sonuc"] == sonuc)


def _dec(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, Decimal):
        return v
    if isinstance(v, (int, float)):
        return Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
    try:
        return Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None


def _tr(d, n=2):
    d = Decimal(d).quantize(Decimal(1).scaleb(-n))
    return f"{d:,.{n}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _xlsx_sayfalari(yol):
    import openpyxl
    wb = openpyxl.load_workbook(yol, data_only=True, read_only=True)
    s = {}
    for ws in wb.worksheets:
        satirlar = [list(r) for r in ws.iter_rows(values_only=True)]
        s[ws.title] = satirlar
    wb.close()
    return s


def _sayfa_bul(sayfalar, tablo_ad):
    """excel_yaz/rapor_yaz sayfa adı = tablo adı (temizlenmiş, 31 karakter); aynı adlar ' 2' ile ayrılır."""
    hedef = re.sub(r"[\[\]:*?/\\]", "", tablo_ad)[:31]
    for ad in sayfalar:
        if ad == hedef or ad.strip() == hedef.strip():
            return ad
    for ad in sayfalar:
        if ad.startswith(hedef[:26]):
            return ad
    return None


def _belge_metni(yol):
    p = Path(yol)
    if p.suffix.lower() == ".docx":
        from docx import Document
        d = Document(str(p))
        parca = [x.text for x in d.paragraphs]
        for t in d.tables:
            for r in t.rows:
                parca.append(" | ".join(c.text for c in r.cells))
        return "\n".join(parca), [x.text for x in d.paragraphs if x.style is not None and x.style.name.lower().startswith(("heading", "başlık"))]
    if p.suffix.lower() in (".html", ".htm", ".md"):
        m = p.read_text(encoding="utf-8", errors="ignore")
        return re.sub(r"<[^>]+>", " ", m), re.findall(r"<h[12][^>]*>(.*?)</h[12]>", m)
    return "", []


def _pdf_sayfa_metin(yol):
    try:
        import subprocess
        r = subprocess.run(["pdftotext", "-layout", str(yol), "-"], capture_output=True, timeout=60)
        if r.returncode == 0:
            return r.stdout.decode("utf-8", "ignore")
    except Exception:
        pass
    try:
        from .belge_oku import pdf_oku
        v = pdf_oku(str(yol))
        return "\n".join(s.get("metin", "") for s in v.get("sayfalar", [])) if isinstance(v, dict) else str(v)
    except Exception:
        return None


# ---------------------------------------------------------------- denetimler
def _dosyalar(D, ciktilar, istenen):
    from .belge_yaz import dogrula
    acilan = []
    for c in ciktilar:
        p = Path(c.get("yol") or "")
        if p.suffix.lower() in (".png", ".svg", ".json"):
            continue
        if not p.exists():
            D.ekle(f"{p.name} var mı", "kaldi", "dosya yerinde yok", kritik=True)
            continue
        try:
            dogrula(p)
        except Exception as e:
            D.ekle(f"{p.name} açılıyor mu", "kaldi", f"{type(e).__name__}: {e}", kritik=True)
            continue
        acilan.append(p)
        uz = p.suffix.lower()
        if uz == ".docx" or uz in (".html", ".md"):
            metin, basliklar = _belge_metni(p)
            dolu = len(re.sub(r"\s+", "", metin))
            D.ekle(f"{p.name}: gerçek içerik", "gecti" if dolu > 400 else "kaldi", f"{dolu} karakter", kritik=dolu <= 400)
            if uz == ".docx":
                eksik = [b for b in ("Özet", "Kaynaklar") if not any(b in h for h in basliklar)] if basliklar else []
                if basliklar:
                    D.ekle(f"{p.name}: Özet ve Kaynaklar bölümleri", "gecti" if not eksik else "kaldi", "eksik: " + ", ".join(eksik) if eksik else "")
        elif uz == ".pdf":
            m = _pdf_sayfa_metin(p)
            if m is None:
                D.ekle(f"{p.name}: metin içeriği", "yapilamadi", "PDF metni okunamadı (pdftotext yok)")
            else:
                dolu = len(re.sub(r"\s+", "", m))
                D.ekle(f"{p.name}: metin içeriği", "gecti" if dolu > 400 else "kaldi", f"{dolu} karakter", kritik=dolu <= 400)
        elif uz == ".xlsx":
            try:
                s = _xlsx_sayfalari(p)
                dolu = sum(1 for rows in s.values() for r in rows[1:] if any(x not in (None, "") for x in r))
                D.ekle(f"{p.name}: veri satırı", "gecti" if dolu else "kaldi", f"{len(s)} sayfa, {dolu} veri satırı", kritik=not dolu)
            except Exception as e:
                D.ekle(f"{p.name}: yeniden okuma", "kaldi", f"{type(e).__name__}", kritik=True)
    turler = {p.suffix.lower().lstrip(".") for p in acilan}
    for t in istenen:
        if t in ("docx", "xlsx", "pdf"):
            D.ekle(f"istenen {t.upper()} üretildi", "gecti" if t in turler else "kaldi", "" if t in turler else "çıktı yok")
    return acilan


def _excel_tablo_esit(D, xlsx, tablolar, etiket):
    """Analizdeki tabloların Excel'deki karşılığı hücre hücre aynı mı (sayılar Decimal, kuruşa)."""
    try:
        sayfalar = _xlsx_sayfalari(xlsx)
    except Exception as e:
        D.ekle(f"{etiket}: Excel yeniden okunamadı", "kaldi", type(e).__name__, kritik=True)
        return None
    toplam, fark = 0, []
    for t in tablolar:
        ad = _sayfa_bul(sayfalar, t["ad"])
        if ad is None:
            fark.append(f"'{t['ad']}' sayfası yok")
            continue
        rows = sayfalar[ad]
        if not rows or [str(x) if x is not None else "" for x in rows[0][:len(t["basliklar"])]] != [str(b) for b in t["basliklar"]]:
            fark.append(f"'{ad}' başlıkları farklı")
            continue
        for i, r in enumerate(t["satirlar"][:50000]):
            xr = rows[i + 1] if i + 1 < len(rows) else []
            for j, v in enumerate(r):
                if isinstance(v, (Decimal, int, float)) and not isinstance(v, bool):
                    toplam += 1
                    x = _dec(xr[j] if j < len(xr) else None)
                    a = _dec(v)
                    if x is None or (abs(x - a) > Decimal("0.005") if isinstance(v, (Decimal, float)) else x != a):
                        fark.append(f"{ad}!{chr(65 + j) if j < 26 else j}{i + 2}: analiz {v}, Excel {xr[j] if j < len(xr) else None}")
    if fark:
        D.ekle(f"{etiket}: Excel değerleri = analiz", "kaldi", f"{len(fark)} fark: " + "; ".join(fark[:4]), kritik=True)
    elif toplam:
        D.ekle(f"{etiket}: Excel değerleri = analiz", "gecti", f"{toplam} sayısal hücre karşılaştırıldı")
    return sayfalar


def _satis_capraz(D, analiz, sayfalar):
    """Excel'den bağımsız yeniden toplama: mağaza sayfası toplamı = özet; aylık sayfa toplamı = özet brüt."""
    def tablo(ad):
        a = _sayfa_bul(sayfalar, ad) if sayfalar else None
        return sayfalar[a] if a else None
    ozet, mag, ay = tablo("Özet (para birimi başına)"), tablo("Mağaza bazında"), tablo("Aylık dağılım")
    if not (ozet and mag and ay):
        D.ekle("Satış: çapraz toplamlar (Excel'den)", "yapilamadi", "Özet/Mağaza/Aylık sayfalarından biri yok")
        return
    bo, bm, ba = ozet[0], mag[0], ay[0]
    hatalar, n = [], 0
    for r in ozet[1:]:
        para = r[0]
        for alan in ("Brüt (KDV dahil)", "KDV", "Net (KDV hariç)", "İade", "Komisyon", "Hizmet bedeli", "Kargo", "Satıcıya kalan"):
            if alan not in bo or alan not in bm:
                continue
            n += 1
            beklenen = _dec(r[bo.index(alan)]).quantize(K)
            mt = sum((_dec(x[bm.index(alan)]).quantize(K) for x in mag[1:] if x[1] == para and x[bm.index(alan)] is not None), Decimal(0))
            if mt != beklenen:
                hatalar.append(f"{para} {alan}: mağazalar {mt} ≠ özet {beklenen}")
        for alan in ("Brüt (KDV dahil)", "İade", "Komisyon"):
            if alan not in ba:
                continue
            n += 1
            beklenen = _dec(r[bo.index(alan)]).quantize(K)
            at = sum((_dec(x[ba.index(alan)]).quantize(K) for x in ay[1:] if x[1] == para and x[ba.index(alan)] is not None), Decimal(0))
            if at != beklenen:
                hatalar.append(f"{para} {alan}: aylar {at} ≠ özet {beklenen}")
        if all(a in bo for a in ("Brüt (KDV dahil)", "İade", "Komisyon", "Kargo", "Satıcıya kalan")):
            n += 1
            k = _dec(r[bo.index("Brüt (KDV dahil)")]) - _dec(r[bo.index("İade")]) - _dec(r[bo.index("Komisyon")]) - _dec(r[bo.index("Kargo")])
            if "Hizmet bedeli" in bo:
                k -= _dec(r[bo.index("Hizmet bedeli")]) or 0
            if k.quantize(K) != _dec(r[bo.index("Satıcıya kalan")]).quantize(K):
                hatalar.append(f"{para}: brüt − iade − komisyon − kargo = {k} ≠ satıcıya kalan {r[bo.index('Satıcıya kalan')]}")
    D.ekle("Satış: çapraz toplamlar (Excel'den yeniden toplandı)", "kaldi" if hatalar else "gecti",
           "; ".join(hatalar[:4]) if hatalar else f"{n} toplam yeniden hesaplandı", kritik=bool(hatalar))
    mut = [m for m in analiz.get("tablolar", []) if m.get("ad") == "Mutabakat kontrolleri"]
    if mut:
        tutmayan = [r[0] for r in mut[0]["satirlar"] if r[3] != "Tutuyor"]
        D.ekle("Satış: motorun mutabakat kontrolleri", "kaldi" if tutmayan else "gecti",
               ", ".join(tutmayan[:3]) if tutmayan else f"{len(mut[0]['satirlar'])} kontrol", kritik=bool(tutmayan))


def _grafik_tablo(D, grafik, tablolar):
    """Grafikteki her (kategori, seri) değeri, dayandığı tablodaki aynı kategori/sütun değeriyle aynı mı."""
    ad = grafik.get("veri_tablosu")
    t = next((x for x in tablolar if x.get("ad") == ad), None) if ad else None
    if t is None:  # tablo adı yoksa: kategori sütunu ilk metin sütunu, seriler aynı adlı sütunlar
        t = next((x for x in tablolar if all(s[0] in x.get("basliklar", []) for s in grafik["seriler"])), None)
    if t is None:
        D.ekle(f"Grafik '{grafik['baslik'][:50]}' = tablo", "yapilamadi", "grafiğin dayandığı tablo bulunamadı")
        return
    b = t["basliklar"]
    fark, n = [], 0
    # kategori sütunu: grafiğin kategorilerini en çok içeren sütun
    kj = max(range(len(b)), key=lambda j: sum(1 for r in t["satirlar"] if str(r[j]) in grafik["kategoriler"]))
    for sad, degerler in grafik["seriler"]:
        if sad in b:
            sj = b.index(sad)
            sec = None
        else:  # 'Brüt' / 'İade' gibi kısa seri adı → sütun adının başı
            sj = next((j for j, x in enumerate(b) if str(x).startswith(sad)), None)
            sec = None
        if sj is None:
            fark.append(f"'{sad}' serisi tabloda yok")
            continue
        for i, kat in enumerate(grafik["kategoriler"]):
            satirlar = [r for r in t["satirlar"] if str(r[kj]) == kat]
            if "Para" in b and len(satirlar) > 1:  # aylık tablo para birimi başına: grafik TL serisini çizer
                para_g = re.search(r"\((TL|EUR|USD|GBP)", grafik["baslik"])
                if para_g:
                    satirlar = [r for r in satirlar if r[b.index("Para")] == para_g.group(1)]
            if not satirlar:
                fark.append(f"'{kat}' tabloda yok")
                continue
            n += 1
            tv = _dec(satirlar[0][sj]) or Decimal(0)
            gv = _dec(degerler[i]) or Decimal(0)
            if abs(tv - gv) > Decimal("0.005"):
                fark.append(f"{kat}/{sad}: grafik {gv} ≠ tablo {tv}")
    D.ekle(f"Grafik '{grafik['baslik'][:50]}' = tablo", "kaldi" if fark else "gecti",
           "; ".join(fark[:4]) if fark else f"{n} değer tabloyla aynı", kritik=bool(fark))


def _ozet_yeniden(D, analiz, kaynak_tablo):
    """tablo_ozetle: sütun istatistiklerindeki toplamlar kaynak tablodan yeniden toplanır."""
    from .araclar import sayiya
    st = next((t for t in analiz.get("tablolar", []) if t.get("ad") == "Sütun istatistikleri"), None)
    if not st or not kaynak_tablo:
        return
    b = kaynak_tablo["basliklar"]
    fark, n = [], 0
    for r in st["satirlar"]:
        if r[1] != "sayı" or r[0] not in b:
            continue
        j = b.index(r[0])
        yeni = sum(x for x in (sayiya(s[j]) for s in kaynak_tablo["satirlar"]) if x is not None)
        n += 1
        if abs(Decimal(repr(yeni)) - Decimal(repr(float(r[3])))) > Decimal("0.005"):
            fark.append(f"{r[0]}: rapor {r[3]} ≠ yeniden {yeni}")
    if n:
        D.ekle(f"'{analiz.get('baslik', '')[:40]}' toplamları kaynaktan yeniden hesaplandı", "kaldi" if fark else "gecti",
               "; ".join(fark[:3]) if fark else f"{n} sütun", kritik=bool(fark))


def _grup_yeniden(D, grup, kaynak_tablo):
    from .araclar import sayiya
    if not kaynak_tablo or len(grup.get("basliklar", [])) != 2:
        return
    gb, deger_ad = grup["basliklar"]
    m = re.match(r"(.+) \((toplam|ortalama|adet)\)$", deger_ad)
    if not m or m.group(2) != "toplam" or gb not in kaynak_tablo["basliklar"] or m.group(1) not in kaynak_tablo["basliklar"]:
        return
    g, d = kaynak_tablo["basliklar"].index(gb), kaynak_tablo["basliklar"].index(m.group(1))
    ref = {}
    for r in kaynak_tablo["satirlar"]:
        k = str(r[g]).strip() if r[g] not in (None, "") else "(boş)"
        v = sayiya(r[d])
        if v is not None:
            ref[k] = ref.get(k, 0) + v
    fark = [f"{k}: {v}≠{ref.get(k)}" for k, v in grup["satirlar"] if abs((ref.get(k) or 0) - (v or 0)) > 0.005]
    D.ekle(f"Gruplama '{grup.get('ad', '')[:40]}' kaynaktan yeniden toplandı", "kaldi" if fark else "gecti",
           "; ".join(fark[:3]) if fark else f"{len(grup['satirlar'])} grup", kritik=bool(fark))


_SAYI_TR = re.compile(r"(?<![\d.,])-?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?![\d,]|\.\d)|(?<![\d.,])-?\d+,\d{2}(?![\d])")


def _uydurma_sayi(D, belge, tablolar, sayfalar):
    """Raporun Özet paragraflarındaki para/sayı ifadeleri (1.234,56 / 12.345) analiz tablolarında ya da Excel'de var mı."""
    metin, _ = _belge_metni(belge)
    ozet = metin.split("\n")
    # yalnız paragraf satırları (tablo satırları ' | ' içerir) ve yöntem/kaynak bölümleri hariç
    paragraf = [s for s in ozet if " | " not in s]
    bilinen = set()
    for t in tablolar:
        for r in t.get("satirlar", []):
            for v in r:
                d = _dec(v) if isinstance(v, (Decimal, int, float)) and not isinstance(v, bool) else None
                if d is not None:
                    bilinen.add(_tr(d))
                    bilinen.add(_tr(d, 0))
    for rows in (sayfalar or {}).values():
        for r in rows:
            for v in r:
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    bilinen.add(_tr(Decimal(repr(v))))
                    bilinen.add(_tr(Decimal(repr(v)), 0))
    bulunan, yabanci = 0, []
    for s in paragraf:
        if re.search(r"(?i)kaynaklar|yöntem|hazırlayan|\d{2}\.\d{2}\.\d{4}", s):
            continue
        for m in _SAYI_TR.finditer(s):
            x = m.group(0)
            onceki = s[max(0, m.start() - 1):m.start()]
            if onceki == "%":
                continue  # yüzde: tablodan türetilmiş oran
            bulunan += 1
            if x not in bilinen and x.lstrip("-") not in bilinen:
                yabanci.append(x)
    if not bulunan:
        D.ekle("Özetteki sayılar tablolarda var (uydurma sayı denetimi)", "yapilamadi", "özette denetlenecek sayı yok")
        return
    D.ekle("Özetteki sayılar tablolarda var (uydurma sayı denetimi)", "kaldi" if yabanci else "gecti",
           f"karşılığı olmayan: {', '.join(yabanci[:6])}" if yabanci else f"{bulunan} sayının hepsi tablolarda/Excel'de var",
           kritik=bool(yabanci))


def denetle(ciktilar, degerler, istenen=(), kaynaklar=(), adim_durumlari=()):
    """ciktilar: [{"yol", "tur"}]; degerler: ara sonuçlar (ad → nesne); kaynaklar: [{"yol"}]; adim_durumlari: ["tamam"|"atlandi"...].
    Döner: {"etiket", "kontroller", "ozet"}."""
    D = Denetim()
    try:
        acilan = _dosyalar(D, ciktilar, list(istenen))
    except Exception as e:  # denetçinin kendi hatası görevi düşürmez ama başarı da sayılmaz
        log.exception("Kalite denetimi (dosyalar)")
        D.ekle("dosya denetimi", "yapilamadi", f"{type(e).__name__}: {e}")
        acilan = []
    xlsx = [p for p in acilan if p.suffix.lower() == ".xlsx"]
    docx = [p for p in acilan if p.suffix.lower() == ".docx"]
    analizler = [v for v in degerler.values() if isinstance(v, dict) and v.get("tur") == "analiz"]
    tum_tablolar = [t for a in analizler for t in a.get("tablolar") or []] + \
                   [v for v in degerler.values() if isinstance(v, dict) and v.get("tur") == "tablo"]
    try:
        sayfalar = None
        for a in analizler:
            if xlsx and a.get("tablolar"):
                sayfalar = _excel_tablo_esit(D, xlsx[0], a["tablolar"], a.get("baslik", "analiz")[:40]) or sayfalar
            if a.get("alt_tur") == "satis":
                _satis_capraz(D, a, sayfalar)
            for g in a.get("grafikler") or []:
                _grafik_tablo(D, g, a.get("tablolar") or [])
        kaynak_tablolar = [v for v in degerler.values() if isinstance(v, dict) and v.get("tur") == "tablo" and v.get("kaynak")
                           and Path(str(v.get("kaynak"))).suffix.lower() in (".xlsx", ".xlsm", ".csv")]
        for a in analizler:
            if a.get("alt_tur") == "tablo_ozeti":
                kt = next((t for t in kaynak_tablolar if t.get("ad") == a.get("kaynak_tablo")), None)
                _ozet_yeniden(D, a, kt)
        for v in degerler.values():
            if isinstance(v, dict) and v.get("tur") == "tablo" and re.search(r" bazında .+ \(toplam\)$", v.get("ad", "")):
                kt = next((t for t in kaynak_tablolar if t.get("kaynak") == v.get("kaynak")), None)
                _grup_yeniden(D, v, kt)
        for v in degerler.values():
            if isinstance(v, dict) and v.get("tur") == "grafik":
                _grafik_tablo(D, v, tum_tablolar)
        if docx and (tum_tablolar or sayfalar):
            _uydurma_sayi(D, docx[0], tum_tablolar, sayfalar or (_xlsx_sayfalari(xlsx[0]) if xlsx else None))
    except Exception as e:
        log.exception("Kalite denetimi (hesap)")
        D.ekle("hesap denetimi", "yapilamadi", f"{type(e).__name__}: {e}")
    eksik_kaynak = [k.get("yol") for k in kaynaklar if k.get("yol") and not Path(k["yol"]).exists()]
    if kaynaklar:
        D.ekle("kaynak dosyalar bulunabiliyor", "kaldi" if eksik_kaynak else "gecti",
               ", ".join(Path(x).name for x in eksik_kaynak[:3]) if eksik_kaynak else f"{len(kaynaklar)} kaynak")
    atlanan = sum(1 for d in adim_durumlari if d == "atlandi")
    kritik_kaldi = any(k["sonuc"] == "kaldi" and k["kritik"] for k in D.kontroller)
    kaldi = D.say("kaldi")
    if not acilan or kritik_kaldi:
        etiket = ETIKETLER[3]
    elif atlanan or kaldi:
        etiket = ETIKETLER[2]
    elif D.say("yapilamadi") or not any(k["sonuc"] == "gecti" and ("=" in k["ad"] or "yeniden" in k["ad"]) for k in D.kontroller):
        etiket = ETIKETLER[1]  # hiçbir hesap denetimi yapılamadıysa "doğrulandı" denmez
    else:
        etiket = ETIKETLER[0]
    ozet = f"{etiket} — {D.say('gecti')} denetim geçti, {kaldi} kaldı, {D.say('yapilamadi')} yapılamadı" + \
           (f", {atlanan} adım atlandı" if atlanan else "")
    return {"etiket": etiket, "kontroller": D.kontroller, "ozet": ozet}
