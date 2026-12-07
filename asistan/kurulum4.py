"""ARYA 4 bakım adımları: geri dönüş noktası (yedek) ve gerçek donanımda ölçümler.

    python arya.py --arya4 yedek        → doğrulanmış şifreli geri dönüş noktası (ARYA açıkken de güvenli)
    python arya.py --arya4 olcum        → mikrofon gürültüsü, uyandırma deneyi, ses ve yapay zekâ süreleri

Hiçbir kullanıcı dosyası ya da eski yedek silinmez. Ham ses kaydedilmez; ölçümler yalnızca sayıdır.
"""
import datetime as dt
import io
import json
import logging
import os
import time
import zipfile

from .yollar import KAYITLAR, KOK

log = logging.getLogger("arya.kurulum4")

KOD_DOSYALARI = ("arya.py", "requirements.txt")
AYAR_DOSYALARI = ("ayarlar.json", "durum.json", "rutinler.json", "ozel_gunler.json", "gunluk.json", "hafiza.json")


class Rapor:
    def __init__(self, baslik):
        self.satir = [f"# {baslik} — {dt.datetime.now():%d.%m.%Y %H:%M}", ""]

    def baslik(self, m):
        self.satir += ["", f"## {m}"]
        print(f"\n== {m} ==", flush=True)

    def yaz(self, m, durum=None):
        isaret = {True: "**TAMAM** — ", False: "**OLMADI** — ", None: ""}[durum]
        self.satir.append(f"- {isaret}{m}")
        print(("  ✓ " if durum else "  ✗ " if durum is False else "  · ") + m, flush=True)

    def kaydet(self, ad):
        KAYITLAR.mkdir(parents=True, exist_ok=True)
        yol = KAYITLAR / f"{ad}_{dt.datetime.now():%Y-%m-%d_%H-%M}.md"
        yol.write_text("\n".join(self.satir) + "\n", encoding="utf-8")
        return yol


def kod_ve_ayar_paketi():
    """Kod + ayar/durum dosyaları (rutinler, özel günler, yerel YZ ayarları dahil) tek zip baytı."""
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for ad in KOD_DOSYALARI + AYAR_DOSYALARI:
            if (KOK / ad).exists():
                z.write(KOK / ad, ad)
        for p in sorted((KOK / "asistan").glob("*")):
            if p.is_file() and p.suffix in (".py", ".html", ".css", ".js"):
                z.write(p, f"asistan/{p.name}")
        for p in sorted(KOK.glob("*.bat")) + sorted(KOK.glob("*.md")):
            z.write(p, p.name)
    return tampon.getvalue()


def yedek_al(neden="arya4_oncesi", r=None):
    """Doğrulanmış geri dönüş noktası: hafıza veritabanı (SQLite yedekleme API'siyle, ARYA açıkken tutarlı) +
    kod ve ayarlar. İkisi de DPAPI ile şifrelenir ve açılarak doğrulanır."""
    from .guvenlik import dpapi_ac, dpapi_paketle
    from .veri import Veri
    r = r or Rapor("ARYA 4 geri dönüş noktası")
    r.baslik("Hafıza veritabanı")
    v = Veri()
    yol, dogru = v.yedekle(neden=neden)
    r.yaz(f"Hafıza (görevler, projeler, notlar, sohbet geçmişi, kararlar, fikirler) şifreli yedeklendi ve açılarak "
          f"doğrulandı: {yol}" if dogru else f"Yedek alındı ama doğrulanamadı: {yol}", bool(dogru))
    r.baslik("Kod ve ayarlar")
    paket = kod_ve_ayar_paketi()
    hedef = KOK / "yedekler" / f"{neden}_kod_ve_ayarlar_{dt.datetime.now():%Y-%m-%d_%H-%M}.aryayedek"
    hedef.parent.mkdir(parents=True, exist_ok=True)
    hedef.write_bytes(dpapi_paketle(paket))
    try:
        with zipfile.ZipFile(io.BytesIO(dpapi_ac(hedef.read_bytes()))) as z:
            tamam = z.testzip() is None
            adlar = z.namelist()
    except Exception as e:
        tamam, adlar = False, []
        log.warning("Kod yedeği doğrulanamadı: %s", type(e).__name__)
    r.yaz(f"{len(adlar)} dosya (kod, panel, ayarlar, durum, rutinler, özel günler, yerel YZ ayarı) şifreli "
          f"yedeklendi ve açılarak doğrulandı: {hedef}" if tamam else f"Kod yedeği doğrulanamadı: {hedef}", tamam)
    return r, bool(dogru and tamam), (yol, hedef)


def calistir(adim):
    if adim in ("yedek", "yedek5"):
        neden = "arya5_oncesi" if adim == "yedek5" else "arya4_oncesi"
        r, tamam, _ = yedek_al(neden, Rapor("ARYA 5 öncesi geri dönüş noktası" if adim == "yedek5" else None)
                               if adim == "yedek5" else None)
        print("\nRapor:", r.kaydet(neden.replace("_oncesi", "_yedek")))
        return 0 if tamam else 1
    if adim == "olcum":
        from .olcum import calistir as olc
        return olc()
    print("Geçerli adımlar: yedek, olcum")
    return 2
