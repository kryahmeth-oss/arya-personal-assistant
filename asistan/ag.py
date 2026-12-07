"""Merkezî ağ kapısı: ARYA'nın internete çıkan her işlemi buradan izin alır.

- Yerel (çevrimdışı) modda hiçbir dış ağ isteği yapılmaz: Edge TTS, ses önbelleği hazırlama, hava, kur, haber,
  Vikipedi, YouTube araması ve tarayıcıda Google/YouTube açma engellenir (AgKapali).
- 127.0.0.1 üzerindeki panel ve yerel Ollama denetimi internet sayılmaz.
- Hibrit modda bağlantı durumu, yapılan gerçek isteklerin sonucundan öğrenilir (ayrıca sürekli yoklama yapılmaz)."""

import logging
import webbrowser

log = logging.getLogger("arya.ag")


class AgKapali(Exception):
    def __init__(self, amac=""):
        super().__init__(amac)
        self.amac = amac


def _modlar():
    from .modlar import modlar
    return modlar()


def izinli(amac=""):
    try:
        return not _modlar().yerel_mi()
    except Exception:
        return True


def kontrol(amac=""):
    if not izinli(amac):
        log.info("Ağ isteği engellendi (yerel mod): %s", amac)
        raise AgKapali(amac)


def sonuc(basarili):
    """Gerçek bir ağ isteğinin sonucunu bağlantı durumuna işler (pasif izleme)."""
    try:
        _modlar().cevrimici = bool(basarili)
    except Exception:
        pass


def tarayici_ac(adres, amac="tarayıcı"):
    """İnternet adresini varsayılan tarayıcıda açar (yerel modda açmaz)."""
    kontrol(amac)
    webbrowser.open(adres)
