"""Klasörler, ayar dosyası, durum dosyası ve kayıt (log) düzeni."""

import copy
import json
import logging
import logging.handlers
import os
import shutil
import threading
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
MODELLER = KOK / "modeller"
ONBELLEK = KOK / "onbellek"
KAYITLAR = KOK / "kayitlar"
AYAR_DOSYASI = KOK / "ayarlar.json"
DURUM_DOSYASI = KOK / "durum.json"
OZEL_GUNLER_DOSYASI = KOK / "ozel_gunler.json"
RUTIN_DOSYASI = KOK / "rutinler.json"
GUNLUK_DOSYASI = KOK / "gunluk.json"
HAFIZA_DOSYASI = KOK / "hafiza.json"
# Uyandırma sözcüğü için küçük Vosk modelleri (Apache-2.0; resmi kaynaktan indirilir, pakete konmaz)
VOSK_MODELLERI = {
    "tr": ("vosk-model-small-tr-0.3", "https://alphacephei.com/vosk/models/vosk-model-small-tr-0.3.zip"),
    "en": ("vosk-model-small-en-us-0.15", "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"),
}


def _kayitli_dil():
    try:
        return (json.loads(AYAR_DOSYASI.read_text(encoding="utf-8")).get("dil") or "en")
    except (OSError, ValueError, NameError):
        return "en"


def vosk_model(dil=None):
    """(model klasörü, indirme adresi) — dil verilmezse ayarlardaki dil."""
    ad, adres = VOSK_MODELLERI.get(dil or _kayitli_dil(), VOSK_MODELLERI["en"])
    return MODELLER / ad, adres


VOSK_KLASORU, VOSK_ADRES = vosk_model()

VARSAYILAN_AYARLAR = {
    "dil": "en",                      # arayüz ve yanıt dili: "en" (İngilizce) | "tr" (Türkçe)
    "kurulum_tamam": False,           # ilk kurulum sihirbazı tamamlandı mı
    "hitap": "",
    "sehir": "",  # COMMUNITY: ilk açılışta sorulmalı
    "ses": "tr-TR-EmelNeural",        # Türkçe kadın sesi (Edge, çevrim içi)
    "ses_en": "en-US-JennyNeural",    # İngilizce kadın sesi (Edge, çevrim içi)
    "konusma_hizi": "+5%",
    "ses_perdesi": "+0Hz",
    "uyandirma_kelimeleri": ["arya", "aria", "ariya", "harya", "arye"],
    "uyandirma_kelimeleri_en": ["aria", "arya", "area", "ariya"],
    "whisper_modeli": "small",
    "islemci_cekirdek": 0,
    "mikrofon": None,
    "ses_esigi": None,
    "dinlerken_sesi_kis": True,
    "youtube_karisik_liste": True,
    "varsayilan_muzik": "",           # boşsa dile göre: "relaxing music" / "Türkçe pop yeni çıkan şarkılar"
    "acilista_brifing": True,
    "ozel_gun_onceden_haber_gun": 7,
    "arama_klasorleri": [
        "~/Desktop",
        "~/Documents",
        "~/Downloads",
        "~/OneDrive",
        "~/Projects",
    ],
    "kure_goster": True,
    "aliskanliklar_acik": True,
    "brifing_doviz": False,
    "brifing_haber": True,
    "haber_kaynagi_adi": "",
    "haber_rss": "",                  # isteğe bağlı RSS adresi (ör. bir haber sitesinin RSS bağlantısı)
    # ---- ARYA 2 ----
    "sessiz_saatler": "00:00-08:00",
    "dizin_klasorleri": [],          # yalnızca açıkça eklenenler: [{"yol": "...", "alan": "is"|"kisisel", "mod": "ad"|"icerik"}]
    "icerik_dizini": True,            # belgelerin içeriğini de dizinle (yalnızca bu bilgisayarda)
    "kutuphane_klasorleri": [],       # Bilgi Kütüphanesi'ne alınacak klasörler (katalog, teknik föy)
    "otomatik_yedek_gun": 7,          # hafızanın otomatik yedeği (gün)
    "proaktif_uyarilar": True,        # teslim tarihi, gecikme, kilitli dosya değişikliği uyarıları
    "hassas_metni_yerel_seslendir": True,  # şifre/IBAN gibi içerik buluta (Edge) gönderilmez
    "panel_port": 0,                  # 0 = otomatik
    "toplanti_hatirlatma_dk": 15,     # "toplantı/görüşme/ziyaret" hatırlatmalarından önce uyarı
    "tanilama_modu": False,           # açıkken niyet türü ve güvenli parametreler günlüğe yazılır (ham metin asla)
    "bulut_ses_kategorileri": ["genel"],  # Edge (Emel) sesine gidebilecek içerik türleri; diğerleri yerel sesle okunur
    "dizin_haric": [],                # dizinlenmeyecek ek klasör/dosya adı parçaları (şifre kasaları zaten hariç)
    "yedek_sifreleme": "dpapi",       # otomatik yedekler Windows DPAPI ile şifrelenir
    # ---- ARYA 3 ----
    "cevap_modu": "sesli_yazili",     # sesli_yazili | yazili | sesli
    "is_modunda_yazili": False,       # iş modunda sessiz yazışma
    "hizli_pencere_sessiz": True,     # klavyeyle yazınca cevap varsayılan olarak sesli okunmaz
    "hizli_kisayol": "Ctrl+Alt+A",
    "sesli_konusmalari_kaydet": True, # sesli konuşmalar yazışma geçmişinde (maskeli) görünür
    "yerel_yz": True,                 # yerel dil modeli kuruluysa kullan (internete gitmez)
    "yz_model": None,                 # yz\modeller içindeki .gguf; boşsa en küçüğü
    "yz_baglam": 4096,
    "yz_azami_token": 350,
    "yz_bosta_kapat_sn": 600,         # boşta kalan model kapatılır, RAM geri verilir
    "yerel_ses_motoru": "otomatik",   # otomatik | yazgi | piper | yok
    "yerel_ses_adi": "female-01",
}

_kilit = threading.Lock()


def ayarlari_yukle():
    ayar = copy.deepcopy(VARSAYILAN_AYARLAR)
    kullanici = {}
    if AYAR_DOSYASI.exists():
        try:
            kullanici = json.loads(AYAR_DOSYASI.read_text("utf-8"))
            if isinstance(kullanici, dict):
                ayar.update(kullanici)
        except Exception:
            logging.getLogger("arya").exception("ayarlar.json okunamadı, varsayılanlar kullanılıyor")
            return ayar
    try:  # ARYA 4: varsayılan konum (kullanıcı ayrıca bir konum seçmediyse); konuma bağlı önbellek düzeltilir
        from . import konum as _konum
        if _konum.ayar_gecisi(ayar, kullanici if isinstance(kullanici, dict) else {}):
            degisen = _konum.durum_gecisi(durum_oku(), _konum.varsayilan(ayar))
            if degisen:
                durum_yaz(**degisen)
            logging.getLogger("arya").info("Konum geçişi yapıldı: %s", _konum.gorunen(_konum.varsayilan(ayar)))
    except Exception:
        logging.getLogger("arya").exception("Konum geçişi yapılamadı")
    # Yeni eklenen ayarlar dosyada da görünsün
    try:
        ayarlari_kaydet(ayar)
    except Exception:
        pass
    return ayar


def atomik_yaz(yol, metin):
    """Dosyayı yarım yazılmış hâlde bırakmadan yazar: aynı klasörde geçici dosya + fsync + os.replace.
    Windows'ta dosya kısa süre kilitliyse (virüs tarayıcı, editör) birkaç kez yeniden dener."""
    import time as _t
    yol = Path(yol)
    gecici = yol.with_name(f".{yol.name}.{os.getpid()}.tmp")
    with open(gecici, "w", encoding="utf-8", newline="\n") as f:
        f.write(metin)
        f.flush()
        os.fsync(f.fileno())
    for deneme in range(6):
        try:
            os.replace(gecici, yol)
            return
        except PermissionError:
            if deneme == 5:
                gecici.unlink(missing_ok=True)
                raise
            _t.sleep(0.15 * (deneme + 1))


def ayarlari_kaydet(ayar):
    with _kilit:
        atomik_yaz(AYAR_DOSYASI, json.dumps(ayar, ensure_ascii=False, indent=2))


def durum_oku():
    with _kilit:
        try:
            return json.loads(DURUM_DOSYASI.read_text("utf-8"))
        except Exception:
            return {}


def durum_yaz(**degerler):
    with _kilit:
        try:
            d = json.loads(DURUM_DOSYASI.read_text("utf-8"))
        except Exception:
            d = {}
        d.update(degerler)
        atomik_yaz(DURUM_DOSYASI, json.dumps(d, ensure_ascii=False, indent=2))


def kayit_baslat(konsol=False):
    KAYITLAR.mkdir(parents=True, exist_ok=True)
    kok = logging.getLogger()
    kok.setLevel(logging.INFO)
    bicim = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    dosya = logging.handlers.RotatingFileHandler(
        KAYITLAR / "arya.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    dosya.setFormatter(bicim)
    from .gizlilik import RedaksiyonFiltresi  # her kayıt yazılmadan önce maskelenir
    dosya.addFilter(RedaksiyonFiltresi())
    kok.addHandler(dosya)
    # ARYA 5.4.1: PDF okuyucunun yazı tipi uyarıları (28.11 18:03'te dakikada yüzlerce satır) günlüğü dolduruyor,
    # 1 MB'lık dönüşümle asıl kayıtları siliyordu. Yalnız gerçek hatalar yazılır.
    for _ad in ("pypdf", "pypdf._cmap", "pypdf._reader", "fontTools"):
        logging.getLogger(_ad).setLevel(logging.ERROR)
    if konsol:
        ekran = logging.StreamHandler()
        ekran.setFormatter(bicim)
        ekran.addFilter(RedaksiyonFiltresi())
        kok.addHandler(ekran)


def genislet(yol):
    return Path(os.path.expandvars(os.path.expanduser(str(yol))))


def ascii_yol(p):
    """Bazı C++ kütüphaneleri (Vosk, CTranslate2) Türkçe karakterli yolları açamaz.
    Yolda ASCII dışı karakter varsa kısa (8.3) yolu, o da olmazsa ProgramData kopyasını kullanır."""
    p = Path(p)
    s = str(p)
    if s.isascii() or os.name != "nt":
        return s
    try:
        import ctypes

        tampon = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(s, tampon, 32768)
        if n and tampon.value.isascii():
            return tampon.value
    except Exception:
        pass
    hedef = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "AryaCommunity" / p.name
    if not hedef.exists():
        hedef.parent.mkdir(parents=True, exist_ok=True)
        if p.is_dir():
            shutil.copytree(p, hedef)
        else:
            shutil.copy2(p, hedef)
    return str(hedef)
