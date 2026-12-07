"""Arayüz ve yanıt dili: İngilizce (varsayılan) ya da Türkçe.

Kaynak metinler Türkçedir; İngilizce karşılıklar asistan/en.json dosyasındadır (SPV Community Edition ile aynı yöntem).
Dil, ayarlar.json'daki "dil" alanından okunur ve panelden / ilk kurulum sihirbazından değiştirilir.
"""
import json
import re
from pathlib import Path

DILLER = {"en": "English", "tr": "Türkçe"}
_EN = None
_DIL = None


def _sozluk():
    global _EN
    if _EN is None:
        try:
            _EN = json.loads(Path(__file__).with_name("en.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _EN = {}
    return _EN


def dil():
    """Geçerli dil kodu ('en' ya da 'tr')."""
    global _DIL
    if _DIL is None:
        try:
            from .yollar import ayarlari_yukle
            _DIL = ayarlari_yukle().get("dil") or "en"
        except Exception:  # noqa: BLE001
            _DIL = "en"
        if _DIL not in DILLER:
            _DIL = "en"
    return _DIL


def ayarla(kod):
    """Dili değiştirir (ayar kaydı çağıranın işidir)."""
    global _DIL
    if kod in DILLER:
        _DIL = kod
    return dil()


def ingilizce():
    return dil() == "en"


def tr(metin):
    """Türkçe kaynak metnin geçerli dildeki karşılığı (sözlükte yoksa olduğu gibi)."""
    if not metin or dil() == "tr":
        return metin
    s = _sozluk()
    if metin in s:
        return s[metin]
    k = metin.strip()
    if k in s:
        return metin.replace(k, s[k])
    return metin


def trf(sablon, *a, **k):
    return tr(sablon).format(*a, **k)


def panel_sozlugu():
    """Panelin İngilizce sözlüğü (anahtar: Türkçe metin)."""
    return _sozluk()


def cevir(metin):
    """Ekrana ya da sese giden metin: İngilizce modda sözlük + yanıt kalıpları (asistan/ingilizce.py)."""
    if not metin or not isinstance(metin, str) or dil() == "tr":
        return metin
    m = tr(metin)
    if m != metin:
        return m
    try:
        from .ingilizce import yanit_cevir
        return yanit_cevir(metin)
    except Exception:  # noqa: BLE001
        return metin
