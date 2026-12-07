"""ARYA 3 kurulum ve bakım adımları (`python arya.py --arya3`).

Sırasıyla: güvenli yedek → eski günlüklerin korunması → eski şifresiz yedeklerin şifreli kopyası → bilgisayar keşfi →
Bilgi Kütüphanesi'ne resmi kataloglar → Ajanda yedeği → yerel yapay zekâ (llama.cpp + Qwen3.5-2B) →
yerel Türkçe ses (Piper; kadın sesi için yazgı-tts denemesi) → doğrulama. Her adım raporlanır; biri başarısız olursa
diğerleri sürer. Hiçbir kullanıcı dosyası ya da eski yedek silinmez.

İndirilenler (yalnızca resmi kaynaklardan, ücretsiz):
- llama.cpp Windows CPU sürümü — github.com/ggml-org/llama.cpp (≈30–60 MB)
- Qwen3.5-2B Q4_K_M — huggingface.co/unsloth/Qwen3.5-2B-GGUF (≈1,3 GB, Apache-2.0)
- Piper — github.com/rhasspy/piper (≈22 MB) ve Türkçe ses tr_TR-dfki-medium — huggingface.co/rhasspy/piper-voices (≈63 MB)
- yazgı-tts (kadın sesi, Apache-2.0) — huggingface.co/erkamk/yazgi-tts-1 + bağımlılıkları (PyTorch CPU dahil, ≈300–600 MB)
"""

import contextlib
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from .yollar import KAYITLAR, KOK, ayarlari_kaydet, ayarlari_yukle

log = logging.getLogger("arya.kurulum3")
PENCERESIZ = 0x08000000 if os.name == "nt" else 0
YZ = KOK / "yz"
LLAMA_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"
MODEL_DEPO = "unsloth/Qwen3.5-2B-GGUF"
MODEL_TERCIH = ("Qwen3.5-2B-Q4_K_M.gguf", "Qwen3.5-2B-UD-Q4_K_XL.gguf")
PIPER_ZIP = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
PIPER_SES = "https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/"
YAZGI_WHL = "https://huggingface.co/erkamk/yazgi-tts-1/resolve/main/dist/yazgi_tts-0.1.0-py3-none-any.whl"
UA = {"User-Agent": "ARYA-kurulum/3"}


class Rapor:
    def __init__(self):
        self.satir = [f"# ARYA 3 kurulum raporu — {dt.datetime.now():%d.%m.%Y %H:%M}", ""]
        self.sonuc = {}

    def baslik(self, m):
        self.satir += ["", f"## {m}"]
        print(f"\n== {m} ==", flush=True)

    def yaz(self, m, durum=None):
        isaret = {True: "**TAMAM** — ", False: "**OLMADI** — ", None: ""}[durum]
        self.satir.append(f"- {isaret}{m}")
        print(("  ✓ " if durum else "  ✗ " if durum is False else "  · ") + m, flush=True)

    def kaydet(self):
        KAYITLAR.mkdir(parents=True, exist_ok=True)
        yol = KAYITLAR / f"arya3_kurulum_{dt.datetime.now():%Y-%m-%d_%H-%M}.md"
        yol.write_text("\n".join(self.satir) + "\n", encoding="utf-8")
        return yol


def _indir(adres, hedef, beklenen_boyut=None, sha256=None, yaz=print):
    """Devam ettirilebilir indirme; bitince boyut ve (varsa) SHA-256 doğrulanır."""
    hedef = Path(hedef)
    hedef.parent.mkdir(parents=True, exist_ok=True)
    gecici = hedef.with_suffix(hedef.suffix + ".indiriliyor")
    if hedef.exists() and (not beklenen_boyut or hedef.stat().st_size == beklenen_boyut):
        return hedef
    bas = gecici.stat().st_size if gecici.exists() else 0
    for deneme in range(4):
        try:
            rq = urllib.request.Request(adres, headers=dict(UA, **({"Range": f"bytes={bas}-"} if bas else {})))
            with urllib.request.urlopen(rq, timeout=60) as c, open(gecici, "ab" if bas and c.status == 206 else "wb") as f:
                if c.status != 206:
                    bas = 0
                toplam = int(c.headers.get("Content-Length") or 0) + bas
                son = time.time()
                while True:
                    parca = c.read(1 << 20)
                    if not parca:
                        break
                    f.write(parca)
                    bas += len(parca)
                    if time.time() - son > 5:
                        yaz(f"    {hedef.name}: {bas / 1e6:.0f}/{toplam / 1e6:.0f} MB")
                        son = time.time()
            break
        except Exception as e:
            yaz(f"    indirme kesildi ({type(e).__name__}), yeniden deneniyor…")
            time.sleep(3 + deneme * 3)
            bas = gecici.stat().st_size if gecici.exists() else 0
    else:
        raise RuntimeError(f"{hedef.name} indirilemedi")
    if beklenen_boyut and gecici.stat().st_size != beklenen_boyut:
        raise RuntimeError(f"{hedef.name} boyutu beklenenden farklı")
    if sha256:
        h = hashlib.sha256()
        with open(gecici, "rb") as f:
            for blok in iter(lambda: f.read(1 << 20), b""):
                h.update(blok)
        if h.hexdigest().lower() != sha256.lower():
            gecici.unlink()
            raise RuntimeError(f"{hedef.name} SHA-256 doğrulaması başarısız")
    os.replace(gecici, hedef)
    return hedef


def _json(adres):
    with urllib.request.urlopen(urllib.request.Request(adres, headers=UA), timeout=40) as c:
        return json.loads(c.read().decode("utf-8"))


def llama_varligi_sec(varliklar):
    """llama.cpp sürüm paketlerinden Windows x64 CPU paketini seçer (ad biçimi sürümden sürüme değişebiliyor).
    Öncelik: '...win-cpu-x64.zip' (tüm işlemcilere uyan) > 'avx2' > 'avx'. GPU, ARM ve AVX-512 paketleri elenir."""
    en_iyi, en_puan = None, -1
    for a in varliklar or []:
        ad = str(a.get("name", "")).lower()
        if not ad.endswith(".zip") or "win" not in ad or not ("x64" in ad or "amd64" in ad):
            continue
        if any(k in ad for k in ("cuda", "cudart", "vulkan", "sycl", "hip", "rocm", "radeon", "opencl", "kompute",
                                 "arm64", "avx512", "noavx", "openvino", "musa", "cann")):
            continue
        puan = 3 if "cpu" in ad else 2 if "avx2" in ad else 1 if "avx" in ad else 0
        if puan > en_puan:
            en_iyi, en_puan = a, puan
    return en_iyi


# ---------------------------------------------------------------- adımlar
def yedek(r, v):
    r.baslik("1. Güvenli yedek")
    yol, dogru = v.yedekle(neden="arya3_oncesi")
    r.yaz(f"Hafıza veritabanı şifreli yedeklendi ve doğrulandı: {yol}", bool(dogru))
    zip_yol = KOK / "yedekler" / f"arya3_oncesi_ayarlar_{dt.datetime.now():%Y-%m-%d_%H-%M}.zip"
    import io
    from .guvenlik import dpapi_paketle
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for ad in ("ayarlar.json", "durum.json", "rutinler.json", "ozel_gunler.json", "gunluk.json", "hafiza.json"):
            if (KOK / ad).exists():
                z.write(KOK / ad, ad)
    hedef = zip_yol.with_suffix(".aryayedek")
    hedef.write_bytes(dpapi_paketle(tampon.getvalue()))
    r.yaz(f"Ayar ve durum dosyaları şifreli yedeklendi: {hedef}", True)


@contextlib.contextmanager
def _gunluk_tutamaclarini_birak():
    """Kurulumun kendi açık tuttuğu arya.log tutamacını geçici olarak bırakır (Windows açık dosyayı değiştirtmez);
    iş bitince günlük kaydı aynı dosyaya kaldığı yerden devam eder."""
    kok = logging.getLogger()
    birakilan = []
    for h in list(kok.handlers):
        try:
            if isinstance(h, logging.FileHandler) and Path(h.baseFilename).resolve().parent == KAYITLAR.resolve():
                kok.removeHandler(h)
                h.acquire()
                try:
                    if h.stream:
                        h.stream.flush()
                        h.stream.close()
                    h.stream = None  # bir sonraki kayıtta FileHandler dosyayı yeniden açar
                finally:
                    h.release()
                birakilan.append(h)
        except Exception:
            pass
    try:
        yield
    finally:
        for h in birakilan:
            kok.addHandler(h)


def gunluk_koruma(r):
    r.baslik("2. Eski günlüklerdeki hassas izler")
    from .gizlilik import log_tara, log_temizle
    from .guvenlik import dpapi_paketle
    tarama = [x for x in log_tara(KAYITLAR) if x.get("riskler")]
    if not tarama:
        r.yaz("Günlüklerde risk bulunmadı.", True)
        return
    for x in tarama:
        kaynak = KAYITLAR / x["dosya"]
        kopya = KOK / "yedekler" / f"eski_gunluk_{x['dosya']}_{dt.datetime.now():%Y-%m-%d_%H-%M}.aryayedek"
        kopya.write_bytes(dpapi_paketle(kaynak.read_bytes()))
        r.yaz(f"{x['dosya']}: özgün hâli şifreli olarak saklandı ({kopya.name})", True)
    with _gunluk_tutamaclarini_birak():
        islenen = log_temizle(KAYITLAR, "maskele", onay=True)
    kalan = [x for x in log_tara(KAYITLAR) if x.get("riskler")]
    r.yaz(f"Konuşma/komut satırları maskelendi: {', '.join(islenen)}; kalan risk: {len(kalan)} dosya", not kalan)


def eski_yedekler(r):
    r.baslik("3. Eski şifresiz yedekler")
    from .guvenlik import dpapi_paketle
    klasor = KOK / "yedekler"
    for p in sorted(klasor.glob("*.zip")):
        hedef = p.with_name(p.stem + "_sifreli.aryayedek")
        if hedef.exists():
            r.yaz(f"{p.name}: şifreli kopyası zaten var")
            continue
        hedef.write_bytes(dpapi_paketle(p.read_bytes()))
        r.yaz(f"{p.name} → {hedef.name} (şifreli kopya). Özgün şifresiz dosya SİLİNMEDİ; silmek senin kararın.", True)


def kesif_adimi(r, v, ayar):
    r.baslik("4. Bilgisayar keşfi")
    from .kesif import calistir, dizin_klasorlerini_ayarla
    don, ozet = calistir(v, ayar, sure_sn=300, yaz=lambda m: print("  " + m, flush=True))
    r.yaz(f"{don.get('windows')} · {don.get('islemci')} · {don.get('ram_gb')} GB RAM · Türkçe ses: "
          f"{', '.join(don['sesler']['turkce']) or 'yok'}", True)
    r.yaz(f"{ozet['klasor_sayisi']} klasör, {ozet['dosya_sayisi']} dosya incelendi ({ozet['sure_sn']} sn)"
          + (" — bazı klasörler süre sınırıyla kısmen" if ozet["zaman_asimi"] else ""), True)
    r.yaz(f"{ozet['projeler']['grup_sayisi']} klasör grubu; {ozet['projeler']['eslesen_grup']} grup ARYA projeleriyle "
          f"eşleşti (öneri); {len(ozet['projeler']['yeni_adaylar'])} yeni proje adayı", True)
    r.yaz(f"Geliştirme Defteri: {ozet['gelistirme']} proje · Kreatif Stüdyo: {ozet['kreatif']} dosya · Profil: "
          f"{ozet['profil_eklenen']} kullanıcı bilgisi, {ozet['profil_cikarim']} ARYA çıkarımı", True)
    yeni = dizin_klasorlerini_ayarla(ayar)
    ayarlari_kaydet(ayar)
    r.yaz("Dosya dizini klasörleri (talimatındaki izinle): " + "; ".join(
        f"{Path(k['yol']).name} ({'ad+içerik' if k['mod'] == 'icerik' else 'yalnız ad'})" for k in yeni), True)
    return don


def kutuphane_kataloglari(r, v, ayar):
    # COMMUNITY AKTARIM NOTU: kişisel ARYA'da bu adım kullanıcının kurumuna ait resmi katalogları İndirilenler'den
    # Bilgi Kütüphanesi'ne kopyalıyordu; kaldırıldı. Community'de kütüphaneye belge eklemek panelden kullanıcıya bırakılır.
    r.baslik("5. Bilgi Kütüphanesi")
    r.yaz("Kütüphaneye belge panelden eklenir (bu adım Community aktarımında boş bırakıldı).")


def ajanda_adimi(r, v):
    # COMMUNITY AKTARIM NOTU: kişisel ARYA'ya özel harici ajanda uygulaması adımı kaldırıldı.
    r.baslik("6. Harici ajanda (salt okunur)")
    r.yaz("Harici ajanda bağlantısı bu aktarımda yok.")


def yerel_yz(r, ayar, don):
    r.baslik("7. Yerel yapay zekâ")
    oneri = (don or {}).get("oneri") or {}
    if oneri.get("seviye") == "yetersiz":
        r.yaz("Donanım yerel dil modeli için yetersiz; kurulmadı.", False)
        return
    llama = YZ / "llama"
    if not list(llama.glob("**/llama-server.exe")):
        surum, varlik, gorulen = None, None, []
        for adres in (LLAMA_API, LLAMA_API.rsplit("/", 1)[0] + "?per_page=8"):
            try:
                veri = _json(adres)
            except Exception as e:
                gorulen.append(f"{adres.rsplit('/', 1)[-1]}: {type(e).__name__}")
                continue
            for s in (veri if isinstance(veri, list) else [veri]):
                gorulen += [a["name"] for a in s.get("assets", []) if "win" in a["name"].lower()][:6]
                varlik = llama_varligi_sec(s.get("assets", []))
                if varlik:
                    surum = s
                    break
            if varlik:
                break
        if not varlik:
            r.yaz("llama.cpp için Windows CPU paketi bulunamadı. Görülen: " + (", ".join(gorulen[:8]) or "hiç paket yok"),
                  False)
            return
        z = _indir(varlik["browser_download_url"], YZ / "indirilen" / varlik["name"], varlik.get("size"))
        llama.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z) as arsiv:
            arsiv.extractall(llama)
        r.yaz(f"llama.cpp kuruldu ({surum.get('tag_name')}, {varlik['name']})", True)
    else:
        r.yaz("llama.cpp zaten kurulu", True)
    model_klasor = YZ / "modeller"
    if not [p for p in model_klasor.glob("*.gguf") if "mmproj" not in p.name.lower()]:
        bilgi = _json(f"https://huggingface.co/api/models/{MODEL_DEPO}?blobs=true")
        dosyalar = {s["rfilename"]: s for s in bilgi.get("siblings", [])}
        ad = next((a for a in MODEL_TERCIH if a in dosyalar), None) or next(
            (a for a in dosyalar if re.search(r"Q4_K_M\.gguf$", a)), None)
        if not ad:
            r.yaz("Model dosyası bulunamadı.", False)
            return
        lfs = dosyalar[ad].get("lfs") or {}
        _indir(f"https://huggingface.co/{MODEL_DEPO}/resolve/main/{ad}", model_klasor / ad, lfs.get("size"),
               lfs.get("sha256"), yaz=lambda m: print(m, flush=True))
        r.yaz(f"Model indirildi ve SHA-256 doğrulandı: {ad} ({(lfs.get('size') or 0) / 1e9:.2f} GB)", True)
    else:
        r.yaz("Model zaten var", True)
    from .beyin import Beyin
    ayar["yz_baglam"] = int(oneri.get("baglam") or 4096)
    b = Beyin(ayar)
    sorular = [("Türkçe anlama/cevap", "Kendini iki kısa Türkçe cümleyle tanıt.", ""),
               ("Bağlamdan yararlanma", "Kullanıcı hangi şirkette çalışıyor? Bağlama göre tek cümleyle cevap ver.",
                "Kullanıcı hakkında: Örnek Şirket A.Ş. bünyesinde çalışıyor."),
               ("Uydurmama", "Örnek ürünün yoğunluğu kaç kg/m³? Bağlamda yoksa uydurma.", "")]
    for ad, soru, baglam in sorular:
        cevap, sure = b.sor(soru, baglam, azami=120, sicaklik=0.2)
        r.yaz(f"{ad}: {sure} sn — “{(cevap or sure or '')[:220]}”", bool(cevap))
    b.kapat()
    r.yaz(f"Yerel model internetsiz çalışır; model boşta {int(ayar.get('yz_bosta_kapat_sn') or 600) // 60} dk "
          "kalınca kapanıp belleği boşaltır.")


def yerel_ses(r, ayar):
    r.baslik("8. Türkçe yerel seslendirme")
    from .yerel_ses import PIPER_EXE, SES, SESLER, YAZGI_PY, YerelSes
    olcum = dict(ayar.get("yerel_ses_olcum") or {})
    # Piper (erkek, hafif, kesin çalışan yedek)
    if not PIPER_EXE.exists():
        z = _indir(PIPER_ZIP, YZ / "indirilen" / "piper_windows_amd64.zip")
        with zipfile.ZipFile(z) as arsiv:
            arsiv.extractall(SES)
    for ek in ("tr_TR-dfki-medium.onnx", "tr_TR-dfki-medium.onnx.json"):
        _indir(PIPER_SES + ek, SESLER / ek)
    ys = YerelSes(dict(ayar, yerel_ses_motoru="piper"))
    bas = time.time()
    veri = ys.sentezle("Merhaba, ben ARYA. Saat on dörtte toplantın var.")
    if veri:
        dizi, hiz = ys.wav_coz(veri)
        sure = len(dizi) / hiz
        olcum["piper_rtf"] = round((time.time() - bas) / max(sure, 0.1), 2)
        r.yaz(f"Piper Türkçe (erkek, dfki): çalışıyor; gerçek zaman oranı {olcum['piper_rtf']}", True)
    else:
        r.yaz("Piper ses üretemedi.", False)
    # yazgı-tts (kadın sesi) — ayrı ortamda; olmazsa Piper kalır
    try:
        if not YAZGI_PY.exists():
            subprocess.run([sys.executable, "-m", "venv", str(SES / "yazgi_venv")], check=True, timeout=300,
                           creationflags=PENCERESIZ)
        if subprocess.run([str(YAZGI_PY), "-c", "import yazgi_tts"], capture_output=True, timeout=120,
                          creationflags=PENCERESIZ).returncode != 0:
            print("  yazgı-tts kuruluyor (birkaç dakika)…", flush=True)
            k = subprocess.run([str(YAZGI_PY), "-m", "pip", "install", "--disable-pip-version-check",
                                "--extra-index-url", "https://download.pytorch.org/whl/cpu", f"yazgi-tts[hub] @ {YAZGI_WHL}"],
                               capture_output=True, timeout=3600, creationflags=PENCERESIZ)
            if k.returncode != 0:
                raise RuntimeError("pip: " + k.stderr.decode("utf-8", "ignore")[-300:])
        shutil.copy2(KOK / "asistan" / "yazgi_sunucu.py", SES / "yazgi_sunucu.py")
        # Ses modelini bir kez (çevrimiçi) indirip önbelleğe al; ARYA'daki sunucu sonra çevrimdışı açılır.
        print("  yazgı-tts ses modeli hazırlanıyor (ilk seferde indirilir)…", flush=True)
        on = subprocess.run([str(YAZGI_PY), "-c", "from yazgi_tts import YazgiTTS; t = YazgiTTS(); "
                             "t.say('Merhaba.', voice='female-01'); print('hazir')"],
                            capture_output=True, timeout=1800, creationflags=PENCERESIZ, cwd=str(SES),
                            env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        if on.returncode != 0 or b"hazir" not in on.stdout:
            raise RuntimeError("model hazırlanamadı: " + on.stderr.decode("utf-8", "ignore").strip()[-300:])
        ys2 = YerelSes(dict(ayar, yerel_ses_motoru="yazgi"))
        with ys2._kilit:
            if not ys2._yazgi_baslat(bekle=600):
                raise RuntimeError("yerel ses sunucusu açılamadı (ayrıntı: kayitlar\\yazgi_sunucu.log)")
        ys2._yazgi_sentez("Isınma.")
        bas = time.time()
        veri = ys2._yazgi_sentez("Merhaba, ben ARYA. Saat on dörtte toplantın var.")
        if veri:
            dizi, hiz = ys2.wav_coz(veri)
            olcum["yazgi_rtf"] = round((time.time() - bas) / max(len(dizi) / hiz, 0.1), 2)
            r.yaz(f"yazgı-tts kadın sesi (female-01): çalışıyor; gerçek zaman oranı {olcum['yazgi_rtf']}"
                  + (" — akıcı" if olcum["yazgi_rtf"] <= 1.0 else " — bu bilgisayarda yavaş; Piper tercih edilecek"), True)
        else:
            r.yaz("yazgı-tts ses üretemedi; Piper kullanılacak.", False)
        ys2.kapat()
    except Exception as e:
        r.yaz(f"Kadın sesi (yazgı-tts) kurulamadı: {str(e)[:200]}. Piper (erkek) kullanılacak.", False)
    ayar["yerel_ses_olcum"] = olcum
    ayarlari_kaydet(ayar)
    secili = YerelSes(ayar).secili()
    r.yaz(f"Seçilen yerel ses: {secili or 'yok (cevaplar yazılı gösterilir)'}", bool(secili))


def kisayol_denetimi(r):
    r.baslik("9. Klavye kısayolu")
    if os.name != "nt":
        r.yaz("Windows değil; denenmedi.")
        return
    import ctypes
    u = ctypes.windll.user32
    if u.RegisterHotKey(None, 0xA7FF, 0x2 | 0x1 | 0x4000, 0x41):
        u.UnregisterHotKey(None, 0xA7FF)
        r.yaz("Ctrl+Alt+A başka bir programca kullanılmıyor (ARYA açıkken ARYA'ya ait olacak).", True)
    else:
        r.yaz("Ctrl+Alt+A şu an kullanımda (ARYA çalışıyorsa normal); ARYA gerekirse Ctrl+Alt+Space'e geçer.")


def calistir(secim=None):
    """secim: yalnız belirli adımları çalıştırmak için (ör. "yz,ses"). Boşsa tüm kurulum."""
    if secim:
        return _secili_calistir([s.strip() for s in str(secim).split(",") if s.strip()])
    return _tam_calistir()


def _secili_calistir(secim):
    """Tek tek adımlar (yeniden deneme için). Yedek/günlük/eski yedek adımları burada da önce yedek alır."""
    r = Rapor()
    r.satir[0] += " (yalnız: " + ", ".join(secim) + ")"
    ayar = ayarlari_yukle()
    from .kesif import sistem_bilgisi
    from .veri import Veri
    v = Veri()
    harita = {"gunluk": lambda: gunluk_koruma(r), "kesif": lambda: kesif_adimi(r, v, ayar), "kutuphane": lambda: kutuphane_kataloglari(r, v, ayar),
              "ajanda": lambda: ajanda_adimi(r, v), "yz": lambda: yerel_yz(r, ayar, sistem_bilgisi()),
              "ses": lambda: yerel_ses(r, ayar), "kisayol": lambda: kisayol_denetimi(r)}
    for ad in secim:
        if ad not in harita:
            r.yaz(f"Bilinmeyen adım: {ad} (geçerli: {', '.join(harita)})", False)
            continue
        try:
            harita[ad]()
        except Exception as e:
            log.exception("Kurulum adımı başarısız: %s", ad)
            r.yaz(f"{ad} adımı tamamlanamadı: {type(e).__name__}: {str(e)[:200]}", False)
    ayarlari_kaydet(ayar)
    yol = r.kaydet()
    print("\nRapor:", yol)
    return 0


def _tam_calistir():
    import ctypes
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
        except Exception:
            pass
    os.environ.pop("ARYA_TEST_SIFRELEME", None)
    r = Rapor()
    ayar = ayarlari_yukle()
    from .veri import Veri
    v = Veri()
    don = None
    adimlar = [("yedek", lambda: yedek(r, v)), ("gunluk", lambda: gunluk_koruma(r)), ("eski_yedek", lambda: eski_yedekler(r)),
               ("kesif", None), ("kutuphane", lambda: kutuphane_kataloglari(r, v, ayar)), ("ajanda", lambda: ajanda_adimi(r, v)),
               ("yz", None), ("ses", lambda: yerel_ses(r, ayar)), ("kisayol", lambda: kisayol_denetimi(r))]
    for ad, f in adimlar:
        try:
            if ad == "kesif":
                don = kesif_adimi(r, v, ayar)
            elif ad == "yz":
                yerel_yz(r, ayar, don)
            else:
                f()
        except Exception as e:
            log.exception("Kurulum adımı başarısız: %s", ad)
            r.yaz(f"{ad} adımı tamamlanamadı: {type(e).__name__}: {str(e)[:200]}", False)
            if ad == "yedek":
                r.yaz("Yedek alınamadığı için diğer adımlar güvenlik gereği yapılmadı.", False)
                break
    ayarlari_kaydet(ayar)
    yol = r.kaydet()
    print("\nRapor:", yol)
    return 0
