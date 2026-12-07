"""Akıllı uyarılar: yarının havası, yaklaşan yağmur, döviz alarmı ve bilgisayarın sağlığı.
Hepsi yalnızca okur: hava ve kur bilgisi alınır, senden hiçbir şey gönderilmez."""

import datetime as dt
import logging
import random
import threading
import time

from . import brifing as brf
from .aliskanlik import kisisellestir
from .yollar import durum_oku, durum_yaz

log = logging.getLogger("arya.uyarilar")

PIL_MESAJ = [
    "{ad}, pil yüzde {p}. Şarj aletine bir uzanmanın tam zamanı.",
    "Pil yüzde {p} kaldı {ad}. Ben de enerjimi sevdiğim için söylüyorum: şarja tak lütfen.",
    "{ad}, pil yüzde {p}. Bilgisayar birazdan uykuya dalabilir, şarja takmaya ne dersin?",
]
DISK_MESAJ = [
    "{ad}, C diskinde sadece {gb} GB boş yer kaldı. İndirilenler klasörüne bir göz atmaya ne dersin? "
    "Ben bir şey silmem, karar senin.",
    "Disk dolmak üzere {ad}: {gb} GB boş yer var. Büyük, eski dosyaları temizlemek bilgisayarı da rahatlatır.",
]
ACIK_MESAJ = [
    "{ad}, bilgisayarın {gun} gündür yeniden başlatılmadı. Bugün kapatırken bir yeniden başlatma ona iyi gelir.",
    "Bilgisayarın {gun} gündür hiç dinlenmedi {ad}. Akşam bir yeniden başlatmaya ne dersin?",
]
BELLEK_MESAJ = [
    "{ad}, bilgisayar biraz zorlanıyor, bellek yüzde {p} dolu. Kullanmadığın programları ya da sekmeleri kapatmak iyi gelir.",
]
YAGMUR_MESAJ = [
    "{ad}, önümüzdeki iki saat içinde {yer} yağmur başlayabilir, ihtimal yüzde {p}. Dışarı çıkacaksan şemsiyeni al.",
    "Bulutlar toplanıyor {ad}: iki saat içinde yağmur ihtimali yüzde {p}. Çamaşır dışarıdaysa bir düşün derim.",
]

# English mode (ARYA Community Edition)
PIL_MESAJ_EN = ["{ad}, battery is at {p}%. Time to grab the charger.",
                "Battery is down to {p}% {ad}. Please plug it in before the computer goes to sleep."]
DISK_MESAJ_EN = ["{ad}, only {gb} GB of free space is left on drive C. Maybe check your Downloads folder? "
                 "I won't delete anything, it's your call."]
ACIK_MESAJ_EN = ["{ad}, your computer hasn't been restarted for {gun} days. A restart when you finish today would help it."]
BELLEK_MESAJ_EN = ["{ad}, the computer is struggling a little: memory is {p}% full. Closing unused programs or tabs would help."]
YAGMUR_MESAJ_EN = ["{ad}, it may start raining in the next two hours ({p}% chance). Take an umbrella if you go out."]


def _m(liste):
    """Etkin dile göre mesaj listesi."""
    from .dil import ingilizce
    return globals().get(liste + "_EN") if ingilizce() else globals()[liste]


def _saat(metin, varsayilan):
    try:
        sa, dk = map(int, str(metin or varsayilan).split(":"))
        return sa, dk
    except Exception:
        sa, dk = map(int, varsayilan.split(":"))
        return sa, dk


def _aralikta(simdi, bas, bit):
    b = simdi.replace(hour=bas[0], minute=bas[1], second=0, microsecond=0)
    e = simdi.replace(hour=bit[0], minute=bit[1], second=0, microsecond=0)
    return b <= simdi <= e


def esik_ifadesi(deger, yon):
    """51 -> '51 lirayı geçti' / '55 lira 50 kuruşun altına indi'."""
    from .bilgi import tl_soyle
    t = tl_soyle(deger)
    if yon == "ust":
        return (t[:-4] + "lirayı" if t.endswith("lira") else t[:-5] + "kuruşu") + " geçti"
    return (t[:-4] + "liranın" if t.endswith("lira") else t[:-5] + "kuruşun") + " altına indi"


def esik_kosulu(deger, yon):
    """51 -> '51 liranın üstüne çıkarsa' / '55 lira 50 kuruşun altına inerse'."""
    from .bilgi import tl_soyle
    t = tl_soyle(deger)
    t = t[:-4] + "liranın" if t.endswith("lira") else t[:-5] + "kuruşun"
    return f"{t} {'üstüne çıkarsa' if yon == 'ust' else 'altına inerse'}"


def bilgisayar_durumu():
    try:
        import psutil
    except Exception:
        return "Bilgisayarın durumunu okuyamadım."
    parca = []
    try:
        parca.append(f"İşlemci yüzde {int(psutil.cpu_percent(interval=0.5))}")
        parca.append(f"bellek yüzde {int(psutil.virtual_memory().percent)} dolu")
    except Exception:
        pass
    try:
        bos = psutil.disk_usage("C:\\" if hasattr(psutil, "WINDOWS") and psutil.WINDOWS else "/").free / 1e9
        parca.append(f"C diskinde {int(bos)} GB boş yer var")
    except Exception:
        pass
    cumle = ", ".join(parca) + "." if parca else ""
    try:
        pil = psutil.sensors_battery()
        if pil is not None:
            cumle += f" Pil yüzde {int(pil.percent)}, {'şarjda' if pil.power_plugged else 'şarjda değil'}."
    except Exception:
        pass
    try:
        gun = int((time.time() - psutil.boot_time()) // 86400)
        cumle += " Bilgisayar bugün açılmış." if gun == 0 else f" Bilgisayar {gun} gündür açık."
        if gun >= 7:
            cumle += " Bir yeniden başlatma iyi gelir."
    except Exception:
        pass
    return cumle.strip() or "Bilgisayarın durumunu okuyamadım."


class AkilliUyarilar:
    def __init__(self, ayar, gorev, aliskanlik):
        self.ayar = ayar
        self.gorev = gorev
        self.aliskanlik = aliskanlik
        self._pil_uyarildi = set()
        self._bellek_say = 0
        self._son_bellek = 0.0
        self._son_doviz = 0.0
        self._son_yagmur = 0.0
        self._aksam_metni = None   # (tarih, metin|"") — gün içinde hava bir kez sorulur
        self._bekleyen = []        # gerçekleşmiş ama söylenememiş döviz alarmları

    @property
    def ayarlar(self):
        return (self.aliskanlik.veri or {}).get("akilli_uyarilar") or {}

    def baslat(self):
        threading.Thread(target=self._dongu, daemon=True, name="uyarilar").start()

    def _dongu(self):
        time.sleep(45)
        while True:
            try:
                self._kontrol(dt.datetime.now())
            except Exception:
                log.exception("Akıllı uyarı kontrolü")
            time.sleep(60)

    def _soyle(self, sablon, seviye="normal", **kv):
        if not self.aliskanlik._musait(seviye):
            return False
        metin = sablon
        for k, v in kv.items():
            metin = metin.replace("{" + k + "}", str(v))
        self.gorev.put(("aliskanlik", kisisellestir(metin, self.ayar.get("hitap"))))
        return True

    def _son(self):
        return durum_oku().get("uyari_son") or {}

    def _isaretle(self, anahtar, deger):
        s = self._son()
        s[anahtar] = deger
        durum_yaz(uyari_son=s)

    def _kontrol(self, simdi):
        from .modlar import modlar
        yerel = modlar(self.ayar).yerel_mi()  # çevrimdışı mod: internete çıkan uyarılar beklesin
        if not yerel:
            self._doviz(simdi)  # senin kurduğun alarm: "rahatsız etme" günü de söyler
        if not self.aliskanlik.acik_mi(simdi.date().isoformat()):
            return
        a = self.ayarlar
        if a.get("pil", True):
            self._pil()
        if a.get("disk", True):
            self._disk(simdi)
        if a.get("yeniden_baslat", True):
            self._acik_kalma(simdi)
        if a.get("bellek", True):
            self._bellek()
        if a.get("yarinin_havasi", True) and not yerel:
            self._hava_aksam(simdi)
        if a.get("yagmur_yaklasiyor", True) and not yerel:
            self._yagmur(simdi)

    # ---- Döviz alarmı ----
    def alarmlar(self):
        return durum_oku().get("doviz_alarmlari") or []

    def alarm_ekle(self, kod, yon, deger):
        liste = [x for x in self.alarmlar() if not (x["kod"] == kod and x["yon"] == yon)]
        liste.append({"kod": kod, "yon": yon, "deger": deger, "eklenme": time.time()})
        durum_yaz(doviz_alarmlari=liste)
        self._son_doviz = 0.0  # hemen kontrol et

    def alarm_sil(self):
        n = len(self.alarmlar())
        durum_yaz(doviz_alarmlari=[])
        return n

    def _doviz(self, simdi):
        if self._bekleyen and self.aliskanlik._musait("onemli"):
            metin = self._bekleyen.pop(0)
            self.gorev.put(("aliskanlik", kisisellestir(metin, self.ayar.get("hitap"))))
            return
        alarmlar = self.alarmlar()
        if not alarmlar or time.time() - self._son_doviz < 3600:
            return
        self._son_doviz = time.time()
        try:
            from .bilgi import KUR_ADLARI, doviz_kurlari, tl_soyle
            _, kurlar = doviz_kurlari()
        except Exception:
            log.exception("Döviz alarmı: kur alınamadı")
            return
        kalan = []
        for x in alarmlar:
            k = kurlar.get(x["kod"])
            if k is None:
                kalan.append(x)
                continue
            oldu = k >= x["deger"] if x["yon"] == "ust" else k <= x["deger"]
            if not oldu:
                kalan.append(x)
                continue
            ad = KUR_ADLARI.get(x["kod"], x["kod"])
            self._bekleyen.append(f"{{ad}}, haber vermemi istemiştin: {ad} {esik_ifadesi(x['deger'], x['yon'])}. "
                                  f"Kur şu an {tl_soyle(k)}.")
        durum_yaz(doviz_alarmlari=kalan)

    # ---- Bilgisayar sağlığı ----
    def _pil(self):
        try:
            import psutil
            pil = psutil.sensors_battery()
        except Exception:
            return
        if pil is None:
            return
        if pil.power_plugged:
            self._pil_uyarildi.clear()
            return
        esik = int(self.ayarlar.get("pil_esik", 20))
        for s in (esik, 10):
            if pil.percent <= s and s not in self._pil_uyarildi:
                if self._soyle(random.choice(_m('PIL_MESAJ')), seviye="kritik" if s <= 10 else "onemli", p=int(pil.percent)):
                    self._pil_uyarildi.update(x for x in (esik, 10) if x >= s)
                return

    def _disk(self, simdi):
        bugun = simdi.date().isoformat()
        if self._son().get("disk") == bugun or not (10 <= simdi.hour < 18):
            return
        try:
            import psutil
            bos = psutil.disk_usage("C:\\").free / 1e9
        except Exception:
            return
        if bos >= float(self.ayarlar.get("disk_esik_gb", 10)):
            self._isaretle("disk", bugun)
            return
        if self._soyle(random.choice(_m('DISK_MESAJ')), gb=int(bos)):
            self._isaretle("disk", bugun)

    def _acik_kalma(self, simdi):
        if not (10 <= simdi.hour < 18):
            return
        son = self._son().get("yeniden_baslat")
        if son and (simdi.date() - dt.date.fromisoformat(son)).days < 3:
            return
        try:
            import psutil
            gun = int((time.time() - psutil.boot_time()) // 86400)
        except Exception:
            return
        if gun >= int(self.ayarlar.get("yeniden_baslat_gun", 7)) and \
                self._soyle(random.choice(_m('ACIK_MESAJ')), gun=gun):
            self._isaretle("yeniden_baslat", simdi.date().isoformat())

    def _bellek(self):
        try:
            import psutil
            yuzde = psutil.virtual_memory().percent
        except Exception:
            return
        self._bellek_say = self._bellek_say + 1 if yuzde >= 92 else 0
        if self._bellek_say >= 3 and time.time() - self._son_bellek > 7200:
            if self._soyle(random.choice(_m('BELLEK_MESAJ')), p=int(yuzde)):
                self._son_bellek = time.time()
                self._bellek_say = 0

    # ---- Hava ----
    def _hava_aksam(self, simdi):
        a = self.ayarlar
        if not _aralikta(simdi, _saat(a.get("yarinin_havasi_saat"), "17:30"), _saat(a.get("yarinin_havasi_bitis"), "21:00")):
            return
        bugun = simdi.date().isoformat()
        if self._son().get("hava_aksam") == bugun:
            return
        from . import konum
        yer = konum.varsayilan(self.ayar)
        if not self._aksam_metni or self._aksam_metni[0] != (bugun, konum.anahtar(yer)):
            try:  # konum değişirse aynı gün içinde de yeniden hesaplanır
                self._aksam_metni = ((bugun, konum.anahtar(yer)), brf.yarin_uyarisi(yer) or "")
            except Exception:
                log.exception("Yarının havası alınamadı")
                return
        metin = self._aksam_metni[1]
        if __import__("asistan.dil", fromlist=["ingilizce"]).ingilizce():
            metin = ""                     # bu uyarının metni yalnız Türkçe
        if not metin:
            self._isaretle("hava_aksam", bugun)
        elif self._soyle(metin):
            self._isaretle("hava_aksam", bugun)

    def _yagmur(self, simdi):
        if not (8 <= simdi.hour < 19) or time.time() - self._son_yagmur < 1800:
            return
        bugun = simdi.date().isoformat()
        if self._son().get("yagmur") == bugun:
            return
        self._son_yagmur = time.time()
        from . import konum
        yer = konum.varsayilan(self.ayar)
        sehir = yer["ad"]
        try:
            p = brf.yakin_yagmur(yer)
        except Exception:
            log.exception("Yağmur tahmini alınamadı")
            return
        if p is not None and p >= int(self.ayarlar.get("yagmur_esik", 70)):
            if self._soyle(random.choice(_m('YAGMUR_MESAJ')), p=int(p), yer=brf.bulunma_eki(sehir)):
                self._isaretle("yagmur", bugun)
