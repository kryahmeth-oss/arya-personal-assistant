"""Salt okunur bilgi kaynakları: Vikipedi özeti, Merkez Bankası kurları, haber başlıkları.
Bunların hiçbiri senden bir şey göndermez; yalnızca aranan kelime ya da adres istenir."""

import html
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

log = logging.getLogger("arya.bilgi")
KIMLIK = "AryaKisiselAsistan/1.1 (kisisel kullanim)"


TARAYICI = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/130.0 Safari/537.36")
SON_KAYNAK = "Merkez Bankası"


def _al(adres, zaman_asimi=7, tarayici=False):
    from . import ag
    ag.kontrol("bilgi: " + urllib.parse.urlsplit(adres).hostname)
    istek = urllib.request.Request(adres, headers={"User-Agent": TARAYICI if tarayici else KIMLIK})
    try:
        with urllib.request.urlopen(istek, timeout=zaman_asimi) as y:
            veri = y.read()
    except OSError:
        ag.sonuc(False)
        raise
    ag.sonuc(True)
    return veri


def _json(adres):
    return json.loads(_al(adres).decode("utf-8"))


# ---------------- Vikipedi ----------------

def _parantezsiz(metin):
    onceki = None
    while onceki != metin:
        onceki = metin
        metin = re.sub(r"\s*\([^()]*\)", "", metin)
    return re.sub(r"\s+", " ", metin).strip()


def vikipedi(konu, azami=300):
    """(başlık, kısa özet) döner; bulamazsa None."""
    from .dil import dil
    api = f"https://{dil()}.wikipedia.org/w/api.php?"
    ara = _json(api + urllib.parse.urlencode({
        "action": "query", "list": "search", "srsearch": konu, "srlimit": 1,
        "format": "json", "formatversion": 2}))
    sonuc = (ara.get("query") or {}).get("search") or []
    if not sonuc:
        return None
    baslik = sonuc[0]["title"]
    ozet = _json(api + urllib.parse.urlencode({
        "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "redirects": 1,
        "titles": baslik, "format": "json", "formatversion": 2}))
    sayfalar = (ozet.get("query") or {}).get("pages") or []
    if isinstance(sayfalar, dict):
        sayfalar = list(sayfalar.values())
    metin = _parantezsiz((sayfalar[0].get("extract") if sayfalar else "") or "")
    if not metin:
        return None
    cumleler = re.split(r"(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ0-9])", metin)
    secilen = ""
    for i, c in enumerate(cumleler):
        if secilen and (i >= 2 or len(secilen) + len(c) > azami):
            break
        secilen = (secilen + " " + c).strip()
    return baslik, secilen


# ---------------- Döviz ----------------

KUR_ADLARI = {"USD": "dolar", "EUR": "euro", "GBP": "sterlin", "CHF": "İsviçre frangı",
              "JPY": "Japon yeni", "RUB": "ruble", "SAR": "riyal", "CNY": "yuan"}


def doviz_kurlari():
    """(tarih, {kod: TL}) döner. Önce Merkez Bankası; ulaşılamazsa Avrupa Merkez Bankası verisi."""
    global SON_KAYNAK
    for _ in range(2):
        try:
            kok = ET.fromstring(_al("https://www.tcmb.gov.tr/kurlar/today.xml", zaman_asimi=15, tarayici=True))
            kurlar = {}
            for c in kok.findall("Currency"):
                kod = c.get("Kod") or c.get("CurrencyCode")
                satis = (c.findtext("ForexSelling") or "").strip()
                birim = int((c.findtext("Unit") or "1").strip() or 1)
                if kod and satis:
                    kurlar[kod] = float(satis) / birim
            if kurlar:
                SON_KAYNAK = "Merkez Bankası"
                return kok.get("Tarih"), kurlar
        except Exception as e:
            log.warning("Merkez Bankası kuru alınamadı: %s", e)
    v = _json("https://api.frankfurter.dev/v1/latest?base=USD&symbols=TRY,EUR,GBP,CHF,JPY,CNY")
    r = v["rates"]
    kurlar = {"USD": r["TRY"]}
    for kod in ("EUR", "GBP", "CHF", "JPY", "CNY"):
        if r.get(kod):
            kurlar[kod] = r["TRY"] / r[kod]
    SON_KAYNAK = "Avrupa Merkez Bankası"
    return v.get("date"), kurlar


def tl_soyle(deger):
    lira = int(deger)
    kurus = int(round((deger - lira) * 100))
    if kurus == 100:
        lira, kurus = lira + 1, 0
    return f"{lira} lira {kurus} kuruş" if kurus else f"{lira} lira"


def doviz_cumlesi(kodlar=("USD", "EUR")):
    tarih, kurlar = doviz_kurlari()
    parca = [f"{KUR_ADLARI.get(k, k)} {tl_soyle(kurlar[k])}" for k in kodlar if k in kurlar]
    if not parca:
        return None
    cumle = ", ".join(parca)
    return cumle[0].upper() + cumle[1:] + "."


# ---------------- Haberler ----------------

def haber_basliklari(adres, adet=3):
    kok = ET.fromstring(_al(adres))
    basliklar = []
    for item in kok.iter("item"):
        b = html.unescape((item.findtext("title") or "").strip())
        b = re.sub(r"\s+", " ", b).rstrip(" .")
        if b and b not in basliklar:
            basliklar.append(b)
        if len(basliklar) >= adet:
            break
    return basliklar
