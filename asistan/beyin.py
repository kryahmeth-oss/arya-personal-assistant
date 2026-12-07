"""ARYA'nın yerel yapay zekâ beyni.

- Çalışma biçimi: llama.cpp'nin `llama-server.exe` programı + küçük, Türkçe bilen bir dil modeli (GGUF).
  İkisi de ARYA klasöründe durur: `yz\\llama\\` ve `yz\\modeller\\`.
- Sunucu yalnızca 127.0.0.1'de açılır, ihtiyaç olunca başlatılır, boşta kalınca kapatılır (RAM geri verilir).
- Belgeler, hafıza ve proje bilgileri YALNIZCA bu yerel modele gider; internete hiçbir şey gönderilmez.
- Şifreli (gizli) notlar modele hiç verilmez; bağlamdaki metinler maskelenir.
"""

import json
import logging
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from .yollar import KOK

from .surec_grubu import bagla

log = logging.getLogger("arya.beyin")
YZ = KOK / "yz"
LLAMA_KLASORU = YZ / "llama"
MODEL_KLASORU = YZ / "modeller"
PENCERESIZ = 0x08000000 if os.name == "nt" else 0
BOSTA_KAPAT_SN = 600

SISTEM = (
    "Sen ARYA'sın: kullanıcının bilgisayarında çalışan kişisel asistanısın. Her zaman Türkçe, sade ve kısa cevap ver. "
    "Kurallar: 1) Kullanıcı, şirketi, projeleri ya da belgeleri hakkında YALNIZCA aşağıdaki BAĞLAM'daki bilgileri "
    "kullan; bağlamda yoksa 'kayıtlarımda bulamadım' de, uydurma. 2) Ürünlerin teknik değerlerini (yoğunluk, ısı "
    "iletkenliği, sıcaklık, yangın sınıfı gibi) asla tahmin etme; yalnızca bağlamdaki onaylı kaynaktan aktar ve "
    "kaynağını söyle. 3) Yaratıcı fikir, plan ve değerlendirme isteklerinde özgür ve somut öneriler ver; bunların "
    "senin önerin olduğunu belli et. 4) Kendi bilgin olmayan güncel olaylar için bilmediğini söyle. "
    "5) Gereksiz giriş ve tekrar yapma; önce kısa cevap, gerekirse en fazla 5 kısa madde. "
    "6) BAĞLAM'dan yalnızca soruyla doğrudan ilgili bilgileri kullan; ilgisiz proje, klasör adı ya da kişisel "
    "bilgileri cevaba katma. 7) Markdown işareti (**, #) kullanma; düz metin yaz."
)


DUSUK_ONCELIK = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS


def _bos_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _istek(adres, veri=None, zaman_asimi=10):
    """127.0.0.1'e vekil (proxy) kullanmadan istek."""
    acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    rq = urllib.request.Request(adres, data=json.dumps(veri).encode("utf-8") if veri is not None else None,
                                headers={"Content-Type": "application/json"})
    with acici.open(rq, timeout=zaman_asimi) as c:
        return json.loads(c.read().decode("utf-8") or "{}")


def dusunceyi_temizle(metin):
    metin = re.sub(r"<think>.*?</think>", "", metin or "", flags=re.S)
    metin = re.sub(r"^\s*<think>.*", "", metin, flags=re.S) if "<think>" in metin else metin
    return sadelestir(metin)


def sadelestir(metin):
    """Model çıktısındaki Markdown işaretlerini kaldırır: kürede, hızlı pencerede ve seste '**' görünmesin/okunmasın."""
    m = re.sub(r"\*\*(.+?)\*\*", r"\1", metin or "", flags=re.S)
    m = re.sub(r"__(.+?)__", r"\1", m, flags=re.S)
    m = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", m)
    m = re.sub(r"(?m)^\s*[*•]\s+", "- ", m)
    m = re.sub(r"`([^`]*)`", r"\1", m)
    m = re.sub(r"\n{3,}", "\n\n", m)
    return m.strip()


class Beyin:
    def __init__(self, ayar):
        self.ayar = ayar
        self._surec = None
        self._port = None
        self._kilit = threading.RLock()
        self._son_kullanim = 0.0
        self.son_sure = None
        self.son_hata = None
        threading.Thread(target=self._bosta_izle, daemon=True, name="beyin-bosta").start()

    # ---------------- Kurulum durumu ----------------
    @staticmethod
    def program():
        adlar = ["llama-server.exe", "llama-server"]
        for ad in adlar:
            for p in [LLAMA_KLASORU / ad, *LLAMA_KLASORU.glob(f"*/{ad}")]:
                if p.exists():
                    return p
        return None

    def model(self):
        istenen = self.ayar.get("yz_model")
        if istenen and (MODEL_KLASORU / istenen).exists():
            return MODEL_KLASORU / istenen
        modeller = sorted(MODEL_KLASORU.glob("*.gguf"), key=lambda p: p.stat().st_size)
        modeller = [m for m in modeller if "mmproj" not in m.name.lower()]
        return modeller[0] if modeller else None

    def kurulu_mu(self):
        return bool(self.program() and self.model()) and self.ayar.get("yerel_yz", True)

    def model_adi(self):
        m = self.model()
        if not m:
            return None
        ad = re.sub(r"\.gguf$", "", m.name)
        return re.sub(r"[-_.](Q\d.*|UD-.*|IQ\d.*)$", "", ad, flags=re.I)

    def durum(self):
        return {"kurulu": self.kurulu_mu(), "program": bool(self.program()), "model": self.model_adi(),
                "calisiyor": self.calisiyor_mu(), "son_sure_sn": self.son_sure, "son_hata": self.son_hata}

    def calisiyor_mu(self):
        return bool(self._surec and self._surec.poll() is None)

    # ---------------- Sunucu ----------------
    def _baslat(self):
        with self._kilit:
            if self.calisiyor_mu():
                return True
            prog, model = self.program(), self.model()
            if not (prog and model):
                self.son_hata = "Yerel yapay zekâ kurulu değil."
                return False
            self._son_kullanim = time.time()  # açılış sürerken boşta-kapatma devreye girmesin
            self._port = _bos_port()
            # Mikrofon, Whisper ve arayüze yer bırak: en çok 5 iş parçacığı, düşük öncelik
            cekirdek = max(2, min(5, (os.cpu_count() or 4) - 3))
            komut = [str(prog), "-m", str(model), "--host", "127.0.0.1", "--port", str(self._port),
                     "-c", str(int(self.ayar.get("yz_baglam") or 4096)), "-t", str(cekirdek), "-np", "1",
                     "--jinja", "--no-webui"]
            kayit = KOK / "kayitlar" / "yz_sunucu.log"
            kayit.parent.mkdir(parents=True, exist_ok=True)
            # Sunucu günlüğü yalnızca teknik bilgi içerir (istek içerikleri yazılmaz: --log-disable yerine dosya)
            f = open(kayit, "w", encoding="utf-8", errors="replace")
            try:
                self._surec = subprocess.Popen(komut, stdout=f, stderr=subprocess.STDOUT, creationflags=PENCERESIZ | DUSUK_ONCELIK,
                                               cwd=str(prog.parent))
                bagla(self._surec)
            except OSError as e:
                if "--no-webui" in komut:  # eski sürümler bu seçeneği tanımayabilir
                    komut.remove("--no-webui")
                    self._surec = subprocess.Popen(komut, stdout=f, stderr=subprocess.STDOUT,
                                                   creationflags=PENCERESIZ | DUSUK_ONCELIK, cwd=str(prog.parent))
                    bagla(self._surec)
                else:
                    self.son_hata = f"Yerel model başlatılamadı: {e}"
                    return False
            bas = time.time()
            while time.time() - bas < 180:
                if self._surec.poll() is not None:
                    if "--no-webui" in komut:
                        komut.remove("--no-webui")
                        self._surec = subprocess.Popen(komut, stdout=f, stderr=subprocess.STDOUT,
                                                       creationflags=PENCERESIZ | DUSUK_ONCELIK, cwd=str(prog.parent))
                        bagla(self._surec)
                        continue
                    self.son_hata = "Yerel model sunucusu kapandı (yz_sunucu.log)."
                    log.warning("Yerel model sunucusu açılamadı")
                    return False
                try:
                    if _istek(f"http://127.0.0.1:{self._port}/health", zaman_asimi=3).get("status") == "ok":
                        log.info("Yerel model hazır (%s, %.0f sn)", self.model_adi(), time.time() - bas)
                        self._son_kullanim = time.time()
                        return True
                except Exception:
                    pass
                time.sleep(1.0)
            self.son_hata = "Yerel model zamanında açılmadı."
            self.kapat()
            return False

    def isit(self, en_az_bos_gb=2.5):
        """Kullanıcı yazışma penceresini açınca modeli arka planda açar; bellek azsa açmaz (8 GB bilgisayar)."""
        if not self.kurulu_mu() or self.calisiyor_mu() or getattr(self, "_isiniyor", False):
            return False
        try:
            from .olcum import _bellek
            _, bos = _bellek()
            if bos is not None and bos < en_az_bos_gb:
                log.info("Yerel model ön açılışı atlandı: boş bellek %.1f GB", bos)
                return False
        except Exception:
            pass
        self._isiniyor = True

        def ac():
            try:
                self._baslat()
            finally:
                self._isiniyor = False
        threading.Thread(target=ac, daemon=True, name="beyin-isit").start()
        return True

    def kapat(self):
        with self._kilit:
            if self._surec and self._surec.poll() is None:
                self._surec.terminate()
                try:
                    self._surec.wait(10)
                except Exception:
                    self._surec.kill()
                log.info("Yerel model kapatıldı (bellek boşaltıldı)")
            self._surec = None

    def _bosta_izle(self):
        while True:
            time.sleep(30)
            self._bosta_denetle()

    def _bosta_suresi_doldu(self):
        return time.time() - self._son_kullanim > int(self.ayar.get("yz_bosta_kapat_sn") or BOSTA_KAPAT_SN)

    def _bosta_denetle(self):
        """Açılış sürerken (kilit tutulurken) dokunmaz; kilidi alınca koşulu yeniden değerlendirir.
        Eskiden koşul kilit dışında okunuyordu: açılış sırasında 'boşta' sanılıp açılır açılmaz kapatılıyordu."""
        if not (self.calisiyor_mu() and self._bosta_suresi_doldu()):
            return False
        if not self._kilit.acquire(blocking=False):
            return False
        try:
            if self.calisiyor_mu() and self._bosta_suresi_doldu():
                self.kapat()
                return True
            return False
        finally:
            self._kilit.release()

    # ---------------- Sorma ----------------
    def sor(self, soru, baglam="", gecmis=None, azami=None, sicaklik=0.6, zaman_asimi=420, sistem=None):
        """(cevap, saniye) döndürür; olmazsa (None, hata). sistem: başka bir görev istemi (6.2: anlama motoru ölçümü)."""
        if not self.kurulu_mu():
            return None, "Yerel yapay zekâ henüz kurulu değil."
        if not self._baslat():
            return None, self.son_hata or "Yerel model açılamadı."
        mesajlar = [{"role": "system", "content": sistem or (SISTEM + ("\n\nBAĞLAM:\n" + baglam if baglam else ""))}]
        for rol, icerik in (gecmis or [])[-6:]:
            mesajlar.append({"role": rol, "content": icerik[:600]})
        mesajlar.append({"role": "user", "content": soru})
        istek = {"messages": mesajlar, "max_tokens": int(azami or min(int(self.ayar.get("yz_azami_token") or 350), 400)),
                 "temperature": sicaklik, "top_p": 0.9, "stream": False,
                 "chat_template_kwargs": {"enable_thinking": False}}
        bas = time.time()
        self._son_kullanim = bas
        self.uretiyor = True  # dosya dizini içerik okumayı bu sırada bekletir (işlemci paylaşımı)
        try:
            yanit = _istek(f"http://127.0.0.1:{self._port}/v1/chat/completions", istek, zaman_asimi=zaman_asimi)
            metin = dusunceyi_temizle(yanit["choices"][0]["message"].get("content") or "")
        except Exception as e:
            self.son_hata = f"Yerel model cevap veremedi ({type(e).__name__})."
            log.warning("Yerel model cevap veremedi: %s", type(e).__name__)
            return None, self.son_hata
        finally:
            self._son_kullanim = time.time()
            self.uretiyor = False
        self.son_sure = round(time.time() - bas, 1)
        log.info("Yerel model cevabı: %.1f sn, %d karakter", self.son_sure, len(metin))
        return metin, self.son_sure


# ---------------- Bağlam (yalnızca yerel) ----------------
def baglam_hazirla(yonetici, soru, sinir=1800):
    """Soruyla ilgili kayıtları kısa bir bağlam metnine çevirir. Gizli notlar asla eklenmez."""
    from .guvenlik import maskele
    from .turkce import sade
    v, parcalar = yonetici.v, []
    S = sade(soru)
    import datetime as dt
    parcalar.append(f"Bugün: {dt.date.today().strftime('%d.%m.%Y %A')}.")
    # 1) Kullanıcı profili (kullanıcının söyledikleri önce)
    prof = v.sorgu("SELECT baslik, icerik, dogrulama, kategori FROM kayitlar WHERE silindi=0 AND gizli IS NULL AND "
                   "kategori IN ('profil','mesleki','tercih','kisisel') ORDER BY CASE dogrulama WHEN 'kullanici' THEN 0 "
                   "WHEN 'dogrulanmis' THEN 1 ELSE 2 END, oncelik, id LIMIT 12")
    if prof:
        # Temel kimlik (kullanıcının kendi söyledikleri, ilk 3) her zaman; diğerleri yalnızca soruyla ortak kelime varsa.
        kelime_s = {k for k in S.split() if len(k) > 3}
        kimlik = [r for r in prof if r["kategori"] == "profil" and r["dogrulama"] == "kullanici"][:2]
        ilgili = [r for r in prof if r not in kimlik and
                  kelime_s & {k for k in sade(f"{r['baslik'] or ''} {r['icerik']}").split() if len(k) > 3}]
        secilen = kimlik + ilgili
        parcalar.append("Kullanıcı hakkında: " + " | ".join(
            f"{(r['baslik'] + ': ') if r['baslik'] else ''}{r['icerik'][:130]}"
            + (" (ARYA'nın çıkarımı)" if r["dogrulama"] == "tahmin" else "") for r in secilen[:5]))
    # 2) İlgili projeler
    projeler = []
    try:
        p, esitler = yonetici.isler.proje_eslestir(soru, esik=3)
        projeler = [x["id"] for x in (esitler or ([p] if p else []))][:2]
    except Exception:
        pass
    for pid in projeler:
        r = v.getir("projeler", pid) or {}
        gorev = v.sorgu("SELECT baslik FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' AND proje_id=? LIMIT 5",
                        (pid,))
        not_ = v.sorgu("SELECT icerik FROM kayitlar WHERE silindi=0 AND gizli IS NULL AND proje_id=? "
                       "ORDER BY id DESC LIMIT 4", (pid,))
        parcalar.append(f"Proje '{r.get('ad')}': durum {r.get('durum')}; {(r.get('aciklama') or '')[:200]} "
                        f"Son özet: {(r.get('son_ozet') or '-')[:200]}. Açık görevler: "
                        f"{', '.join(g['baslik'] for g in gorev) or 'yok'}. Notlar: "
                        f"{' / '.join(n['icerik'][:120] for n in not_) or 'yok'}.")
    # 3) İlgili hafıza kayıtları (FTS benzeri basit eşleşme)
    kelimeler = [k for k in S.split() if len(k) > 3][:6]
    if kelimeler:
        kosul = " OR ".join(["ara_metni LIKE ?"] * len(kelimeler))
        for r in v.sorgu(f"SELECT icerik, dogrulama, kaynak FROM kayitlar WHERE silindi=0 AND gizli IS NULL AND "
                         f"({kosul}) ORDER BY oncelik, id DESC LIMIT 3", [f"%{k}%" for k in kelimeler]):
            etiket = {"kullanici": "kullanıcının kesinleştirdiği", "dogrulanmis": "güvenilir kaynaktan doğrulanmış",
                      "belge": "belgede bulundu, güncelliği belirsiz", "tahmin": "ARYA'nın çıkarımı",
                      "oneri": "taslak/öneri, karar değil"}.get(r["dogrulama"], "")
            parcalar.append(f"Kayıt ({etiket}): {maskele(r['icerik'])[0][:220]}")
    # 4) Bilgi Kütüphanesi (onaylı belgeler)
    try:
        kaynak, _ = yonetici.kutuphane.ara(soru, sinir=2)
        for k in kaynak:
            parcalar.append(f"Onaylı belge '{k['ad']}' s.{k.get('sayfa') or '?'}: {k['parca'][:450]}")
    except Exception:
        pass
    # 5) Planlama soruları için bugünün işleri
    if any(k in S for k in ("planla", "bugun", "yarin", "oncelik", "isler", "gorev")):
        gorev = v.sorgu("SELECT baslik, son_tarih, oncelik FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' "
                        "ORDER BY oncelik, COALESCE(son_tarih,'9999') LIMIT 8")
        if gorev:
            parcalar.append("Açık görevler: " + "; ".join(
                f"{g['baslik']}" + (f" (son {g['son_tarih']})" if g["son_tarih"] else "") for g in gorev))
    # 6) Bağlamdaki dosya / evrak içeriği ("bu katalog", "bu dosya", "şu iki doküman")
    metinler = getattr(yonetici, "baglam_belgeleri", None) or []
    for ad, icerik in metinler[:2]:
        parcalar.append(f"Belge '{ad}' içeriği (ilk kısım): {maskele(icerik)[0][:1400]}")
    metin = "\n".join(parcalar)
    return metin[:sinir]
