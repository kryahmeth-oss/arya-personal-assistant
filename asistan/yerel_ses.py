"""İnternetsiz Türkçe seslendirme.

ARYA 5 ses kimliği: KADIN SESİ (kullanıcının kesin ve kalıcı tercihi).
  * "otomatik" / "kadin" / "yazgi": yalnızca yazgı-tts kadın sesi (Apache-2.0), 127.0.0.1'de ayrı ortamda.
  * Kadın sesi kullanılamazsa erkek sesine (Piper) OTOMATİK GEÇİLMEZ: cevap yazılı gösterilir, kısa bir bip çalar.
  * Piper (erkek) yalnızca kullanıcı ayarlardan açıkça "piper" seçerse kullanılır.
Metin hiçbir zaman internete gönderilmez. Sabit diyalog cümlelerinin kadın sesi önbellekte tutulur (kişisel içerik yok).
"""

import io
import json
import logging
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

from .surec_grubu import bagla
from .yollar import KOK

log = logging.getLogger("arya.yerelses")
SES = KOK / "yz" / "ses"
PIPER_EXE = SES / "piper" / "piper.exe"
SESLER = SES / "sesler"
YAZGI_PY = SES / "yazgi_venv" / "Scripts" / "python.exe"
YAZGI_SUNUCU = SES / "yazgi_sunucu.py"
PENCERESIZ = 0x08000000 if os.name == "nt" else 0

BIRLER = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
ONLAR = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]


def sayi_oku(n):
    """0..999999 arası tam sayıyı Türkçe okur (piper sayıları kendisi okuyamaz)."""
    n = int(n)
    if n == 0:
        return "sıfır"
    parca = []
    binler, kalan = divmod(n, 1000)
    if binler:
        parca.append(("" if binler == 1 else sayi_oku(binler) + " ") + "bin")
    yuz, kalan = divmod(kalan, 100)
    if yuz:
        parca.append(("" if yuz == 1 else BIRLER[yuz] + " ") + "yüz")
    on, bir = divmod(kalan, 10)
    if on:
        parca.append(ONLAR[on])
    if bir:
        parca.append(BIRLER[bir])
    return " ".join(p.strip() for p in parca if p.strip())


BIRIM_OKUNUS = {"mm": "milimetre", "cm": "santimetre", "m²": "metrekare", "m2": "metrekare", "kg": "kilogram",
                "gr": "gram", "lt": "litre", "km": "kilometre", "°C": "derece"}


def konusma_metni(metin):
    """Yerel kadın sesine gitmeden önce: para ve büyük sayılar sözle ('100.000 TL' -> 'yüz bin lira'),
    birimler açık okunuşla ('5 mm' -> '5 milimetre'). Tarih ve saat yazgı'nın kendi okuyuşuna bırakılır."""
    m = metin or ""

    def para(x):
        sayi = int(x.group(1).replace(".", ""))
        kurus = x.group(2)
        oku = sayi_oku(sayi) if sayi < 1_000_000 else x.group(1)
        return f"{oku} lira" + (f" {sayi_oku(int(kurus))} kuruş" if kurus and int(kurus) else "")
    m = re.sub(r"\b(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{2}))?\s?(?:TL|₺|lira)\b", para, m)
    m = re.sub(r"\b(\d{1,3}(?:\.\d{3})+)\b(?![.:]\d)", lambda x: sayi_oku(int(x.group(1).replace(".", "")))
               if int(x.group(1).replace(".", "")) < 1_000_000 else x.group(1), m)
    for kisa, uzun in BIRIM_OKUNUS.items():
        m = re.sub(rf"(\d)\s?{re.escape(kisa)}(?=[\s.,;:!?)]|$)", rf"\1 {uzun}", m)
    m = re.sub(r"%\s?(\d+)", lambda x: "yüzde " + x.group(1), m)
    return m


def okunur_metin(metin):
    m = metin
    m = re.sub(r"\b(\d{1,2})[.:](\d{2})\b", lambda x: sayi_oku(x.group(1)) + (
        "" if x.group(2) == "00" else " " + sayi_oku(x.group(2))), m)
    m = re.sub(r"%\s?(\d+)", lambda x: "yüzde " + sayi_oku(x.group(1)), m)
    m = re.sub(r"\b\d{1,6}\b", lambda x: sayi_oku(x.group(0)), m)
    m = m.replace("•", "").replace("…", ".")
    return m


def _bos_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def cumlelere_bol(metin, ilk_azami=70, azami=220):
    """Seslendirme parçaları: ilk parça kısa tutulur (ilk ses çabuk gelsin), sonrakiler cümle gruplarıdır."""
    cumleler = [c.strip() for c in re.split(r"(?<=[.!?…])\s+|\n+", metin or "") if c.strip()]
    parcalar, simdiki = [], ""
    for c in cumleler:
        sinir = ilk_azami if not parcalar else azami
        if simdiki and len(simdiki) + len(c) + 1 > sinir:
            parcalar.append(simdiki)
            simdiki = c
        else:
            simdiki = f"{simdiki} {c}".strip()
    if simdiki:
        parcalar.append(simdiki)
    return parcalar


class PiperSureci:
    """Piper'ı bir kez açıp ses modelini bellekte tutar (--json-input). Her cümle için yeni süreç açıp 63 MB'lık
    modeli yeniden yüklemek ilk sözcükten önce ~1 sn gecikme yaratıyordu. Boşta kalınca kapanır (bellek geri verilir)."""

    def __init__(self):
        self.p = None
        self._kilit = threading.Lock()
        self._satirlar = None
        self._klasor = Path(tempfile.mkdtemp(prefix="arya_ses_"))
        self.son = 0.0
        self.ses = None

    def calisiyor(self):
        return self.p is not None and self.p.poll() is None

    def _baslat(self, ses):
        import queue as _q
        self.p = subprocess.Popen([str(PIPER_EXE), "--model", str(ses), "--json-input", "--output_dir",
                                   str(self._klasor)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, creationflags=PENCERESIZ, cwd=str(PIPER_EXE.parent))
        bagla(self.p)
        self.ses = ses
        self._satirlar = _q.Queue()
        p, kuyruk = self.p, self._satirlar

        def oku():
            for satir in iter(p.stdout.readline, b""):
                kuyruk.put(satir.decode("utf-8", "ignore").strip())
            kuyruk.put(None)
        threading.Thread(target=oku, daemon=True, name="piper-oku").start()

    def sentezle(self, ses, metin, zaman_asimi=60):
        import queue as _q
        import uuid
        with self._kilit:
            if not self.calisiyor() or self.ses != ses:
                self.kapat_kilitsiz()
                self._baslat(ses)
            cikti = self._klasor / f"{uuid.uuid4().hex}.wav"
            satir = json.dumps({"text": okunur_metin(metin), "output_file": str(cikti)}, ensure_ascii=False) + "\n"
            try:
                self.p.stdin.write(satir.encode("utf-8"))
                self.p.stdin.flush()
                gelen = self._satirlar.get(timeout=zaman_asimi)
            except (OSError, _q.Empty):
                self.kapat_kilitsiz()
                return None
            self.son = time.time()
            if gelen is None or not cikti.exists():
                self.kapat_kilitsiz()
                return None
            try:
                return cikti.read_bytes()
            finally:
                try:
                    cikti.unlink()
                except OSError:
                    pass

    def kapat_kilitsiz(self):
        p, self.p = self.p, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(3)
            except Exception:
                p.kill()

    def kapat(self):
        with self._kilit:
            self.kapat_kilitsiz()


KISA_IFADELER = ("Efendim?", "Tamam.", "Bir düşüneyim.", "Tekrar söyler misin?", "Buyur, dinliyorum.",
                 "Hâlâ bir önceki soruyu düşünüyorum; bitince söyleyeceğim.",
                 # ARYA 5 diyalog soruları (kişisel içerik yok): kadın sesiyle önceden hazırlanır, anında çalınır
                 "Tabii, neyi hatırlatayım?", "Olur. Neyi hatırlatayım?", "Tabii. Ne için hatırlatma kuralım?",
                 "Saat kaçta hatırlatayım?", "Ne zaman hatırlatayım?", "Neyi hatırlatayım?",
                 "Tamam, vazgeçtim. Hatırlatma kurmadım.", "Tamam, hatırlatma kurmadım.", "Peki.",
                 "Tabii, yarın için neyi hatırlatayım?", "Sabah saat kaçta hatırlatayım?",
                 "Öğleden sonra saat kaçta hatırlatayım?", "Akşam saat kaçta hatırlatayım?",
                 "Kayıtlı bekleyen hatırlatman yok.", "Duyamadım, tekrar söyler misin?", "Hazırım.",
                 "Bunu tam anlayamadım. Bir hatırlatma mı kuralım, bir dosya mı arayalım, yoksa not mu alayım?",
                 "Hatırlatmayla ilgili bir şey söyledin. Yeni bir hatırlatma mı oluşturacağız?")
KADIN_SESLERI = ("female-01", "female-02", "female-03", "female-04")


class YerelSes:
    def __init__(self, ayar):
        self.ayar = ayar
        self._yazgi = None
        self._yazgi_port = None
        self._kilit = threading.Lock()
        self._son = 0.0
        self._piper_sureci = PiperSureci()
        self._onbellek = {}  # yalnız kısa, sabit ifadeler; bellekte tutulur, diske yazılmaz
        threading.Thread(target=self._bosta, daemon=True, name="yerel-ses-bosta").start()

    def isit(self):
        """Seçili yerel sesi önceden açar ve sabit diyalog cümlelerini (diskte yoksa) hazırlar (arka planda)."""
        self.onbellegi_hazirla()

    # ---------- durum ----------
    @staticmethod
    def piper_ses():
        sesler = sorted(SESLER.glob("tr_TR-*.onnx")) if SESLER.exists() else []
        return sesler[0] if sesler else None

    def motorlar(self):
        m = []
        if YAZGI_PY.exists() and YAZGI_SUNUCU.exists():
            m.append("yazgi")
        if PIPER_EXE.exists() and self.piper_ses():
            m.append("piper")
        return m

    def secili(self):
        """ARYA 5: kadın sesi (yazgı). Erkek sesi (Piper) yalnızca kullanıcı açıkça 'piper' seçtiyse.
        Hız gerekçesiyle erkek sese OTOMATİK geçilmez; kadın sesi yoksa None (cevap yazılı gösterilir)."""
        tercih = self.ayar.get("yerel_ses_motoru") or "otomatik"
        var = self.motorlar()
        if tercih == "yok":
            return None
        if tercih == "piper":
            return "piper" if "piper" in var else None
        return "yazgi" if "yazgi" in var else None

    def ses_adi(self):
        ad = self.ayar.get("yerel_ses_adi") or "female-01"
        return ad if ad in KADIN_SESLERI or self.ayar.get("yerel_ses_motoru") == "piper" else "female-01"

    def kimlik(self):
        """Tanılama ve testler için: hangi ses kullanılacak."""
        m = self.secili()
        return {"yazgi": f"yerel kadın sesi (yazgı {self.ses_adi()})", "piper": "yerel erkek sesi (Piper, kullanıcı seçti)",
                None: "yok — cevaplar yazılı"}[m]

    def hazir(self):
        return self.secili() is not None

    def durum(self):
        return {"motorlar": self.motorlar(), "secili": self.secili(),
                "ses": (self.piper_ses().stem if self.piper_ses() else None), "olcum": self.ayar.get("yerel_ses_olcum")}

    # ---------- sentez ----------
    def _onbellek_yolu(self, motor, metin):
        import hashlib
        from .yollar import ONBELLEK
        k = hashlib.md5(f"{motor}|{self.ses_adi()}|{metin.strip()}".encode("utf-8")).hexdigest()
        klasor = ONBELLEK / "ses_yerel"
        klasor.mkdir(parents=True, exist_ok=True)
        return klasor / f"{k}.wav"

    def onbellekte(self, metin):
        """Sabit diyalog cümlesi önceden hazırlandıysa WAV baytları (anında çalınır)."""
        motor = self.secili()
        if not motor or (metin or "").strip() not in KISA_IFADELER:
            return None
        anahtar = (motor, self.ses_adi(), metin.strip())
        if anahtar in self._onbellek:
            return self._onbellek[anahtar]
        try:
            yol = self._onbellek_yolu(motor, metin)
            if yol.exists() and yol.stat().st_size > 1000:
                self._onbellek[anahtar] = yol.read_bytes()
                return self._onbellek[anahtar]
        except Exception:
            pass
        return None

    def sentezle(self, metin):
        """WAV baytları döndürür ya da None."""
        motor = self.secili()
        if not motor or not metin.strip():
            return None
        v = self.onbellekte(metin)
        if v:
            return v
        veri = self._sentezle_motor(motor, metin)
        if veri and metin.strip() in KISA_IFADELER:
            self._onbellek[(motor, self.ses_adi(), metin.strip())] = veri
            try:
                self._onbellek_yolu(motor, metin).write_bytes(veri)  # yalnız sabit, kişisel olmayan cümleler
            except Exception:
                pass
        return veri

    def _sentezle_motor(self, motor, metin):
        try:
            if motor == "yazgi":
                return self._yazgi_sentez(konusma_metni(metin)) or None  # erkek sese geçiş YOK
            return self._piper(metin)
        except Exception as e:
            log.warning("Yerel ses üretilemedi (%s): %s", motor, type(e).__name__)
            return None

    def akis(self, metin):
        """Kadın sesini üretilirken parça parça verir: (örnek_hızı, int16 numpy parça) üreteci. Hata olursa biter."""
        import numpy as np
        if self.secili() != "yazgi" or not (metin or "").strip():
            return
        with self._kilit:
            if not self._yazgi_baslat():
                log.warning("Kadın sesi (yazgı) açılamadı")
                return
            self._son = time.time()
            rq = urllib.request.Request(f"http://127.0.0.1:{self._yazgi_port}/akis",
                                        data=json.dumps({"text": konusma_metni(metin), "voice": self.ses_adi()}).encode("utf-8"),
                                        headers={"Content-Type": "application/json"})
            try:
                c = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(rq, timeout=180)
            except Exception as e:
                log.warning("Kadın sesi akışı açılamadı: %s", type(e).__name__)
                return
            hiz = int(c.headers.get("X-Ornek-Hizi") or 24000)
            artik = b""
            try:
                while True:
                    parca = c.read1(19200) if hasattr(c, "read1") else c.read(19200)
                    if not parca:
                        break
                    parca = artik + parca
                    kes = len(parca) - (len(parca) % 2)
                    artik = parca[kes:]
                    self._son = time.time()
                    yield hiz, np.frombuffer(parca[:kes], dtype=np.int16)
            finally:
                c.close()
                self._son = time.time()

    def onbellegi_hazirla(self, bekle=45):
        """Sabit diyalog cümlelerinin kadın sesini arka planda hazırlar (açılıştan bir süre sonra, düşük öncelikte)."""
        def _is():
            time.sleep(bekle)
            for m in KISA_IFADELER:
                if self.onbellekte(m):
                    continue
                try:
                    self.sentezle(m)
                except Exception:
                    return
                time.sleep(2)
        threading.Thread(target=_is, daemon=True, name="yerel-ses-onbellek").start()

    def _piper(self, metin):
        ses = self.piper_ses()
        try:
            veri = self._piper_sureci.sentezle(ses, metin)
            if veri:
                return veri
        except Exception as e:
            log.warning("Kalıcı Piper kullanılamadı (%s); tek seferlik deneniyor", type(e).__name__)
        with tempfile.TemporaryDirectory() as t:
            cikti = Path(t) / "s.wav"
            c = subprocess.run([str(PIPER_EXE), "--model", str(ses), "--output_file", str(cikti)],
                               input=okunur_metin(metin).encode("utf-8"), capture_output=True, timeout=120,
                               creationflags=PENCERESIZ, cwd=str(PIPER_EXE.parent))
            if c.returncode != 0 or not cikti.exists():
                log.warning("Piper hata kodu %s", c.returncode)
                return None
            return cikti.read_bytes()

    def _yazgi_baslat(self, bekle=180):
        p = self._yazgi
        if p and p.poll() is None:
            return True
        try:  # ARYA güncellendiyse ses ortamındaki sunucu dosyasını da güncelle (akışlı üretim, iş parçacığı ayarı)
            kaynak = KOK / "asistan" / "yazgi_sunucu.py"
            if kaynak.exists() and YAZGI_SUNUCU.parent.exists() and \
                    (not YAZGI_SUNUCU.exists() or YAZGI_SUNUCU.read_bytes() != kaynak.read_bytes()):
                YAZGI_SUNUCU.write_bytes(kaynak.read_bytes())
        except Exception:
            pass
        self._son = time.time()  # açılış sürerken boşta-kapatma devreye girmesin
        port = _bos_port()
        # Model önceden indirildi (kurulum); sunucu internete çıkmasın diye çevrimdışı çalıştırılır.
        ortam = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONIOENCODING="utf-8")
        hata_dosyasi = None
        try:
            from .yollar import KAYITLAR
            KAYITLAR.mkdir(parents=True, exist_ok=True)
            hata_dosyasi = open(KAYITLAR / "yazgi_sunucu.log", "ab")  # yalnız teknik hata; metin yazılmaz
        except Exception:
            pass
        p = subprocess.Popen([str(YAZGI_PY), str(YAZGI_SUNUCU), str(port)], stdout=subprocess.DEVNULL,
                             stderr=hata_dosyasi or subprocess.DEVNULL, creationflags=PENCERESIZ, cwd=str(SES), env=ortam)
        if hata_dosyasi:
            hata_dosyasi.close()
        bagla(p)
        self._yazgi, self._yazgi_port = p, port
        bas = time.time()
        while time.time() - bas < bekle:
            self._son = time.time()
            if p.poll() is not None:
                log.warning("Kadın sesi sunucusu kapandı (çıkış kodu %s); ayrıntı: kayitlar\\yazgi_sunucu.log", p.returncode)
                return False
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                        f"http://127.0.0.1:{port}/saglik", timeout=2) as c:
                    if c.status == 200:
                        return True
            except Exception:
                time.sleep(0.7)
        return False

    def _yazgi_sentez(self, metin):
        with self._kilit:
            if not self._yazgi_baslat():
                log.warning("Kadın sesi (yazgı) açılamadı; Piper'a geçiliyor")
                return None
            self._son = time.time()
            ses = self.ses_adi()
            rq = urllib.request.Request(f"http://127.0.0.1:{self._yazgi_port}/tts",
                                        data=json.dumps({"text": metin, "voice": ses}).encode("utf-8"),
                                        headers={"Content-Type": "application/json"})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(rq, timeout=180) as c:
                veri = c.read()
            self._son = time.time()
            return veri or None

    def _bosta(self):
        while True:
            time.sleep(30)
            # Kadın sesi seçiliyse model sık açılıp kapanmasın (açılışı yavaş); seçili değilse 5 dk'da kapanır.
            self._bosta_denetle(1800 if self.secili() == "yazgi" else 300)
            ps = self._piper_sureci
            if ps.calisiyor() and time.time() - ps.son > 900 and ps._kilit.acquire(blocking=False):
                try:
                    ps.kapat_kilitsiz()
                    log.info("Piper boşta kaldığı için kapatıldı")
                finally:
                    ps._kilit.release()

    def _bosta_denetle(self, sinir=300):
        # Sentez/açılış sürerken kilit tutulur; o anda kapatma denenmez.
        if not self._kilit.acquire(blocking=False):
            return False
        try:
            p = self._yazgi
            if p and p.poll() is None and time.time() - self._son > sinir:
                p.terminate()
                self._yazgi = None
                log.info("Kadın sesi motoru boşta kaldığı için kapatıldı")
                return True
            return False
        finally:
            self._kilit.release()

    def kapat(self):
        p = self._yazgi
        self._yazgi = None
        if p and p.poll() is None:
            p.terminate()
        self._piper_sureci.kapat()

    @staticmethod
    def wav_coz(veri):
        import numpy as np
        with wave.open(io.BytesIO(veri)) as w:
            kanal, genislik, hiz = w.getnchannels(), w.getsampwidth(), w.getframerate()
            ham = w.readframes(w.getnframes())
        dizi = np.frombuffer(ham, dtype=np.int16 if genislik == 2 else np.int32)
        if kanal > 1:
            dizi = dizi.reshape(-1, kanal)[:, 0]
        return dizi, hiz
