"""Türkçe metin yardımcıları: sadeleştirme, kelimelere ayırma, sayılar, tarih adları, ekler."""

import re
import unicodedata
from dataclasses import dataclass

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
         "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]

_BUYUK_I = str.maketrans({"I": "ı", "İ": "i"})
_ASCII = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
                        "â": "a", "î": "i", "û": "u"})
_KESME = "'’`´‘"


def kucuk(s):
    return s.translate(_BUYUK_I).lower()


def buyuk_bas(s):
    """Türkçeye uygun ilk harf büyütme (i→İ, ı→I)."""
    if not s:
        return s
    ilk = {"i": "İ", "ı": "I"}.get(s[0], s[0].upper())
    return ilk + s[1:]


def sade(s):
    """Küçük harf, Türkçe karaktersiz, noktalamasız hali: 'Excel'i Aç!' -> 'exceli ac'."""
    s = kucuk(s or "").translate(_ASCII)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(f"[{_KESME}]", "", s)
    s = re.sub(r"[^0-9a-z%\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Kelime:
    ham: str   # orijinal (noktalaması kırpılmış)
    kok: str   # kesme işaretinden önceki kısım: "Excel'i" -> "Excel"
    s: str     # sade tam hali: "exceli"
    sk: str    # sade kök: "excel"


def kelimelere_ayir(metin):
    metin = re.sub(r"%\s*(\d+)", r"yüzde \1", metin or "")
    metin = re.sub(r"\b(\d{1,2})[.:](\d{2})\b", r"\1 \2", metin)  # 15.30 / 15:30 -> 15 30
    sonuc = []
    for parca in metin.split():
        ham = parca.strip(".,!?;:\"“”()[]{}…-–—")
        if not ham:
            continue
        kok = re.split(f"[{_KESME}]", ham)[0] or ham
        s = sade(ham).replace(" ", "")
        if not s:
            continue
        sonuc.append(Kelime(ham=ham, kok=kok, s=s, sk=sade(kok).replace(" ", "")))
    return sonuc


_BIRLER = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5,
           "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50,
          "altmis": 60, "yetmis": 70, "seksen": 80, "doksan": 90}


def sayilari_rakama(sade_metin):
    """'yirmi bes dakika' -> '25 dakika', 'bir bucuk saat' -> '1.5 saat', 'yarim saat' -> '0.5 saat'."""
    cikti, deger, sayida = [], 0, False
    for t in sade_metin.split():
        if t in _BIRLER or t in _ONLAR or t == "yuz":
            if t == "yuz":
                deger = (deger or 1) * 100
            else:
                deger += _BIRLER.get(t, 0) + _ONLAR.get(t, 0)
            sayida = True
            continue
        if sayida:
            cikti.append(str(deger))
            deger, sayida = 0, False
        if t == "bucuk" and cikti and re.fullmatch(r"\d+", cikti[-1]):
            cikti[-1] = cikti[-1] + ".5"
            continue
        if t == "yarim":
            cikti.append("0.5")
            continue
        if t == "ceyrek":
            cikti.append("0.25")
            continue
        cikti.append(t)
    if sayida:
        cikti.append(str(deger))
    return " ".join(cikti)


_KALIN = set("aıou")
_INCE = set("eiöü")
_SERT = set("çfhkpsşt")


def _son_unlu(kelime):
    for h in reversed(kucuk(kelime)):
        if h in _KALIN or h in _INCE:
            return h
    return "e"


def bulunma_eki(kelime):
    """İstanbul -> İstanbul'da, Bursa -> Bursa'da, İzmir -> İzmir'de, Kocaeli -> Kocaeli'de."""
    son = kucuk(kelime)[-1:] or "e"
    unlu = "a" if _son_unlu(kelime) in _KALIN else "e"
    unsuz = "t" if son in _SERT else "d"
    return f"{kelime}'{unsuz}{unlu}"


def tarih_soyle(t, yil=True, gun_adi=True):
    s = f"{t.day} {AYLAR[t.month - 1]}"
    if yil:
        s += f" {t.year}"
    if gun_adi:
        s += f" {GUNLER[t.weekday()]}"
    return s


def gun_farki_soyle(n):
    if n == 0:
        return "bugün"
    if n == 1:
        return "yarın"
    if n == 2:
        return "öbür gün"
    return f"{n} gün sonra"
