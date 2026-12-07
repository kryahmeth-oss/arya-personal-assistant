"""ARYA 4 gerçek donanım ölçümleri (python arya.py --arya4 olcum).

Ölçülenler (hiçbir ham ses ve konuşma içeriği kaydedilmez; rapor yalnızca sayı içerir):
 1. Mikrofon aygıtları ve ortam gürültüsü (4 sn, canlı akıştan seviye)
 2. Vosk sözlüğünde hangi uyandırma biçimleri var
 3. Uyandırma deneyi: Piper ile seslendirilmiş olumlu/olumsuz cümleler (temiz + gürültülü), eski ve yeni yöntem
 4. Tek nefeste komut: ön tampon + Whisper + uyandırma sonrası kırpma (başı/sonu kesiliyor mu)
 5. Whisper süresi (çekirdek sayısına göre)
 6. Seslendirme: tek seferlik Piper ile kalıcı Piper, ilk ses gecikmesi
 7. Yerel yapay zekâ: açılış, kısa ve yaratıcı soru süreleri, bellek
 8. Yapay zekâ çalışırken zamanlayıcı ne kadar şaşıyor
NOT: Sentetik ses kullanıcının sesi değildir; mikrofonla gerçek deneme ayrıca gerekir.
"""
import ctypes
import json
import os
import statistics
import sys
import threading
import time

import numpy as np

from .kurulum4 import Rapor
from .yollar import KAYITLAR, KOK, VOSK_KLASORU, ascii_yol, ayarlari_yukle, durum_yaz

ORNEK = 16000
OLUMLU = ["Hey Arya", "Arya", "Günaydın Arya", "Arya beni duyuyor musun", "Arya saat kaç",
          "Arya bugün programım ne", "Hey Arya, ürün föyünü bul", "Hey Arya, yarın saat onda toplantıyı hatırlat"]
OLUMSUZ = ["Araya bir toplantı daha girdi", "Haritaya bir bakalım", "Bu akşam maç var", "Arada bir uğra bize",
           "Yarın saat onda görüşürüz", "Haydi bakalım işimize", "Arıyla ilgili bir belgesel izledim",
           "Hayır, öyle demedim", "Ayran ister misin", "Aryan bugün gelmedi", "Karya bölgesinde antik kentler var",
           "Haryana Hindistan'da bir eyalettir", "Bahar geldi", "Daha var mı"]
KOMUTLU = [("Hey Arya, ürün föyünü bul", ("urun", "föy")),
           ("Hey Arya, yarın saat onda toplantıyı hatırlat", ("yarın", "toplantı", "hatırlat"))]


def _bellek():
    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.ullTotalPhys / 2 ** 30, 2), round(m.ullAvailPhys / 2 ** 30, 2)
    except Exception:
        return None, None


def _yuzdelik(x, p):
    x = sorted(x)
    return x[min(len(x) - 1, int(round(p / 100 * (len(x) - 1))))] if x else None


def _yeniden_ornekle(dizi, hiz):
    if hiz == ORNEK:
        return dizi.astype(np.int16)
    n = int(len(dizi) * ORNEK / hiz)
    return np.interp(np.linspace(0, len(dizi) - 1, n), np.arange(len(dizi)), dizi.astype(np.float32)).astype(np.int16)


def _gurultu_ekle(dizi, snr_db, tohum=1):
    r = np.random.default_rng(tohum)
    s = dizi.astype(np.float32)
    guc = float(np.mean(s ** 2)) or 1.0
    g = r.normal(0, (guc / (10 ** (snr_db / 10))) ** 0.5, len(s))
    return np.clip(s + g, -32768, 32767).astype(np.int16)


def calistir():
    r = Rapor("ARYA 4 donanım ölçümleri")
    ayar = ayarlari_yukle()
    toplam, bos = _bellek()
    r.satir.append(f"Donanım: {os.cpu_count()} çekirdek · {toplam} GB RAM (boş {bos} GB) · Python {sys.version.split()[0]}")
    r.satir.append("Not: Uyandırma deneyinde sentetik (Piper) ses kullanıldı; kullanıcının kendi sesi ve odası farklıdır.")
    sonuc = {"zaman": time.strftime("%Y-%m-%d %H:%M")}

    # 1) Mikrofon
    r.baslik("1. Mikrofon")
    try:
        import sounddevice as sd
        from .dinleme import mikrofon_coz, mikrofon_listesi
        liste = mikrofon_listesi()
        for c in liste:
            r.yaz(f"{c['ad']} · {c['api']}{' · Bluetooth' if c['bluetooth'] else ''}{' · VARSAYILAN' if c['varsayilan'] else ''}")
        indeks, kimlik, uyari = mikrofon_coz(ayar.get("mikrofon"), liste)
        r.yaz(f"ARYA'nın kullandığı: {(kimlik or {}).get('ad') or 'Windows varsayılanı'}" + (f" — {uyari}" if uyari else ""))
        sev = []
        akis = sd.InputStream(samplerate=ORNEK, channels=1, dtype="int16", blocksize=1600, device=indeks,
                              callback=lambda d, f, t, s: sev.append(float(np.sqrt(np.mean(d.astype(np.float32) ** 2)))))
        with akis:
            time.sleep(4.0)
        if sev:
            p50, p90 = _yuzdelik(sev, 50), _yuzdelik(sev, 90)
            sonuc["gurultu"] = {"p50": round(p50), "p90": round(p90)}
            r.yaz(f"Ortam seviyesi (4 sn): ortanca {p50:.0f}, üst %10 {p90:.0f}; kayıtlı konuşma eşiği {ayar.get('ses_esigi')}",
                  True)
        else:
            r.yaz("Mikrofondan ses gelmedi", False)
    except Exception as e:
        r.yaz(f"Mikrofon ölçülemedi: {type(e).__name__}: {str(e)[:120]}", False)

    # 2) Vosk sözlüğü
    r.baslik("2. Vosk sözlüğünde uyandırma biçimleri")
    import vosk
    model = vosk.Model(ascii_yol(VOSK_KLASORU))
    varyantlar = sorted({"arya", "aria", "ariya", "arye", "harya"} | set(ayar.get("uyandirma_kelimeleri") or []))
    sozlukte, yakalanan = [], 0
    try:
        import tempfile
        for v in varyantlar:
            gecici = tempfile.TemporaryFile()
            eski = os.dup(2)
            os.dup2(gecici.fileno(), 2)
            try:
                vosk.SetLogLevel(0)
                vosk.KaldiRecognizer(model, ORNEK, json.dumps([v, "[unk]"]))
            finally:
                os.dup2(eski, 2)
                os.close(eski)
                vosk.SetLogLevel(-1)
            gecici.seek(0)
            gunluk = gecici.read()
            yakalanan += len(gunluk)
            if b"missing" not in gunluk.lower():
                sozlukte.append(v)
        if not yakalanan:
            sozlukte = []
            r.yaz("Vosk günlüğü yakalanamadı; sözlük bilgisi bu yolla öğrenilemedi (uyandırma deneyi yine geçerli).")
        else:
            r.yaz("Sözlükte olan: " + (", ".join(sozlukte) or "yok") + " · olmayan: " +
                  (", ".join(x for x in varyantlar if x not in sozlukte) or "yok"), bool(sozlukte))
    except Exception as e:
        r.yaz(f"Sözlük denetlenemedi: {type(e).__name__}", None)
    sonuc["sozlukte"] = sozlukte

    # Sentetik ses
    from .yerel_ses import YerelSes
    ys = YerelSes(dict(ayar, yerel_ses_motoru="piper"))

    def ses(metin):
        v = ys.sentezle(metin)
        if not v:
            return None
        d, h = ys.wav_coz(v)
        return _yeniden_ornekle(np.asarray(d), h)

    # 3) Uyandırma deneyi
    r.baslik("3. Uyandırma deneyi (sentetik ses)")
    from .dinleme import Dinleyici

    class K:
        def mesgul(self):
            return False

    def dene(dizi, hassasiyet, yontem):
        a = dict(ayar, uyandirma_hassasiyeti=hassasiyet)
        dn = Dinleyici(a, K())
        dn._rec = vosk.KaldiRecognizer(model, ORNEK)
        from .dinleme import uyandirma_dilbilgisi
        dn._rec_g = vosk.KaldiRecognizer(model, ORNEK, json.dumps(uyandirma_dilbilgisi(dn.varyantlar), ensure_ascii=False)) \
            if yontem != "eski" else None
        if dn._rec_g:
            dn._rec_g.SetWords(True)
        sessiz = np.zeros(int(0.6 * ORNEK), np.int16)
        tam = np.concatenate([sessiz, dizi, np.zeros(int(1.2 * ORNEK), np.int16)])
        for i in range(0, len(tam) - 1599, 1600):
            dn.q.put(tam[i:i + 1600].tobytes())
        dn.kapan_zaman = time.time()

        def dur():
            time.sleep(0.05)
            while not dn.q.empty():
                time.sleep(0.02)
            time.sleep(0.15)
            dn.kapan.set()
        threading.Thread(target=dur, daemon=True).start()
        tur, veri = dn.uyandirma_bekle()
        return tur == "ses"

    sentetik = {}
    for m in OLUMLU + OLUMSUZ:
        d = ses(m)
        if d is not None:
            sentetik[m] = d
    if not sentetik:
        r.yaz("Piper ile ses üretilemedi; uyandırma deneyi yapılamadı", False)
    else:
        tablo = {}
        for ad, (h, yontem) in {"eski (yalnız serbest)": ("normal", "eski"), "yeni-düşük": ("dusuk", "yeni"),
                                "yeni-normal": ("normal", "yeni"), "yeni-yüksek": ("yuksek", "yeni")}.items():
            dogru = yanlis = toplam_o = toplam_n = 0
            for kosul, donustur in (("temiz", lambda x: x), ("15 dB", lambda x: _gurultu_ekle(x, 15)),
                                    ("10 dB", lambda x: _gurultu_ekle(x, 10))):
                for m, d in sentetik.items():
                    sonuc_ = dene(donustur(d), h, yontem)
                    if m in OLUMLU:
                        toplam_o += 1
                        dogru += sonuc_
                    else:
                        toplam_n += 1
                        yanlis += sonuc_
            tablo[ad] = {"yakalanan": dogru, "olumlu": toplam_o, "yanlis_uyanma": yanlis, "olumsuz": toplam_n}
            r.yaz(f"{ad}: {dogru}/{toplam_o} uyandırma yakalandı · {yanlis}/{toplam_n} yanlış uyanma")
        sonuc["uyandirma"] = tablo

    # 4-5) Whisper
    r.baslik("4. Tek nefeste komut ve Whisper süresi")
    try:
        from faster_whisper import WhisperModel

        from .dinleme import IPUCU, MODELLER
        ad = ayar.get("whisper_modeli") or "small"
        yerel = MODELLER / f"whisper-{ad}"
        kaynak = ascii_yol(yerel) if (yerel / "model.bin").exists() else ad
        os.environ["HF_HUB_OFFLINE"] = "1"
        sureler = {}
        for cekirdek in (4, 6):
            wm = WhisperModel(kaynak, device="cpu", compute_type="int8", cpu_threads=cekirdek,
                              download_root=ascii_yol(MODELLER / "hf"))
            list(wm.transcribe(np.zeros(ORNEK, np.float32), language="tr")[0])
            olc = []
            for metin, beklenen in KOMUTLU:
                d = ses(metin)
                if d is None:
                    continue
                a = d.astype(np.float32) / 32768.0
                bas = time.time()
                yazi = " ".join(p.text.strip() for p in wm.transcribe(
                    a, language="tr", beam_size=1, temperature=0.0, condition_on_previous_text=False,
                    initial_prompt=IPUCU, without_timestamps=True)[0])
                olc.append(time.time() - bas)
                if cekirdek == 4:
                    dn = Dinleyici(ayar, K())
                    komut, duyuldu = dn.uyandirma_sonrasi(yazi)
                    tamam = all(k in komut.lower() for k in beklenen)
                    r.yaz(f"'{metin}' → uyandırma {'duyuldu' if duyuldu else 'duyulmadı'}, komut "
                          f"{'eksiksiz' if tamam else 'EKSİK'} ({len(d) / ORNEK:.1f} sn ses, {olc[-1]:.1f} sn tanıma)", tamam)
            sureler[cekirdek] = round(statistics.mean(olc), 2) if olc else None
            del wm
        r.yaz("Whisper ortalama tanıma süresi: " + ", ".join(f"{k} çekirdek {v} sn" for k, v in sureler.items()))
        sonuc["whisper"] = sureler
    except Exception as e:
        r.yaz(f"Whisper ölçülemedi: {type(e).__name__}: {str(e)[:120]}", False)

    # 6) Seslendirme
    r.baslik("5. Seslendirme gecikmesi")
    try:
        import subprocess
        import tempfile

        from .yerel_ses import PENCERESIZ, PIPER_EXE, okunur_metin
        sesm = ys.piper_ses()
        tek = []
        for m in ("Tamam.", "Saat on dört otuz.", "Görevlere ekledim, teslim yarın."):
            with tempfile.TemporaryDirectory() as t:
                bas = time.time()
                subprocess.run([str(PIPER_EXE), "--model", str(sesm), "--output_file", os.path.join(t, "s.wav")],
                               input=okunur_metin(m).encode("utf-8"), capture_output=True, creationflags=PENCERESIZ,
                               cwd=str(PIPER_EXE.parent), timeout=120)
                tek.append(time.time() - bas)
        ys._piper_sureci.kapat()
        ys._onbellek.clear()
        kalici = []
        for m in ("Tamam.", "Saat on dört otuz.", "Görevlere ekledim, teslim yarın."):
            bas = time.time()
            ys._piper_sureci.sentezle(sesm, m)
            kalici.append(time.time() - bas)
        r.yaz(f"Piper tek seferlik: {', '.join(f'{x:.2f}' for x in tek)} sn · kalıcı süreç: "
              f"{', '.join(f'{x:.2f}' for x in kalici)} sn (ilk değer modelin ilk yüklenmesi)", True)
        sonuc["piper"] = {"tek": [round(x, 2) for x in tek], "kalici": [round(x, 2) for x in kalici]}
        ys.kapat()
    except Exception as e:
        r.yaz(f"Seslendirme ölçülemedi: {type(e).__name__}: {str(e)[:120]}", False)

    # 7-8) Yerel yapay zekâ ve zamanlayıcı
    r.baslik("6. Yerel yapay zekâ ve eşzamanlı hatırlatma")
    try:
        from .beyin import Beyin
        b = Beyin(ayar)
        if not b.kurulu_mu():
            r.yaz("Yerel yapay zekâ kurulu değil", False)
        else:
            _, bos0 = _bellek()
            bas = time.time()
            b._baslat()
            acilis = time.time() - bas
            _, bos1 = _bellek()
            kayma = []

            def zamanlayici():
                for _ in range(6):
                    hedef = time.time() + 2.0
                    time.sleep(2.0)
                    kayma.append(time.time() - hedef)
            t = threading.Thread(target=zamanlayici, daemon=True)
            t.start()
            kisa = [b.sor("Kısaca: Ankara hangi bölgededir?", "", azami=40, sicaklik=0.2)[1] for _ in range(3)]
            yaratici = b.sor("Bir kahve dükkânı için tek cümlelik bir slogan öner.", "", azami=80)[1]
            t.join()
            b.kapat()
            r.yaz(f"Model açılışı {acilis:.1f} sn · bellek kullanımı ≈ {((bos0 or 0) - (bos1 or 0)):.2f} GB", True)
            r.yaz(f"Kısa soru: {', '.join(str(x) for x in kisa)} sn · yaratıcı soru: {yaratici} sn", True)
            r.yaz(f"Model çalışırken 2 sn'lik zamanlayıcı en çok {max(kayma) * 1000:.0f} ms şaştı", max(kayma) < 0.5)
            sonuc["yz"] = {"acilis": round(acilis, 1), "kisa": kisa, "yaratici": yaratici,
                           "zamanlayici_kayma_ms": round(max(kayma) * 1000)}
    except Exception as e:
        r.yaz(f"Yapay zekâ ölçülemedi: {type(e).__name__}: {str(e)[:120]}", False)

    durum_yaz(arya4_olcum=sonuc)
    (KAYITLAR / "arya4_olcum.json").write_text(json.dumps(sonuc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nRapor:", r.kaydet("arya4_olcum"))
    return 0
