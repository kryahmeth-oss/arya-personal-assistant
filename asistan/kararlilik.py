"""ARYA 6.2 — kararlılık kayıtları (panel: Komut Tanılama → "Kararlılık · son 24 saat").

Her sesli/yazılı komutun YOLU kaydedilir; konuşmanın METNİ ASLA yazılmaz (yalnız tür, işin adı, motor, süre).
Dosya: kayitlar\\kararlilik.jsonl (2 MB'ı geçince eski yarısı atılır).

Olay türleri:
  komut        : ARYA bir cümleyi işledi (kanal, yol, niyet, motor, süreler, sonuç)
  ortam        : konuşma ARYA'ya değil (TV/ortam) — komut sayılmaz
  red          : uyandırma kapısında sessizce yoksayıldı (kapı, neden)
  yanlis_uyanma: uyandırma algılandı ama ardından ARYA'ya söylenmiş bir şey yok
  duzeltme     : kullanıcı bir önceki işi düzeltti ("Yok, 11 olsun", "yanlış")
  model_hatasi : anlama motorunda hız/kota/meşgul/zaman aşımı/erişim hatası (tür)
  model_gecisi : birincil anlama motoru yerine yedek motor cevap verdi
"""
import collections
import datetime as dt
import json
import threading

from .yollar import KAYITLAR

DOSYA = KAYITLAR / "kararlilik.jsonl"
AZAMI_BAYT = 2 * 1024 * 1024
_kilit = threading.Lock()
_YASAK_ALAN = {"metin", "cumle", "cevap", "soru", "icerik"}  # metin asla yazılmaz


def olay(olay_turu, /, **alanlar):
    kayit = {"z": dt.datetime.now().isoformat(timespec="seconds"), "t": olay_turu}
    for k, v in alanlar.items():
        if k in _YASAK_ALAN or v is None:
            continue
        kayit[k] = v if isinstance(v, (int, float, bool)) else str(v)[:80]
    try:
        with _kilit:
            DOSYA.parent.mkdir(parents=True, exist_ok=True)
            with open(DOSYA, "a", encoding="utf-8") as f:
                f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
            if DOSYA.stat().st_size > AZAMI_BAYT:
                satirlar = DOSYA.read_text(encoding="utf-8", errors="ignore").splitlines()
                DOSYA.write_text("\n".join(satirlar[len(satirlar) // 2:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def _oku(saat=24):
    sinir = dt.datetime.now() - dt.timedelta(hours=saat)
    sonuc = []
    try:
        satirlar = DOSYA.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return sonuc
    for s in satirlar:
        try:
            k = json.loads(s)
            if dt.datetime.fromisoformat(k["z"]) >= sinir:
                sonuc.append(k)
        except (ValueError, KeyError, TypeError):
            continue
    return sonuc


def ozet(saat=24, motorlar=None):
    """Panel için özet. Ortam konuşmaları komut sayılmaz; doğrulanmamış iş 'doğru' sayılmaz:
    'doğru işlendi' = iş yapıldı ve kullanıcı ardından düzeltmedi; 'düzeltilen' ayrı; 'anlaşılmadı/soru' ayrı."""
    olaylar = _oku(saat)
    komut = [k for k in olaylar if k["t"] == "komut"]
    sayac = collections.Counter(k.get("sonuc") for k in komut)
    duzeltme = sum(1 for k in olaylar if k["t"] == "duzeltme")
    modeller = collections.Counter(k.get("motor") for k in komut if k.get("motor"))
    # motorlar verilirse yalnız ARYA'nın kullandığı anlama motorlarının hataları sayılır (ölçüm çalışmalarınınki sayılmaz)
    hatalar = collections.Counter(k.get("tur") for k in olaylar if k["t"] == "model_hatasi" and
                                  (not motorlar or f"{k.get('saglayici')}/{k.get('model')}" in motorlar))
    sureler = [float(k["toplam_sn"]) for k in komut if k.get("toplam_sn") not in (None, "")]
    anlama = [float(k["anlama_sn"]) for k in komut if k.get("anlama_sn") not in (None, "")]
    yapilan = sayac.get("yapildi", 0)

    def ort(x):
        return round(sum(x) / len(x), 2) if x else None

    return {
        "saat": saat,
        "komut": len(komut),
        "yapildi": yapilan,
        "dogru": max(0, yapilan - duzeltme),
        "duzeltilen": duzeltme,
        "soru_soruldu": sayac.get("soru", 0),
        "sohbet": sayac.get("sohbet", 0),
        "anlasilmadi": sayac.get("anlasilmadi", 0),
        "hata": sayac.get("hata", 0),
        "ortam": sum(1 for k in olaylar if k["t"] == "ortam"),
        "red": sum(1 for k in olaylar if k["t"] == "red"),
        "yanlis_uyanma": sum(1 for k in olaylar if k["t"] == "yanlis_uyanma"),
        "modeller": dict(modeller.most_common(6)),
        "model_gecisi": sum(1 for k in olaylar if k["t"] == "model_gecisi"),
        "kota_sorunu": dict(hatalar),
        "ort_toplam_sn": ort(sureler),
        "ort_anlama_sn": ort(anlama),
    }
