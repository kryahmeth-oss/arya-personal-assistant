"""ARYA ↔ Smart Project Vault Community Edition (isteğe bağlı).

SPV CE ayrı bir uygulamadır ve kendi süreçinde çalışır (spv_bridge.py). Bağlantı yalnız kullanıcı SPV CE klasörünü
seçtiğinde etkinleşir (Ayarlar → Smart Project Vault ya da SPV CE'nin ARYA_BAGLA.bat dosyası). SPV kurulu değilse ya da
yanıt vermezse cümle ARYA'nın kendi akışına gider; ARYA'nın diğer özellikleri etkilenmez.

Güvenlik: yalnız SPV *Community Edition* klasörü kabul edilir (spv/paths.py içinde 'SmartProjectVaultCommunity' veri yolu).
Yakalanan cümle bulut anlama motoruna gönderilmez; yanıt 'kisisel' kategorisindedir (bulut sesine gitmez).
Bu dosya SPV CE'deki entegrasyon/arya/spv_arac.py (MIT) temel alınarak yazıldı.
"""
import json
import logging
import re
import subprocess
from pathlib import Path

log = logging.getLogger("arya.spv")
AYAR = Path(__file__).with_name("spv_arac.json")   # SPV CE'nin ARYA_BAGLA.bat aracı bu dosyayı yazar
_SADE = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"})
ILGILI = re.compile(r"proje|\bspv\b|devam prompt|bulut.*(kapasite|alan)|yedek(len|le\b|ler)|gorev\w* ?tamamlanma|"
                    r"tamamlanma\w* gorev|nerede kalmistik|(claude|codex|opencode) (ile|icin)|"
                    r"nerede kal(mistik|mistim|dik|dim)|\bprojects?\b|\bvault\b|\bbackups?\b|back up|left off|leave off|"
                    r"cloud (capacity|space|storage)")


def _sade(metin):
    return (metin or "").replace("İ", "i").replace("I", "ı").lower().translate(_SADE)


def topluluk_klasoru_mu(klasor):
    """Klasör SPV Community Edition mı? (kişisel/kurumsal SPV kurulumlarına bağlanılmaz)"""
    try:
        k = Path(klasor)
        return (k / "spv_bridge.py").is_file() and "SmartProjectVaultCommunity" in (k / "spv" / "paths.py").read_text("utf-8")
    except OSError:
        return False


def yapilandirma(ayar=None):
    """{'python', 'bridge'} ya da None. Önce ayarlardaki SPV CE klasörü, yoksa SPV'nin yazdığı spv_arac.json."""
    klasor = ((ayar or {}).get("spv_klasoru") or "").strip()
    if klasor:
        k = Path(klasor)
        if not topluluk_klasoru_mu(k):
            return None
        py = k / ".venv" / "Scripts" / "python.exe"
        if not py.is_file():
            py = k / ".venv" / "bin" / "python"
        return {"python": str(py), "bridge": str(k / "spv_bridge.py")} if py.is_file() else None
    try:
        j = json.loads(AYAR.read_text("utf-8"))
        return j if topluluk_klasoru_mu(Path(j["bridge"]).parent) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def durum(ayar=None):
    """Panel için: bağlı mı, hangi klasör."""
    y = yapilandirma(ayar)
    return {"bagli": bool(y), "klasor": str(Path(y["bridge"]).parent) if y else ""}


def sor(metin, kanal, baglam, ayar=None):
    """SPV köprüsüne sorar. Döner: yanıt sözlüğü ya da None (SPV yapılandırılmamış/ulaşılamadı)."""
    y = yapilandirma(ayar)
    if not y:
        return None
    try:
        istek = json.dumps({"text": metin, "channel": kanal, "context": baglam}, ensure_ascii=False)
        p = subprocess.run([y["python"], y["bridge"], "ask"], input=istek.encode("utf-8"), capture_output=True, timeout=45,
                           cwd=str(Path(y["bridge"]).parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode:
            log.warning("SPV köprüsü hata kodu %s", p.returncode)
            return None
        return json.loads(p.stdout.decode("utf-8"))
    except Exception:
        log.warning("SPV köprüsüne ulaşılamadı", exc_info=True)
        return None


def bagla(Yonetici, Yanit):
    """Yonetici.metni_isle önüne SPV katmanını ekler (bir kez)."""
    if getattr(Yonetici, "_spv_bagli", False):
        return
    asil = Yonetici.metni_isle

    def metni_isle(self, metin, kanal="ses"):
        ayar = getattr(self, "ayar", None)
        baglam = getattr(self, "_spv_baglam", {})
        onay = (baglam.get("pending") or {}).get("channel") == kanal
        diyalog = getattr(self, "diyalog", None)
        arya_bekliyor = bool(getattr(self, "bekleyen", None) or getattr(diyalog, "bekleyen", None))
        if onay or (not arya_bekliyor and ILGILI.search(_sade(metin))):
            r = sor(metin, kanal, baglam, ayar)
            if r is not None:
                self._spv_baglam = r.get("context") or {}
                if r.get("handled"):
                    return Yanit(r.get("text") or "", takip=bool(self._spv_baglam.get("pending")), kategori="kisisel",
                                 motor="Smart Project Vault")
        return asil(self, metin, kanal)

    Yonetici.metni_isle = metni_isle
    Yonetici._spv_bagli = True
