"""Konum: ARYA'nın varsayılan konumu ve geçici başka şehir soruları.

COMMUNITY AKTARIM NOTU: kişisel varsayılan konum kaldırıldı; örnek varsayılan İstanbul. Community'de konum ilk
açılışta kullanıcıya sorulmalı.

- Varsayılan konum ayarlar.json'daki "konum" kaydıdır; IP adresinden tahmin YAPILMAZ.
- "Yarın İstanbul'da hava nasıl?" gibi sorular varsayılanı DEĞİŞTİRMEZ; o şehrin koordinatı ayrı önbellekte tutulur.
- Hava önbelleği konum anahtarına bağlıdır: başka bir konumun eski hava bilgisi bu konum için kullanılmaz.
"""
import logging
import re

from .turkce import sade

log = logging.getLogger("arya.konum")

# Örnek varsayılan konum (kişisel değildir; Community: ilk açılışta kullanıcı kendi konumunu seçmeli)
VARSAYILAN_KONUM = {"ad": "İstanbul", "ilce": "İstanbul", "il": "İstanbul", "ulke": "Türkiye", "ulke_kodu": "TR",
        "enlem": 41.0082, "boylam": 28.9784, "saat_dilimi": "Europe/Istanbul",
        "kaynak": "Örnek varsayılan"}
KONUM_SURUMU = 4

# Türkiye'nin 81 ili (sade biçim → yazılış). Apostrofsuz konuşma dökümünde de şehir adını tanımak için.
ILLER = ["Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Amasya", "Ankara", "Antalya", "Artvin", "Aydın", "Balıkesir",
         "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı", "Çorum", "Denizli",
         "Diyarbakır", "Edirne", "Elazığ", "Erzincan", "Erzurum", "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane",
         "Hakkari", "Hatay", "Isparta", "Mersin", "İstanbul", "İzmir", "Kars", "Kastamonu", "Kayseri", "Kırklareli",
         "Kırşehir", "Kocaeli", "Konya", "Kütahya", "Malatya", "Manisa", "Kahramanmaraş", "Mardin", "Muğla", "Muş",
         "Nevşehir", "Niğde", "Ordu", "Rize", "Sakarya", "Samsun", "Siirt", "Sinop", "Sivas", "Tekirdağ", "Tokat",
         "Trabzon", "Tunceli", "Şanlıurfa", "Uşak", "Van", "Yozgat", "Zonguldak", "Aksaray", "Bayburt", "Karaman",
         "Kırıkkale", "Batman", "Şırnak", "Bartın", "Ardahan", "Iğdır", "Yalova", "Karabük", "Kilis", "Osmaniye",
         "Düzce",
         # Sık sorulan ilçeler / yakın yerler
         "Ödemiş", "Bayındır", "Torbalı", "Selçuk", "Kuşadası", "Çeşme", "Bodrum", "Fethiye", "Marmaris",
         "Alanya", "Didim", "Urla", "Foça", "Ayvalık", "Kapadokya"]
_ILLER_SADE = {sade(i): i for i in ILLER}
_EKLER = ("da", "de", "ta", "te", "icin", "nda", "nde")


def varsayilan(ayar):
    """Kullanıcının seçtiği konum (yoksa örnek varsayılan)."""
    k = (ayar or {}).get("konum")
    if isinstance(k, dict) and "enlem" in k and "boylam" in k:
        return dict(k)
    return dict(VARSAYILAN_KONUM)


def anahtar(k):
    return f"{k.get('ad')}|{round(float(k['enlem']), 3)}|{round(float(k['boylam']), 3)}"


def gorunen(k):
    """Ekranda: 'İlçe, İl, Ülke'."""
    parca = [k.get("ilce") or k.get("ad"), k.get("il"), k.get("ulke")]
    sonuc = []
    for p in parca:
        if p and p not in sonuc:
            sonuc.append(p)
    return ", ".join(sonuc)


def ayar_gecisi(ayar, kullanici_ayari):
    """ARYA 4 geçişi (bir kez): kullanıcı bir konum seçmediyse örnek varsayılan kullanılır.
    Eski varsayılan 'İstanbul' kullanıcı tarafından seçilmemişti (programın ilk varsayılanıydı)."""
    if int(ayar.get("konum_surumu") or 0) >= KONUM_SURUMU:
        return False
    if not isinstance((kullanici_ayari or {}).get("konum"), dict):
        ayar["konum"] = dict(VARSAYILAN_KONUM)
        ayar["sehir"] = VARSAYILAN_KONUM["ad"]
    ayar["konum_surumu"] = KONUM_SURUMU
    return True


def durum_gecisi(durum, k):
    """Durum dosyasında yalnızca konuma bağlı önbellekleri düzeltir. Hatırlatmalar, brifing ve uyarı kayıtları
    olduğu gibi kalır. Döner: değişen anahtarlar sözlüğü (boşsa değişiklik yok)."""
    degisen = {}
    eski = durum.get("konum") or {}
    if eski.get("sehir") != k["ad"] or abs(float(eski.get("enlem", 0)) - k["enlem"]) > 0.01:
        degisen["konum"] = {"sehir": k["ad"], "il": k.get("il"), "ilce": k.get("ilce"), "ulke": k.get("ulke"),
                            "enlem": k["enlem"], "boylam": k["boylam"], "saat_dilimi": k.get("saat_dilimi")}
    son = durum.get("son_hava")
    if son and son.get("konum") != anahtar(k):
        degisen["son_hava"] = None  # başka konumun (ör. İstanbul) hava bilgisi bu konum için kullanılmaz
    return degisen


def sorudaki_sehir(metin):
    """'Yarın İstanbul'da hava nasıl?' → 'İstanbul'. Yoksa None. Varsayılan konumu değiştirmez."""
    m = re.search(r"([A-ZÇĞİÖŞÜ][a-zçğıöşü]+)['’](?:da|de|ta|te|nda|nde)\b", metin or "")
    if m and sade(m.group(1)) not in {"arya", "aria"}:
        return m.group(1)
    for k in sade(metin or "").split():
        kok = k
        for ek in _EKLER:
            if k.endswith(ek) and sade(k[: -len(ek)]) in _ILLER_SADE:
                kok = k[: -len(ek)]
                break
        if kok in _ILLER_SADE:
            return _ILLER_SADE[kok]
    m = re.search(r"\b([A-ZÇĞİÖŞÜ][a-zçğıöşü]+)\s+(?:için|hava)", metin or "")
    if m and sade(m.group(1)) not in {"hava", "arya", "yarin", "bugun", "yarın", "bugün"}:
        return m.group(1)
    return None


def coz(ayar, sehir=None, getir_json=None):
    """Konumu çözer. sehir None ya da varsayılanla aynıysa varsayılan konum (ağ isteği yok).
    Başka şehir için Open-Meteo coğrafi aramasıyla (Türkiye öncelikli) koordinat bulur; varsayılanı değiştirmez."""
    v = varsayilan(ayar)
    if not sehir or sade(sehir) in {sade(v.get("ad") or ""), sade(v.get("ilce") or "")}:
        return v
    from .yollar import durum_oku, durum_yaz
    onbellek = durum_oku().get("konum_onbellek") or {}
    k = onbellek.get(sade(sehir))
    if k:
        return k
    import urllib.parse
    if getir_json is None:
        from .brifing import _json_al as getir_json
    adres = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": sehir, "count": 5, "language": __import__("asistan.dil", fromlist=["dil"]).dil(), "format": "json"})
    sonuclar = getir_json(adres).get("results") or []
    if not sonuclar:
        raise ValueError(f"Şehir bulunamadı: {sehir}")
    s = next((x for x in sonuclar if x.get("country_code") == "TR"), sonuclar[0])
    k = {"ad": sehir, "ilce": s.get("admin2") or s.get("name"), "il": s.get("admin1"), "ulke": s.get("country"),
         "ulke_kodu": s.get("country_code"), "enlem": s["latitude"], "boylam": s["longitude"],
         "saat_dilimi": s.get("timezone") or "auto", "kaynak": "Open-Meteo coğrafi arama"}
    onbellek[sade(sehir)] = k
    durum_yaz(konum_onbellek=dict(list(onbellek.items())[-12:]))
    return k
