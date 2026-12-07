"""Windows doğrulama modu: `python arya.py --dogrula`

Gerçek Windows üzerinde ARYA'nın güvenlikle ilgili parçalarını dener. Kişisel verilere dokunmaz:
- Bütün denemeler geçici bir klasörde, geçici bir veritabanıyla yapılır; sonunda bu klasör silinir.
- Gerçek veritabanı, ayarlar, yedekler ve günlükler yalnızca SAYILMAK için okunur (içerik rapora yazılmaz).
- Rapor `kayitlar\\dogrulama_<tarih>.md` dosyasına yazılır; içinde kişisel içerik yoktur.
"""

import datetime as dt
import http.client
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from .yollar import KAYITLAR, KOK, ayarlari_yukle

PENCERESIZ = 0x08000000 if os.name == "nt" else 0


class Rapor:
    def __init__(self):
        self.satirlar = []
        self.gecen = 0
        self.kalan = 0
        self.atlanan = 0

    def baslik(self, metin):
        self.satirlar.append(f"\n## {metin}\n")
        print(f"\n== {metin} ==")

    def sonuc(self, ad, durum, ayrinti=""):
        """durum: True (geçti), False (başarısız), None (bu ortamda denenemedi)."""
        isaret = {True: "GEÇTİ", False: "BAŞARISIZ", None: "DENENEMEDİ"}[durum]
        if durum is True:
            self.gecen += 1
        elif durum is False:
            self.kalan += 1
        else:
            self.atlanan += 1
        self.satirlar.append(f"- **{isaret}** — {ad}" + (f" ({ayrinti})" if ayrinti else ""))
        print(f"  [{isaret}] {ad}" + (f"  ({ayrinti})" if ayrinti else ""))

    def bilgi(self, metin):
        self.satirlar.append(f"- {metin}")
        print("  · " + metin)


def _dene(r, ad, islev):
    try:
        islev()
    except Exception as e:
        r.sonuc(ad, False, f"{type(e).__name__}: {e}")
        traceback.print_exc()


# ------------------------------------------------------------------ bölümler
def ortam(r):
    r.baslik("Ortam")
    r.bilgi(f"İşletim sistemi: {platform.platform()}")
    r.bilgi(f"Python: {sys.version.split()[0]} ({sys.executable})")
    r.sonuc("Windows üzerinde çalışıyor", os.name == "nt", os.name)
    if os.name != "nt":
        return
    edge = [p for p in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")) if os.path.exists(p)]
    r.sonuc("Microsoft Edge bulundu (panel penceresi için)", bool(edge), edge[0] if edge else "yok")
    try:
        c = subprocess.run(["powershell", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"],
                           capture_output=True, timeout=30, creationflags=PENCERESIZ)
        r.sonuc("PowerShell çalışıyor (dosya/klasör seçme pencereleri için)", c.returncode == 0,
                c.stdout.decode("utf-8", "ignore").strip())
    except Exception as e:
        r.sonuc("PowerShell çalışıyor", False, str(e))
    try:
        komut = ("Add-Type -AssemblyName System.Speech; "
                 "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
                 "ForEach-Object { $_.VoiceInfo.Culture.Name + '|' + $_.VoiceInfo.Gender + '|' + $_.VoiceInfo.Name }")
        c = subprocess.run(["powershell", "-NoProfile", "-Command", komut], capture_output=True, timeout=40,
                           creationflags=PENCERESIZ)
        sesler = [s for s in c.stdout.decode("utf-8", "ignore").splitlines() if s.strip()]
        tr = [s for s in sesler if s.lower().startswith("tr")]
        r.sonuc("Yerel (SAPI) ses var — bulut kapalıyken konuşabilir", bool(sesler), f"{len(sesler)} ses")
        r.bilgi("Yerel Türkçe ses: " + (", ".join(s.split("|")[-1] for s in tr) if tr else
                                        "YOK — yerel seslendirme Türkçeyi yabancı sesle okur"))
    except Exception as e:
        r.sonuc("Yerel (SAPI) ses listesi", False, str(e))
    try:
        st = os.stat(KOK / "arya.py")
        r.sonuc("Dosya özniteliği okunabiliyor (bulutta duran dosyaları tanımak için)",
                hasattr(st, "st_file_attributes"), "st_file_attributes")
    except Exception as e:
        r.sonuc("Dosya özniteliği okunabiliyor", False, str(e))


def sifreleme(r):
    r.baslik("Şifreleme (DPAPI ve parolalı paket)")
    from . import guvenlik
    s = guvenlik.oz_dogrulama()
    r.bilgi(f"Şifreleme yöntemi: {s['durum'].get('yontem')}")
    r.sonuc("Test kodlaması kapalı (üretimde 'test:' kullanılmıyor)", not s["durum"].get("test_modu"),
            "ARYA_TEST_SIFRELEME açık!" if s["durum"].get("test_modu") else "")
    if "dpapi_hata" in s:
        r.sonuc("DPAPI ile şifreleme", False, s["dpapi_hata"])
    else:
        r.sonuc("DPAPI ile şifreleme gerçekten yapılıyor", s.get("dpapi_sifrele") == "dpapi2", s.get("dpapi_sifrele"))
        r.sonuc("DPAPI şifrele → çöz aynı metni veriyor", s.get("dpapi_gidis_donus") is True)
        r.sonuc("Şifreli veride düz metin yok", s.get("duz_metin_yok") is True)
        r.sonuc("Büyük veri (300 KB) DPAPI gidiş-dönüş", s.get("buyuk_veri") is True)
    if "parola_hata" in s:
        r.sonuc("Parolalı şifreleme", False, s["parola_hata"])
    else:
        r.sonuc("Parolalı paket şifrele → çöz", s.get("parola_gidis_donus") is True)
        r.sonuc("Yanlış parola reddediliyor", s.get("yanlis_parola_reddedildi") is True)


def veritabani_ve_yedek(r, gecici):
    r.baslik("Yeni veritabanı, şifreli yedek ve geri yükleme (geçici klasörde)")
    from . import veri as vm
    from .guvenlik import coz, maskele, sifrele
    yol = gecici / "veri" / "arya.db"
    v = vm.Veri(yol)
    r.sonuc("Yeni veritabanı oluşturuldu (WAL, şema)", yol.exists() and v.meta("sema_surumu") == str(vm.SEMA_SURUMU),
            f"şema {v.meta('sema_surumu')}")
    gizli_ornek = "Wi-Fi sifresi Dogrulama-" + os.urandom(4).hex()
    gizli = sifrele(gizli_ornek)  # ARYA'nın hassas not yolu: görünen metin maskeli, asıl değer DPAPI ile
    v.ekle("kayitlar", icerik=maskele(gizli_ornek)[0], gizli=gizli, kategori="genel", alan="kisisel",
           ara_metni="wi-fi (gizli)")
    v.ekle("kayitlar", icerik="Şirket notu doğrulama", kategori="genel", alan="is", ara_metni="sirket notu")
    v.ekle("gorevler", baslik="Doğrulama görevi", durum="acik", alan="is")
    v.db.commit()
    ham = yol.read_bytes() + (yol.with_name("arya.db-wal").read_bytes() if yol.with_name("arya.db-wal").exists() else b"")
    r.sonuc("Hassas not veritabanına şifreli yazıldı", gizli.startswith("dpapi") and gizli_ornek.encode() not in ham)
    hedef = gecici / "yedekler"
    yedek, ilk_dogru = v.yedekle(hedef_klasor=hedef, neden="dogrulama")
    ham_yedek = yedek.read_bytes()
    r.sonuc("Yedek şifreli biçimde (.aryayedek) yazıldı", yedek.suffix == ".aryayedek", yedek.name)
    r.sonuc("Yedek dosyasında açık kayıt yok", "Doğrulama görevi".encode() not in ham_yedek and b"SQLite format" not in ham_yedek
            and not ham_yedek.startswith(b"PK"))
    gk = gecici / "gecici"
    r.sonuc("Yedek bütünlüğü doğrulandı (açılıp SQLite integrity_check)",
            ilk_dogru and vm.Veri.yedek_dogrula(yedek, gecici_klasor=gk))
    bozuk = gecici / "bozuk.aryayedek"
    bozuk.write_bytes(ham_yedek[:-40] + os.urandom(40))
    r.sonuc("Bozulmuş yedek reddediliyor", not vm.Veri.yedek_dogrula(bozuk, gecici_klasor=gk))
    try:
        v.ice_aktar(bozuk)
        r.sonuc("Bozuk yedek geri yüklenmiyor (veri korunuyor)", False, "geri yüklemeye izin verdi")
    except Exception:
        sayi = v.sorgu("SELECT COUNT(*) n FROM gorevler")[0]["n"]
        r.sonuc("Bozuk yedek geri yüklenmiyor (veri korunuyor)", sayi == 1)
    v.ekle("gorevler", baslik="Yedekten sonra eklenen", durum="acik")
    v.db.commit()
    onceki = v.ice_aktar(yedek)
    sayi = v.sorgu("SELECT COUNT(*) n FROM gorevler")[0]["n"]
    r.sonuc("Şifreli yedekten geri yükleme", sayi == 1, f"görev sayısı {sayi}")
    r.sonuc("Geri yüklemeden önce mevcut hâlin şifreli yedeği alındı", Path(onceki).exists()
            and Path(onceki).suffix == ".aryayedek" and Path(onceki).parent == hedef)
    r.sonuc("Eski yedeklerin üzerine yazılmadı", yedek.exists() and yedek.read_bytes() == ham_yedek)
    satir = v.sorgu("SELECT gizli FROM kayitlar WHERE gizli IS NOT NULL")
    r.sonuc("Geri yüklenen gizli not çözülebiliyor", bool(satir) and coz(satir[0]["gizli"]) == gizli_ornek)
    tasi = gecici / "tasima.aryatasi"
    v.tasinabilir_disa_aktar(tasi, "Dogrulama-Parolasi-1", alan="is")
    ham_tasi = tasi.read_bytes()
    r.sonuc("Parolalı taşıma paketi şifreli", "Doğrulama".encode() not in ham_tasi and not ham_tasi.startswith(b"PK"))
    r.sonuc("Taşıma paketi doğru parolayla açılıyor",
            vm.Veri.yedek_dogrula(tasi, parola="Dogrulama-Parolasi-1", gecici_klasor=gk))
    r.sonuc("Taşıma paketi yanlış parolayla açılmıyor",
            not vm.Veri.yedek_dogrula(tasi, parola="yanlis-parola-xyz", gecici_klasor=gk))
    v2 = vm.Veri(gecici / "veri2" / "arya.db")
    v2.ice_aktar(tasi, parola="Dogrulama-Parolasi-1")
    alanlar = {x["alan"] for x in v2.sorgu("SELECT alan FROM kayitlar")}
    r.sonuc("Yalnızca 'iş' alanı taşındı (kişisel ayrı kaldı)", alanlar == {"is"}, str(alanlar))
    r.sonuc("Doğrulama gerçek yedek klasörüne dosya yazmadı", v.yedek_klasoru != vm.YEDEK_KLASORU)
    v.db.close()
    v2.db.close()


def atomik_yazma(r, gecici):
    r.baslik("Atomik dosya yazma")
    from .yollar import atomik_yaz
    hedef = gecici / "durum_deneme.json"
    hedef.write_text('{"eski": 1}', encoding="utf-8")
    hatalar = []

    def okuyucu():
        for _ in range(400):
            try:
                json.loads(hedef.read_text(encoding="utf-8"))
            except (ValueError, PermissionError) as e:
                hatalar.append(type(e).__name__)
            except OSError:
                pass

    t = threading.Thread(target=okuyucu)
    t.start()
    for i in range(200):
        atomik_yaz(hedef, json.dumps({"sayi": i, "dolgu": "x" * 2000}))
    t.join()
    son = json.loads(hedef.read_text(encoding="utf-8"))
    r.sonuc("Yazma sırasında okuyan hiç yarım dosya görmedi", not [h for h in hatalar if h == "ValueError"],
            f"{len(hatalar)} okuma hatası")
    r.sonuc("Son yazılan değer kalıcı", son.get("sayi") == 199)
    r.sonuc("Geride geçici dosya kalmadı", not [p for p in gecici.iterdir() if p.name.startswith(".durum_deneme")
                                                 or p.suffix == ".tmp"])


def ag_kapisi(r):
    r.baslik("Çevrimdışı mod: dış ağ isteği yapılmıyor")
    from . import ag
    from .modlar import modlar

    m = modlar()
    baglantilar = []

    def kanca(olay, arg):
        # Bu bölümde panel ya da başka yerel servis çalışmıyor: HER bağlantı (127.0.0.1 üzerindeki bir vekil dahil)
        # ve her urllib isteği dış istek sayılır. Böylece sonuç vekil ayarlarından etkilenmez.
        try:
            if olay == "urllib.Request":
                baglantilar.append("url:" + str(arg[0]).split("?")[0][:60])
            elif olay == "socket.connect":
                adres = arg[1]
                baglantilar.append(str(adres[0] if isinstance(adres, tuple) else adres))
            elif olay == "socket.getaddrinfo":
                baglantilar.append("dns:" + str(arg[0]))
        except Exception:
            baglantilar.append("?")

    # Yerel mod yalnızca bu işlemin belleğinde açılır; durum.json'a yazılmaz (çalışan ARYA etkilenmez).
    m.yerel_mi = lambda: True
    sys.addaudithook(kanca)
    engellenen = []
    try:
        from . import bilgi, brifing, muzik
        from .konusma import Konusmaci
        islemler = [
            ("Hava durumu", lambda: brifing.hava_durumu("İstanbul")),
            ("Döviz kuru", lambda: bilgi.doviz_kurlari()),
            ("YouTube araması", lambda: muzik.youtube_ara("deneme")),
            ("Tarayıcıda Google açma", lambda: ag.tarayici_ac("https://www.google.com/search?q=deneme", "google")),
            ("Vikipedi", lambda: bilgi.vikipedi("Ankara")),
            ("Haberler", lambda: bilgi.haber_basliklari("https://www.aa.com.tr/tr/rss/default?cat=guncel")),
        ]
        for ad, islev in islemler:
            try:
                islev()
            except ag.AgKapali:
                engellenen.append(ad)
            except Exception:
                pass
        k = Konusmaci(ayarlari_yukle())
        k.onbellegi_isit()
        time.sleep(3)  # önbellek iş parçacığına çalışma fırsatı ver; ağa çıkarsa kanca yakalar
        try:
            k._sentezle("ARYA doğrulama cümlesi " + os.urandom(3).hex())  # önbellekte olmayan bir cümle
        except ag.AgKapali:
            engellenen.append("Edge TTS")
        except Exception as e:
            r.bilgi(f"Edge TTS denemesi: {type(e).__name__}")
    finally:
        del m.yerel_mi  # sınıftaki gerçek yöntem geri gelir
    r.bilgi("Engellenen işlemler: " + (", ".join(engellenen) or "-"))
    r.sonuc("Yerel modda hiçbir dış bağlantı açılmadı (Python denetim kancası ile ölçüldü)", not baglantilar,
            ", ".join(sorted(set(baglantilar)))[:200])
    r.sonuc("Yerel modda Google/YouTube açılmadı", "Tarayıcıda Google açma" in engellenen)
    r.sonuc("Yerel modda Edge TTS engellendi", "Edge TTS" in engellenen)
    r.sonuc("Yerel modda YouTube araması engellendi", "YouTube araması" in engellenen)


def panel_http(r, gecici):
    r.baslik("Panel: gerçek HTTP denetimleri (geçici sunucu)")
    from .panel import Panel

    class SahteYonetici:
        def __init__(self):
            self.ayar = {"panel_port": 0}

        def _guvenlik_cevabi(self, e):
            return str(e)

    p = Panel(SahteYonetici())
    p.baslat()

    def iste(yontem, yol, host=None, anahtar=None, govde=None, tur="application/json", koken=None):
        c = http.client.HTTPConnection("127.0.0.1", p.port, timeout=10)
        bas = {"Host": host or f"127.0.0.1:{p.port}"}
        if anahtar is not None:
            bas["X-Arya-Anahtar"] = anahtar
        if govde is not None:
            bas["Content-Type"] = tur
        if koken:
            bas["Origin"] = koken
        c.request(yontem, yol, body=json.dumps(govde).encode() if govde is not None else None, headers=bas)
        y = c.getresponse()
        y.read()
        c.close()
        return y.status

    r.sonuc("Panel yalnızca 127.0.0.1 üzerinde dinliyor", p.sunucu.server_address[0] == "127.0.0.1")
    r.sonuc("Panel sayfası açılıyor (doğru Host)", iste("GET", "/") == 200)
    r.sonuc("Farklı Host başlığı reddediliyor (DNS rebinding)", iste("GET", "/", host="kotu-site.com") == 403)
    r.sonuc("Farklı Host ile API reddediliyor", iste("GET", "/api/ozet", host=f"kotu-site.com:{p.port}",
                                                     anahtar=p.anahtar) == 403)
    r.sonuc("Yabancı Origin reddediliyor", iste("GET", "/", koken="http://kotu-site.com") == 403)
    r.sonuc("Anahtarsız API isteği reddediliyor", iste("GET", "/api/ozet") == 401)
    r.sonuc("Yanlış anahtar reddediliyor", iste("GET", "/api/ozet", anahtar="yanlis-anahtar") == 401)
    r.sonuc("JSON olmayan POST reddediliyor (CSRF önlemi)",
            iste("POST", "/api/ayarlar", anahtar=p.anahtar, govde={"x": 1}, tur="text/plain") == 415)
    p.sunucu.shutdown()
    p.sunucu.server_close()


def gercek_durum(r):
    """Gerçek verileri yalnızca SAYAR; içerik okumaz/yazmaz."""
    r.baslik("Mevcut kurulumun durumu (yalnızca sayım, değişiklik yok)")
    ayar = ayarlari_yukle()
    db = KOK / "veri" / "arya.db"
    if db.exists():
        try:
            c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
            surum = c.execute("SELECT deger FROM meta WHERE anahtar='sema_surumu'").fetchone()
            sayi = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("kayitlar", "gorevler", "projeler",
                                                                                      "fikirler")}
            gizli = c.execute("SELECT COUNT(*) FROM kayitlar WHERE gizli IS NOT NULL").fetchone()[0]
            dpapi = c.execute("SELECT COUNT(*) FROM kayitlar WHERE gizli LIKE 'dpapi%'").fetchone()[0]
            c.close()
            r.sonuc("ARYA veritabanı açılıyor", True, f"şema {surum[0] if surum else '?'}; " +
                    ", ".join(f"{k} {v}" for k, v in sayi.items()))
            r.sonuc("Gizli notların hepsi DPAPI ile şifreli", gizli == dpapi, f"{dpapi}/{gizli}")
        except Exception as e:
            r.sonuc("ARYA veritabanı açılıyor", False, f"{type(e).__name__}: {e}")
    else:
        r.bilgi("ARYA veritabanı henüz oluşmamış")
    ddb = KOK / "veri" / "dosyalar.db"
    if ddb.exists():
        try:
            boyut = sum(p.stat().st_size for p in ddb.parent.glob("dosyalar.db*"))
            c = sqlite3.connect(f"file:{ddb}?mode=ro", uri=True, timeout=5)
            toplam = c.execute("SELECT COUNT(*) FROM dosyalar").fetchone()[0]
            c.close()
            r.bilgi(f"Dosya dizini: {toplam} kayıt, {boyut // (1024 * 1024)} MB (silinmedi)")
            klas = ayar.get("dizin_klasorleri") or []
            r.bilgi(f"Açıkça izin verilen dizin klasörü sayısı: {len(klas)}"
                    + (" — izin verilmeyen klasörlerdeki eski kayıtlar artık aranmıyor" if toplam else ""))
        except Exception as e:
            r.bilgi(f"Dosya dizini okunamadı: {type(e).__name__}")
    yed = KOK / "yedekler"
    if yed.exists():
        tur = {".zip": 0, ".aryayedek": 0, ".aryatasi": 0}
        for p in yed.iterdir():
            if p.suffix in tur:
                tur[p.suffix] += 1
        r.bilgi(f"Yedekler: şifresiz eski .zip {tur['.zip']}, şifreli .aryayedek {tur['.aryayedek']}, "
                f"parolalı .aryatasi {tur['.aryatasi']} (hiçbiri silinmedi)")
    from .gizlilik import log_tara
    try:
        tarama = log_tara(KAYITLAR)
        riskli = [x for x in tarama if x.get("riskler")]
        for x in tarama:
            r.bilgi(f"Günlük {x['dosya']}: " + (", ".join(f"{k} {n} satır" for k, n in x["riskler"].items())
                                                if x.get("riskler") else "risk yok"))
        r.sonuc("Eski günlüklerde hassas içerik izi yok", not riskli,
                f"{len(riskli)} dosyada risk — temizlik için onayın gerekiyor" if riskli else "")
    except Exception as e:
        r.bilgi(f"Günlük taraması yapılamadı: {type(e).__name__}")


def calistir():
    os.environ.pop("ARYA_TEST_SIFRELEME", None)
    r = Rapor()
    baslangic = dt.datetime.now()
    gecici = Path(tempfile.mkdtemp(prefix="arya_dogrulama_"))
    print("ARYA Windows doğrulaması — kişisel verilere dokunulmaz; denemeler geçici klasörde yapılır.")
    try:
        for ad, islev in (("Ortam", lambda: ortam(r)), ("Şifreleme", lambda: sifreleme(r)),
                          ("Veritabanı/yedek", lambda: veritabani_ve_yedek(r, gecici)),
                          ("Atomik yazma", lambda: atomik_yazma(r, gecici)),
                          ("Panel", lambda: panel_http(r, gecici)),
                          ("Ağ kapısı", lambda: ag_kapisi(r)),
                          ("Mevcut durum", lambda: gercek_durum(r))):
            _dene(r, ad + " bölümü hatasız tamamlandı", islev)
    finally:
        shutil.rmtree(gecici, ignore_errors=True)
    sure = (dt.datetime.now() - baslangic).total_seconds()
    ozet = f"**Sonuç:** {r.gecen} geçti, {r.kalan} başarısız, {r.atlanan} denenemedi ({sure:.0f} sn)"
    metin = (f"# ARYA Windows doğrulama raporu\n\nTarih: {baslangic:%Y-%m-%d %H:%M}\n\n{ozet}\n"
             + "\n".join(r.satirlar) + "\n\n_Bu rapor kişisel içerik içermez; yalnızca sayılar ve sonuçlar vardır._\n")
    KAYITLAR.mkdir(parents=True, exist_ok=True)
    hedef = KAYITLAR / f"dogrulama_{baslangic:%Y-%m-%d_%H-%M}.md"
    hedef.write_text(metin, encoding="utf-8")
    print("\n" + ozet.replace("**", ""))
    print("Rapor:", hedef)
    return 0 if r.kalan == 0 else 1


if __name__ == "__main__":
    sys.exit(calistir())
