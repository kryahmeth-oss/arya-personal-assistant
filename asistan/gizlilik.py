"""Kayıt (log) gizliliği: merkezî redaksiyon, güvenli niyet özeti, eski log taraması.

İlke: Kullanıcının söylediği cümleler ve komut içerikleri günlüğe yazılmaz. Günlükte yalnızca
işlem türü, durum ve güvenli teknik özet bulunur. Tanılama modu (varsayılan kapalı) bile ham
metin toplamaz; yalnızca niyet türünü, sayısal/seçenek parametrelerini ve metin uzunluklarını yazar.
Her günlük kaydı ayrıca RedaksiyonFiltresi'nden geçer (IBAN, kart no, şifre kalıpları maskelenir)."""

import logging
import re
from pathlib import Path

# Değeri günlüğe yazılabilecek (içerik taşımayan) niyet parametreleri
GUVENLI_PARAMETRE = {"saat", "dakika", "nitelik", "saniye", "mod", "eylem", "esik", "sure", "alan", "sayfa", "gun",
                     "deger", "kod", "yon", "adim", "soru", "ayrintili", "gecici", "son", "en_son", "hedef_turu",
                     "dakika_", "video", "karisik", "durum", "ag", "kapsam"}

_KALIPLAR = [
    (re.compile(r"\bTR\s?\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.I), "[IBAN]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[KART/NUMARA]"),
    (re.compile(r"\b[1-9]\d{10}\b"), "[KIMLIK/NUMARA]"),
    (re.compile(r"(?i)\b(şifre\w*|sifre\w*|parola\w*|password|pin(?: kodu)?|cvv|cvc|iban|otp|doğrulama kodu|"
                r"dogrulama kodu)\b(\s*[:=]?\s*)(\S+)"), r"\1\2[GİZLİ]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[E-POSTA]"),
    (re.compile(r"(?<!\d)(?:\+?90[ -]?)?0?5\d{2}[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\d)"), "[TELEFON]"),
]
# Eski ARYA sürümlerinin ham metin yazdığı satırlar
_RISKLI_SATIR = [
    ("Duyulan cümle", re.compile(r" arya: Duyulan: ")),
    ("Niyet içeriği", re.compile(r" arya\.yonetici: Niyet: .*'(icerik|mesaj|sorgu|soru|konu|baslik|metin|hedef|kisi|ad)'")),
    ("Uyandırma metni", re.compile(r" arya\.dinleme: Uyandırma duyuldu: ")),
    ("Komut hatası (niyet ayrıntısı)", re.compile(r"Komut çalıştırılamadı: Niyet\(")),
]


def redakte(metin, iletisim=True):
    """Metindeki hassas kalıpları maskeler (IBAN, kart/kimlik no, şifre sonrası değer; iletisim=True ise
    e-posta ve telefon da). Dosya dizininde iletişim bilgileri aranabilir kalsın diye iletisim=False kullanılır."""
    if not metin:
        return metin
    s = str(metin)
    for i, (kalip, yerine) in enumerate(_KALIPLAR):
        if not iletisim and yerine in ("[E-POSTA]", "[TELEFON]"):
            continue
        s = kalip.sub(yerine, s)
    return s


def metin_ozeti(metin):
    """Ham metin yerine günlüğe yazılacak özet."""
    if not metin:
        return "boş"
    return f"{len(metin)} karakter, {len(str(metin).split())} sözcük"


def niyet_ozeti(niyet, tanilama=False):
    """Günlük için niyet özeti. Varsayılan: yalnızca tür ve parametre adları."""
    p = getattr(niyet, "p", {}) or {}
    if not tanilama:
        return f"{niyet.tur} [{', '.join(sorted(p))}]" if p else niyet.tur
    parca = []
    for k, v in sorted(p.items()):
        if k in GUVENLI_PARAMETRE and (v is None or isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) <= 12)):
            parca.append(f"{k}={v!r}")
        elif isinstance(v, str):
            parca.append(f"{k}=<{len(v)} karakter>")
        elif isinstance(v, (list, tuple, dict)):
            parca.append(f"{k}=<{type(v).__name__} {len(v)}>")
        else:
            parca.append(f"{k}=<{type(v).__name__}>")
    return f"{niyet.tur} {{{', '.join(parca)}}}"


class RedaksiyonFiltresi(logging.Filter):
    """Her günlük kaydını ve hata metnini yazılmadan önce maskeler."""

    def filter(self, kayit):
        try:
            mesaj = kayit.getMessage()
            kayit.msg, kayit.args = redakte(mesaj), None
            if kayit.exc_info and not kayit.exc_text:
                kayit.exc_text = redakte(logging.Formatter().formatException(kayit.exc_info))
            elif kayit.exc_text:
                kayit.exc_text = redakte(kayit.exc_text)
        except Exception:
            pass
        return True


def log_tara(klasor):
    """Eski günlüklerde hassas içerik bulunma ihtimalini tarar. İçerik yazdırmaz/kopyalamaz:
    yalnızca dosya adı, satır sayıları ve risk türlerini döndürür."""
    sonuc = []
    for yol in sorted(Path(klasor).glob("*.log*")):
        if not yol.is_file():
            continue
        sayac, satirlar, toplam = {}, {}, 0
        try:
            with open(yol, encoding="utf-8", errors="replace") as f:
                for no, satir in enumerate(f, 1):
                    toplam += 1
                    for ad, kalip in _RISKLI_SATIR:
                        if kalip.search(satir):
                            sayac[ad] = sayac.get(ad, 0) + 1
                            satirlar.setdefault(ad, []).append(no)
                    if redakte(satir) != satir:
                        sayac["Hassas kalıp (IBAN/kart/şifre/e-posta/telefon)"] = \
                            sayac.get("Hassas kalıp (IBAN/kart/şifre/e-posta/telefon)", 0) + 1
        except OSError as e:
            sonuc.append({"dosya": yol.name, "hata": type(e).__name__})
            continue
        sonuc.append({"dosya": yol.name, "boyut": yol.stat().st_size, "satir": toplam, "riskler": sayac,
                      "ornek_satir_no": {k: v[:10] for k, v in satirlar.items()}})
    return sonuc


def log_temizle(klasor, yontem, onay=False):
    """Kullanıcı onayıyla eski günlükleri temizler.
    yontem='maskele': riskli satırları '[gizlilik nedeniyle kaldırıldı]' yapar, kalanları maskeleyerek yeniden yazar.
    yontem='sil': günlük dosyalarını siler. onay=True olmadan hiçbir şey yapmaz."""
    if onay is not True:
        raise PermissionError("Günlük temizleme için açık onay gerekli")
    islenen = []
    for yol in sorted(Path(klasor).glob("*.log*")):
        if not yol.is_file():
            continue
        try:
            if yontem == "sil":
                yol.unlink()
                islenen.append(yol.name)
                continue
            gecici = yol.with_name(yol.name + ".temizleniyor")
            with open(yol, encoding="utf-8", errors="replace") as g, open(gecici, "w", encoding="utf-8") as c:
                for satir in g:
                    if any(k.search(satir) for _, k in _RISKLI_SATIR):
                        zaman = satir[:23] if re.match(r"\d{4}-\d\d-\d\d ", satir) else ""
                        c.write(f"{zaman} [gizlilik nedeniyle kaldırıldı]\n")
                    else:
                        c.write(redakte(satir))
            gecici.replace(yol)
            islenen.append(yol.name)
        except PermissionError:
            # Windows'ta ARYA'nın açık tuttuğu günlük değiştirilemez: ARYA kapalıyken (ya da panelden) tekrar dene.
            Path(str(yol) + ".temizleniyor").unlink(missing_ok=True)
            islenen.append(yol.name + " (kullanımda, atlandı)")
    return islenen
