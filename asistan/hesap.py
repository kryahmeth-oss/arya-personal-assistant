"""ARYA 5.3 — sesli hesap, birim çevirme ve gün sayma.

Güvenlik: söylenen metin hiçbir zaman Python ifadesi olarak çalıştırılmaz (eval yok). Sayılar ve işlem sözcükleri
küçük bir ayrıştırıcıyla belirteçlere çevrilir; yalnız + − × ÷ ve üs hesaplanır.
"""
import calendar
import datetime as dt
import math
import re

_TR = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"})

BIRLER = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80,
         "doksan": 90}
BUYUK = {"bin": 1000, "milyon": 10 ** 6, "milyar": 10 ** 9}
AYLAR = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim", "aralik"]
AY_ADI = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
GUN_ADI = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def sadelestir(metin):
    """Küçük harf, Türkçe harfler sadeleşir; ondalık/binlik yazımı korunur ('1.250,75' → '1250.75')."""
    s = (metin or "").replace("İ", "i").replace("I", "ı").lower().translate(_TR)
    s = re.sub(r"(?<=\d)[’'`´]", " ", s)                       # 1250'nin → 1250 nin
    s = re.sub(r",(?=\s)", " ", s)                              # "300, 1200'ün" — virgülden sonra boşluk: ayraç
    s = re.sub(r"\b(\d{1,3}(?:\.\d{3})+),(\d+)\b", lambda m: m.group(1).replace(".", "") + "." + m.group(2), s)
    s = re.sub(r"\b(\d{1,3}(?:\.\d{3})+)\b(?![.,]\d)", lambda m: m.group(1).replace(".", ""), s)
    s = re.sub(r"\b(\d+),(\d+)\b", r"\1.\2", s)                # 3,5 → 3.5
    s = s.replace("%", " yuzde ")
    s = re.sub(r"[’'`´]", " ", s)
    s = re.sub(r"(?<=\d)\s*([x×*/+^])\s*(?=\d)", r" \1 ", s)    # 4x5 → 4 x 5
    s = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", s)    # 5kg → 5 kg
    s = re.sub(r"[?!:;\"()]", " ", s)
    s = re.sub(r"(?<!\d)[.,](?!\d)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_SAYI_SOZ = sorted(list(BIRLER) + list(ONLAR) + ["yuz", "bin", "milyon", "milyar"], key=len, reverse=True)
_EKLER = ("ye", "ya", "e", "a", "nin", "nun", "in", "un", "den", "dan", "ten", "tan", "de", "da", "te", "ta", "yi",
          "yu", "i", "u", "si", "su", "le", "la", "yle", "yla")


def _sayi_ekli(t):
    """'elliye' → 'elli', 'dörde' → 'dort', 'bine' → 'bin', 'otuza' → 'otuz' (sayı sözcüğü + ek). Yoksa None."""
    for k in _SAYI_SOZ:
        for kok in {k, k[:-1] + "d" if k.endswith("t") else k}:
            if t.startswith(kok) and t[len(kok):] in _EKLER:
                return k
    return None


def sayilari_coz(s):
    """'dört yüz elli' → 450, 'iki bin yirmi yedi' → 2027, 'üç virgül beş' → 3.5, 'bir buçuk' → 1.5,
    'bin iki yüz elliye' → 1250."""
    tok = []
    for t in s.split():
        if t in BIRLER or t in ONLAR or t in BUYUK or t in ("yuz", "yuzde", "bucuk", "virgul"):
            tok.append(t)
            continue
        k = _sayi_ekli(t)
        if k:
            tok += [k, "|"]  # ekli sayı sözcüğü sayıyı bitirir: "bin iki yüz elliye | yüzde yirmi"
        else:
            tok.append(t)
    out, i = [], 0
    while i < len(tok):
        t = tok[i]
        if t in BIRLER or t in ONLAR or t in ("yuz", "bin") or (t in BUYUK and out and isinstance(out[-1], float)):
            toplam, grup, j, gordu = 0.0, 0.0, i, False
            while j < len(tok):
                w = tok[j]
                if w in BIRLER:
                    grup += BIRLER[w]
                elif w in ONLAR:
                    grup += ONLAR[w]
                elif w == "yuz":
                    grup = (grup or 1) * 100
                elif w in BUYUK:
                    toplam += (grup or 1) * BUYUK[w]
                    grup = 0
                else:
                    break
                gordu = True
                j += 1
            if not gordu:
                out.append(t)
                i += 1
                continue
            deger = toplam + grup
            if j < len(tok) and tok[j] == "bucuk":
                deger += 0.5
                j += 1
            elif j + 1 < len(tok) and tok[j] == "virgul" and (tok[j + 1] in BIRLER or tok[j + 1] in ONLAR
                                                               or re.fullmatch(r"\d+", tok[j + 1])):
                k = j + 1
                ond = ""
                while k < len(tok) and (tok[k] in BIRLER or tok[k] in ONLAR or re.fullmatch(r"\d+", tok[k])):
                    ond += str(BIRLER.get(tok[k], ONLAR.get(tok[k], tok[k])))
                    k += 1
                deger = float(f"{int(deger)}.{ond}")
                j = k
            out.append(float(deger))
            i = j
            continue
        if re.fullmatch(r"\d+(\.\d+)?", t):
            v = float(t)
            if i + 1 < len(tok) and tok[i + 1] in BUYUK:  # "2 bin", "1,5 milyon"
                v *= BUYUK[tok[i + 1]]
                i += 1
            if i + 1 < len(tok) and tok[i + 1] == "bucuk":
                v += 0.5
                i += 1
            out.append(v)
        elif t != "|":
            out.append(t)
        i += 1
    return [x for x in out if x != "|"]


def bicim(x):
    """Konuşmaya uygun sayı: 1475 · 2,5 · 0,33 · 1250000."""
    if x is None or isinstance(x, complex) or math.isnan(x) or math.isinf(x):
        return "tanımsız"
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    y = f"{x:.4f}" if abs(x) < 1 else f"{x:.2f}"
    return y.rstrip("0").rstrip(".").replace(".", ",")


_IYELIK_BIR = {0: "ı", 1: "i", 2: "si", 3: "ü", 4: "ü", 5: "i", 6: "sı", 7: "si", 8: "i", 9: "u"}
_IYELIK_ON = {1: "u", 2: "si", 3: "u", 4: "ı", 5: "si", 6: "ı", 7: "i", 8: "i", 9: "ı"}


def iyelik(x):
    """Sayıdan sonra 3. tekil iyelik eki: 18'i, 10'u, 25'i, 40'ı, 100'ü, 2,5'i."""
    b = bicim(x)
    rakam = b.replace(",", "").lstrip("-")
    if not rakam.isdigit():
        return f"{b}'i"
    n = int(rakam)
    if n == 0:
        ek = "ı"
    elif n % 10:
        ek = _IYELIK_BIR[n % 10]
    elif n % 100:
        ek = _IYELIK_ON[(n // 10) % 10]
    elif n % 1000:
        ek = "ü"
    else:
        ek = "i"
    return f"{b}'{ek}"


# ----------------------------------------------------------------------------- dört işlem
_OP = {"arti": "+", "+": "+", "topla": "+", "eksi": "-", "-": "-", "cikar": "-", "carpi": "*", "kere": "*",
       "x": "*", "×": "*", "*": "*", "bolu": "/", "/": "/", "bol": "/", "uzeri": "^", "^": "^", "ussu": "^"}
_ONCELIK = {"+": 1, "-": 1, "*": 2, "/": 2, "^": 3}


def _ifade(dizi):
    """[sayı, op, sayı, ...] → sonuç (öncelik kuralıyla). Hatalıysa None."""
    cikis, yigin = [], []
    bekle_sayi = True
    for x in dizi:
        if isinstance(x, float):
            if not bekle_sayi:
                return None
            cikis.append(x)
            bekle_sayi = False
        elif x in _ONCELIK:
            if bekle_sayi:
                return None
            while yigin and (_ONCELIK[yigin[-1]] > _ONCELIK[x] or (_ONCELIK[yigin[-1]] == _ONCELIK[x] and x != "^")):
                cikis.append(yigin.pop())
            yigin.append(x)
            bekle_sayi = True
        else:
            return None
    if bekle_sayi:
        return None
    cikis.extend(reversed(yigin))
    st = []
    for x in cikis:
        if isinstance(x, float):
            st.append(x)
            continue
        if len(st) < 2:
            return None
        b, a = st.pop(), st.pop()
        if x == "/" and b == 0:
            raise ZeroDivisionError
        if x == "^" and (abs(b) > 64 or abs(a) > 1e6):
            return None
        st.append({"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else 0, "^": a ** b}[x])
    return st[0] if len(st) == 1 else None


def hesapla(metin):
    """Döner: (cevap metni) ya da None (hesap değilse)."""
    s = sadelestir(metin)
    t = sayilari_coz(s)
    sayilar = [x for x in t if isinstance(x, float)]
    if not sayilar:
        return None
    w = [x for x in t if isinstance(x, str)]
    try:
        # Yüzde: "1250'nin yüzde 18'i", "1250'ye yüzde 20 KDV ekle", "1250'den yüzde 15 indirim", "300, 1200'ün yüzde kaçı"
        if "yuzde" in w:
            yi = t.index("yuzde")
            once = [x for x in t[:yi] if isinstance(x, float)]
            sonra = [x for x in t[yi + 1:] if isinstance(x, float)]
            if "kaci" in w or "kacidir" in w:
                if len(once) >= 2:
                    a, b = once[-2], once[-1]
                    return f"{bicim(a)}, {bicim(b)} sayısının yüzde {iyelik(a / b * 100)}."
                return None
            if once and sonra:
                a, p = once[-1], sonra[0]
                metin_s = " ".join(w)
                if re.search(r"\b(ekle|arti|dahil|kdv|zam|fazlasi|artir)", metin_s):
                    return f"{bicim(a)} artı yüzde {bicim(p)}: {bicim(a * (1 + p / 100))}."
                if re.search(r"\b(indirim|dus|eksi|cikar|azalt|eksigi|indir)", metin_s):
                    return f"{bicim(a)} eksi yüzde {bicim(p)}: {bicim(a * (1 - p / 100))}."
                return f"{bicim(a)} sayısının yüzde {iyelik(p)} {bicim(a * p / 100)}."
            if sonra and len(sonra) >= 2:  # "yüzde 18'i 1250"
                return f"{bicim(sonra[1])} sayısının yüzde {iyelik(sonra[0])} {bicim(sonra[1] * sonra[0] / 100)}."
            return None
        if any(x.startswith("karekok") for x in w):
            return f"{bicim(sayilar[0])} sayısının karekökü {bicim(math.sqrt(sayilar[0]))}." if sayilar[0] >= 0 else \
                "Negatif sayının gerçek karekökü yok."
        if any(x.startswith("karesi") for x in w) and len(sayilar) == 1:
            return f"{bicim(sayilar[0])} sayısının karesi {bicim(sayilar[0] ** 2)}."
        if any(x.startswith("kupu") for x in w) and len(sayilar) == 1:
            return f"{bicim(sayilar[0])} sayısının küpü {bicim(sayilar[0] ** 3)}."
        # Dört işlem: yalnız sayı ve işlem sözcükleri arasında kalan kısım
        dizi = []
        for x in t:
            if isinstance(x, float):
                dizi.append(x)
            elif x in _OP:
                dizi.append(_OP[x])
            elif dizi and isinstance(dizi[-1], float) and x in {"ile", "ve"} and "carp" in " ".join(w):
                dizi.append("*")
        while dizi and not isinstance(dizi[0], float):
            dizi.pop(0)
        while dizi and not isinstance(dizi[-1], float):
            dizi.pop()
        if len(dizi) >= 3:
            r = _ifade(dizi)
            if r is not None:
                okunus = " ".join(bicim(x) if isinstance(x, float) else
                                  {"+": "artı", "-": "eksi", "*": "çarpı", "/": "bölü", "^": "üzeri"}[x] for x in dizi)
                return f"{okunus} eşittir {bicim(r)}."
    except ZeroDivisionError:
        return "Sıfıra bölme tanımsız."
    except (OverflowError, ValueError):
        return "Bu sayı çok büyük, hesaplayamadım."
    return None


def hesap_mi(metin):
    """Niyet için: cümle bir hesap isteği mi (dört işlem sözcüğü ya da yüzde + iki sayı)?"""
    s = sadelestir(metin)
    t = sayilari_coz(s)
    n = sum(isinstance(x, float) for x in t)
    w = [x for x in t if isinstance(x, str)]
    if re.search(r"\b(ses|sesi|sesini|parlaklik|dolar|euro|avro|sterlin|altin|tl|lira|dakika|saniye|saat|alarm|"
                 r"hatirlat|zamanlayici)\b", s):
        return False
    if n >= 2 and any(x in _OP for x in w):
        return True
    if n >= 2 and "yuzde" in w:
        return True
    if n >= 1 and any(x.startswith(("karekok", "karesi", "kupu")) for x in w):
        return True
    return False


# ----------------------------------------------------------------------------- birim çevirme
# (önek, birim adı, tür, temel birime çarpan)
BIRIMLER = [
    ("milimetre", "milimetre", "uzunluk", 0.001), ("mm", "milimetre", "uzunluk", 0.001),
    ("santimetre", "santimetre", "uzunluk", 0.01), ("santim", "santimetre", "uzunluk", 0.01),
    ("cm", "santimetre", "uzunluk", 0.01), ("kilometre", "kilometre", "uzunluk", 1000.0),
    ("km", "kilometre", "uzunluk", 1000.0), ("metre", "metre", "uzunluk", 1.0),
    ("inc", "inç", "uzunluk", 0.0254), ("inch", "inç", "uzunluk", 0.0254), ("parmak", "inç", "uzunluk", 0.0254),
    ("ayak", "ayak", "uzunluk", 0.3048), ("feet", "ayak", "uzunluk", 0.3048), ("fit", "ayak", "uzunluk", 0.3048),
    ("yarda", "yarda", "uzunluk", 0.9144), ("deniz mil", "deniz mili", "uzunluk", 1852.0),
    ("mil", "mil", "uzunluk", 1609.344),
    ("miligram", "miligram", "agirlik", 1e-6), ("kilogram", "kilogram", "agirlik", 1.0),
    ("kilo", "kilogram", "agirlik", 1.0), ("kg", "kilogram", "agirlik", 1.0), ("gram", "gram", "agirlik", 0.001),
    ("ton", "ton", "agirlik", 1000.0), ("libre", "libre", "agirlik", 0.45359237),
    ("pound", "libre", "agirlik", 0.45359237), ("ons", "ons", "agirlik", 0.028349523),
    ("mililitre", "mililitre", "hacim", 0.001), ("ml", "mililitre", "hacim", 0.001), ("litre", "litre", "hacim", 1.0),
    ("galon", "galon", "hacim", 3.785411784), ("metrekup", "metreküp", "hacim", 1000.0),
    ("kilometrekare", "kilometrekare", "alan", 1e6), ("metrekare", "metrekare", "alan", 1.0),
    ("hektar", "hektar", "alan", 10000.0), ("dekar", "dekar", "alan", 1000.0), ("donum", "dönüm", "alan", 1000.0),
    ("terabayt", "terabayt", "veri", 1024.0 ** 4), ("tb", "terabayt", "veri", 1024.0 ** 4),
    ("gigabayt", "gigabayt", "veri", 1024.0 ** 3), ("gb", "gigabayt", "veri", 1024.0 ** 3),
    ("megabayt", "megabayt", "veri", 1024.0 ** 2), ("mb", "megabayt", "veri", 1024.0 ** 2),
    ("kilobayt", "kilobayt", "veri", 1024.0), ("kb", "kilobayt", "veri", 1024.0),
    ("hafta", "hafta", "sure", 604800.0), ("gun", "gün", "sure", 86400.0), ("saat", "saat", "sure", 3600.0),
    ("dakika", "dakika", "sure", 60.0), ("saniye", "saniye", "sure", 1.0),
    ("santigrat", "santigrat", "sicaklik", None), ("celsius", "santigrat", "sicaklik", None),
    ("fahrenhayt", "fahrenhayt", "sicaklik", None), ("fahrenheit", "fahrenhayt", "sicaklik", None),
    ("kelvin", "kelvin", "sicaklik", None),
]
_KISA_TAM = {"mm", "cm", "km", "kg", "ml", "tb", "gb", "mb", "kb", "mil", "ton", "ons", "fit", "gun", "inc"}


_BIRIM_SIRALI = sorted(BIRIMLER, key=lambda b: -len(b[0]))  # "metrekare" "metre"den, "kilogram" "kilo"dan önce


def _birim(tok, tok2=""):
    for on, ad, tur, k in _BIRIM_SIRALI:
        if " " in on:
            if f"{tok} {tok2}".startswith(on):
                return ad, tur, k, 2
            continue
        if on in _KISA_TAM:
            if tok == on or re.fullmatch(on + r"(e|a|ye|ya|i|u|yi|yu|de|da|den|dan|ta|te|tan|ten|lik|luk)?", tok):
                return ad, tur, k, 1
        elif tok.startswith(on):
            return ad, tur, k, 1
    return None


def _sicaklik(v, a, b):
    c = v if a == "santigrat" else (v - 32) * 5 / 9 if a == "fahrenhayt" else v - 273.15
    return c if b == "santigrat" else c * 9 / 5 + 32 if b == "fahrenhayt" else c + 273.15


def birim_cevir(metin):
    """'3 inç kaç santim', '5 kilo kaç libre', '100 fahrenhayt kaç derece', '2 gigabayt kaç megabayt'.
    Döner: cevap ya da None."""
    s = sadelestir(metin)
    s = re.sub(r"\bderece\b", "santigrat", s) if "fahrenhayt" in s or "fahrenheit" in s or "kelvin" in s else s
    t = sayilari_coz(s)
    deger, kaynak, hedef = None, None, None
    i = 0
    while i < len(t):
        x = t[i]
        if isinstance(x, float) and deger is None:
            deger = x
            i += 1
            continue
        if isinstance(x, str):
            b = _birim(x, t[i + 1] if i + 1 < len(t) and isinstance(t[i + 1], str) else "")
            if b:
                if deger is not None and kaynak is None:
                    kaynak = b
                elif kaynak is not None and hedef is None:
                    hedef = b
                i += b[3]
                continue
        i += 1
    if deger is None or not kaynak or not hedef or kaynak[1] != hedef[1] or kaynak[0] == hedef[0]:
        return None
    if kaynak[1] == "sicaklik":
        r = _sicaklik(deger, kaynak[0], hedef[0])
    else:
        r = deger * kaynak[2] / hedef[2]
    return f"{bicim(deger)} {kaynak[0]}, {bicim(r)} {hedef[0]} eder."


def birim_mi(metin):
    s = sadelestir(metin)
    if not re.search(r"\b(kac|cevir|donustur|eder|yapar)\b", s):
        return False
    return birim_cevir(metin) is not None


# ----------------------------------------------------------------------------- gün sayma
def _hedef_tarih(s, bugun, ozel_gunler=None):
    """Söylenen hedef → (tarih, ad). ozel_gunler: [(date, ad), ...] (sıradaki 400 gün)."""
    if re.search(r"\byil ?basi", s):
        t = dt.date(bugun.year + 1, 1, 1)
        return t, "Yılbaşı"
    if ozel_gunler:
        sozcukler = [w for w in s.split() if len(w) >= 4 and w not in {"kadar", "kaldi", "kaldi", "gunu", "gune",
                                                                         "gun", "gunler", "gunleri"}]
        en_iyi = None
        for t, ad in ozel_gunler:
            a = ad.replace("İ", "i").lower().translate(_TR)
            eslesen = sum(1 for w in sozcukler if any(k.startswith(w[:5]) for k in a.split()))
            # "Kurban Bayramı" söylendiyse "Kurban Bayramı Arifesi" değil bayramın kendisi: fazla sözcük puan düşürür.
            # ARYA 5.4.2: "arife" söylenmediyse arife adayı ayrıca düşer ("Kurban Bayramı birinci gün" kazanır —
            # 29.11 10:53'te "Kurban bayramına kaç gün var?" arifeyi söylemişti)
            puan = eslesen - 0.1 * max(0, len(a.split()) - eslesen)
            if "arife" in a and not any(w.startswith("arife") for w in sozcukler):
                puan -= 0.5
            if eslesen and (en_iyi is None or puan > en_iyi[0]):
                en_iyi = (puan, t, ad)
        if en_iyi:
            return en_iyi[1], en_iyi[2]
    for j, a in enumerate(AYLAR):
        m = re.search(r"(\d{1,2})\s*(?:[a-z]{0,3}\s+)?" + a, s)
        if m:
            g = int(m.group(1))
            ym = re.search(r"\b(19\d{2}|20\d{2})\b", s)
            yil = int(ym.group(1)) if ym else bugun.year
            try:
                t = dt.date(yil, j + 1, g)
            except ValueError:
                return None, f"{g} {AY_ADI[j]}"
            if not ym and t < bugun:
                t = dt.date(yil + 1, j + 1, g)
            return t, f"{g} {AY_ADI[j]}{' ' + str(t.year) if t.year != bugun.year else ''}"
    return None, None


def gun_say(metin, bugun=None, ozel_gunler=None):
    """'Yılbaşına kaç gün kaldı', 'Kurban Bayramı'na kaç gün var', '15 Aralık'a kaç gün kaldı',
    '100 gün sonra hangi tarih', '3 hafta sonra ne gün', '45 gün önce hangi tarihti'. Döner: cevap ya da None."""
    bugun = bugun or dt.date.today()
    s = sadelestir(metin)
    t = sayilari_coz(s)
    # Göreli: "N gün/hafta/ay/yıl sonra|önce"
    m = None
    for i, x in enumerate(t):
        if isinstance(x, float) and i + 2 < len(t) + 1 and i + 1 < len(t) and isinstance(t[i + 1], str):
            birim = t[i + 1]
            yon = t[i + 2] if i + 2 < len(t) and isinstance(t[i + 2], str) else ""
            if birim.startswith(("gun", "hafta", "ay", "yil", "sene")) and yon in ("sonra", "once", "sonrasi",
                                                                                   "oncesi"):
                m = (int(x), birim, yon)
                break
    if m and re.search(r"\b(tarih|gun|hangi|ne|gunlerden|kacina)", " ".join(w for w in t if isinstance(w, str))):
        n, birim, yon = m
        isaret = -1 if yon.startswith("once") else 1
        if birim.startswith("gun"):
            hedef = bugun + dt.timedelta(days=isaret * n)
        elif birim.startswith("hafta"):
            hedef = bugun + dt.timedelta(weeks=isaret * n)
        else:
            aylar = n * (12 if birim.startswith(("yil", "sene")) else 1) * isaret
            yil, ay = divmod(bugun.month - 1 + aylar, 12)
            yil += bugun.year
            gun = min(bugun.day, calendar.monthrange(yil, ay + 1)[1])
            hedef = dt.date(yil, ay + 1, gun)
        ne = {"g": "gün", "h": "hafta", "a": "ay", "y": "yıl", "s": "yıl"}[birim[0]]
        zaman = "sonra" if isaret > 0 else "önce"
        fiil = "olacak" if isaret > 0 else "idi"
        return (f"{n} {ne} {zaman} {hedef.day} {AY_ADI[hedef.month - 1]} {hedef.year} {GUN_ADI[hedef.weekday()]} "
                f"{fiil}.")
    if not re.search(r"\bkac (gun|hafta|ay)\b", s) and "kaldi" not in s and not _hedefe_kac(s):
        return None
    hedef, ad = _hedef_tarih(s, bugun, ozel_gunler)
    if hedef is None:
        return f"{ad} diye bir tarih yok." if ad else None
    fark = (hedef - bugun).days
    gun_adi = GUN_ADI[hedef.weekday()]
    tarih = f"{hedef.day} {AY_ADI[hedef.month - 1]} {hedef.year} {gun_adi}"
    if fark == 0:
        return f"{ad} bugün!"
    if fark < 0:
        return f"{ad} {-fark} gün önceydi ({tarih})."
    ek = ""
    if fark >= 14:
        hafta, kalan = divmod(fark, 7)
        ek = f", yani {hafta} hafta{' ' + str(kalan) + ' gün' if kalan else ''}"
    return f"{ad} için {fark} gün kaldı{ek}: {tarih}."


def _hedefe_kac(s):
    """'yilbasina kac', 'kurban bayrami na kac gun', '15 aralik a kac', 'sevgililer gunu ne kac gun':
    yönelme ekli bir tarih/özel gün + 'kaç' (sayı ya da hesap sözcüğü yoksa)."""
    if not re.search(r"\bkac\b", s) or re.search(r"\b(yuzde|carpi|arti|eksi|bolu|kere|kdv|indirim|lira|tl)\b", s):
        return False
    if re.search(r"\byil ?basi(na|ne)?\b", s):
        return True
    if re.search(r"\b(bayram\w*|kandil\w*|arife\w*|gunu|gunune|haftasi\w*)\s*(na|ne|a|e|ya|ye)?\s+kac\b", s):
        return True
    return bool(re.search(r"\b\d{1,2}\s*(" + "|".join(AYLAR) + r")\w*\s*(a|e|ya|ye|na|ne)?\s+kac\b", s))


def gun_say_mi(metin):
    s = sadelestir(metin)
    if re.search(r"\b(hatirlat|alarm|zamanlayici|kur)\b", s):
        return False
    if re.search(r"\bkac (gun|hafta|ay) (kaldi|var)\b", s) or re.search(r"\bkaldi\b", s) and "kac" in s:
        return True
    # ARYA 5.4.1: "Yılbaşına kaç." / "Kurban Bayramı'na kaç gün?" / "15 Aralık'a kaç?" (kaldı/var söylenmeden)
    if _hedefe_kac(s):
        return True
    return bool(re.search(r"\b\d+ (gun|hafta|ay|yil|sene) (sonra|once)\b.*\b(tarih|hangi gun|ne gun|gunlerden)",
                          " ".join(str(int(x)) if isinstance(x, float) else x for x in sayilari_coz(s))))
