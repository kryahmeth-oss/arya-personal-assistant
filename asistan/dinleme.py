"""Mikrofonu dinler: 'Arya' uyandırma kelimesini (Vosk, internetsiz) yakalar,
ardından komutu kaydedip Whisper ile (internetsiz) yazıya çevirir.

ARYA 5.1: Tek başına "Arya" (önünde ve arkasında kısa sessizlik) → ARYA "Efendim {hitap}" der → yalnız komut kaydedilir.
Tek nefeste "Arya, müziği aç" eskisi gibi çalışır. Akan konuşmanın (TV) içindeki "arya" için "Efendim" denmez.

ARYA 4 iyileştirmeleri
- İki Vosk tanıyıcı: serbest tanıma (eski yöntem) + yalnız uyandırma sözcüklerini bilen dilbilgisi kısıtlı tanıyıcı.
  "Arya" sıradan bir Türkçe sözcük olmadığından serbest tanıyıcı onu çoğu zaman "arye/harya/araya" diye duyuyordu.
- 4,5 saniyelik ön tampon + enerjiye göre kırpma: "Hey Arya, yarın saat 10'da…" tek nefeste söylenince ilk
  kelimeler kesilmez. Whisper metni uyandırma sözcüğünden sonrası alınarak temizlenir.
- Komutun bittiğini anlama eşiği ortam gürültüsüne uyum sağlar (ölçülmüş eşik alt sınır olarak korunur).
- ARYA konuştuktan sonra kısa bir bekleme: kendi sesini yeni komut sanmaz.
- Mikrofon ad + ses sürücüsü (host API) ile kalıcı seçilir; cihaz sırası değişse de doğru mikrofon açılır.
- Ham ses kaydedilmez. Panel için yalnızca sayılar tutulur: seviye, gürültü, uyanma/kaçırma sayaçları.
"""

import collections
import json
import logging
import os
import queue
import threading
import time

import numpy as np

from .turkce import sade
from .yollar import MODELLER, VOSK_KLASORU, ascii_yol

log = logging.getLogger("arya.dinleme")

ORNEK = 16000
BLOK = 1600  # 100 ms
ON_TAMPON = 70  # 7 sn (kesin sonuç cümle sonunda gelebilir; uzun tek nefes komutların başı kesilmesin)

DIKTE_IPUCU = "Merhaba, toplantı notlarını aşağıda paylaşıyorum. Teşekkürler, iyi çalışmalar."
IPUCU = ("Hey Arya, yarın saat 10'da toplantıyı hatırlat. Arya, ürün föyünü bul. Günaydın Arya. Hava nasıl? "
         "Excel'i aç. ürün kataloğunu aç. 5 dakikalık zamanlayıcı kur.")

# Whisper'ın sessizlikte uydurduğu bilinen cümleler
HALUSINASYON = ("altyazi", "izlediginiz icin", "abone olmay", "abone olun", "begenmeyi unutma",
                "bir sonraki videoda", "videoyu begen", "kanalima abone")
ACILIS = {"hey", "hay", "ey", "hei", "he", "hi", "heey", "hey,"}
SELAMLAR = {"gunaydin", "merhaba", "selam", "tunaydin", "iyi aksamlar", "iyi geceler", "iyi gunler"}
HASSASIYET = ("dusuk", "normal", "yuksek")
HAL_EKLERI = {"", "yi", "ya", "yla", "nin", "cim", "cigim", "cik", "yicim"}
# Dilbilgisi kısıtlı uyandırma tanıyıcısı için "yem" sözcükleri: uyandırma olmayan konuşma bunlara eşlenir.
# (Yalnız "arya" + "[unk]" ile hemen her konuşma "arya" sanılıyordu.) Sentetik denemede: temiz 24/24 yakalama,
# 15 dB gürültüde 24/24; yanlış uyanmalar yalnızca içinde "arya" geçen sözcüklerde (Karya, Aryan, Haryana).
# Model sözlüğünde olmayan sözcükleri Vosk kendisi yok sayar ("arya" sözlükte; aria/ariya/arye/harya değil).
YEM_SOZCUKLER = ["araya", "arada", "harita", "haritaya", "ayran", "arı", "arıya", "arıyla", "bahar", "daha", "hayır",
                 "haydi", "ara", "orada", "yarın", "aya", "ayar", "arka", "harika", "aile", "ayna", "arpa", "karya",
                 "hayat", "aryan", "yarı", "aradı", "arayan", "ayla", "arda", "hey", "ey", "hay"]


def uyandirma_dilbilgisi(varyantlar=()):
    return ["hey arya", "arya"] + sorted(set(varyantlar) - {"arya"}) + YEM_SOZCUKLER + ["[unk]"]


def halusinasyon_mu(metin):
    s = sade(metin)
    return any(h in s for h in HALUSINASYON)


def _mesafe(a, b):
    """Levenshtein uzaklığı (kısa sözcükler için)."""
    if a == b:
        return 0
    onceki = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        simdi = [i]
        for j, cb in enumerate(b, 1):
            simdi.append(min(onceki[j] + 1, simdi[j - 1] + 1, onceki[j - 1] + (ca != cb)))
        onceki = simdi
    return onceki[-1]


# ---------------------------------------------------------------- Mikrofon seçimi
def mikrofon_listesi():
    """Giriş aygıtları: [{indeks, ad, api, varsayilan, bluetooth, kanal, hiz}]"""
    import sounddevice as sd
    apiler = [h["name"] for h in sd.query_hostapis()]
    try:
        varsayilan = sd.default.device[0]
    except Exception:
        varsayilan = None
    sonuc = []
    for i, c in enumerate(sd.query_devices()):
        if c.get("max_input_channels", 0) <= 0:
            continue
        ad = str(c["name"])
        sonuc.append({"indeks": i, "ad": ad, "api": apiler[c["hostapi"]] if c["hostapi"] < len(apiler) else "?",
                      "varsayilan": i == varsayilan, "kanal": c["max_input_channels"],
                      "hiz": int(c.get("default_samplerate") or 0),
                      "bluetooth": any(k in ad.lower() for k in ("hands-free", "bthhfenum", "bluetooth", "headset"))})
    return sonuc


def mikrofon_coz(secim, liste=None):
    """Kayıtlı seçimi aygıt numarasına çevirir. secim: None | int (eski) | 'ad' | {'ad','api'}.
    Döner: (indeks|None, kimlik|None, uyarı|None). Bulunamazsa Windows'un varsayılan mikrofonu kullanılır."""
    if secim in (None, "", {}):
        return None, None, None
    try:
        liste = liste if liste is not None else mikrofon_listesi()
    except Exception as e:
        return None, None, f"Mikrofon listesi alınamadı ({type(e).__name__}); varsayılan mikrofon kullanılıyor."
    if isinstance(secim, int):  # eski biçim: yalnız sıra numarası (değişebilir)
        c = next((x for x in liste if x["indeks"] == secim), None)
        if c:
            return c["indeks"], {"ad": c["ad"], "api": c["api"]}, None
        return None, None, "Kayıtlı mikrofon numarası artık yok; varsayılan mikrofon kullanılıyor."
    ad = secim.get("ad") if isinstance(secim, dict) else str(secim)
    api = secim.get("api") if isinstance(secim, dict) else None
    adaylar = [x for x in liste if x["ad"] == ad] or [x for x in liste if ad and ad.lower() in x["ad"].lower()]
    if api:
        adaylar = [x for x in adaylar if x["api"] == api] or adaylar
    if not adaylar:
        return None, None, f"Seçili mikrofon ({ad}) şu an bağlı değil; varsayılan mikrofon kullanılıyor."
    # Aynı ad birden çok sürücüde: MME (16 kHz'e kendisi çevirir) tercih edilir
    c = sorted(adaylar, key=lambda x: (x["api"] != "MME", x["indeks"]))[0]
    return c["indeks"], {"ad": c["ad"], "api": c["api"]}, None


# ARYA 5.1: "Arya" → "Efendim {hitap}" → komut. Komut ayrı kaydedildiği için ipucunda uyandırma sözcüğü YOK
# (Whisper sessizlikte ipucundaki cümleleri uydurabiliyor; "Arya" yazdırmasın).
# ARYA 5.2: özel ad içermez ("Tarkan'ın …" ipucu, "aldığın notu" cümlesini "Tarkan'ın otu" diye yazdırmıştı)
IPUCU_KOMUT = ("Şarkıyı aç. Müziği durdur. Not al. Aldığın notu söyle. Word sayfası aç. Excel'i aç. "
               "Masaüstündeki klasörü aç. Tarayıcıyı kapat. Videoyu kapat. Bir saat sonra hatırlat. "
               "Yarın saat 10'da toplantıyı hatırlat. Sabah 7'ye alarm kur. Bugün günlerden ne? "
               "9 Mayıs 2027 hangi güne denk geliyor? Hava nasıl? Bu ayın özel günlerini söyle. Pencereyi küçült. "
               "Yılbaşına kaç gün kaldı?")
# ARYA 5.3: "Neler yapabilirsin?" ipucundan çıkarıldı: Whisper "Bu ayın özel günleri neler?"in sonuna onu ekliyordu
# ARYA 5.2: "Efendim {hitap}" sesinin yankısı komut kaydına girerse metnin başından atılır
EFENDIM_SOZ = ("efendim", "efendi", "efendin", "yes")  # COMMUNITY: hitap (ayar "hitap") de buraya eklenmeli


class OnTampon(list):
    """Uyandırma anındaki ses blokları (+ tek nefeste komut mu, selamla mı, tek başına 'Arya' çağrısı mı)."""
    sonrasi_var = False
    selam = False
    yalniz_cagri = False  # ARYA 5.1: önünde ve arkasında sessizlik olan kısa "Arya" / "Hey Arya" → "Efendim"
    guclu = True          # ARYA 5.3: serbest tanıyıcı da "Arya" duydu mu (yalnız dilbilgisi tanıyıcısı = zayıf çağrı)


class Dinleyici:
    def __init__(self, ayar, konusmaci):
        self.ayar = ayar
        self.konusmaci = konusmaci
        self.q = queue.Queue(maxsize=600)
        self.elle_uyandir = threading.Event()
        self.gorev = queue.Queue()
        self.kapan = threading.Event()
        self.uyandirma_acik = True
        self.gurultu = 150.0
        self._akis = None
        self._rec = None          # serbest tanıyıcı
        self._rec_g = None        # dilbilgisi kısıtlı tanıyıcı (yalnız uyandırma sözcükleri)
        self._whisper = None
        self.whisper_hazir = threading.Event()
        self.whisper_hata = None
        self.cihaz = None         # {"ad","api"} ya da None (varsayılan)
        # 6.2: "mikrofonu kapat" dendiğinde ARYA dinlemeyi KENDİSİ bırakır (Windows'ta mikrofonu sessize almak her
        # aygıtta işe yaramıyordu: 30.11 23:31'de sessize alındı denmesine rağmen "Arya" yine duyuldu)
        self.sessiz_mi = lambda: False
        self.cihaz_uyari = None
        self.seviyeler = collections.deque(maxlen=50)  # son 5 sn blok seviyeleri (sayı; ses değil)
        self._bosta_seviye = collections.deque(maxlen=300)  # son 30 sn boşta (uyandırma beklerken) seviyeleri
        self.gurultu_ust = 0.0  # boşta seviyelerin %80'lik dilimi (klavye, TV gibi ara sesler dahil)
        self.son_blok = 0.0
        self._sustu = 0.0         # ARYA'nın konuşmasının bittiği an (kendi sesini duymamak için)
        self._cagri_seviye = None  # ARYA 5.2: son "Arya" deyişinin ses seviyesi (sayı; ses değil)
        self._cagri_zaman = 0.0
        self.oynatma_sesi = []     # "Efendim" çalınırken gelen bloklar (yalnız bellekte, bir sonraki komuta dek)
        self.son_komut_esigi = None
        self.istatistik = {"uyanma": 0, "dogrulanan": 0, "supheli": 0, "yakin_kacirma": 0, "komut_bos": 0,
                           "son_olay": None, "son_olay_zaman": None, "dilbilgisi": False}
        # Yanlış uyanma sayacı: 5 dk'da 3 şüpheli uyanma (TV/müzik/sohbet) yoğunluk sayılır (5.4: algılama değişmez).
        # Gerçek, doğrulanmış bir komut gelince fren hemen kalkar. Kullanıcı 'yüksek' seçtiyse dokunulmaz.
        self._supheli_zamanlar = collections.deque(maxlen=10)
        self._fren_bitis = 0.0
        self.dil = "en" if (ayar.get("dil") or "en") == "en" else "tr"   # konuşma tanıma dili (Whisper)
        self.varyantlari_guncelle((ayar.get("uyandirma_kelimeleri_en") if self.dil == "en" else None)
                                  or ayar.get("uyandirma_kelimeleri") or ["arya"])

    def varyantlari_guncelle(self, kelimeler):
        self.varyantlar = sorted({sade(v).replace(" ", "") for v in kelimeler if v and sade(v)} | {"arya"})

    # ---- Başlatma ----
    def baslat(self, whisper=True):
        import sounddevice as sd
        import vosk

        vosk.SetLogLevel(-1)
        if not VOSK_KLASORU.exists():
            raise FileNotFoundError("Wake-word (Vosk) model missing — run KURULUM.bat again. / Vosk modeli yok, KURULUM.bat dosyasını yeniden çalıştır.")
        model = vosk.Model(ascii_yol(VOSK_KLASORU))
        self._rec = vosk.KaldiRecognizer(model, ORNEK)
        try:  # model sözlüğünde olmayan sözcükleri Vosk yok sayar; "[unk]" ve yem sözcükler diğer konuşmayı yakalar
            self._rec_g = vosk.KaldiRecognizer(model, ORNEK, json.dumps(uyandirma_dilbilgisi(self.varyantlar),
                                                                         ensure_ascii=False))
            self._rec_g.SetWords(True)
            self.istatistik["dilbilgisi"] = True
        except Exception as e:
            self._rec_g = None
            log.warning("Uyandırma dilbilgisi kurulamadı (%s); yalnız serbest tanıma", type(e).__name__)
        indeks, self.cihaz, self.cihaz_uyari = mikrofon_coz(self.ayar.get("mikrofon"))
        if self.cihaz_uyari:
            log.warning("Mikrofon: %s", self.cihaz_uyari)
        if isinstance(self.ayar.get("mikrofon"), int) and self.cihaz:
            self.ayar["mikrofon"] = dict(self.cihaz)  # eski sıra numarası → kalıcı ad + sürücü
            try:
                from .yollar import ayarlari_kaydet
                ayarlari_kaydet(self.ayar)
            except Exception:
                pass
        self._akis_ac(indeks)
        log.info("Mikrofon açıldı: %s", (self.cihaz or {}).get("api") or "varsayılan aygıt")
        if whisper:
            threading.Thread(target=self._whisper_yukle, daemon=True, name="whisper").start()
        threading.Thread(target=self._bekci, daemon=True, name="mikrofon-bekci").start()

    def _akis_ac(self, indeks=None):
        import sounddevice as sd
        self._akis = sd.InputStream(samplerate=ORNEK, channels=1, dtype="int16", blocksize=BLOK,
                                    device=indeks, callback=self._geri)
        self._akis.start()
        self.son_blok = time.time()

    def _bekci(self):
        """6.2 kararlılık: mikrofon aygıtı çıkarılıp takılınca, bilgisayar uykudan dönünce ya da ses sürücüsü takılınca ses
        akışı sessizce durabiliyordu (ARYA sağır kalıyordu; yalnız yeniden başlatma düzeltiyordu). 5 sn ses bloğu gelmezse
        akış kapatılıp yeniden açılır; aygıt yoksa 5 sn'de bir yeniden denenir. Mikrofonun ARYA'da kapalı olması akışı
        etkilemez (kapalıyken gelen ses zaten dinlenmez)."""
        bekleme = 5.0
        while not self.kapan.wait(2.0):
            try:
                akis = self._akis
                canli = akis is not None and getattr(akis, "active", True) and time.time() - self.son_blok < bekleme
            except Exception:
                canli = False
            if canli:
                continue
            log.warning("Mikrofon akışı durdu (%.0f sn ses yok); yeniden açılıyor", time.time() - self.son_blok)
            self.istatistik["akis_yenileme"] = self.istatistik.get("akis_yenileme", 0) + 1
            try:
                if self._akis:
                    try:
                        self._akis.abort()
                    except Exception:
                        pass
                    try:
                        self._akis.close()
                    except Exception:
                        pass
                indeks, self.cihaz, self.cihaz_uyari = mikrofon_coz(self.ayar.get("mikrofon"))
                try:
                    self._akis_ac(indeks)
                except Exception:
                    # aygıt listesi eski kalmış olabilir (çıkarılıp takılan USB mikrofon): ses çalınmıyorsa PortAudio
                    # yenilenir (çalarken yenilemek konuşmayı keserdi)
                    import sounddevice as sd
                    if self.konusmaci.mesgul():
                        raise
                    sd._terminate()
                    sd._initialize()
                    indeks, self.cihaz, self.cihaz_uyari = mikrofon_coz(self.ayar.get("mikrofon"))
                    self._akis_ac(indeks)
                log.info("Mikrofon yeniden açıldı: %s", (self.cihaz or {}).get("api") or "varsayılan aygıt")
                bekleme = 5.0
            except Exception as e:
                log.warning("Mikrofon açılamadı (%s); 5 sn sonra yeniden denenecek", type(e).__name__)
                self.son_blok = time.time()  # yeniden deneme aralığı
                bekleme = 5.0

    def durdur(self):
        self.kapan.set()
        try:
            if self._akis:
                self._akis.stop()
                self._akis.close()
        except Exception:
            pass

    def _geri(self, indata, frames, t, status):
        b = bytes(indata)
        self.son_blok = time.time()
        try:
            a = np.frombuffer(b, dtype=np.int16).astype(np.float32)
            self.seviyeler.append(float(np.sqrt(np.mean(a * a))) if a.size else 0.0)
        except Exception:
            pass
        try:
            self.q.put_nowait(b)
        except queue.Full:
            pass

    def _whisper_yukle(self):
        try:
            from faster_whisper import WhisperModel

            ad = self.ayar.get("whisper_modeli") or "small"
            yerel = MODELLER / f"whisper-{ad}"
            kaynak = ascii_yol(yerel) if (yerel / "model.bin").exists() else ad
            if kaynak != ad:  # model bilgisayarda: Hugging Face'e hiçbir istek gitmesin
                os.environ["HF_HUB_OFFLINE"] = "1"
            hf = MODELLER / "hf"
            hf.mkdir(parents=True, exist_ok=True)
            self._whisper = WhisperModel(kaynak, device="cpu", compute_type="int8",
                                         cpu_threads=whisper_cekirdek(self.ayar),
                                         download_root=ascii_yol(hf))
            # Isınma: ilk tanıma yavaş olmasın
            list(self._whisper.transcribe(np.zeros(ORNEK, dtype=np.float32), language=self.dil)[0])
            log.info("Whisper hazır (%s, %d çekirdek)", ad, whisper_cekirdek(self.ayar))
        except Exception as e:
            log.exception("Whisper yüklenemedi")
            self.whisper_hata = e
        finally:
            self.whisper_hazir.set()

    # ---- Yardımcılar ----
    def bosalt(self, topla=False):
        alinan = []
        while True:
            try:
                b = self.q.get_nowait()
            except queue.Empty:
                return alinan
            if topla:
                alinan.append(b)

    @staticmethod
    def rms(blok):
        a = np.frombuffer(blok, dtype=np.int16).astype(np.float32)
        return float(np.sqrt(np.mean(a * a))) if a.size else 0.0

    def esik(self):
        """Konuşma/sessizlik eşiği. Kalibrasyonla ölçülen eşik alt sınırdır; ortam gürültüsü artarsa eşik de
        yükselir (yoksa televizyon açıkken komut hiç bitmiyor, 10 saniye bekleniyordu)."""
        olculen = self.ayar.get("ses_esigi")
        # Windows ölçümü (23.11): oda ortanca 106, üst %10 320 iken sabit eşik 150 gürültü tepelerini "konuşma"
        # sayıyor, komut 6-9 sn sürüyordu. Eşik artık ara seslerin üstünde tutulur.
        uyumlu = min(max(self.gurultu * 2.4, self.gurultu_ust * 1.5, 120.0), 1500.0)
        return max(float(olculen), uyumlu) if olculen else min(max(self.gurultu * 2.8, 220.0), 1100.0)

    def secili_hassasiyet(self):
        h = self.ayar.get("uyandirma_hassasiyeti") or "normal"
        return h if h in HASSASIYET else "normal"

    def hassasiyet(self):
        """Etkin hassasiyet: seçili ayar. ARYA 5.4: yanlış uyanma freni artık algılamayı 'düşük'e indirmiyor —
        28.11 17:05–17:17 arası fren yüzünden kullanıcının gerçek "Arya"ları hiç algılanmadı. Sahte uyanmaya karşı
        koruma artık uyandıktan SONRA yapılıyor (zayıf çağrıda yalnız açık komut; belirsizde Whisper doğrulaması).
        Fren sayacı istatistik ve panel için tutulur."""
        return self.secili_hassasiyet()

    def fren_sn(self):
        return max(0, int(self._fren_bitis - time.time()))

    def uyandi_mi(self, metin):
        """Serbest tanıma metninde uyandırma sözcüğü var mı (eski kural, korunuyor)."""
        t = sade(metin).split()
        for i, k in enumerate(t):
            adaylar = [k]
            if i + 1 < len(t):
                adaylar.append(k + t[i + 1])
            for a in adaylar:
                for v in self.varyantlar:
                    if a == v or (a.startswith(v) and len(a) - len(v) <= 2):
                        return True
        return False

    def _tam_eslesme(self, metin):
        return any(k in self.varyantlar for k in sade(metin).split())

    def _yakin_mi(self, metin):
        """Uyandırmaya çok benzeyen ama tetiklemeyen sözcük (kaçırılmış olabilecek uyandırma; yalnız sayılır)."""
        for k in sade(metin).split():
            if 3 <= len(k) <= 7 and any(_mesafe(k, v) == 1 for v in self.varyantlar):
                return True
        return False

    def _gram_uyandi(self, metin):
        return any(k != "hey" and k in set(self.varyantlar) | {"arya", "aria", "harya"} for k in sade(metin).split())

    @staticmethod
    def _sonrasi_var(metin, varyantlar):
        t = sade(metin).split()
        for i, k in enumerate(t):
            if k in varyantlar or any(k.startswith(v) for v in varyantlar):
                return any(x not in ACILIS for x in t[i + 1:])
        return False

    def _olay(self, ad):
        self.istatistik[ad] = self.istatistik.get(ad, 0) + 1
        self.istatistik["son_olay"] = ad
        self.istatistik["son_olay_zaman"] = time.strftime("%H:%M:%S")
        simdi_ = time.time()
        if ad == "supheli":
            self._supheli_zamanlar.append(simdi_)
            son5 = [t for t in self._supheli_zamanlar if simdi_ - t <= 300]
            if len(son5) >= 3 and self.secili_hassasiyet() == "normal":
                if self.fren_sn() == 0:
                    log.info("Sahte uyanma yoğun: 5 dk'da %d şüpheli uyanma (5.4: algılama değişmez)", len(son5))
                    self.istatistik["fren"] = self.istatistik.get("fren", 0) + 1
                self._fren_bitis = simdi_ + 600
        elif ad == "dogrulanan" and self._fren_bitis:
            if self.fren_sn() > 0:
                log.info("Yanlış uyanma freni kalktı (doğrulanmış komut)")
            self._fren_bitis = 0.0
            self._supheli_zamanlar.clear()

    def on_tampon_kirp(self, bloklar):
        """Ön tamponu, uyandırmayı içeren son konuşma parçasına kırpar (öncesindeki ≥0,4 sn sessizlikten sonrası).
        En az 1,2 sn tutulur; tek nefeste 'Günaydın Arya' gibi bitişik ifadeler bölünmez."""
        if not bloklar:
            return []
        esik = self.esik() * 0.8
        sev = [self.rms(b) for b in bloklar]
        sessiz, bas = 0, 0
        for i in range(len(sev) - 1, -1, -1):
            if sev[i] < esik:
                sessiz += 1
                if sessiz >= 4 and len(sev) - i >= 12:
                    bas = i + sessiz - 2  # 0,2 sn pay bırak
                    break
            else:
                sessiz = 0
        return list(bloklar[max(0, bas):])

    # ---- 1) Uyandırma kelimesini bekle ----
    def uyandirma_bekle(self):
        """('ses', OnTampon) | ('elle', []) | ('gorev', None) | ('kapan', None)"""
        halka = collections.deque(maxlen=ON_TAMPON)
        susuyordu = False
        onceki_g = ""
        while not self.kapan.is_set():
            if self.elle_uyandir.is_set():
                self.elle_uyandir.clear()
                self.bosalt()
                self._sifirla()
                return "elle", []
            if not self.gorev.empty():
                return "gorev", None
            try:
                blok = self.q.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                kapali = self.sessiz_mi()
            except Exception:
                kapali = False
            if kapali:  # mikrofon ARYA'da kapalı: ses dinlenmez, uyandırma aranmaz (tıklama ve kısayol çalışır)
                halka.clear()
                continue
            if self.konusmaci.mesgul():
                susuyordu = True
                continue
            if susuyordu:
                self._sifirla()
                halka.clear()
                susuyordu = False
                self._sustu = time.time()
            halka.append(blok)
            r = self.rms(blok)
            if r < self.gurultu * 3:
                self.gurultu = 0.97 * self.gurultu + 0.03 * max(r, 20.0)
            self._bosta_seviye.append(r)
            if len(self._bosta_seviye) >= 50 and len(self._bosta_seviye) % 20 == 0:
                sirali = sorted(self._bosta_seviye)
                self.gurultu_ust = sirali[int(len(sirali) * 0.8)]
            if not self.uyandirma_acik:
                continue
            if time.time() - self._sustu < 0.7:  # kendi sesinin yankısı/kuyruğu
                self._rec.AcceptWaveform(blok)
                if self._rec_g:
                    self._rec_g.AcceptWaveform(blok)
                continue
            # Serbest tanıyıcı
            if self._rec.AcceptWaveform(blok):
                metin, son = json.loads(self._rec.Result()).get("text", ""), True
            else:
                metin, son = json.loads(self._rec.PartialResult()).get("partial", ""), False
            # Dilbilgisi kısıtlı tanıyıcı
            metin_g, son_g, guven = "", False, 0.0
            if self._rec_g:
                if self._rec_g.AcceptWaveform(blok):
                    r_g = json.loads(self._rec_g.Result())
                    metin_g, son_g = r_g.get("text", ""), True
                    guven = max([w.get("conf", 0) for w in r_g.get("result", []) if w.get("word") == "arya"] or [0])
                else:
                    metin_g = json.loads(self._rec_g.PartialResult()).get("partial", "")
            h = self.hassasiyet()
            serbest = bool(metin) and (self._tam_eslesme(metin) if h == "dusuk" else self.uyandi_mi(metin))
            gram = bool(metin_g) and self._gram_uyandi(metin_g)
            if h == "normal":  # iki ardışık kısmi sonuçta da sürmeli (anlık titreşim değil) ya da kesin sonuç
                gram = gram and (son_g or self._gram_uyandi(onceki_g))
            elif h == "dusuk":  # TV açıkken: yalnız kesin sonuç ve yüksek güven
                gram = gram and son_g and guven >= 0.7
            onceki_g = "" if son_g else metin_g
            yakin = h == "yuksek" and bool(metin) and self._yakin_mi(metin)
            if serbest or gram or yakin:
                self._olay("uyanma")
                self.cagri_seviyesi_olc(list(halka))
                tur, ek = self.cagri_turu(list(halka))
                halka.extend(ek)
                log.info("Uyandırma algılandı (%s; %s)", "+".join(
                    x for x, v in (("serbest", serbest), ("dilbilgisi", gram), ("yakın", yakin)) if v),
                    {"yalniz": "tek başına çağrı", "devam": "arkasından konuşma", "belirsiz": "belirsiz"}[tur])
                tampon = OnTampon(self.on_tampon_kirp(list(halka)))
                tampon.yalniz_cagri = tur == "yalniz"
                tampon.guclu = bool(serbest)
                tampon.sonrasi_var = (not tampon.yalniz_cagri) and (
                    tur == "devam" or self._sonrasi_var(metin, self.varyantlar)
                    or self._sonrasi_var(metin_g.replace("[unk]", "x"), ["arya"]))
                tampon.selam = any(sel in sade(metin) for sel in SELAMLAR)
                self._sifirla()
                return "ses", tampon
            if son and metin and self._yakin_mi(metin):
                self._olay("yakin_kacirma")  # içerik yazılmaz; yalnız sayı
        return "kapan", None

    def cagri_turu(self, onceki, azami=2.2, kaynak=None):
        """Tetiklenen uyandırmanın türü (yalnız ses seviyesine bakar; içerik tutulmaz):
        'yalniz'   — önünde ≥0,3 sn sessizlik, kendisi ≤1,7 sn, arkasından ≥0,8 sn sessizlik: "Arya." diye seslenildi
                     (ARYA 5.2: 0,6 → 0,8 sn; "Arya … komut" arasında kısa duraklayan kişi "Efendim"in üstüne konuşuyordu)
        'devam'    — arkasından konuşma sürüyor: tek nefeste komut ("Arya, müziği aç") ya da akan konuşma (TV)
        'belirsiz' — ikisi de değil (gürültülü ortam): eski yol, Whisper doğrular.
        Döner: (tür, tetikten sonra okunan bloklar). Okunan bloklar ön tampona eklenir, kaybolmaz."""
        esik = self.esik()
        sev = [self.rms(b) for b in onceki]
        sessiz_son = 0
        for v in reversed(sev):
            if v < esik:
                sessiz_son += 1
            else:
                break
        # Tetiklemeden önceki konuşma parçası: sondaki sessizlikten geriye, ≥3 sessiz blok bulunana dek
        i = len(sev) - sessiz_son - 1
        konusma_once, sessiz_ara, once_sessizlik = 0, 0, False
        while i >= 0:
            if sev[i] < esik:
                sessiz_ara += 1
                if sessiz_ara >= 3:
                    once_sessizlik = True
                    break
            else:
                konusma_once += 1 + sessiz_ara
                sessiz_ara = 0
            i -= 1
        if i < 0 and konusma_once < len(sev) - sessiz_son:
            once_sessizlik = True  # tamponun başı: önünde ses yoktu
        ek, sessiz, sonra = [], sessiz_son, 0
        kuyruk = kaynak if kaynak is not None else self.q
        while sessiz < 8 and len(ek) < azami * 10 and not self.kapan.is_set():
            try:
                blok = kuyruk.get(timeout=0.5)
            except queue.Empty:
                break
            ek.append(blok)
            if self.rms(blok) >= esik:
                sonra += 1
                sessiz = 0
                if sonra >= 8:  # ≥0,8 sn daha konuşma: tek nefeste komut ya da akan konuşma
                    break
            else:
                sessiz += 1
        toplam = konusma_once + sonra
        if once_sessizlik and sessiz >= 8 and 2 <= toplam <= 17:
            return "yalniz", ek
        if sonra >= 3:
            return "devam", ek
        return "belirsiz", ek

    def cagri_seviyesi_olc(self, bloklar):
        """'Arya' deyişinin ses seviyesi: tetiklemeden önceki 2 sn'nin en yüksek ikinci bloğu (tek çıtırtı sayılmaz).
        Komut eşiği buna göre ayarlanır: ortam gürültüsü (müzik, film) eşiği şişirse de kullanıcının sesi duyulur."""
        sev = sorted(self.rms(b) for b in bloklar[-20:])
        if len(sev) >= 3 and sev[-2] > max(self.gurultu * 1.5, 80.0):
            self._cagri_seviye, self._cagri_zaman = sev[-2], time.time()

    def komut_esigi(self, ortam=None):
        """Komut kaydı için konuşma eşiği (ARYA 5.2). Canlı denemede (28.11) müzik/film açıkken genel eşik kullanıcının
        sesinin üstüne çıkmış, 'Efendim'den sonraki komutlar 6 sn boyunca hiç algılanmamıştı.
        ortam: dinleme başındaki en sessiz blok (o anki gerçek arka plan; ses kısılmış olabilir)."""
        genel = self.esik()
        taban = max((ortam if ortam is not None else self.gurultu) * 2.2, 110.0)
        cs = self._cagri_seviye if (self._cagri_seviye and time.time() - self._cagri_zaman < 900) else None
        if cs:
            # Kullanıcının kendi sesinin ~%35'i: komut "Arya" kadar yüksek sesle söylenmese de yakalanır
            e = min(genel, max(taban, cs * 0.35))
            e = min(e, max(cs * 0.6, 130.0))
        else:
            e = min(genel, max(taban, 160.0))
        return float(e)

    def konusma_bitti(self, metin=None):
        """ARYA konuşmasını bitirdi (arya.py konus()). Konuşma sırasında gelen ses ATILMAZ, son 3 sn bellekte kenara
        alınır: ardından komut dinlenirse kullanıcının ARYA'nın üstüne başladığı söz kurtarılır. Diske yazılmaz;
        bir sonraki konuşmada ya da kullanılınca silinir. (Eskiden burada kuyruk tamamen boşaltılıyordu.)"""
        self.oynatma_sesi = self.bosalt(topla=True)[-30:]
        self._oynatma_zaman = time.time()
        self.son_cumle = metin or ""

    def komut_dinle(self, bekleme=6.0, sessizlik=0.9, azami=12.0):
        """'Efendim' dedikten sonra yalnız komutu kaydeder (ön tampon yok, uyandırma sözcüğü yok).
        ARYA 5.2: 'Efendim' çalınırken gelen ses atılmaz, kenara alınır; kullanıcı 'Efendim'in üstüne konuşmaya
        başladıysa komutun başı buradan eklenir (Whisper metninin başındaki 'Efendim {hitap}' sonra atılır)."""
        taze = time.time() - getattr(self, "_oynatma_zaman", 0.0) < 2.0
        self.oynatma_sesi = ((self.oynatma_sesi if taze else []) + self.bosalt(topla=True))[-30:]
        self._oynatma_zaman = 0.0
        ses, konustu = self.komut_kaydet([], bekleme=bekleme, sessizlik=sessizlik, azami=azami, uyarlamali=True)
        self.on_ek_eklendi = False
        if konustu and getattr(self, "_bas_konusma", False) and self.oynatma_sesi:
            on = np.frombuffer(b"".join(self.oynatma_sesi[-12:]), dtype=np.int16)
            ses = np.concatenate([on, ses])
            self.on_ek_eklendi = True
        return ses, konustu

    def kurtarma_sesi(self, ses):
        """Komut algılanmadıysa son çare: 'Efendim' sırasındaki ses + sonrası, ancak içinde ortamdan belirgin
        biçimde yüksek bir bölüm varsa (aksi hâlde None: hiç konuşulmamış, Whisper boşuna çalışmasın)."""
        on = np.frombuffer(b"".join(self.oynatma_sesi), dtype=np.int16) if self.oynatma_sesi else np.zeros(0, np.int16)
        tum = np.concatenate([on, ses]) if ses is not None and ses.size else on
        if tum.size < ORNEK * 0.5:
            return None
        sev = [self.rms(tum[i:i + BLOK].tobytes()) for i in range(0, tum.size - BLOK + 1, BLOK)]
        if not sev:
            return None
        sirali = sorted(sev)
        taban = max(sirali[len(sirali) // 5], 20.0)  # en sessiz %20
        yuksek = sum(1 for v in sev if v > max(taban * 2.2, 120.0))
        return tum if yuksek >= 4 else None

    @staticmethod
    def efendim_ayikla(metin, son_cumle=None):
        """Kayda giren ARYA yankısını metnin başından atar: 'Efendim {hitap}' ya da ARYA'nın az önce sorduğu cümlenin
        son sözcükleri ('Ne zaman hatırlatayım?' → '…hatırlatayım. Bir saat sonra')."""
        yanki = [sade(w).strip(".,!?;:'’\"") for w in (son_cumle or "").split()][-4:]
        yanki = [w for w in yanki if len(w) >= 4]
        k = (metin or "").split()
        i = 0
        while i < len(k) and i < 4:
            s = sade(k[i]).strip(".,!?;:'’\"")
            if s and (s in EFENDIM_SOZ or (len(s) >= 5 and any(_mesafe(s, e) <= 1 for e in ("efendim",)))
                      or (len(s) >= 4 and any(_mesafe(s, w) <= max(1, len(w) // 5) for w in yanki))):
                i += 1
                continue
            break
        return " ".join(k[i:]).strip(" ,.;:!?") if i else (metin or "").strip()

    def _sifirla(self):
        self._rec.Reset()
        if self._rec_g:
            self._rec_g.Reset()

    # ---- 2) Komutu kaydet ----
    def komut_kaydet(self, onceki, bekleme=4.5, sessizlik=0.8, azami=12.0, uyarlamali=False):
        """uyarlamali=True (ARYA 5.2): eşik dinlemenin ilk 0,3 sn'sindeki gerçek ortama ve kullanıcının 'Arya'
        deyişindeki ses düzeyine göre belirlenir. Konuşmanın bitişi ayrıca konuşmanın kendi tepe düzeyine göre
        de anlaşılır (müzik/film arkadayken komut 12 sn'ye uzamasın)."""
        kareler = list(onceki)
        if getattr(onceki, "selam", False):  # "Günaydın Arya": ayrıca komut beklemek için uzun durma
            bekleme = min(bekleme, 1.3)
        esik = self.komut_esigi() if not uyarlamali else None
        ilk = []
        # Uyandırma anında konuşma sürüyorsa (tek nefeste komut) sessizlik sayacı hemen başlar
        sonda = [self.rms(b) for b in kareler[-3:]]
        konustu = bool(getattr(onceki, "sonrasi_var", False)) and any(s > (esik or self.komut_esigi()) for s in sonda)
        sessiz, gecen, guclu, tepe = 0.0, 0.0, 0, 0.0
        son3 = collections.deque(maxlen=3)
        atla = 0.25 if not uyarlamali else 0.0  # bip sesi sırasında ses algılamayı yoksay
        self._bas_konusma = False
        while gecen < azami and not self.kapan.is_set():
            try:
                blok = self.q.get(timeout=0.5)
            except queue.Empty:
                gecen += 0.5
                continue
            dt = len(blok) / 2 / ORNEK
            gecen += dt
            kareler.append(blok)
            r = self.rms(blok)
            if esik is None:
                ilk.append(r)
                if len(ilk) < 3:
                    continue
                cs = self._cagri_seviye if (self._cagri_seviye and time.time() - self._cagri_zaman < 900) else None
                # Dinleme başında kullanıcının kendi ses düzeyinde ses varsa konuşma 'Efendim'in üstünde başlamıştır:
                # o zaman ortam o bloklardan değil, boştaki ölçümden alınır (yoksa eşik konuşmanın üstüne çıkıyordu)
                baslamis = bool(cs) and min(ilk) > max(cs * 0.3, self.gurultu * 3.0, 150.0)
                esik = self.komut_esigi(ortam=self.gurultu if baslamis else min(ilk))
                self.son_komut_esigi = round(esik)
                if baslamis or all(v > esik for v in ilk):
                    self._bas_konusma = True
                    konustu, guclu = True, 2
                    tepe = max(tepe, sum(ilk) / 3)
                    continue
                r = ilk[-1]
            if gecen <= atla:
                continue
            son3.append(r)
            if len(son3) == 3:
                tepe = max(tepe, sum(son3) / 3)
            bitis = max(esik, tepe * 0.15) if konustu else esik
            if r > bitis:
                guclu += 1
                if guclu >= 2:  # tek bir çıtırtı konuşma sayılmaz
                    konustu = True
                sessiz = 0.0
            elif konustu:
                sessiz += dt
                if sessiz >= sessizlik:
                    break
            elif gecen >= bekleme:
                break
        if uyarlamali:
            log.info("Komut eşiği %s (çağrı sesi %s, genel eşik %d)", self.son_komut_esigi,
                     round(self._cagri_seviye) if self._cagri_seviye else "-", round(self.esik()))
        ses = np.frombuffer(b"".join(kareler), dtype=np.int16) if kareler else np.zeros(0, np.int16)
        return ses, konustu

    # ---- 3) Yazıya çevir ----
    def yaziya_cevir(self, ses, ipucu=None, vad=False):
        if not self.whisper_hazir.wait(timeout=90) or self._whisper is None:
            return ""
        if ses.size < ORNEK * 0.3:
            return ""
        a = ses.astype(np.float32) / 32768.0
        tepe = float(np.abs(a).max())
        if 0.005 < tepe < 0.5:
            a = a * (0.6 / tepe)
        parcalar, _ = self._whisper.transcribe(
            a, language=self.dil, beam_size=1, temperature=0.0, condition_on_previous_text=False,
            initial_prompt=ipucu or getattr(self, "ipucu_metni", None) or IPUCU, vad_filter=vad, without_timestamps=True)
        parcalar = list(parcalar)
        metin = " ".join(p.text.strip() for p in parcalar).strip()
        try:  # Komut Tanılama için yalnız sayılar (metin değil)
            self.son_tanima = {"guven": round(sum(p.avg_logprob for p in parcalar) / len(parcalar), 2) if parcalar else None,
                               "konusma_yok": round(max((p.no_speech_prob for p in parcalar), default=0), 2)}
        except Exception:
            self.son_tanima = None
        if halusinasyon_mu(metin):
            log.info("Whisper uydurması yoksayıldı (%d karakter)", len(metin))
            return ""
        return metin

    def uyandirma_sonrasi(self, metin):
        """Whisper metnini uyandırma sözcüğünden sonrasına kırpar. Döner: (komut, uyandirma_duyuldu).
        'Günaydın Arya' gibi selamlar korunur; ön tampona giren alakasız konuşma (TV) atılır."""
        kelimeler = (metin or "").split()
        s = [sade(k).strip(".,!?;:'’\"") for k in kelimeler]
        for i, k in enumerate(s):
            kk = k.replace("'", "")
            # Yalnız uyandırma biçimi ya da Türkçe hâl ekiyle ("Arya'cığım"). "Aryan", "Karya", "Haryana" sayılmaz.
            if kk in self.varyantlar or any(kk.startswith(v) and kk[len(v):] in HAL_EKLERI for v in self.varyantlar):
                sonra = " ".join(kelimeler[i + 1:]).strip(" ,.;:!")
                if sonra:
                    return sonra, True
                once = " ".join(s[max(0, i - 3):i])
                if any(sel in once for sel in SELAMLAR):
                    sel = next(sel for sel in SELAMLAR if sel in once)
                    return {"gunaydin": "Günaydın", "iyi aksamlar": "İyi akşamlar", "iyi geceler": "İyi geceler",
                            "merhaba": "Merhaba", "selam": "Selam", "tunaydin": "Tünaydın",
                            "iyi gunler": "İyi günler"}[sel], True
                return "", True
        return (metin or "").strip(), False

    # ---- Panel / kalibrasyon ----
    def seviye(self):
        s = list(self.seviyeler)[-5:]
        return round(sum(s) / len(s)) if s else 0

    def durum(self):
        return {"cihaz": self.cihaz or {"ad": "Windows varsayılan mikrofonu", "api": None},
                "uyari": self.cihaz_uyari, "calisiyor": bool(self._akis) and time.time() - self.son_blok < 2.0,
                "seviye": self.seviye(), "gurultu": round(self.gurultu), "gurultu_ust": round(self.gurultu_ust),
                "esik": round(self.esik()),
                "olculen_esik": self.ayar.get("ses_esigi"), "hassasiyet": self.secili_hassasiyet(),
                "etkin_hassasiyet": self.hassasiyet(), "fren_sn": self.fren_sn(),
                "whisper": "hazır" if self._whisper is not None else ("hata" if self.whisper_hata else "yükleniyor"),
                "istatistik": dict(self.istatistik)}

    def kalibre(self, sure=3.0, konusarak=False):
        """Canlı akıştan (kayıt yapmadan) seviye ölçer. konusarak=False: ortam gürültüsü;
        True: kullanıcı konuşurken konuşma seviyesi ve önerilen eşik. Ham ses saklanmaz."""
        self.seviyeler.clear()
        bitis = time.time() + sure
        while time.time() < bitis and not self.kapan.is_set():
            time.sleep(0.1)
        s = sorted(self.seviyeler)
        if not s:
            return {"tamam": False, "hata": "Mikrofondan ses gelmiyor. Mikrofon bağlı ve açık mı?"}
        p50, p90 = s[len(s) // 2], s[min(len(s) - 1, int(len(s) * 0.9))]
        if not konusarak:
            self.gurultu = max(20.0, p50)
            return {"tamam": True, "gurultu": round(p50), "gurultu_ust": round(p90), "esik": round(self.esik()),
                    "yorum": "Ortam sessiz." if p90 < 200 else ("Ortamda biraz ses var." if p90 < 600 else
                                                                 "Ortam gürültülü; uyandırma zorlaşabilir.")}
        gurultu = self.gurultu
        oneri = int(max(120, min(1500, (max(gurultu, 20.0) * max(p90, 1.0)) ** 0.5)))
        yorum = ("Sesin çok kısık geliyor; mikrofona yaklaş ya da Windows'ta mikrofon seviyesini artır."
                 if p90 < gurultu * 3 else "Sesin iyi duyuluyor.")
        return {"tamam": True, "konusma": round(p90), "gurultu": round(gurultu), "onerilen_esik": oneri,
                "yorum": yorum}


def whisper_cekirdek(ayar):
    """Whisper iş parçacığı: ayarda verilmişse o; yoksa çekirdek sayısının 2 eksiği (en az 4, en çok 6).
    Yerel yapay zekâ ve seslendirme için çekirdek bırakılır."""
    n = int(ayar.get("islemci_cekirdek") or 0)
    if n > 0:
        return n
    c = os.cpu_count() or 8
    # Windows ölçümü (i3-N300, 8 çekirdek): 4 çekirdek 4,66 sn, 6 çekirdek 3,60 sn → 6
    return max(4, min(6, c - 2))
