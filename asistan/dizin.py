"""Yerel dosya dizini: YALNIZCA senin açıkça eklediğin klasörlerdeki dosyaların adı, türü, tarihi ve
(o klasör için içerik araması seçildiyse) belge içeriği.

- Varsayılan klasör yoktur: Masaüstü, Belgeler, İndirilenler, OneDrive kendiliğinden dizinlenmez.
- Her klasör için alan (iş / kişisel) ve mod ('ad': yalnızca dosya adı, 'icerik': ad + içerik) seçilir.
- Şifre kasaları, anahtar dosyaları ve güvenlik klasörleri her zaman dışarıda bırakılır (+ 'dizin_haric').
- OneDrive'da yalnızca bulutta duran dosyaların içeriği okunmaz (indirilmez).
- Daha önce oluşturulmuş kayıtlar, klasör listeden çıkarılsa bile izinsiz silinmez; yalnızca aramadan çıkar.
  Silmek için panelden onay gerekir.
- İçerik okuma yavaş ve kesintili yapılır; ARYA dinlerken/konuşurken durur.
- Veri: veri/dosyalar.db. Senin dosyalarına dokunmaz; silmez, taşımaz, değiştirmez."""

import datetime as dt
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from . import icerik
from .acici import ATLA_KLASOR, DOSYA_UZANTI, _kapsama, _kelime_eslesir, _parcala
from .turkce import sade
from .veri import VERI_KLASORU
from .yollar import genislet

log = logging.getLogger("arya.dizin")

SEMA = """
CREATE TABLE IF NOT EXISTS dosyalar (
  id INTEGER PRIMARY KEY, yol TEXT UNIQUE NOT NULL, ad TEXT, uzanti TEXT, klasor TEXT, kok TEXT, alan TEXT,
  boyut INTEGER, mtime REAL, ctime REAL, klasor_mu INTEGER DEFAULT 0, ad_sade TEXT,
  icerik_durum TEXT DEFAULT 'yok', icerik_mtime REAL, kutuphane INTEGER DEFAULT 0, gorulme REAL);
CREATE INDEX IF NOT EXISTS dosyalar_mtime ON dosyalar(mtime);
CREATE TABLE IF NOT EXISTS meta (anahtar TEXT PRIMARY KEY, deger TEXT);
"""
FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS parcalar USING fts5(yol UNINDEXED, sayfa UNINDEXED, ham UNINDEXED, metin)"

BULUT_BAYRAKLARI = 0x400000 | 0x40000 | 0x1000  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE
# Her zaman dışarıda: parola kasaları, anahtarlar, sertifikalar, cüzdanlar
HARIC_UZANTI = {".kdbx", ".kdb", ".1pux", ".opvault", ".agilekeychain", ".psafe3", ".pem", ".key", ".pfx", ".p12",
                ".ppk", ".gpg", ".asc", ".keychain", ".wallet"}
HARIC_AD = ("sifre", "parola", "password", "passwd", "keepass", "bitwarden", "1password", "lastpass", "vault",
            "kasa", ".ssh", ".gnupg", "credential", "kimlik bilgi", "wallet", "cuzdan")
IKINCIL_BEKLEME = 0.3  # içerik okumada dosyalar arası bekleme (sn)
CEVRIM_SINIRI = 400    # bir döngüde en fazla bu kadar belge okunur
TUR_IPUCU = {
    "sunum": {".pptx", ".ppt", ".key"}, "excel": {".xlsx", ".xls", ".xlsm", ".csv"},
    "tablo": {".xlsx", ".xls", ".xlsm", ".csv"}, "word": {".docx", ".doc"}, "pdf": {".pdf"},
    "katalog": {".pdf", ".indd", ".ai"}, "video": {".mp4", ".mov"}, "film": {".mp4", ".mov"},
    "fotograf": {".jpg", ".jpeg", ".png", ".heic", ".webp"}, "resim": {".jpg", ".jpeg", ".png", ".webp", ".svg"},
    "gorsel": {".jpg", ".jpeg", ".png", ".webp", ".svg", ".ai", ".psd"},
    "foy": {".pdf", ".docx", ".doc", ".indd", ".ai"}, "tds": {".pdf", ".docx", ".doc", ".indd", ".ai"},
    "brosur": {".pdf", ".indd", ".ai"},
}
# Belge türü bildiren kelimeler aranan kelime değil, tür ipucudur: "ürün föyünü bul" → adında/içinde "ürün"
# geçen PDF/Word dosyaları. (Eskiden "föyünü" de zorunlu sayılıyor, içinde iki kelime de geçen bir web sayfası öne çıkıyordu.)
TUR_KELIME = ("sunum", "excel", "word", "pdf", "tablo", "video", "film", "fotograf", "resim", "gorsel", "katalog",
              "foy", "tds", "brosur")
DOLGU = {"dosya", "dosyasi", "dosyasini", "dosyayi", "dosyalarimi", "bul", "bulsana", "ara", "arat", "goster",
         "ac", "acsana", "getir", "son", "en", "yeni", "hazirladigimiz", "hazirladigim", "duzenledigimiz",
         "duzenledigim", "yaptigimiz", "olan", "ile", "ilgili", "icin", "bana", "benim", "su", "bu", "bir",
         "gecen", "hafta", "haftaki", "ay", "ayki", "dun", "dunku", "bugun", "bugunku", "sene", "yil", "lutfen",
         "misin", "mi", "klasoru", "klasorunu", "klasor", "surumu", "surumunu", "versiyonu", "olarak",
         "dosyalarinda", "dosyalarda", "dosyada", "dosyasinda", "belge", "belgeyi", "belgeler", "belgelerde",
         "belgesini", "belgede", "iceren", "icinde", "gecen", "gecenleri", "yazan", "yazili", "bulunan",
         "derece", "santigrat", "mm", "cm", "kg", "metre", "lira", "tl"}


class Dizin:
    def __init__(self, ayar, isler=None):
        self.ayar = ayar
        self.isler = isler
        self.yol = VERI_KLASORU / "dosyalar.db"
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        self._kilit = threading.RLock()
        self.db = sqlite3.connect(str(self.yol), check_same_thread=False, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SEMA)
        try:
            self.db.execute(FTS)
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False
            log.warning("FTS5 yok; içerik araması basit modda çalışacak")
            self.db.execute("CREATE TABLE IF NOT EXISTS parcalar (yol TEXT, sayfa INTEGER, ham TEXT, metin TEXT)")
        self.db.commit()
        self.hazir = threading.Event()
        self.mesgul = lambda: False  # arya.py bağlar: dinleme/konuşma sürerken içerik okuma bekler
        self.durum = {"asama": "bekliyor", "dosya": 0, "icerik_bekleyen": 0, "icerik_tamam": 0, "son_tarama": None}
        self._dur = threading.Event()

    # ---------------- Ayarlar ----------------
    def klasorler(self):
        """Yalnızca açıkça eklenen klasörler. Eski biçim (mod yok) güvenli varsayılanla 'ad' sayılır."""
        sonuc = []
        for k in self.ayar.get("dizin_klasorleri") or []:
            if isinstance(k, str):
                k = {"yol": k}
            if not k.get("yol"):
                continue
            sonuc.append({"yol": k["yol"], "alan": k.get("alan") or "belirsiz",
                          "mod": "icerik" if k.get("mod") == "icerik" else "ad"})
        return sonuc

    def aktif_kokler(self):
        return [str(genislet(k["yol"])) for k in self.klasorler()]

    def _icerik_kokleri(self):
        return [str(genislet(k["yol"])) for k in self.klasorler() if k["mod"] == "icerik"]

    def haric_mi(self, ad, klasor_mu=False):
        s = sade(ad)
        if not klasor_mu and os.path.splitext(ad)[1].lower() in HARIC_UZANTI:
            return True
        ek = [sade(x) for x in (self.ayar.get("dizin_haric") or []) if x]
        return any(h in s for h in HARIC_AD) or any(e and e in s for e in ek)

    def pasif_kayit_sayisi(self):
        kokler = self.aktif_kokler()
        with self._kilit:
            if not kokler:
                return self.db.execute("SELECT count(*) FROM dosyalar WHERE kutuphane=0").fetchone()[0]
            return self.db.execute(f"SELECT count(*) FROM dosyalar WHERE kutuphane=0 AND kok NOT IN "
                                   f"({','.join('?' * len(kokler))})", kokler).fetchone()[0]

    def pasifleri_sil(self, onay=False):
        """Listeden çıkarılmış klasörlerin dizin kayıtlarını siler (yalnızca dizin; dosyalara dokunmaz)."""
        if onay is not True:
            raise PermissionError("Dizin kayıtlarını silmek için onay gerekli")
        kokler = self.aktif_kokler()
        kosul = f"kutuphane=0 AND kok NOT IN ({','.join('?' * len(kokler))})" if kokler else "kutuphane=0"
        with self._kilit:
            yollar = [r[0] for r in self.db.execute(f"SELECT yol FROM dosyalar WHERE {kosul}", kokler)]
            for i in range(0, len(yollar), 500):
                parca = yollar[i:i + 500]
                self.db.execute(f"DELETE FROM parcalar WHERE yol IN ({','.join('?' * len(parca))})", parca)
            self.db.execute(f"DELETE FROM dosyalar WHERE {kosul}", kokler)
            self.db.commit()
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return len(yollar)

    def icerik_acik(self):
        return self.ayar.get("icerik_dizini", True)

    # ---------------- Tarama ----------------
    def baslat(self):
        # Önceki oturumdan kalan dizin varsa arama hemen çalışsın; yenileme taraması arkada sürer.
        try:
            with self._kilit:
                if self.db.execute("SELECT 1 FROM dosyalar WHERE kutuphane=0 LIMIT 1").fetchone():
                    self.hazir.set()
        except Exception:
            pass
        threading.Thread(target=self._dongu, daemon=True, name="dizin").start()

    def _dongu(self):
        time.sleep(90)  # açılışı yavaşlatmasın
        while not self._dur.is_set():
            try:
                self.tara()
                self.hazir.set()
                if self.icerik_acik():
                    self.icerik_isle()
            except Exception:
                log.exception("Dizin taraması")
            self.hazir.set()
            for _ in range(20 * 60):
                if self._dur.is_set():
                    return
                time.sleep(1)

    def tara(self):
        self.durum["asama"] = "taranıyor"
        gorulen_zaman = time.time()
        sayac = 0
        kokler = []
        for k in self.klasorler():
            p = genislet(k["yol"])
            if p.exists():
                kokler.append((p, k.get("alan") or "belirsiz"))
        if not kokler:
            self.durum.update(asama="klasör seçilmedi", son_tarama=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
            with self._kilit:
                self.durum["dosya"] = self.db.execute("SELECT count(*) FROM dosyalar").fetchone()[0]
            return
        with self._kilit:
            mevcut = {r["yol"]: (r["mtime"], r["boyut"]) for r in self.db.execute("SELECT yol, mtime, boyut FROM dosyalar")}
        yeni, guncel = [], []

        def ekle(yol, ad, uz, klasor_mu, st, kok, alan):
            onceki = mevcut.get(yol)
            if onceki and onceki[0] == st.st_mtime and onceki[1] == st.st_size:
                guncel.append(yol)
                return
            ad_kok = os.path.splitext(ad)[0] if not klasor_mu else ad
            yeni.append((yol, ad, uz, os.path.dirname(yol), str(kok), alan, st.st_size, st.st_mtime,
                         getattr(st, "st_ctime", st.st_mtime), 1 if klasor_mu else 0, " ".join(_parcala(ad_kok)),
                         gorulen_zaman))

        def gez(klasor, derinlik, kok, alan):
            nonlocal sayac
            if derinlik > 8 or self._dur.is_set():
                return
            try:
                with os.scandir(klasor) as it:
                    for e in it:
                        ad = e.name
                        if ad.startswith((".", "~$")):
                            continue
                        if self.haric_mi(ad, e.is_dir(follow_symlinks=False)):
                            continue
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if ad.lower() in ATLA_KLASOR:
                                    continue
                                ekle(e.path, ad, "", True, e.stat(), kok, alan)
                                gez(e.path, derinlik + 1, kok, alan)
                            else:
                                uz = os.path.splitext(ad)[1].lower()
                                if uz in DOSYA_UZANTI or uz in icerik.BELGE_UZANTI:
                                    ekle(e.path, ad, uz, False, e.stat(), kok, alan)
                            sayac += 1
                            if sayac % 2000 == 0:
                                time.sleep(0.05)
                        except OSError:
                            continue
            except OSError:
                return

        for kok, alan in kokler:
            gez(str(kok), 0, kok, alan)
        with self._kilit:
            self.db.executemany(
                "INSERT INTO dosyalar (yol, ad, uzanti, klasor, kok, alan, boyut, mtime, ctime, klasor_mu, ad_sade, gorulme) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(yol) DO UPDATE SET ad=excluded.ad, uzanti=excluded.uzanti, "
                "klasor=excluded.klasor, kok=excluded.kok, alan=excluded.alan, boyut=excluded.boyut, mtime=excluded.mtime, "
                "ctime=excluded.ctime, ad_sade=excluded.ad_sade, gorulme=excluded.gorulme", yeni)
            if guncel:
                self.db.executemany("UPDATE dosyalar SET gorulme=? WHERE yol=?", [(gorulen_zaman, y) for y in guncel])
            # Yalnızca ŞU AN taranan klasörlerde artık bulunmayan dosyaların kaydı çıkarılır (dosyaya dokunulmaz).
            # Listeden çıkarılmış klasörlerin kayıtları silinmez, yalnızca aramaya katılmaz.
            aktif = [str(k) for k, _ in kokler]
            silinen = [r["yol"] for r in self.db.execute(
                f"SELECT yol FROM dosyalar WHERE gorulme < ? AND kutuphane=0 AND kok IN ({','.join('?' * len(aktif))})",
                [gorulen_zaman] + aktif)]
            for y in silinen:
                self.db.execute("DELETE FROM dosyalar WHERE yol=?", (y,))
                self.db.execute("DELETE FROM parcalar WHERE yol=?", (y,))
            self.db.commit()
            self.durum["dosya"] = self.db.execute("SELECT count(*) FROM dosyalar").fetchone()[0]
        self.durum["son_tarama"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.durum["asama"] = "hazır"
        log.info("Dizin: %d kayıt (%d yeni/değişen, %d kaldırılan)", self.durum["dosya"], len(yeni), len(silinen))

    def icerik_isle(self, sinir=None):
        """Belgelerin içeriğini (yalnızca değişenleri) okur."""
        kokler = self._icerik_kokleri()
        kok_kosul = f"(kutuphane=1 OR kok IN ({','.join('?' * len(kokler))}))" if kokler else "kutuphane=1"
        with self._kilit:
            bekleyen = [dict(r) for r in self.db.execute(
                "SELECT yol, uzanti, mtime FROM dosyalar WHERE klasor_mu=0 AND uzanti IN (%s) "
                "AND (icerik_mtime IS NULL OR icerik_mtime != mtime) AND %s ORDER BY kutuphane DESC, mtime DESC"
                % (",".join("?" * len(icerik.BELGE_UZANTI)), kok_kosul), tuple(icerik.BELGE_UZANTI) + tuple(kokler))]
        self.durum["icerik_bekleyen"] = len(bekleyen)
        self.durum["asama"] = "içerik okunuyor" if bekleyen else "hazır"
        sinir = sinir or CEVRIM_SINIRI
        for i, r in enumerate(bekleyen[:sinir]):
            if self._dur.is_set():
                return
            bekleme = 0
            while self.mesgul() and bekleme < 120:  # ARYA dinlerken/konuşurken araya girme
                time.sleep(0.5)
                bekleme += 0.5
            self.icerik_ekle(r["yol"], r["mtime"])
            self.durum["icerik_bekleyen"] = len(bekleyen) - i - 1
            self.durum["icerik_tamam"] += 1
            time.sleep(IKINCIL_BEKLEME)
        self.durum["asama"] = "hazır" if len(bekleyen) <= sinir else "içerik okunuyor (sonraki döngüde sürecek)"

    def icerik_ekle(self, yol, mtime=None, kutuphane=False):
        try:
            st = os.stat(yol)
        except OSError:
            return False
        mtime = mtime or st.st_mtime
        durum = "var"
        # OneDrive vb. "yalnızca bulutta" dosyalar okunursa indirilir: içeriklerine dokunma
        if getattr(st, "st_file_attributes", 0) & BULUT_BAYRAKLARI and not kutuphane:
            with self._kilit:
                self.db.execute("UPDATE dosyalar SET icerik_durum='bulutta', icerik_mtime=? WHERE yol=?", (mtime, yol))
                self.db.commit()
            return False
        try:
            parcalar = icerik.parcala(icerik.cikar(yol))
        except ValueError:
            parcalar, durum = [], "buyuk"
        except Exception as e:
            log.info("İçerik okunamadı (%s dosyası): %s", Path(yol).suffix.lower(), type(e).__name__)
            parcalar, durum = [], "hata"
        with self._kilit:
            if kutuphane:
                p = Path(yol)
                self.db.execute(
                    "INSERT INTO dosyalar (yol, ad, uzanti, klasor, kok, alan, boyut, mtime, ctime, ad_sade, kutuphane, gorulme) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,1,?) ON CONFLICT(yol) DO UPDATE SET kutuphane=1",
                    (str(p), p.name, p.suffix.lower(), str(p.parent), str(p.parent), "is", st.st_size, st.st_mtime,
                     st.st_ctime, " ".join(_parcala(p.stem)), time.time()))
            self.db.execute("DELETE FROM parcalar WHERE yol=?", (yol,))
            from .gizlilik import redakte  # şifre, IBAN, kart ve kimlik numaraları dizine yazılmaz
            temiz = [(no, redakte(ham, iletisim=False)) for no, ham in parcalar]
            self.db.executemany("INSERT INTO parcalar (yol, sayfa, ham, metin) VALUES (?,?,?,?)",
                                [(yol, no, ham, sade(ham)) for no, ham in temiz])
            self.db.execute("UPDATE dosyalar SET icerik_durum=?, icerik_mtime=? WHERE yol=?", (durum, mtime, yol))
            self.db.commit()
        return durum == "var"

    # ---------------- Arama ----------------
    def _icerik_ara(self, kelimeler, yollar=None, sinir=200, veya=False):
        if not kelimeler:
            return []
        with self._kilit:
            if self.fts:
                sorgu = (" OR " if veya else " ").join(f'"{k}"*' for k in kelimeler)
                try:
                    satirlar = self.db.execute(
                        "SELECT yol, sayfa, ham, bm25(parcalar) AS puan FROM parcalar WHERE parcalar MATCH ? "
                        "ORDER BY puan LIMIT ?", (sorgu, sinir)).fetchall()
                    if not satirlar and len(kelimeler) > 1 and not veya:
                        sorgu = " OR ".join(f'"{k}"*' for k in kelimeler)
                        satirlar = self.db.execute(
                            "SELECT yol, sayfa, ham, bm25(parcalar) AS puan FROM parcalar WHERE parcalar MATCH ? "
                            "ORDER BY puan LIMIT ?", (sorgu, sinir)).fetchall()
                except sqlite3.OperationalError:
                    satirlar = []
            else:
                kosul = (" OR " if veya else " AND ").join("metin LIKE ?" for _ in kelimeler)
                satirlar = self.db.execute(f"SELECT yol, sayfa, ham, 0 AS puan FROM parcalar WHERE {kosul} LIMIT ?",
                                           tuple(f"%{k}%" for k in kelimeler) + (sinir,)).fetchall()
        sonuc = [dict(r) for r in satirlar]
        if yollar is not None:
            sonuc = [r for r in sonuc if r["yol"] in yollar]
        return sonuc

    def ara(self, sorgu, uzantilar=None, aralik=None, alan=None, sinir=10, sadece_klasor=False, icerik_ile=True):
        """Ad + içerik + tarih ile arama. Dönüş: [{yol, ad, uzanti, klasor, mtime, puan, eslesme, alinti, sayfa}]"""
        s = sade(sorgu)
        tokenler = [t for t in s.split() if t not in DOLGU and len(t) > 1]
        if uzantilar is None:
            uzantilar = set()
            for t in tokenler:
                for k, v in TUR_IPUCU.items():
                    if t.startswith(k):
                        uzantilar |= v
        gerekli = [t for t in tokenler if not t.startswith(TUR_KELIME)]
        tur_kokleri = {k for t in tokenler for k in TUR_KELIME if t.startswith(k)}
        if not gerekli:  # yalnızca "katalog bul" gibi: tür kelimesi adda aranır
            gerekli = [t for t in tokenler if t.startswith(("katalog", "foy", "tds", "brosur"))]
        kosul, par = ["klasor_mu=?"], [1 if sadece_klasor else 0]
        aktif = self.aktif_kokler()  # listeden çıkarılmış klasörlerin eski kayıtları aranmaz
        if aktif:
            kosul.append(f"(kutuphane=1 OR kok IN ({','.join('?' * len(aktif))}))")
            par += aktif
        else:
            kosul.append("kutuphane=1")
        if aralik:
            b = dt.datetime.combine(aralik[0], dt.time.min).timestamp()
            e = dt.datetime.combine(aralik[1], dt.time.max).timestamp()
            kosul.append("mtime BETWEEN ? AND ?")
            par += [b, e]
        if alan:
            kosul.append("alan=?")
            par.append(alan)
        with self._kilit:
            satirlar = [dict(r) for r in self.db.execute(
                f"SELECT * FROM dosyalar WHERE {' AND '.join(kosul)}", par)]
        adaylar = {}
        for r in satirlar:
            ad_t = (r["ad_sade"] or "").split()
            if gerekli:
                kq, ka = _kapsama(gerekli, ad_t)
                if kq < 0.5:
                    continue
                puan = kq + 0.15 * ka
            else:
                puan = 0.4
            if uzantilar:
                puan += 0.25 if r["uzanti"] in uzantilar else -0.4
            if tur_kokleri and any(k in (r["ad_sade"] or "") for k in tur_kokleri):
                puan += 0.1  # adında "katalog/föy/tds" geçen dosya biraz öne
            adaylar[r["yol"]] = dict(r, puan=puan, eslesme="ad", alinti=None, sayfa=None)
        if icerik_ile and gerekli and not sadece_klasor:
            # Belge düzeyinde: kelimeler belgenin farklı sayfalarında ya da adında geçebilir
            bulunan = self._icerik_ara(gerekli, sinir=600, veya=True)
            belge = {}
            for b in bulunan:
                ham_s = sade(b["ham"])
                vurus = {g for g in gerekli if _gecer(g, ham_s)}
                e = belge.setdefault(b["yol"], {"vurus": set(), "en": None, "en_n": -1})
                e["vurus"] |= vurus
                n = sum(_agirlik(g) for g in vurus)
                if n > e["en_n"]:
                    e["en"], e["en_n"] = b, n
            if belge:
                with self._kilit:
                    ust = {r["yol"]: dict(r) for r in self.db.execute(
                        f"SELECT * FROM dosyalar WHERE yol IN ({','.join('?' * len(belge))})", tuple(belge))}
                toplam = sum(_agirlik(g) for g in gerekli)
                for yol, e in belge.items():
                    r = ust.get(yol)
                    if not r or (not r.get("kutuphane") and r.get("kok") not in aktif):
                        continue
                    if aralik and not (dt.datetime.combine(aralik[0], dt.time.min).timestamp() <= (r["mtime"] or 0)
                                       <= dt.datetime.combine(aralik[1], dt.time.max).timestamp()):
                        continue
                    if alan and r.get("alan") != alan:
                        continue
                    ad_s = r.get("ad_sade") or ""
                    vurus = e["vurus"] | {g for g in gerekli if _gecer(g, ad_s)}
                    kapsam = sum(_agirlik(g) for g in vurus) / toplam
                    if kapsam < 0.5 or (any(g.isdigit() for g in gerekli) and
                                        not all(g in vurus for g in gerekli if g.isdigit())):
                        continue  # sayı sorulduysa belgede mutlaka geçmeli
                    b = e["en"]
                    puan = 0.35 + 0.5 * kapsam
                    if uzantilar:
                        puan += 0.2 if r["uzanti"] in uzantilar else -0.3
                    alinti = alinti_bul(b["ham"], gerekli)
                    if yol in adaylar:
                        adaylar[yol]["puan"] += 0.3 * kapsam
                        adaylar[yol]["eslesme"] = "ad+içerik"
                        adaylar[yol]["alinti"] = alinti
                        adaylar[yol]["sayfa"] = b["sayfa"]
                    else:
                        adaylar[yol] = dict(r, puan=puan, eslesme="içerik", alinti=alinti, sayfa=b["sayfa"])
        if not adaylar:
            return []
        en_yeni = max((a["mtime"] or 0) for a in adaylar.values()) or 1
        for a in adaylar.values():
            a["puan"] += 0.08 * ((a["mtime"] or 0) / en_yeni) ** 50
        sirali = sorted(adaylar.values(), key=lambda a: (round(a["puan"], 2), a["mtime"] or 0), reverse=True)
        return sirali[:sinir]

    def _aktif_kosul(self):
        aktif = self.aktif_kokler()
        if not aktif:
            return "0", []
        return f"kok IN ({','.join('?' * len(aktif))})", aktif

    def son_degisenler(self, adet=5, uzantilar=None):
        uzantilar = uzantilar or (icerik.BELGE_UZANTI | {".psd", ".ai", ".indd", ".mp4", ".mov"})
        k, par = self._aktif_kosul()
        with self._kilit:
            r = self.db.execute(
                f"SELECT * FROM dosyalar WHERE klasor_mu=0 AND {k} AND uzanti IN ({','.join('?' * len(uzantilar))}) "
                "ORDER BY mtime DESC LIMIT ?", tuple(par) + tuple(uzantilar) + (adet,)).fetchall()
        return [dict(x) for x in r]

    def degisen_dosyalar(self, bas, bit, sinir=50):
        b = dt.datetime.combine(bas, dt.time.min).timestamp()
        e = dt.datetime.combine(bit, dt.time.max).timestamp()
        with self._kilit:
            k, par = self._aktif_kosul()
            r = self.db.execute(f"SELECT * FROM dosyalar WHERE klasor_mu=0 AND {k} AND mtime BETWEEN ? AND ? "
                                "ORDER BY mtime DESC LIMIT ?", tuple(par) + (b, e, sinir)).fetchall()
        return [dict(x) for x in r]

    def dosya(self, yol):
        with self._kilit:
            r = self.db.execute("SELECT * FROM dosyalar WHERE yol=?", (yol,)).fetchone()
        return dict(r) if r else None

    def parcalar(self, yol):
        with self._kilit:
            return [dict(r) for r in self.db.execute("SELECT sayfa, ham FROM parcalar WHERE yol=? ORDER BY rowid", (yol,))]

    def istatistik(self):
        with self._kilit:
            toplam = self.db.execute("SELECT count(*) FROM dosyalar WHERE klasor_mu=0").fetchone()[0]
            icerikli = self.db.execute("SELECT count(*) FROM dosyalar WHERE icerik_durum='var'").fetchone()[0]
        return dict(self.durum, toplam=toplam, icerikli=icerikli, fts=self.fts, pasif=self.pasif_kayit_sayisi(),
                    klasor_sayisi=len(self.klasorler()))

    def proje_klasor_onerileri(self, proje, sinir=5):
        """Proje adına en çok benzeyen klasörler (öneri; otomatik bağlanmaz)."""
        try:
            import json
            kw = json.loads(proje.get("anahtar_kelimeler") or "{}")
            ana = kw.get("ana", []) if isinstance(kw, dict) else kw
        except Exception:
            ana = []
        sorgular = [proje["ad"]] + ana[:2]
        gorulen, sonuc = set(), []
        for s in sorgular:
            for r in self.ara(s, sadece_klasor=True, sinir=3, icerik_ile=False):
                if r["yol"] not in gorulen and r["puan"] >= 0.9:
                    gorulen.add(r["yol"])
                    sonuc.append(r)
        return sonuc[:sinir]


def _agirlik(g):
    return 2 if g.isdigit() else 1


def _gecer(g, metin_sade):
    if g.isdigit():
        return re.search(rf"(?<![0-9]){g}(?![0-9])", metin_sade) is not None
    return g[:5] in metin_sade


def alinti_bul(ham, kelimeler, uzunluk=220):
    """Parçadan, aranan kelimelerin geçtiği en iyi cümleyi/satırı seçer."""
    satirlar = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", ham or "") if s.strip()]
    en, en_puan = None, -1
    for s in satirlar:
        ss = sade(s)
        puan = sum(_agirlik(k) for k in kelimeler if _gecer(k, ss)) + (0.1 if re.search(r"\d", s) else 0)
        if puan > en_puan:
            en, en_puan = s, puan
    en = en or (ham or "")[:uzunluk]
    return en if len(en) <= uzunluk else en[:uzunluk].rsplit(" ", 1)[0] + "…"


def kelime_eslesir(a, b):
    return _kelime_eslesir(a, b)
