"""Arya'nın sesi — ARYA 5: tutarlı KADIN SESİ kimliği.
  * İzin verilen (genel) içerik ve internet varsa: Microsoft Edge'in Türkçe kadın sesi (Emel), önbellekli.
  * Diğer her şey ve internet yoksa: yerel kadın sesi (yazgı). Erkek sesine (Piper/Windows Tolga) otomatik geçilmez;
    kadın sesi yoksa cevap yazılı gösterilir.
Gizlilik: Edge sesi metni Microsoft'un sunucusunda seslendirir. Bu yüzden yalnızca genel, kişisel olmayan
cümleler (ve kullanıcının açıkça izin verdiği kategoriler) Edge'e gider. Kişisel/dinamik içerik (notlar,
hatırlatmalar, görevler, projeler, raporlar, toplantı, dosya adları), hassas içerik ve çevrimdışı moddaki
her şey Windows'un yerel sesiyle okunur ve önbelleğe yazılmaz."""

import asyncio
import os
import hashlib
import logging
import threading
import time

import numpy as np

from .yollar import ONBELLEK

log = logging.getLogger("arya.konusma")

ONCEDEN_HAZIRLA = [
    "Efendim?",
    "Tamam.",
    "Peki.",
    "Duyamadım, tekrar söyler misin?",
    "Rica ederim.",
    "Hazırım.",
    "Durdurdum.",
    "Devam ediyorum.",
    "Sıradakine geçiyorum.",
]


def seslendirme_politikasi(ayar, modlar):
    """ARYA 5 seslendirme politikası: buluta (Edge/Emel, kadın) yalnızca izin verilen kategoriler gider (varsayılan
    yalnızca 'genel'). Yerel modda, hassas içerikte ve diğer kategorilerde her zaman yerel KADIN sesi (yazgı).
    Döndürülen işlev True derse metin bu bilgisayardan çıkmaz."""
    from .modlar import hassas_mi

    def yerel_mi(metin, kategori="genel"):
        if modlar.yerel_mi():
            return True
        if kategori == "yerel":  # ARYA 5.4: pano içeriği gibi her şeyi içerebilecek metin hiçbir ayarda buluta gitmez
            return True
        if bool(ayar.get("hassas_metni_yerel_seslendir", True)) and hassas_mi(metin):
            return True
        if getattr(modlar, "cevrimici", True) is False:
            return True  # ARYA 5.1: bağlantı yok bilindiğinde bulutu boşuna deneyip beklemesin
        izinli = ayar.get("bulut_ses_kategorileri")
        izinli = set(izinli if isinstance(izinli, list) else ["genel"])
        if "hepsi" in izinli:  # ARYA 5.1: kullanıcı onayı (28.11.2026) — hassas olmayan her cevap Emel ile
            return False
        return (kategori or "kisisel") not in izinli
    return yerel_mi


class Konusmaci:
    def __init__(self, ayar):
        from .dil import ingilizce
        self.ses = (ayar.get("ses_en") or "en-US-JennyNeural") if ingilizce() else (ayar.get("ses") or "tr-TR-EmelNeural")
        self.hiz = ayar.get("konusma_hizi") or "+0%"
        self.perde = ayar.get("ses_perdesi") or "+0Hz"
        self._kilit = threading.RLock()
        self.konusuyor = threading.Event()
        self._son_bitis = 0.0
        self._sapi = None
        self.klasor = ONBELLEK / "ses"
        self.klasor.mkdir(parents=True, exist_ok=True)
        self.yerel_mi = lambda metin, kategori="genel": False  # arya.py bağlar: gizlilik politikası
        self._edge_hata = 0
        from .yerel_ses import YerelSes
        self.yerel_ses = YerelSes(ayar)
        self._sapi_tr = None          # SAPI'de Türkçe ses var mı (ilk kullanımda öğrenilir)
        self.yaziya_dus = lambda metin: None  # arya.py bağlar: konuşamıyorsa küre/panelde yazılı göster
        self.son_motor = None
        self.son_ilk_ses_sn = None

    # Mikrofon, Arya konuşurken ve hemen sonrasında kendi sesini duymasın diye
    def mesgul(self):
        return self.konusuyor.is_set() or (time.time() - self._son_bitis) < 0.4

    def _dosya(self, metin):
        anahtar = hashlib.md5(f"{self.ses}|{self.hiz}|{self.perde}|{metin}".encode("utf-8")).hexdigest()
        return self.klasor / f"{anahtar}.mp3"

    def _sentezle(self, metin):
        yol = self._dosya(metin)
        if yol.exists() and yol.stat().st_size > 0:
            return yol
        from . import ag
        ag.kontrol("Edge seslendirme")
        import edge_tts

        gecici = yol.with_suffix(".tmp")

        async def _is():
            c = edge_tts.Communicate(metin, self.ses, rate=self.hiz, pitch=self.perde)
            await c.save(str(gecici))

        asyncio.run(_is())
        gecici.replace(yol)
        return yol

    @staticmethod
    def _cal(veri, ornek):
        import sounddevice as sd

        sd.play(veri, ornek)
        sd.wait()

    def _cal_mp3(self, yol):
        import miniaudio

        d = miniaudio.decode_file(str(yol), output_format=miniaudio.SampleFormat.SIGNED16,
                                  nchannels=1, sample_rate=24000)
        veri = np.frombuffer(d.samples, dtype=np.int16)
        self._cal(veri, d.sample_rate)

    def soyle(self, metin, kategori="genel"):
        from .dil import cevir
        metin = (cevir(metin) or "").strip()
        if not metin:
            return
        with self._kilit:
            self.konusuyor.set()
            bas = time.time()
            self.son_ilk_ses_sn = None  # 6.2 ölçüm: her cümlede yeniden (eski değer yeni cevaba yazılmasın)
            try:
                yerel = True  # politika değerlendirilemezse güvenli taraf: yerel ses
                try:
                    yerel = bool(self.yerel_mi(metin, kategori))
                except Exception:
                    log.warning("Seslendirme politikası değerlendirilemedi; yerel ses kullanılıyor")
                if yerel and not self._dosya(metin).exists():
                    self._yerel_soyle(metin)
                    return
                try:
                    try:
                        yol = self._sentezle(metin)
                    except Exception:
                        time.sleep(0.8)  # açılışta ağ henüz hazır olmayabilir: bir kez daha dene
                        yol = self._sentezle(metin)
                    self.son_ilk_ses_sn = round(time.time() - bas, 2)  # bulut sesi: üretim bitince çalmaya başlar
                    self._cal_mp3(yol)
                    self.son_motor = f"bulut:{self.ses}"
                    self._edge_hata = 0
                except Exception:
                    self._edge_hata += 1
                    if self._edge_hata <= 2:
                        log.warning("Edge sesi kullanılamadı, yerel ses deneniyor")
                    self._yerel_soyle(metin)
            except Exception:
                log.exception("Konuşma başarısız")
            finally:
                self.konusuyor.clear()
                self._son_bitis = time.time()

    def onceden_hazirla(self, metinler, yerel_mi=None):
        """ARYA 5.1: 'Efendim {hitap}.' gibi cümleleri arka planda hazırlar (bulut sesi önbelleği + yerel kadın sesi
        önbelleği): seslenince ARYA anında cevap verir."""
        from .dil import ingilizce

        def _is():
            for m in metinler:
                try:
                    if yerel_mi is None or not yerel_mi(m, "genel"):
                        self._sentezle(m)
                except Exception:
                    pass
                try:
                    if self.yerel_ses.secili() and not ingilizce() and not self.yerel_ses.onbellekte(m):
                        self.yerel_ses.sentezle(m)
                except Exception:
                    pass
        threading.Thread(target=_is, daemon=True, name="ses-hazirla").start()

    def _yerel_soyle(self, metin):
        """İnternetsiz Türkçe ses (ARYA 5): KADIN SESİ (yazgı). Önceden hazırlanmış sabit cümle anında çalınır; diğerleri
        üretilirken akışla çalınır. Kadın sesi kullanılamazsa erkek sesine ya da Windows'un (erkek) Tolga sesine
        GEÇİLMEZ: cevap yazılı gösterilir ve kısa bir bip çalar.
        Community Edition, İngilizce mod: yerel Türkçe sesler İngilizce okuyamaz; Windows'ta İngilizce KADIN sesi
        (ör. Microsoft Zira) varsa o kullanılır, yoksa cevap yazılı gösterilir."""
        from .dil import ingilizce
        if ingilizce():
            if self._sapi_en_kadin_soyle(metin):
                return
            self.son_motor = "yazili"
            log.info("İngilizce yerel kadın sesi yok: cevap yazılı gösterildi")
            try:
                self.yaziya_dus(metin)
            except Exception:
                pass
            self.bip("bitti")
            return
        motor = self.yerel_ses.secili()
        veri = self.yerel_ses.onbellekte(metin) if motor else None
        if veri:
            dizi, hiz = self.yerel_ses.wav_coz(veri)
            self.son_motor = f"yerel:{motor}:önbellek"
            self.son_ilk_ses_sn = 0.0
            self._cal(dizi, hiz)
            return
        if motor == "yazgi":
            from .yerel_ses import cumlelere_bol
            uzun = len(cumlelere_bol(metin, ilk_azami=60, azami=160)) > 1
            if (self._yerel_cumleli(metin) if uzun else self._yerel_akis(metin)):
                return
        if motor == "piper":  # yalnız kullanıcı açıkça erkek sesini seçtiyse
            from .yerel_ses import cumlelere_bol
            parcalar = cumlelere_bol(metin)
            if len(parcalar) > 1 and self._yerel_parcali(parcalar):
                return
            try:
                veri = self.yerel_ses.sentezle(metin)
            except Exception:
                veri = None
            if veri:
                dizi, hiz = self.yerel_ses.wav_coz(veri)
                self.son_motor = "yerel:piper"
                self._cal(dizi, hiz)
                return
        self.son_motor = "yazili"
        log.info("Kadın sesi kullanılamadı: cevap yazılı gösterildi (erkek sese geçilmedi)")
        try:
            self.yaziya_dus(metin)
        except Exception:
            pass
        self.bip("bitti")

    def _yerel_akis(self, metin):
        """Kadın sesini üretilirken çalar. Bu işlemci sesi gerçek zamandan ~1,8 kat yavaş ürettiği için çalmaya,
        sonuna kadar kesintisiz sürecek kadar ses biriktikten sonra başlar (ilk ses yine de tümünü beklemekten erken)."""
        import numpy as np
        try:
            import sounddevice as sd
        except Exception as e:
            log.warning("Ses çıkışı açılamadı: %s", type(e).__name__)
            return False
        olcum = self.yerel_ses.ayar.get("yerel_ses_olcum") or {}
        rtf = float(olcum.get("yazgi_rtf_akis") or olcum.get("yazgi_rtf") or 1.8)
        tahmini_sure = max(0.8, len(metin) / 13.0)          # Türkçe konuşma ~13 karakter/sn
        on_tampon = min(8.0, max(0.5, tahmini_sure * (1 - 1 / max(rtf, 1.01))))
        bas = time.time()
        biriken, toplam, hiz, akis_ = [], 0, None, None
        try:
            for hiz, parca in self.yerel_ses.akis(metin):
                if akis_ is None:
                    biriken.append(parca)
                    toplam += len(parca)
                    if toplam / hiz >= on_tampon:
                        akis_ = sd.OutputStream(samplerate=hiz, channels=1, dtype="int16")
                        akis_.start()
                        self.son_ilk_ses_sn = round(time.time() - bas, 2)
                        for b in biriken:
                            akis_.write(b.reshape(-1, 1))
                        biriken = []
                else:
                    akis_.write(parca.reshape(-1, 1))
            if akis_ is None and biriken:
                self.son_ilk_ses_sn = round(time.time() - bas, 2)
                self._cal(np.concatenate(biriken), hiz)
            if akis_ is not None:
                time.sleep(0.15)
                akis_.stop()
                akis_.close()
        except Exception as e:
            log.warning("Kadın sesi akışla çalınamadı: %s", type(e).__name__)
            try:
                if akis_ is not None:
                    akis_.close()
            except Exception:
                pass
            if toplam == 0 and akis_ is None:
                return False
        if toplam == 0 and akis_ is None:
            return False
        self.son_motor = f"yerel:yazgi:{self.yerel_ses.ses_adi()}"
        log.info("Kadın sesi: ilk ses %.1f sn (ön tampon %.1f sn)", getattr(self, "son_ilk_ses_sn", 0) or 0, on_tampon)
        return True

    def _yerel_cumleli(self, metin):
        """Uzun metin (ARYA 5): ilk cümle ayrı üretilir ve kısa bir ön tamponla hemen çalmaya başlar; sonraki cümleler
        o sırada arka planda üretilir. Kadın sesi bu işlemcide gerçek zamandan yavaş üretildiği için cümle aralarında
        kısa duraklama olabilir, ama uzun bir metnin ilk sesi metnin tamamını beklemez. Hazır (önbellekteki) cümleler
        anında çalınır. Döner: en az bir parça çalındıysa True."""
        import queue as _q
        try:
            import sounddevice as sd
        except Exception as e:  # ses aygıtı kitaplığı yoksa yazılıya düşülür
            log.warning("Ses çıkışı açılamadı: %s", type(e).__name__)
            return False
        from .yerel_ses import cumlelere_bol
        parcalar = cumlelere_bol(metin, ilk_azami=60, azami=160)
        olcum = self.yerel_ses.ayar.get("yerel_ses_olcum") or {}
        rtf = float(olcum.get("yazgi_rtf_akis") or olcum.get("yazgi_rtf") or 1.8)
        kuyruk = _q.Queue(maxsize=600)
        dur = threading.Event()

        def uret():
            try:
                for i, p in enumerate(parcalar):
                    if dur.is_set():
                        return
                    veri = self.yerel_ses.onbellekte(p)
                    if veri:
                        dizi, hiz = self.yerel_ses.wav_coz(veri)
                        kuyruk.put(("ses", i, hiz, dizi))
                    else:
                        n = 0
                        for hiz, parca in self.yerel_ses.akis(p):
                            if dur.is_set():
                                return
                            kuyruk.put(("ses", i, hiz, parca))
                            n += 1
                        if n == 0:
                            kuyruk.put(("hata", i, None, None))
                            return
                    kuyruk.put(("son", i, None, None))
            except Exception as e:
                log.warning("Kadın sesi cümle üretimi durdu: %s", type(e).__name__)
            finally:
                kuyruk.put(("bitti", None, None, None))

        threading.Thread(target=uret, daemon=True, name="ses-cumle").start()
        bas = time.time()
        akis_, akis_hizi, bekleyen, basladi, calinan = None, None, [], False, 0
        self.son_ilk_ses_sn = None

        def yaz(parca, hiz):
            nonlocal akis_, akis_hizi, calinan
            if akis_ is not None and akis_hizi != hiz:
                akis_.stop(); akis_.close(); akis_ = None
            if akis_ is None:
                akis_ = sd.OutputStream(samplerate=hiz, channels=1, dtype="int16")
                akis_.start()
                akis_hizi = hiz
            if self.son_ilk_ses_sn is None:
                self.son_ilk_ses_sn = round(time.time() - bas, 2)
            akis_.write(parca.reshape(-1, 1))
            calinan += len(parca)

        try:
            while True:
                tur, i, hiz, parca = kuyruk.get(timeout=240)
                if tur in ("bitti", "hata"):
                    break
                if tur == "ses":
                    if basladi:
                        yaz(parca, hiz)
                        continue
                    bekleyen.append((parca, hiz))
                    tampon = sum(len(b) for b, _ in bekleyen) / hiz
                    gerek = min(4.0, max(0.4, len(parcalar[i]) / 13.0 * (1 - 1 / max(rtf, 1.01))))
                    if tampon >= gerek:
                        for b, h in bekleyen:
                            yaz(b, h)
                        bekleyen, basladi = [], True
                elif tur == "son":
                    for b, h in bekleyen:
                        yaz(b, h)
                    bekleyen, basladi = [], False
        except Exception as e:
            log.warning("Kadın sesi cümle cümle çalınamadı: %s", type(e).__name__)
        finally:
            dur.set()
            try:
                if akis_ is not None:
                    time.sleep(0.15)
                    akis_.stop()
                    akis_.close()
            except Exception:
                pass
        if not calinan:
            return False
        self.son_motor = f"yerel:yazgi:{self.yerel_ses.ses_adi()}"
        log.info("Kadın sesi (cümle cümle, %d parça): ilk ses %.1f sn", len(parcalar), self.son_ilk_ses_sn or 0)
        return True

    def _yerel_parcali(self, parcalar):
        """Uzun cevapta ilk cümle hazırlanır hazırlanmaz çalınır; sonraki cümleler o sırada arka planda üretilir.
        Döner: en az bir parça çalındıysa True."""
        import queue as _q
        kuyruk = _q.Queue(maxsize=3)

        def uret():
            for p in parcalar:
                try:
                    v = self.yerel_ses.sentezle(p)
                except Exception:
                    v = None
                kuyruk.put(v)
                if v is None:
                    break
            kuyruk.put(False)
        threading.Thread(target=uret, daemon=True, name="ses-uret").start()
        calindi = False
        while True:
            v = kuyruk.get()
            if not v:
                return calindi
            dizi, hiz = self.yerel_ses.wav_coz(v)
            self.son_motor = "yerel:" + (self.yerel_ses.secili() or "?")
            self._cal(dizi, hiz)
            calindi = True

    def _sapi_turkce_mi(self):
        if self._sapi_tr is None:
            self._sapi_tr = False
            try:
                import comtypes.client
                v = comtypes.client.CreateObject("SAPI.SpVoice")
                sesler = v.GetVoices()
                for i in range(sesler.Count):
                    acik = sesler.Item(i).GetDescription()
                    if "Turkish" in acik or "Türk" in acik or "Tolga" in acik:
                        self._sapi_tr = True
            except Exception:
                self._sapi_tr = False
        return self._sapi_tr

    def _sapi_en_kadin_soyle(self, metin):
        """Windows SAPI'de İngilizce ve kadın (Gender=Female) bir ses varsa onunla okur. Erkek sese geçmez."""
        if os.name != "nt":
            return False
        try:
            import comtypes.client
            if getattr(self, "_sapi_en", None) is None:
                v = comtypes.client.CreateObject("SAPI.SpVoice")
                secilen = None
                sesler = v.GetVoices()
                for i in range(sesler.Count):
                    s = sesler.Item(i)
                    try:
                        cins = s.GetAttribute("Gender") or ""
                        dil_kodu = (s.GetAttribute("Language") or "").lower()
                    except Exception:
                        continue
                    # 409 en-US, 809 en-GB, c09 en-AU, 1009 en-CA, 4009 en-IN
                    if cins.lower() == "female" and any(k in dil_kodu.split(";") for k in ("409", "809", "c09", "1009", "4009")):
                        secilen = s
                        break
                if secilen is None:
                    self._sapi_en = False
                    return False
                v.Voice = secilen
                self._sapi_en = v
            if self._sapi_en is False:
                return False
            self._sapi_en.Speak(metin)
            self.son_motor = "yerel:windows-en"
            return True
        except Exception:
            log.warning("Windows İngilizce kadın sesi kullanılamadı")
            self._sapi_en = False
            return False

    def _sapi_soyle(self, metin):
        import comtypes.client

        if self._sapi is None:
            v = comtypes.client.CreateObject("SAPI.SpVoice")
            try:
                sesler = v.GetVoices()
                for i in range(sesler.Count):
                    s = sesler.Item(i)
                    acik = s.GetDescription()
                    if "Turkish" in acik or "Türk" in acik or "Tolga" in acik:
                        v.Voice = s
                        break
            except Exception:
                pass
            self._sapi = v
        self._sapi.Speak(metin)

    def onbellegi_isit(self):
        """Sık söylenen cümleleri arka planda hazırlar, böylece anında söylenir. Yerel ses de önceden açılır."""
        try:
            self.yerel_ses.isit()
        except Exception:
            pass

        def _is():
            from . import ag
            for m in ONCEDEN_HAZIRLA:
                if not ag.izinli("ses önbelleği"):
                    return  # çevrimdışı modda önbellek için internete çıkılmaz
                try:
                    self._sentezle(m)
                except Exception:
                    return
        threading.Thread(target=_is, daemon=True).start()

    # ---- Kısa sesler ----
    def bip(self, tur="uyan"):
        try:
            import sounddevice as sd
        except Exception:
            return
        sr = 24000

        def ton(f, sure, guc=0.20):
            t = np.arange(int(sr * sure)) / sr
            zarf = np.minimum(1.0, np.minimum(t / 0.008, np.maximum(0.0, (sure - t) / 0.05)))
            return (np.sin(2 * np.pi * f * t) * 0.8 + np.sin(4 * np.pi * f * t) * 0.2) * zarf * guc

        def bos(sure):
            return np.zeros(int(sr * sure))

        if tur == "uyan":
            dalga = np.concatenate([ton(784, 0.07), ton(1175, 0.12)])
        elif tur == "hazir":
            dalga = np.concatenate([ton(659, 0.08, 0.14), ton(880, 0.08, 0.14), ton(1319, 0.16, 0.14)])
        elif tur == "alarm":
            tek = np.concatenate([ton(988, 0.14, 0.3), bos(0.06), ton(1319, 0.2, 0.3), bos(0.3)])
            dalga = np.concatenate([tek, tek, tek])
        else:  # "bitti"
            dalga = np.concatenate([ton(1175, 0.07, 0.14), ton(784, 0.12, 0.14)])
        veri = dalga.astype(np.float32)
        try:
            if tur == "alarm":
                with self._kilit:
                    self.konusuyor.set()
                    try:
                        self._cal(veri, sr)
                    finally:
                        self.konusuyor.clear()
                        self._son_bitis = time.time()
            else:
                sd.play(veri, sr)
        except Exception:
            log.exception("Bip çalınamadı")
