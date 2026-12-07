"""Sabah brifingi: selam, tarih, hava durumu (Open-Meteo, ücretsiz) ve özel günler."""

import datetime as dt
import json
import logging
import urllib.parse
import urllib.request

from .turkce import AYLAR, bulunma_eki, gun_farki_soyle, tarih_soyle
from .yollar import OZEL_GUNLER_DOSYASI, durum_oku, durum_yaz

log = logging.getLogger("arya.brifing")

HAVA_KODU = {
    0: "açık", 1: "çoğunlukla açık", 2: "parçalı bulutlu", 3: "kapalı",
    45: "sisli", 48: "kırağılı ve sisli",
    51: "hafif çiseleyen", 53: "çiseleyen", 55: "yoğun çiseleyen",
    56: "dondurucu çiseleyen", 57: "dondurucu çiseleyen",
    61: "hafif yağmurlu", 63: "yağmurlu", 65: "kuvvetli yağmurlu",
    66: "dondurucu yağmurlu", 67: "dondurucu yağmurlu",
    71: "hafif kar yağışlı", 73: "kar yağışlı", 75: "yoğun kar yağışlı", 77: "kar taneli",
    80: "hafif sağanak yağışlı", 81: "sağanak yağışlı", 82: "şiddetli sağanak yağışlı",
    85: "kar sağanaklı", 86: "yoğun kar sağanaklı",
    95: "gök gürültülü sağanaklı", 96: "dolu ihtimalli fırtınalı", 99: "dolu ihtimalli fırtınalı",
}

HAVA_KODU_EN = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy with rime",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with hail",
}


def _json_al(adres, zaman_asimi=7):
    from . import ag
    ag.kontrol("hava: " + urllib.parse.urlsplit(adres).hostname)
    istek = urllib.request.Request(adres, headers={"User-Agent": "Arya-Asistan/1.0"})
    try:
        with urllib.request.urlopen(istek, timeout=zaman_asimi) as y:
            veri = json.loads(y.read().decode("utf-8"))
    except OSError:
        ag.sonuc(False)
        raise
    ag.sonuc(True)
    return veri


def _yer(yer):
    """yer: konum sözlüğü (konum.varsayilan / konum.coz) ya da şehir adı. Döner: konum sözlüğü."""
    from . import konum
    if isinstance(yer, dict):
        return yer
    return konum.coz({}, yer, getir_json=_json_al)


def _konum(yer):
    k = _yer(yer)
    return k["enlem"], k["boylam"]


def _ad(yer):
    return (yer.get("ad") if isinstance(yer, dict) else yer) or "İstanbul"


def _saat_dilimi(yer):
    return (yer.get("saat_dilimi") if isinstance(yer, dict) else None) or "auto"


def _derece(x):
    x = int(round(x))
    return f"eksi {abs(x)}" if x < 0 else str(x)


def hava_durumu(sehir, gun=0):
    sehir = _yer(sehir)
    enlem, boylam = _konum(sehir)
    adres = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": enlem, "longitude": boylam,
        "current": "temperature_2m,apparent_temperature,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": _saat_dilimi(sehir), "forecast_days": 3})
    v = _json_al(adres)
    g = v["daily"]
    from .dil import ingilizce
    if ingilizce():
        return _hava_en(v, g, _ad(sehir), gun)
    yer = bulunma_eki(_ad(sehir))
    yuksek, dusuk = g["temperature_2m_max"][gun], g["temperature_2m_min"][gun]
    yagis = g.get("precipitation_probability_max", [None] * 3)[gun]
    durum = HAVA_KODU.get(int(g["weather_code"][gun]), "değişken")
    if gun == 0:
        su_an = v.get("current") or {}
        cumle = (f"{yer} hava şu an {_derece(su_an.get('temperature_2m', yuksek))} derece, "
                 f"{HAVA_KODU.get(int(su_an.get('weather_code', g['weather_code'][0])), durum)}. "
                 f"Gün içinde en yüksek {_derece(yuksek)}, en düşük {_derece(dusuk)} derece.")
    else:
        cumle = (f"Yarın {yer} hava {durum} olacak. En yüksek {_derece(yuksek)}, "
                 f"en düşük {_derece(dusuk)} derece bekleniyor.")
    if yagis is not None and yagis >= 50:
        cumle += f" Yağış ihtimali yüzde {int(yagis)}, şemsiyeni almayı unutma."
    elif yuksek >= 32:
        cumle += " Hava çok sıcak, bol su içmeyi unutma."
    elif dusuk <= 0:
        cumle += " Buzlanma olabilir, dikkatli ol."
    return cumle


def _hava_en(v, g, yer, gun):
    """hava_durumu'nun İngilizce cümlesi (Community Edition)."""
    c = lambda x: str(int(round(x)))  # noqa: E731
    yuksek, dusuk = g["temperature_2m_max"][gun], g["temperature_2m_min"][gun]
    yagis = g.get("precipitation_probability_max", [None] * 3)[gun]
    durum = HAVA_KODU_EN.get(int(g["weather_code"][gun]), "changeable")
    if gun == 0:
        su_an = v.get("current") or {}
        cumle = (f"In {yer} it's {c(su_an.get('temperature_2m', yuksek))} degrees right now, "
                 f"{HAVA_KODU_EN.get(int(su_an.get('weather_code', g['weather_code'][0])), durum)}. "
                 f"Today's high is {c(yuksek)} and the low is {c(dusuk)} degrees.")
    else:
        cumle = f"Tomorrow in {yer} it will be {durum}. High {c(yuksek)}, low {c(dusuk)} degrees."
    if yagis is not None and yagis >= 50:
        cumle += f" {int(yagis)} percent chance of rain, don't forget your umbrella."
    elif yuksek >= 32:
        cumle += " It's very hot, remember to drink plenty of water."
    elif dusuk <= 0:
        cumle += " There may be ice, be careful."
    return cumle


YAGISLI = set(range(51, 68)) | set(range(71, 78)) | set(range(80, 87)) | {95, 96, 99}
KARLI = {71, 73, 75, 77, 85, 86}


def tahmin(sehir):
    sehir = _yer(sehir)
    enlem, boylam = _konum(sehir)
    adres = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": enlem, "longitude": boylam, "current": "weather_code,temperature_2m",
        "hourly": "precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": _saat_dilimi(sehir), "forecast_days": 2})
    return _json_al(adres)


def yarin_uyarisi(sehir, v=None):
    """Yarın için dikkat edilmesi gereken bir hava durumu varsa cümlesini döner, yoksa None."""
    v = v or tahmin(sehir)
    g = v["daily"]
    kod, yagis = int(g["weather_code"][1]), g.get("precipitation_probability_max", [0, 0])[1] or 0
    yuksek, dusuk = g["temperature_2m_max"][1], g["temperature_2m_min"][1]
    yer = bulunma_eki(_ad(sehir))
    if kod in KARLI:
        return f"{{ad}}, yarın {yer} kar bekleniyor. Sıkı giyin, yola çıkacaksan biraz erken çık."
    if yagis >= 60:
        return (f"{{ad}}, yarın {yer} yağmur bekleniyor, ihtimal yüzde {int(yagis)}. "
                "Şemsiyeni şimdiden kapının yanına koymaya ne dersin?")
    if dusuk <= 0:
        return "{ad}, yarın sabah hava eksi derecelere iniyor. Buzlanmaya dikkat, kalın giyin."
    if yuksek >= 33:
        return f"{{ad}}, yarın {yer} hava {int(round(yuksek))} dereceye çıkıyor. Yanına su almayı unutma."
    return None


def yakin_yagmur(sehir, saat=2, v=None):
    """Önümüzdeki birkaç saatte en yüksek yağış ihtimali (yüzde); şu an zaten yağıyorsa None."""
    v = v or tahmin(sehir)
    if int((v.get("current") or {}).get("weather_code", 0)) in YAGISLI:
        return None
    simdi = dt.datetime.now()
    s = v["hourly"]
    en = 0
    for t, p in zip(s["time"], s["precipitation_probability"]):
        zaman = dt.datetime.fromisoformat(t)
        if simdi < zaman <= simdi + dt.timedelta(hours=saat) and p is not None:
            en = max(en, p)
    return en


# ---------------- Özel günler ----------------

def _ozel_gun_verisi():
    try:
        return json.loads(OZEL_GUNLER_DOSYASI.read_text("utf-8"))
    except Exception:
        log.exception("ozel_gunler.json okunamadı")
        return {}


def _kural_tarihi(yil, ay, hafta_gunu, kacinci):
    t = dt.date(yil, ay, 1)
    while t.weekday() != hafta_gunu:
        t += dt.timedelta(days=1)
    return t + dt.timedelta(weeks=kacinci - 1)


def gunleri_listele(baslangic, gun_sayisi):
    """[(tarih, ad), ...] — baslangic dahil, gun_sayisi gün ileriye."""
    veri = _ozel_gun_verisi()
    bitis = baslangic + dt.timedelta(days=gun_sayisi)
    liste = []
    for yil in {baslangic.year, bitis.year}:
        for g in veri.get("sabit", []) + veri.get("kisisel", []):
            try:
                if "tarih" in g and len(g["tarih"]) == 10:
                    t = dt.date.fromisoformat(g["tarih"])
                elif "tarih" in g:  # "AA-GG"
                    ay, gun = map(int, g["tarih"].split("-"))
                    t = dt.date(yil, ay, gun)
                else:
                    t = dt.date(yil, int(g["ay"]), int(g["gun"]))
                liste.append((t, g["ad"]))
            except Exception:
                continue
        for k in veri.get("kurallar", []):
            try:
                liste.append((_kural_tarihi(yil, k["ay"], k["hafta_gunu"], k["kacinci"]), k["ad"]))
            except Exception:
                continue
    for g in veri.get("degisken", []):
        try:
            liste.append((dt.date.fromisoformat(g["tarih"]), g["ad"]))
        except Exception:
            continue
    liste = sorted({(t, a) for t, a in liste if baslangic <= t <= bitis})
    return liste


ULUSLARARASI_GUNLER = {"Yılbaşı": "New Year's Day", "Sevgililer Günü": "Valentine's Day",
                      "Dünya Kadınlar Günü": "International Women's Day", "Anneler Günü": "Mother's Day",
                      "Babalar Günü": "Father's Day", "Dünya Çocuk Günü": "World Children's Day"}


def ozel_gunler_dilli(liste):
    """Ekranda gösterilecek özel günler. İngilizce modda: kullanıcının kendi günleri + uluslararası günler (İngilizce
    adıyla); Türkiye'ye özgü resmî/dinî günler gösterilmez. Türkçe modda liste aynen döner."""
    from .dil import ingilizce
    if not ingilizce():
        return liste
    kisisel = {g.get("ad") for g in _ozel_gun_verisi().get("kisisel", [])}
    sonuc = []
    for t, a in liste:
        if a in kisisel:
            sonuc.append((t, a))
        elif a in ULUSLARARASI_GUNLER:
            sonuc.append((t, ULUSLARARASI_GUNLER[a]))
    return sonuc


def ozel_gunler_cumlesi(bugun, onceden):
    liste = gunleri_listele(bugun, onceden)
    if not liste:
        return ""
    bugunku = [a for t, a in liste if t == bugun]
    yaklasan = [(t, a) for t, a in liste if t > bugun]
    parcalar = []
    if bugunku:
        parcalar.append("Bugün " + " ve ".join(bugunku) + ".")
    if yaklasan:
        ifadeler = [f"{gun_farki_soyle((t - bugun).days)} {a}" for t, a in yaklasan[:3]]
        on = "Yaklaşanlar: " if len(ifadeler) > 1 else "Hatırlatayım, "
        parcalar.append(on + "; ".join(ifadeler) + ".")
    return " ".join(parcalar)


def ay_ozel_gunleri_yaniti(bugun, yil, ay):
    """ARYA 5.2: 'Kasım ayındaki önemli günler', 'bu ayın özel günleri'. Geçenler ve kalanlar ayrı söylenir."""
    import calendar
    son = calendar.monthrange(yil, ay)[1]
    liste = gunleri_listele(dt.date(yil, ay, 1), son - 1)
    ad = AYLAR[ay - 1] if yil == bugun.year else f"{yil} {AYLAR[ay - 1]}"
    if not liste:
        return f"{ad} ayında kayıtlı bir özel gün yok."
    gecen = [f"{t.day} {AYLAR[t.month - 1]} {a}" for t, a in liste if t < bugun]
    bugunku = [a for t, a in liste if t == bugun]
    kalan = [f"{t.day} {AYLAR[t.month - 1]} {a}" for t, a in liste if t > bugun]
    parcalar = [f"{ad} ayındaki özel günler."]
    if bugunku:
        parcalar.append("Bugün " + " ve ".join(bugunku) + ".")
    if kalan:
        parcalar.append(("Gelecekler: " if gecen else "") + "; ".join(kalan[:8]) + ".")
    if gecen:
        parcalar.append(("Geçenler: " if kalan or bugunku else "Hepsi geçti: ") + "; ".join(gecen[:8]) + ".")
    return " ".join(parcalar)


def ozel_gunler_yaniti(bugun, onceden=30):
    liste = gunleri_listele(bugun, onceden)
    if not liste:
        return f"Önümüzdeki {onceden} günde kayıtlı bir özel gün yok."
    ifadeler = []
    for t, a in liste[:5]:
        fark = (t - bugun).days
        zaman = gun_farki_soyle(fark) if fark <= 2 else f"{t.day} {AYLAR[t.month - 1]}, {fark} gün sonra"
        ifadeler.append(f"{a}: {zaman}")
    return "Yaklaşan özel günler. " + ". ".join(ifadeler) + "."


# ---------------- Brifing ----------------

def selam(simdi, hitap=""):
    s = simdi.hour
    if 5 <= s < 11:
        m = "Günaydın"
    elif 11 <= s < 17:
        m = "İyi günler"
    elif 17 <= s < 22:
        m = "İyi akşamlar"
    else:
        m = "İyi geceler"
    return f"{m} {hitap}".strip()


def brifing(ayar, simdi=None):
    simdi = simdi or dt.datetime.now()
    parcalar = [selam(simdi, ayar.get("hitap", "")) + "!",
                f"Bugün {tarih_soyle(simdi.date())}. Saat {simdi.hour} {simdi.minute:02d}."]
    try:
        from . import konum
        parcalar.append(hava_durumu(konum.varsayilan(ayar)))
    except Exception:
        log.exception("Hava durumu alınamadı")
        parcalar.append("Hava durumuna şu an ulaşamadım.")
    if ayar.get("brifing_doviz", True):
        try:
            from . import bilgi
            d = bilgi.doviz_cumlesi()
            if d:
                parcalar.append(f"{bilgi.SON_KAYNAK} kurları: " + d[0].lower() + d[1:])
        except Exception:
            log.exception("Döviz kurları alınamadı")
    ozel = ozel_gunler_cumlesi(simdi.date(), int(ayar.get("ozel_gun_onceden_haber_gun") or 7))
    if ozel:
        parcalar.append(ozel)
    if ayar.get("brifing_haber", True) and ayar.get("haber_rss"):
        try:
            from .bilgi import haber_basliklari
            h = haber_basliklari(ayar["haber_rss"], 3)
            if h:
                kaynak = ayar.get("haber_kaynagi_adi") or "Haber"
                parcalar.append(f"{kaynak} başlıkları: " + ". ".join(h) + ".")
        except Exception:
            log.exception("Haber başlıkları alınamadı")
    parcalar.append("Güzel bir gün geçirmeni dilerim.")
    durum_yaz(son_brifing=simdi.date().isoformat())
    return " ".join(parcalar)
