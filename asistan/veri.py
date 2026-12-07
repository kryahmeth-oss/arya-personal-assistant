"""ARYA'nın yerel veritabanı (SQLite): hafıza kayıtları, projeler, görevler, fikirler,
olay günlüğü, raporlar, kilitli dosyalar, içerik planı ve toplantılar.

- Her şey bu bilgisayarda, veri/arya.db dosyasındadır.
- Silme işlemleri önce çöp kutusuna gider (silindi=1); geri alınabilir.
- Şema değişiklikleri sürüm numarasıyla, önce yedek alınarak yapılır."""

import base64
import datetime as dt
import io
import os
import json
import logging
import shutil
import sqlite3
import threading
import zipfile
from pathlib import Path

from .turkce import sade
from .yollar import KOK

log = logging.getLogger("arya.veri")

VERI_KLASORU = KOK / "veri"
DB_YOLU = VERI_KLASORU / "arya.db"
YEDEK_KLASORU = KOK / "yedekler"
SEMA_SURUMU = 5

KATEGORILER = {
    "profil": "Kullanıcı profili", "aliskanlik": "Çalışma alışkanlıkları", "mesleki": "Mesleki bilgiler",
    "not": "Kişisel notlar", "karar": "Önemli kararlar", "teknik": "Teknik bilgiler",
    "dosya": "Dosya ve klasör ilişkileri", "tercih": "Program kullanım tercihleri",
    "alisveris": "Alışveriş", "arastirma": "Araştırma", "hatirlatma": "Hatırlatmalar", "kisisel": "Kişisel",
}
DOGRULAMA = {"kullanici": "Senin söylediğin", "dogrulanmis": "Doğrulanmış belge", "tahmin": "ARYA'nın çıkarımı"}

SEMA = """
CREATE TABLE IF NOT EXISTS meta (anahtar TEXT PRIMARY KEY, deger TEXT);
CREATE TABLE IF NOT EXISTS projeler (
  id INTEGER PRIMARY KEY, ad TEXT NOT NULL, kategori TEXT, alan TEXT DEFAULT 'is', aciklama TEXT,
  kurum TEXT, baslangic TEXT, son_calisma TEXT, durum TEXT DEFAULT 'belirsiz', oncelik INTEGER DEFAULT 2,
  anahtar_kelimeler TEXT DEFAULT '[]', klasorler TEXT DEFAULT '[]', son_ozet TEXT, korunacaklar TEXT,
  kaynak TEXT, ara_metni TEXT, olusturma TEXT, guncelleme TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS kayitlar (
  id INTEGER PRIMARY KEY, kategori TEXT NOT NULL, baslik TEXT, icerik TEXT NOT NULL, proje_id INTEGER,
  proje_tahmin INTEGER DEFAULT 0, alan TEXT DEFAULT 'is', kaynak TEXT, dogrulama TEXT DEFAULT 'kullanici',
  oncelik INTEGER DEFAULT 2, gecici_bitis TEXT, etiketler TEXT, ara_metni TEXT,
  olusturma TEXT, guncelleme TEXT, silindi INTEGER DEFAULT 0, gizli TEXT);
CREATE TABLE IF NOT EXISTS fikirler (
  id INTEGER PRIMARY KEY, baslik TEXT NOT NULL, aciklama TEXT, proje_id INTEGER, proje_tahmin INTEGER DEFAULT 0,
  durum TEXT DEFAULT 'yeni', gelistirme_notlari TEXT, alan TEXT DEFAULT 'is', kaynak TEXT, ara_metni TEXT,
  olusturma TEXT, guncelleme TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS gorevler (
  id INTEGER PRIMARY KEY, baslik TEXT NOT NULL, aciklama TEXT, proje_id INTEGER, proje_tahmin INTEGER DEFAULT 0,
  durum TEXT DEFAULT 'acik', oncelik INTEGER DEFAULT 2, son_tarih TEXT, tahmini_dk INTEGER, bekleyen TEXT,
  bagimli_gorev INTEGER, bugun INTEGER DEFAULT 0, alan TEXT DEFAULT 'is', kaynak TEXT, ara_metni TEXT,
  olusturma TEXT, guncelleme TEXT, tamamlanma TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS olaylar (
  id INTEGER PRIMARY KEY, zaman TEXT NOT NULL, tur TEXT NOT NULL, aciklama TEXT, proje_id INTEGER,
  dosya TEXT, kaynak TEXT DEFAULT 'sistem');
CREATE INDEX IF NOT EXISTS olaylar_zaman ON olaylar(zaman);
CREATE TABLE IF NOT EXISTS raporlar (
  id INTEGER PRIMARY KEY, tur TEXT NOT NULL, tarih TEXT NOT NULL, ozet TEXT, icerik TEXT, olusturma TEXT);
CREATE TABLE IF NOT EXISTS proje_dosyalari (
  proje_id INTEGER NOT NULL, yol TEXT NOT NULL, kaynak TEXT DEFAULT 'kullanici', eklenme TEXT,
  PRIMARY KEY (proje_id, yol));
CREATE TABLE IF NOT EXISTS kilitler (
  id INTEGER PRIMARY KEY, yol TEXT NOT NULL, ad TEXT, sha256 TEXT, boyut INTEGER, mtime REAL, metin TEXT,
  hucreler TEXT, proje_id INTEGER, notlar TEXT, onay_tarihi TEXT, kopya_yolu TEXT, son_kontrol TEXT,
  son_durum TEXT, son_bildirilen_sha TEXT, aktif INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS kutuphane (
  id INTEGER PRIMARY KEY, yol TEXT NOT NULL UNIQUE, ad TEXT, guven INTEGER DEFAULT 3, surum TEXT,
  proje_id INTEGER, eklenme TEXT, notlar TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS icerik_plani (
  id INTEGER PRIMARY KEY, tarih TEXT NOT NULL, baslik TEXT NOT NULL, kanal TEXT, adim TEXT DEFAULT 'tasarim',
  notlar TEXT, ozel_gun TEXT, olusturma TEXT, guncelleme TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS toplantilar (
  id INTEGER PRIMARY KEY, baslik TEXT, proje_id INTEGER, baslangic TEXT, bitis TEXT, kararlar TEXT,
  yapilacaklar TEXT, sorumlular TEXT, tarihler TEXT, takip TEXT, notlar TEXT);
CREATE TABLE IF NOT EXISTS sohbet (
  id INTEGER PRIMARY KEY, zaman TEXT NOT NULL, rol TEXT NOT NULL, metin TEXT, kanal TEXT, motor TEXT,
  durum TEXT, ek TEXT);
CREATE INDEX IF NOT EXISTS sohbet_zaman ON sohbet(zaman);
CREATE TABLE IF NOT EXISTS proje_baglantilari (
  id INTEGER PRIMARY KEY, proje_id INTEGER, grup TEXT, yol TEXT NOT NULL, tur TEXT DEFAULT 'klasor',
  guven REAL DEFAULT 0, kaynak TEXT DEFAULT 'kesif', onay INTEGER DEFAULT 0, son_degisim REAL,
  dosya_sayisi INTEGER, ozet TEXT, eklenme TEXT, UNIQUE (proje_id, yol));
CREATE TABLE IF NOT EXISTS gelistirme (
  id INTEGER PRIMARY KEY, ad TEXT, yol TEXT UNIQUE, teknoloji TEXT, surum TEXT, son_degisim REAL, git_son TEXT,
  son_rapor TEXT, son_rapor_ozet TEXT, test_raporu TEXT, yedekler TEXT, son_dosyalar TEXT, proje_id INTEGER,
  guncelleme TEXT);
CREATE TABLE IF NOT EXISTS evrak (
  id INTEGER PRIMARY KEY, ad TEXT, yol TEXT, kaynak_yol TEXT, sha256 TEXT, boyut INTEGER, tur TEXT, metin TEXT,
  okundu INTEGER DEFAULT 0, ozet TEXT, proje_id INTEGER, eklenme TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ajanda (
  id TEXT PRIMARY KEY, tarih TEXT, saat TEXT, kurum TEXT, kisi TEXT, tur TEXT, yer TEXT, durum TEXT,
  oncelik TEXT, notlar TEXT, sonuc TEXT, kaynak_dosya TEXT, alinma TEXT);
CREATE TABLE IF NOT EXISTS yasam (
  id INTEGER PRIMARY KEY, modul TEXT NOT NULL, tarih TEXT, baslik TEXT, km INTEGER, tutar REAL, notlar TEXT,
  olusturma TEXT, silindi INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS hatirlatmalar (
  id INTEGER PRIMARY KEY, kimlik TEXT UNIQUE, tur TEXT, mesaj TEXT, bitis REAL, durum TEXT DEFAULT 'bekliyor',
  tekrar TEXT, olusturma REAL, guncelleme REAL, tetiklenme REAL, tamamlanma REAL, ertele_sayisi INTEGER DEFAULT 0,
  kaynak TEXT, proje_id INTEGER, ilk_bitis REAL);
CREATE INDEX IF NOT EXISTS hatirlatma_durum ON hatirlatmalar(durum, bitis);
CREATE TABLE IF NOT EXISTS komut_ogrenme (
  id INTEGER PRIMARY KEY, kalip TEXT UNIQUE, niyet TEXT, sayi INTEGER DEFAULT 1, olusturma TEXT, son_kullanim TEXT);
CREATE TABLE IF NOT EXISTS kreatif (
  id INTEGER PRIMARY KEY, grup TEXT, yol TEXT UNIQUE, ad TEXT, tur TEXT, oran TEXT, dil TEXT, sure_sn REAL,
  surum TEXT, son_degisim REAL, proje_id INTEGER, guncelleme TEXT);
"""

ARA_ALANLARI = {
    "projeler": ("ad", "aciklama", "kurum", "son_ozet"),
    "kayitlar": ("baslik", "icerik", "etiketler"),
    "fikirler": ("baslik", "aciklama", "gelistirme_notlari"),
    "gorevler": ("baslik", "aciklama", "bekleyen"),
}
TABLOLAR = {"projeler", "kayitlar", "fikirler", "gorevler", "olaylar", "raporlar", "proje_dosyalari",
            "kilitler", "kutuphane", "icerik_plani", "toplantilar", "meta", "sohbet", "proje_baglantilari",
            "gelistirme", "evrak", "ajanda", "yasam", "kreatif", "hatirlatmalar", "komut_ogrenme"}


def simdi():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def bugun():
    return dt.date.today().isoformat()


class Veri:
    def __init__(self, yol=None):
        self.yol = Path(yol or DB_YOLU)
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        # Varsayılan veritabanının yedekleri ARYA klasöründeki yedekler\; başka bir veritabanınınki (doğrulama,
        # test) kendi klasörünün yanındaki yedekler\ klasörüne gider — gerçek yedek klasörüne karışmaz.
        varsayilan = yol is None or Path(yol) == DB_YOLU
        self.yedek_klasoru = YEDEK_KLASORU if varsayilan else self.yol.parent.parent / "yedekler"
        self.kok = KOK if varsayilan else self.yol.parent.parent  # yedeğe girecek ayar/JSON dosyalarının klasörü
        yeni = not self.yol.exists()
        self._kilit = threading.RLock()
        self.db = sqlite3.connect(str(self.yol), check_same_thread=False, timeout=15)
        self.db.row_factory = sqlite3.Row
        with self._kilit:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("PRAGMA foreign_keys=ON")
        self._sema(yeni)

    # ---------------- Şema ----------------
    def _sema(self, yeni):
        with self._kilit:
            self.db.executescript(SEMA)
            surum = self.meta("sema_surumu")
            if surum is None:
                self.meta_yaz("sema_surumu", str(SEMA_SURUMU))
                self.meta_yaz("olusturma", simdi())
            elif int(surum) < SEMA_SURUMU:
                try:
                    self.yedekle(neden=f"sema_{surum}_to_{SEMA_SURUMU}")
                except Exception as e:  # sütun eklemek veri silmez; yedek alınamasa da güncelleme sürer
                    log.warning("Şema güncellemesi öncesi yedek alınamadı: %s", type(e).__name__)
                self.meta_yaz("sema_surumu", str(SEMA_SURUMU))
            if "kategori" not in {r[1] for r in self.db.execute("PRAGMA table_info(fikirler)")}:
                self.db.execute("ALTER TABLE fikirler ADD COLUMN kategori TEXT")  # sürüm 3: fikir kategorisi
            sutunlar = {r[1] for r in self.db.execute("PRAGMA table_info(kayitlar)")}
            if "gizli" not in sutunlar:  # sürüm 2: hassas notların şifreli hâli
                self.db.execute("ALTER TABLE kayitlar ADD COLUMN gizli TEXT")
            # sürüm 4: Bilgi Kütüphanesi'nde belge KEŞFİ ile kullanıcı ONAYI ayrı. Keşifle eklenen belge onaylı sayılmaz.
            ku = {r[1] for r in self.db.execute("PRAGMA table_info(kutuphane)")}
            if "onay_durumu" not in ku:
                self.db.execute("ALTER TABLE kutuphane ADD COLUMN onay_durumu TEXT DEFAULT 'kesfedildi'")
                self.db.execute("ALTER TABLE kutuphane ADD COLUMN onay_tarihi TEXT")
                self.db.execute("ALTER TABLE kutuphane ADD COLUMN belge_tarihi TEXT")
                # ARYA 3 kurulumu katalogları "yüksek güven" ile eklemişti: onay kullanıcıya ait, keşif seviyesine çek
                self.db.execute("UPDATE kutuphane SET guven=2, onay_durumu='kesfedildi' WHERE guven>=3 "
                                "AND COALESCE(onay_durumu,'kesfedildi')='kesfedildi'")
            # ARYA 5.4.2: hatırlatmanın zamanı gelince söyleyeceği özel söz (boşsa eski davranış)
            if "soz" not in {r[1] for r in self.db.execute("PRAGMA table_info(hatirlatmalar)")}:
                self.db.execute("ALTER TABLE hatirlatmalar ADD COLUMN soz TEXT")
            self.db.commit()

    def meta(self, anahtar, varsayilan=None):
        with self._kilit:
            r = self.db.execute("SELECT deger FROM meta WHERE anahtar=?", (anahtar,)).fetchone()
        return r["deger"] if r else varsayilan

    def meta_yaz(self, anahtar, deger):
        with self._kilit:
            self.db.execute("INSERT INTO meta(anahtar, deger) VALUES(?, ?) "
                            "ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger", (anahtar, deger))
            self.db.commit()

    # ---------------- Genel CRUD ----------------
    @staticmethod
    def _ara_metni(tablo, alanlar):
        parca = [str(alanlar.get(a) or "") for a in ARA_ALANLARI.get(tablo, ())]
        return sade(" ".join(parca))

    def ekle(self, tablo, **alanlar):
        assert tablo in TABLOLAR
        zaman = simdi()
        if tablo in ARA_ALANLARI:
            alanlar.setdefault("olusturma", zaman)
            alanlar.setdefault("guncelleme", zaman)
            alanlar["ara_metni"] = self._ara_metni(tablo, alanlar)
        elif tablo in ("icerik_plani",):
            alanlar.setdefault("olusturma", zaman)
            alanlar.setdefault("guncelleme", zaman)
        anahtarlar = list(alanlar)
        with self._kilit:
            imlec = self.db.execute(
                f"INSERT INTO {tablo} ({', '.join(anahtarlar)}) VALUES ({', '.join('?' * len(anahtarlar))})",
                [self._sakla(alanlar[a]) for a in anahtarlar])
            self.db.commit()
            return imlec.lastrowid

    @staticmethod
    def _sakla(deger):
        if isinstance(deger, (list, dict)):
            return json.dumps(deger, ensure_ascii=False)
        return deger

    def getir(self, tablo, kimlik):
        assert tablo in TABLOLAR
        with self._kilit:
            r = self.db.execute(f"SELECT * FROM {tablo} WHERE id=?", (kimlik,)).fetchone()
        return dict(r) if r else None

    def guncelle(self, tablo, kimlik, **alanlar):
        assert tablo in TABLOLAR
        if not alanlar:
            return
        if tablo in ARA_ALANLARI or tablo == "icerik_plani":
            alanlar["guncelleme"] = simdi()
        if tablo in ARA_ALANLARI:
            mevcut = self.getir(tablo, kimlik) or {}
            mevcut.update(alanlar)
            alanlar["ara_metni"] = self._ara_metni(tablo, mevcut)
        with self._kilit:
            self.db.execute(f"UPDATE {tablo} SET {', '.join(f'{a}=?' for a in alanlar)} WHERE id=?",
                            [self._sakla(v) for v in alanlar.values()] + [kimlik])
            self.db.commit()

    def sil(self, tablo, kimlik):
        """Çöp kutusuna taşır (geri alınabilir)."""
        self.guncelle(tablo, kimlik, silindi=1)

    def geri_al(self, tablo, kimlik):
        self.guncelle(tablo, kimlik, silindi=0)

    def kalici_sil(self, tablo, kimlik):
        """Yalnızca çöp kutusundaki kayıt için; arayüzde ayrıca onay istenir."""
        with self._kilit:
            self.db.execute(f"DELETE FROM {tablo} WHERE id=? AND silindi=1", (kimlik,))
            self.db.commit()

    def sorgu(self, sql, parametre=()):
        with self._kilit:
            return [dict(r) for r in self.db.execute(sql, parametre).fetchall()]

    def calistir(self, sql, parametre=()):
        with self._kilit:
            self.db.execute(sql, parametre)
            self.db.commit()

    def listele(self, tablo, kosul="1=1", parametre=(), sira="id DESC", sinir=200, silinenler=False):
        assert tablo in TABLOLAR
        sil = "" if tablo not in ARA_ALANLARI and tablo not in ("icerik_plani", "kutuphane") else \
            (" AND silindi=1" if silinenler else " AND silindi=0")
        return self.sorgu(f"SELECT * FROM {tablo} WHERE ({kosul}){sil} ORDER BY {sira} LIMIT ?",
                          tuple(parametre) + (sinir,))

    def ara(self, tablo, metin, kosul="1=1", parametre=(), sinir=50):
        """Türkçe karakterden bağımsız basit arama: tüm kelimeler geçmeli."""
        kelimeler = [k for k in sade(metin).split() if len(k) > 1]
        if not kelimeler:
            return self.listele(tablo, kosul, parametre, sinir=sinir)
        ek = " AND ".join("ara_metni LIKE ?" for _ in kelimeler)
        return self.listele(tablo, f"({kosul}) AND {ek}", tuple(parametre) + tuple(f"%{k[:6]}%" for k in kelimeler),
                            sinir=sinir)

    # ---------------- Olay günlüğü ----------------
    def olay(self, tur, aciklama, proje_id=None, dosya=None, kaynak="sistem"):
        try:
            self.ekle("olaylar", zaman=simdi(), tur=tur, aciklama=aciklama, proje_id=proje_id, dosya=dosya,
                      kaynak=kaynak)
            if proje_id:
                self.calistir("UPDATE projeler SET son_calisma=? WHERE id=?", (simdi(), proje_id))
        except Exception:
            log.exception("Olay yazılamadı")

    # ---------------- Yedekleme / dışa-içe aktarma ----------------
    YEDEK_DOSYALARI = ("ayarlar.json", "durum.json", "gunluk.json", "ozel_gunler.json", "rutinler.json", "hafiza.json")

    def _db_kopyasi(self):
        """arya.db'nin tutarlı bir kopyasını (online backup API) bayt olarak döndürür."""
        gecici = self.yol.parent / f"_kopya_{os.getpid()}_{threading.get_ident()}.db"
        try:
            with self._kilit:
                hedef_db = sqlite3.connect(str(gecici))
                self.db.backup(hedef_db)
                hedef_db.close()
            return gecici.read_bytes()
        finally:
            gecici.unlink(missing_ok=True)

    def _zip_bayt(self, db_bayt, tasinabilir=False, dosyalar=None):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("veri/arya.db", db_bayt)
            for ad in (self.YEDEK_DOSYALARI if dosyalar is None else dosyalar):
                p = self.kok / ad
                if p.exists():
                    z.write(p, ad)
            z.writestr("ARYA_YEDEK.json", json.dumps({"uygulama": "ARYA", "sema": SEMA_SURUMU, "zaman": simdi(),
                                                      "tasinabilir": tasinabilir}, ensure_ascii=False))
        return tampon.getvalue()

    def yedekle(self, hedef_klasor=None, neden="elle"):
        """Şifreli yedek: arya.db + ayar dosyaları zip'lenir, zip Windows DPAPI ile şifrelenir (.aryayedek).
        Şifreleme yapılamazsa yedek ALINMAZ (SifrelemeHatasi). Yedek açılıp doğrulanır; eski yedeklere dokunulmaz."""
        from .guvenlik import dpapi_paketle
        hedef_klasor = Path(hedef_klasor or self.yedek_klasoru)
        hedef_klasor.mkdir(parents=True, exist_ok=True)
        damga = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        paket = dpapi_paketle(self._zip_bayt(self._db_kopyasi()))
        yol = hedef_klasor / f"arya_hafiza_{damga}_{neden}.aryayedek"
        gecici = yol.with_suffix(".yaziliyor")
        gecici.write_bytes(paket)
        os.replace(gecici, yol)  # mevcut bir dosyanın üzerine yazılmaz: ad saniyeye kadar benzersiz
        dogru = self.yedek_dogrula(yol, gecici_klasor=self.yol.parent)
        self.meta_yaz("son_yedek", simdi())
        return yol, dogru

    @staticmethod
    def _yedek_zip_bayt(yol, parola=None):
        """Yedek dosyasını zip baytlarına çevirir: .zip (eski, şifresiz), .aryayedek (DPAPI), .aryatasi (parola)."""
        from .guvenlik import dpapi_ac, parola_ile_coz
        ham = Path(yol).read_bytes()
        if ham.startswith(b"PK"):
            return ham
        if ham.startswith(b"ARYAPW1\n"):
            if not parola:
                raise ValueError("Bu dosya parolayla korunuyor; parola gerekli")
            return parola_ile_coz(ham, parola)
        return dpapi_ac(ham)

    @classmethod
    def yedek_dogrula(cls, yol, parola=None, gecici_klasor=None):
        """Yedeği gerçekten açıp (gerekirse şifresini çözüp) veritabanının bütünlüğünü kontrol eder."""
        gecici_klasor = Path(gecici_klasor or VERI_KLASORU)
        gecici_klasor.mkdir(parents=True, exist_ok=True)
        gecici = gecici_klasor / f"_dogrulama_{os.getpid()}_{threading.get_ident()}.db"
        try:
            with zipfile.ZipFile(io.BytesIO(cls._yedek_zip_bayt(yol, parola))) as z:
                if z.testzip() is not None:
                    return False
                veri = z.read("veri/arya.db")
            gecici.write_bytes(veri)
            c = sqlite3.connect(str(gecici))
            try:
                sonuc = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                c.execute("SELECT count(*) FROM kayitlar").fetchone()
            finally:
                c.close()
            return sonuc
        except Exception as e:
            log.warning("Yedek doğrulanamadı: %s", type(e).__name__)
            return False
        finally:
            gecici.unlink(missing_ok=True)

    def ice_aktar(self, yol, parola=None):
        """Bir yedeği geri yükler. Önce doğrular, sonra mevcut hâlin (şifreli) yedeğini alır, sonra SQLite
        backup API ile tek işlemde aktarır. Ayar dosyalarına dokunmaz. Taşınabilir pakette çözülmüş hassas
        notlar bu bilgisayarın DPAPI'siyle yeniden şifrelenir."""
        if not self.yedek_dogrula(yol, parola, gecici_klasor=self.yol.parent):
            raise ValueError("Yedek dosyası bozuk, parola yanlış ya da ARYA yedeği değil.")
        onceki, onceki_dogru = self.yedekle(neden="ice_aktarma_oncesi")
        if not onceki_dogru:
            raise ValueError("Geri yüklemeden önce alınan güvenlik yedeği doğrulanamadı; işlem yapılmadı.")
        with zipfile.ZipFile(io.BytesIO(self._yedek_zip_bayt(yol, parola))) as z:
            veri = z.read("veri/arya.db")
        gecici = self.yol.parent / f"_ice_{os.getpid()}.db"
        gecici.write_bytes(veri)
        try:
            kaynak = sqlite3.connect(str(gecici))
            self._tasima_sifrele(kaynak)
            with self._kilit:
                kaynak.backup(self.db)
            kaynak.close()
        finally:
            gecici.unlink(missing_ok=True)
        self._sema(False)
        return onceki

    @staticmethod
    def _tasima_sifrele(baglanti):
        from .guvenlik import sifrele
        sutunlar = {r[1] for r in baglanti.execute("PRAGMA table_info(kayitlar)")}
        if "gizli" not in sutunlar:
            return
        for kid, paket in baglanti.execute("SELECT id, gizli FROM kayitlar WHERE gizli LIKE 'tasima:%'").fetchall():
            acik = base64.b64decode(paket.split(":", 1)[1]).decode("utf-8")
            baglanti.execute("UPDATE kayitlar SET gizli=? WHERE id=?", (sifrele(acik), kid))
        baglanti.commit()

    def tasinabilir_disa_aktar(self, hedef, parola, alan=None):
        """Başka bilgisayara taşınabilen, parolayla şifreli paket (.aryatasi). DPAPI ile şifreli notlar çözülüp
        paketin kendi parolalı şifrelemesinin içine alınır. alan='is' ya da 'kisisel' verilirse yalnızca o alan."""
        from .guvenlik import coz, parola_ile_sifrele
        gecici = self.yol.parent / f"_tasi_{os.getpid()}.db"
        gecici.write_bytes(self._db_kopyasi())
        try:
            c = sqlite3.connect(str(gecici))
            for kid, paket in c.execute("SELECT id, gizli FROM kayitlar WHERE gizli IS NOT NULL").fetchall():
                acik = coz(paket)
                c.execute("UPDATE kayitlar SET gizli=? WHERE id=?",
                          ("tasima:" + base64.b64encode(acik.encode("utf-8")).decode("ascii"), kid))
            if alan in ("is", "kisisel"):
                for t in ("kayitlar", "fikirler", "gorevler", "projeler"):
                    c.execute(f"DELETE FROM {t} WHERE COALESCE(alan,'is') != ?", (alan,))
                c.execute("DELETE FROM olaylar WHERE proje_id IS NOT NULL AND proje_id NOT IN (SELECT id FROM projeler)")
            c.commit()
            c.execute("VACUUM")
            c.close()
            # Yalnızca "iş" alanı taşınırken kişisel JSON dosyaları (doğum günleri, eski hafıza, rutinler) pakete girmez.
            dosyalar = () if alan == "is" else None
            paket = parola_ile_sifrele(self._zip_bayt(gecici.read_bytes(), tasinabilir=True, dosyalar=dosyalar), parola)
        finally:
            gecici.unlink(missing_ok=True)
        hedef = Path(hedef)
        if hedef.exists():
            raise FileExistsError("Bu adla bir dosya zaten var; üzerine yazmıyorum")
        hedef.write_bytes(paket)
        return hedef

    def yedekleri_listele(self):
        if not self.yedek_klasoru.exists():
            return []
        tur = {".zip": "şifresiz (eski)", ".aryayedek": "DPAPI ile şifreli", ".aryatasi": "parolayla şifreli"}
        return sorted(({"ad": p.name, "yol": str(p), "boyut": p.stat().st_size, "tur": tur.get(p.suffix, "?"),
                        "sifreli": p.suffix != ".zip",
                        "zaman": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}
                       for p in self.yedek_klasoru.iterdir() if p.suffix in tur), key=lambda x: x["zaman"], reverse=True)


_tek = None
_tek_kilit = threading.Lock()


def veri():
    """Uygulama genelinde tek veritabanı nesnesi."""
    global _tek
    with _tek_kilit:
        if _tek is None:
            _tek = Veri()
        return _tek


def json_liste(deger):
    try:
        v = json.loads(deger or "[]")
        return v if isinstance(v, list) else []
    except Exception:
        return []


def kopyala_guvenli(kaynak, hedef):
    hedef = Path(hedef)
    hedef.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(kaynak, hedef)
    return hedef
