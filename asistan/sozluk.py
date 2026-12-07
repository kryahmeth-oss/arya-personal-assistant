"""ARYA 5 — yerel ad sözlüğü: sık kullanılan ürün, kurum ve proje adları.

İki işe yarar:
  1. Whisper'a ipucu (initial_prompt): bu adları duyduğunda doğru yazma olasılığı artar.
  2. Yazıya çevrilen metinde bilinen yanlış yazımları düzeltir (ör. "araya" -> "ARYA").
Yalnızca adların YAZIMI düzeltilir; tarih, saat, kişi ya da işlem hedefi kendiliğinden değiştirilmez.
Sözlük ARYA'nın kendi proje kayıtlarından ve kullanıcının onayladığı düzeltmelerden üretilir; internete gönderilmez."""
import re

# COMMUNITY AKTARIM NOTU: kişisel ARYA'daki kurum, ürün ve proje adları kaldırıldı. Kullanıcı kendi sık kullandığı
# adları ayarlardan eklemelidir. Aşağıdakiler yalnızca biçim örneğidir.
SABIT = ["ARYA"]
DEGISKEN = [
    (r"\b(?:arya|araya|aria)\b", "ARYA"),
]


def duzelt(metin):
    """Bilinen ad yazımlarını düzeltir (ekleri korur)."""
    s = metin or ""
    for kalip, dogru in DEGISKEN:
        s = re.sub(kalip, dogru, s, flags=re.I)
    return s


def adlar(veri=None, sinir=12):
    """Whisper ipucu için ad listesi: sabit adlar + projelerin kısa adları (son çalışılanlar önce)."""
    liste = list(SABIT)
    if veri is not None:
        try:
            for r in veri.sorgu("SELECT ad FROM projeler WHERE silindi=0 ORDER BY COALESCE(son_calisma, guncelleme) DESC "
                                "LIMIT 20"):
                ad = (r.get("ad") or "").strip()
                if 2 < len(ad) <= 40 and ad not in liste:
                    liste.append(ad)
        except Exception:
            pass
    return liste[:len(SABIT) + sinir]


def whisper_ipucu(veri=None):
    """Kısa, doğal bir ipucu cümlesi (Whisper ipucu ~200 belirteçle sınırlı)."""
    ad = ", ".join(adlar(veri)[:16])
    return ("Hey Arya, hatırlatma yap. Yarın saat 10'da Mehmet Bey'i aramayı hatırlat. Saat 11 olsun. Onu aç. "
            f"ürün kataloğunu bul. Günaydın Arya. {ad}.")
