"""Niyeti işe çevirir: hangi komut hangi yeteneği çalıştırır, Arya ne söyler."""

import datetime as dt
import json
import logging
import os
import random
import re
import time
import urllib.parse
from dataclasses import dataclass

from . import ag
from . import bilgi
from . import brifing as brf
from . import muzik
from .acici import Acici
from .aliskanlik import Aliskanliklar
from .hafiza import Hafiza
from .uyarilar import AkilliUyarilar, bilgisayar_durumu, esik_kosulu
from .guvenlik import HassasVeriReddedildi, SifrelemeHatasi
from .yonetici2 import Yonetici2Mixin, niyet_kategorisi
from .yonetici3 import Yonetici3Mixin
from .niyet import Niyet, coz
from .sistem import Medya, SesKontrol
from .turkce import sade
from .zaman import Zamanlayicilar, saat_coz, saat_cumlesi, tarih_cumlesi
from .yollar import RUTIN_DOSYASI, ayarlari_kaydet, durum_oku, durum_yaz, genislet

log = logging.getLogger("arya.yonetici")

YARDIM = ("Şunları yapabilirim. YouTube'dan müzik açarım; 'Tarkan'dan Şımarık çal' demen yeter. "
          "Müziği durdurur, devam ettirir, sıradakine geçer, sesi ayarlarım. "
          "'Günaydın' dersen tarih, hava durumu ve yaklaşan özel günlerle günün özetini veririm. "
          "Programlarını ve dosyalarını açarım; mesela 'Excel'i aç' ya da 'ürün kataloğunu aç'. "
          "Saat, tarih, zamanlayıcı ve hatırlatma kurarım; 'saat 3'te toplantıyı hatırlat' diyebilirsin. "
          "'Yaz' dersen söylediklerini açık olan pencereye yazarım. 'Nikola Tesla kimdir' gibi sorulara "
          "Vikipedi'den cevap veririm. 'İşe başlıyorum', 'toplantıya giriyorum', 'mola veriyorum' gibi "
          "rutinlerin de var. 'Şunu unutma' dersen aklımda tutarım, sonra sorabilirsin. "
          "Doğum günlerini kaydeder, zamanı gelince hatırlatırım. Akşamları yarın yağmur varsa söylerim, "
          "'dolar 51'i geçerse haber ver' dersen kuru takip ederim. "
          "Ayrıca görevlerini sıralarım, projelerinde nerede kaldığını söylerim, fikirlerini Fikir Kasası'na "
          "yazarım, gün sonu raporu hazırlarım, dosyalarını içeriğiyle ararım, onaylı sürümleri kilitleyip "
          "değişirse haber veririm. Programları ve pencereleri kapatırım; kaydedilmemiş işin varsa program sorar. "
          "Hepsini görmek için 'paneli aç' de.")
YARDIM_KISA = ("Kısaca: YouTube'dan müzik ve video açarım, programları açar kapatırım, dosya ve klasör bulurum; alarm, hatırlatma "
               "ve zamanlayıcı kurarım; saat, tarih, hava durumu ve haberleri söylerim, notlarını aklımda tutarım. "
               "Mesela 'Tarkan'ın Şımarık şarkısını aç' ya da 'yarın sabah 7'ye alarm kur' diyebilirsin. "
               "Tam liste için 'paneli aç' de.")
FIKRALAR = [
    "Temel'e sormuşlar: Saatin kaç? Temel: Bir tane, demiş.",
    "Temel doktora gitmiş: Doktor bey, nereme dokunsam ağrıyor. Doktor bakmış: Parmağın kırık Temel.",
    "Öğretmen sormuş: Temel, dünyanın en uzun kelimesi hangisi? Temel: Belediye, demiş. "
    "Çünkü içinde bir sürü büro var.",
    "Dursun bilgisayar almış. Temel sormuş: Ne işe yarıyor? Dursun: İşlerimin yarısını yapıyor. "
    "Temel: O zaman iki tane al!",
]


def _yeni_hatirlatma_komutu_mu(S):
    """'Neyi değiştireyim?' sorusundan sonra gelen cümle yeni bir hatırlatma isteğiyse ('hatırlatma yaz …',
    '… hatırlat') düzeltme cevabı sayılmaz."""
    duzeltme = ("degistir", "duzelt", "guncelle", "olsun", "yap", "son ", "onceki", "saatini", "gununu", "konusunu")
    return ("hatirlat" in S or "beni uyar" in S) and not any(k in S for k in duzeltme)


@dataclass
class Yanit:
    metin: str = ""
    cikis: bool = False
    takip: bool = False  # cevaptan sonra uyandırma kelimesi beklemeden dinle
    dikte: bool = False  # cevaptan sonra dikte kaydı başlat
    icerik: str = ""     # doğrudan yazılacak metin
    kategori: str = None  # seslendirme gizliliği: "genel" bulut sesine gidebilir; diğerleri izin gerektirir
    motor: str = None     # cevabı üreten motor: Komut motoru / Yerel YZ (model, süre)
    ek: dict = None       # yazışma ekranı için kartlar (dosyalar, onay, proje, denetim…)
    anlasilmadi: bool = False  # ARYA 5.1: hiçbir katman anlamadı (sesli kanalda sessiz kalmak için)


from .yonetici4 import Yonetici4Mixin  # noqa: E402
from .yonetici5 import Yonetici5Mixin  # noqa: E402
from .yonetici6 import Yonetici6Mixin  # noqa: E402


class Yonetici(Yonetici6Mixin, Yonetici5Mixin, Yonetici4Mixin, Yonetici3Mixin, Yonetici2Mixin):
    def __init__(self, ayar, konusmaci, gorev_kuyrugu):
        self.ayar = ayar
        self.konusmaci = konusmaci
        self.gorev = gorev_kuyrugu
        self.ses = SesKontrol()
        self.medya = Medya()
        self.acici = Acici(ayar)
        self.zaman = Zamanlayicilar(lambda m: self.gorev.put(("alarm", m)))
        self.konus = konusmaci.soyle  # arya.py küreyle senkron bir sürümünü verir
        self.rutinler = self._rutinleri_yukle()
        self.aliskanlik = Aliskanliklar(ayar, gorev_kuyrugu, self.ses)
        self.hafiza = Hafiza()
        self.uyarilar = AkilliUyarilar(ayar, gorev_kuyrugu, self.aliskanlik)
        self._arya2_kur()
        self._yonetici3_kur()
        from .proaktif import Proaktif
        self.proaktif = Proaktif(self)
        from .diyalog import Diyalog
        from .tanilama import Tanilama
        self.diyalog = Diyalog(self)   # ARYA 5: bekleyen işlem, eksik bilgi, düzeltme, kısa süreli bağlam
        self.tanilama = Tanilama()     # ARYA 5: Komut Tanılama (yalnız bellek)

    @staticmethod
    def _rutinleri_yukle():
        try:
            veri = json.loads(RUTIN_DOSYASI.read_text("utf-8"))
            return {r["ad"]: r for r in veri.get("rutinler", []) if r.get("ad")}
        except Exception:
            log.exception("rutinler.json okunamadı")
            return {}

    def baslat(self):
        self.acici.arka_planda_hazirla()
        self.aliskanlik.baslat()
        self.uyarilar.baslat()
        self.dizin.baslat()
        self.proaktif.baslat()

    def acilis_brifingi_gerekli_mi(self):
        if not self.ayar.get("acilista_brifing", True):
            return False
        simdi = dt.datetime.now()
        return 5 <= simdi.hour < 12 and durum_oku().get("son_brifing") != simdi.date().isoformat()

    # ---------- Ana giriş ----------
    def metni_isle(self, metin, kanal="ses"):
        """ARYA 6.2: önce anlama motoru (kullanıcı izniyle, maskelenmiş); kullanılamazsa kural katmanı.
        Her komutun yolu ve süreleri kararlılık kaydına yazılır (metin yazılmaz)."""
        if getattr(self, "_groq_icinde", False):
            return self._kural_isle(metin, kanal)
        bas = time.time()
        self._son_niyet = None
        self._son_anlama = {"yol": "kurallar", "motor": "kurallar", "sure": 0.0}
        try:
            r = self._groq_ile_isle(metin, kanal)
        except Exception:
            log.exception("Anlama katmanı")
            r = None
        if r is None:
            r = self._kural_isle(metin, kanal)
        try:
            self._olcum_hazirla(metin, kanal, r, time.time() - bas)
        except Exception:
            log.debug("Kararlılık ölçümü yazılamadı", exc_info=True)
        return r

    _DUZELTME = re.compile(r"(?i)^\s*(yok|hayır|hayir|yanlış|yanlis|değil|degil|olmadı|olmadi)\b")

    def _olcum_hazirla(self, metin, kanal, r, sure):
        """Komutun sonucu sınıflanır; sesli kanalda arya.py konuşma sürelerini ekleyip kaydı yazar, öteki kanallarda
        burada yazılır. 'yapildi' = bir iş çalıştı (doğru olduğu kullanıcı düzeltmezse kabul edilir)."""
        from . import kararlilik
        from .anlama_groq import basarisiz_mi
        a = getattr(self, "_son_anlama", None) or {}
        if a.get("yol") == "sessiz" or (r is not None and getattr(r, "anlasilmadi", False) and not (r.metin or "")
                                        and a.get("tur") == "ortam"):
            sonuc = "ortam"
        elif r is None or basarisiz_mi(r):
            sonuc = "anlasilmadi"
        elif a.get("yol") == "sor" or (getattr(r, "takip", False) and (r.metin or "").rstrip().endswith("?")):
            sonuc = "soru"
        elif a.get("yol") == "sohbet":
            sonuc = "sohbet"
        else:
            sonuc = "yapildi"
        niyet = getattr(self, "_son_niyet", None)
        duzeltme = bool(niyet and "duzelt" in niyet) or \
            (bool(self._DUZELTME.search(metin or "")) and a.get("tur") == "takip")
        self._son_olcum = {"kanal": kanal, "yol": a.get("yol"), "niyet": niyet, "motor": a.get("motor"),
                           "anlama_sn": a.get("sure"), "isleme_sn": round(max(0.0, sure - (a.get("sure") or 0)), 2),
                           "sonuc": sonuc, "neden": a.get("neden"), "duzeltme": duzeltme}
        if kanal != "ses":
            self.olcum_yaz()

    def olcum_yaz(self, **ek):
        from . import kararlilik
        o = dict(getattr(self, "_son_olcum", None) or {})
        if not o:
            return
        self._son_olcum = None
        o.update({k: v for k, v in ek.items() if v is not None})
        if o.get("sonuc") == "ortam":
            kararlilik.olay("ortam", kanal=o.get("kanal"), motor=o.get("motor"))
            return
        if o.pop("duzeltme", False):
            kararlilik.olay("duzeltme", kanal=o.get("kanal"))
        kararlilik.olay("komut", **o)

    def groq_on_anla(self, metin):
        """6.2: sesli kanalda kurallar 'açık komut' görmediğinde (zayıf çağrı) Groq'a sorulur. Döner: tür ya da None."""
        try:
            from .anlama_groq import GroqAnlama
            g = getattr(self, "_groq_anlama", None)
            if g is None:
                g = self._groq_anlama = GroqAnlama(self)
            if not g.etkin()[0]:
                return None
            a = g.anla(metin, "ses", onbellege_yaz=True)
            return a["tur"] if a else None
        except Exception:
            log.debug("Groq ön anlama yapılamadı", exc_info=True)
            return None

    def _groq_ile_isle(self, metin, kanal):
        """6.2: anlama motoru (Groq ve yedekleri) + tek karar noktası (anlama_groq.karar). Döner Yanit ya da None
        (None: özgün cümle ARYA'nın kurallarıyla işlenir)."""
        from .anlama_groq import _YAPAMAM, GroqAnlama, basarisiz_mi, karar
        g = getattr(self, "_groq_anlama", None)
        if g is None:
            g = self._groq_anlama = GroqAnlama(self)
        self._son_anlama = {"yol": "kurallar", "motor": "kurallar", "sure": 0.0}
        if g.atla_mi(metin, kanal):
            self._son_anlama["neden"] = "kısa kesin komut"
            return None
        ok, neden = g.etkin()
        if not ok:
            self._son_anlama["neden"] = f"anlama motoru yok: {neden}"
            return None
        a = g.anla(metin, kanal)
        if a is None:
            self._son_anlama.update(neden=f"motor cevap vermedi ({g.son_hata_turu})", sure=g.son_sure or 0.0)
            return None
        cagrili = kanal != "ses" or bool(getattr(self, "_ses_cagrili", True))
        k = karar(a, metin, kanal, self.ayar, cagrili)
        self._son_anlama = {"yol": k["yol"], "motor": a.get("model") or "?", "sure": a["sure"], "neden": k["neden"],
                            "tur": a["tur"]}
        self._tani("groq_anlama", a["tur"], komut=len(a["komutlar"]), sure=a["sure"])
        motor = f"Anlama · {a['sure']} sn" + (f" · {a['model'].split('/')[-1]}" if a.get("model") else "")
        if k["yol"] != "kaliplar":
            log.info("Anlama kararı: %s (%s)", k["yol"], k["neden"])
        if k["yol"] == "kurallar":
            return None
        if k["yol"] == "sessiz":
            return Yanit("", anlasilmadi=True, motor=motor)
        if k["yol"] == "sor":
            return Yanit(k["metin"], takip=True, kategori="genel", motor=motor)
        if k["yol"] == "sohbet":
            return Yanit(k["metin"], kategori="genel", motor=motor)
        # kalıp komutlar: ARYA'nın kendi komut motoru çalıştırır
        if getattr(self, "bekleyen", None):
            self.bekleyen = None  # kullanıcı soruyu bırakıp yeni bir iş istedi
        d = getattr(self, "diyalog", None)
        if d is not None and getattr(d, "bekleyen", None):
            d.bekleyen = None
        yanitlar = []
        for kalip in k["komutlar"]:
            self._groq_icinde = True
            try:
                r = self._kural_isle(kalip, kanal)
            finally:
                self._groq_icinde = False
            if basarisiz_mi(r):
                log.info("Anlama: kalıp komut kurallarda karşılık bulmadı")
                r = None
            yanitlar.append(r)
        if not any(yanitlar):
            if a["cevap"]:
                return Yanit(a["cevap"], kategori="genel", motor=motor)
            self._son_anlama["yol"] = "kurallar"
            return None  # kurallar özgün cümleyle bir kez daha dener
        tamam = [r for r in yanitlar if r is not None]
        son = tamam[-1]
        if len(tamam) > 1:
            metinler = [(r.metin or "").strip() for r in tamam if (r.metin or "").strip()]
            son = Yanit(" ".join(metinler), cikis=any(r.cikis for r in tamam), takip=son.takip, dikte=son.dikte,
                        icerik=son.icerik, kategori=son.kategori, ek=son.ek)
        if len(tamam) < len(yanitlar):
            son.metin = ((son.metin or "") + " Bir isteğini yapamadım.").strip()
        if a["cevap"] and _YAPAMAM.search(a["cevap"]) and not _YAPAMAM.search(son.metin or ""):
            son.metin = ((son.metin or "") + " " + a["cevap"]).strip()
        son.motor = motor + " → " + (getattr(son, "motor", None) or "Komut motoru")
        return son

    def _kural_isle(self, metin, kanal="ses"):
        """kanal: 'ses' (mikrofon), 'panel' (panel komut kutusu) ya da 'yazi' (yazı modu). Onay beklentileri
        yalnızca başlatıldıkları kanaldan gelen cevapla sonuçlanır."""
        self._kanal = kanal
        try:
            bekleyen = self._bekleyeni_isle(metin or "", kanal)
        except (HassasVeriReddedildi, SifrelemeHatasi) as e:
            self.bekleyen = None
            bekleyen = Yanit(self._guvenlik_cevabi(e), kategori="genel")
        except Exception:
            log.exception("Bekleyen işlem")
            self.bekleyen = None
            bekleyen = Yanit("Bunu yaparken bir sorun çıktı. Ayrıntıyı kayıt dosyasına yazdım.")
        if bekleyen is not None:
            self._tani("onay_cevabi", "bekleyen onay/devam")
            return bekleyen
        # ARYA 5.1: "Hangi şarkıyı açayım?" sorusunun cevabı
        sarki = self._sarki_cevabi(metin or "")
        if sarki is not None:
            return sarki
        kapat = self._kapat_cevabi(metin or "")  # ARYA 5.2: "Hangi programı kapatayım?" cevabı
        if kapat is not None:
            return kapat
        # ARYA 5: doğal dil ve diyalog katmanı (hatırlatma ailesi, eksik bilgi, düzeltme, bağlam göndermeleri)
        diyalog = getattr(self, "diyalog", None)
        if diyalog is not None:
            try:
                y = diyalog.isle(metin or "", kanal)
            except (HassasVeriReddedildi, SifrelemeHatasi) as e:
                y = Yanit(self._guvenlik_cevabi(e), kategori="genel")
            except Exception:
                log.exception("Diyalog katmanı")
                y = None
            if y is not None:
                if not getattr(y, "motor", None):
                    y.motor = "Anlama ve diyalog"
                diyalog.baglami_izle()
                yeni_iz = diyalog.son_izler[getattr(diyalog, "iz_sayisi", 0):] if diyalog.son_izler else []
                izler = yeni_iz[-1]["karar"] if yeni_iz else ("bilgi_sorusu" if diyalog.bekleyen else "diyalog_yaniti")
                self._tani("diyalog", izler, eksik=bool(diyalog.bekleyen), takip=bool(y.takip))
                if izler in ("hatirlatma_duzeltildi", "bekleyen_vazgec") and getattr(self, "tanilama", None):
                    self.tanilama.duzeltildi()
                log.info("Niyet: diyalog (%s%s)", izler, ", bilgi bekleniyor" if diyalog.bekleyen else "")
                self._son_niyet = "diyalog:" + str(izler)
                if izler == "hatirlatma_kaydedildi" and not getattr(self, "_deneme", False):
                    try:
                        from .komut_kullanim import say
                        say("hatirlatma")
                    except Exception:
                        pass
                return y
        niyet = coz(metin, self.ayar.get("uyandirma_kelimeleri") or [],
                    [(ad, r.get("tetikleyiciler") or []) for ad, r in self.rutinler.items()])
        if niyet is None:
            return None
        from .gizlilik import niyet_ozeti
        log.info("Niyet: %s", niyet_ozeti(niyet, tanilama=bool(self.ayar.get("tanilama_modu"))))
        self._tani("komut_motoru", niyet.tur, parametreler=sorted(k for k in niyet.p if not k.startswith("_")))
        self._son_niyet = niyet.tur + (f":{niyet.p.get('eylem')}" if isinstance(niyet.p.get("eylem"), str) else "")
        try:
            r = self.calistir(niyet, kanal)
            try:  # 6.2: kalıcı kullanım sayacı (yalnız iş adı; kısayol önerileri için). Canlı sınama sayılmaz.
                from .komut_kullanim import say
                if not getattr(self, "_deneme", False):
                    say(niyet.tur)
            except Exception:
                pass
            if diyalog is not None:
                diyalog.baglami_izle()
            return r
        except (HassasVeriReddedildi, SifrelemeHatasi) as e:
            return Yanit(self._guvenlik_cevabi(e), kategori="genel")
        except Exception:
            log.exception("Komut çalıştırılamadı: %s", niyet.tur)
            self._tani("hata", niyet.tur)
            return Yanit("Bunu yaparken bir sorun çıktı. Ayrıntıyı kayıt dosyasına yazdım.")

    def _tani(self, katman, niyet, **ek):
        """Komut tanılama kaydı (yalnız bellek; panelde 'Komut Tanılama' açıkken görünür)."""
        t = getattr(self, "tanilama", None)
        if t is not None:
            try:
                t.niyet(katman, niyet, **ek)
            except Exception:
                pass

    def calistir(self, n: Niyet, kanal=None):
        if kanal:
            self._kanal = kanal
        f = getattr(self, f"_n_{n.tur}", None)
        if f is None:
            return Yanit("Bunu henüz yapamıyorum.", kategori="genel")
        engel = self._ag_kapisi(n.tur)
        if engel:
            return Yanit(engel, kategori="genel")
        try:
            r = f(dict(n.p, _metin=n.metin))
        except ag.AgKapali:
            r = Yanit("Çevrimdışı moddayım; bu iş internet gerektiriyor. 'Hibrit moda geç' dersen yaparım.",
                      kategori="genel")
        r = r if isinstance(r, Yanit) else Yanit(r or "")
        if r.kategori is None:
            r.kategori = niyet_kategorisi(n.tur)
        if r.metin and not r.takip:
            r.metin = self._kisalt(r.metin, n.tur)
        return r

    @staticmethod
    def _guvenlik_cevabi(e):
        if isinstance(e, HassasVeriReddedildi):
            return str(e)
        return ("Bu içerikte hassas bilgi var ve şu an güvenli şifreleme yapamadığım için kaydetmedim. "
                "Düz metin olarak saklamıyorum.")

    # ---------- Arya ----------
    def _n_cikis(self, p):
        return Yanit("Görüşmek üzere.", cikis=True)

    def _n_veda(self, p):
        return random.choice(["Görüşürüz! İhtiyacın olursa buradayım.", "Görüşmek üzere, ben buradayım."])

    def _n_uyu(self, p):
        return "Peki."

    def _n_tesekkur(self, p):
        return random.choice(["Rica ederim.", "Ne demek, her zaman.", "Rica ederim, başka bir şey olursa buradayım."])

    def _n_yardim(self, p):
        if getattr(self, "_kanal", "ses") == "ses":  # ARYA 5.2: sesli cevap kısa (uzun liste bir dakika sürüyordu)
            return YARDIM_KISA
        return YARDIM

    def _n_sohbet(self, p):
        konu = p.get("konu")
        if konu == "nasilsin":
            return random.choice(["İyiyim, teşekkür ederim! Senin için ne yapabilirim?",
                                  "Gayet iyiyim. Bugün neye yardım edeyim?"])
        if konu == "kimsin":
            return "Ben Arya, senin kişisel asistanın. Müzik açarım, programlarını açarım, günün özetini veririm."
        if konu == "fikra":
            return random.choice(FIKRALAR)
        if konu == "su_ictim":
            return random.choice(["Aferin! Böbreklerin sana teşekkür ediyor.",
                                  "Harika! Bir bardak daha içersen seni gerçekten çok severim.",
                                  "Süpersin. Bu hızla gidersen bitkilerle yarışı kazanırsın."])
        if konu == "yemek_yedim":
            return random.choice(["Afiyet olsun! Şarj yüzde yüz, devam edebiliriz.",
                                  "Afiyet şeker olsun. Şimdi bir kahve, sonra işlere hücum!",
                                  "Afiyet olsun! Umarım tatlı da vardı."])
        if konu == "duyuyor":
            return "Evet, seni duyuyorum."
        if konu == "selam":
            return random.choice(["Merhaba!", "Selam, buradayım."])
        return "Buradayım."

    # ---------- Zaman ----------
    def _n_saat(self, p):
        return saat_cumlesi()

    def _n_tarih(self, p):
        return tarih_cumlesi()

    def _n_zamanlayici_kur(self, p):
        return self.zaman.kur(p["saniye"], p.get("mesaj"))

    def _n_zamanlayici_iptal(self, p):
        return self.zaman.iptal()

    def _n_zamanlayici_iptal_son(self, p):
        return self.zaman.iptal_son()

    def _n_zamanlayici_kalan(self, p):
        return self.zaman.kalan()

    def _n_zamanlayici_saatli(self, p):
        return ("Saati anlayamadım. 'Saat 3'te toplantıyı hatırlat' ya da '20 dakika sonra çayı hatırlat' "
                "gibi söyleyebilirsin.")

    def _n_hatirlatma_saatli(self, p):
        """Hatırlatmayı kaydeder ve KAYITTAKİ bilgiyle teyit eder. Aynısı varsa yenisini eklemez."""
        import re as _re
        from .zaman import teyit_metni
        t = saat_coz(p["saat"], p["dakika"], p.get("nitelik"), p.get("tarih") or {})
        mesaj = p.get("mesaj")
        if not mesaj and _re.search(r"\b(bunu|şunu|sunu|onu)\b", p.get("_metin") or "", _re.I):
            b = self.isler.baglam  # "gelecek hafta bunu hatırlat": bağlamdaki kayıt/görev
            if b.get("kayit"):
                r = self.v.getir(*b["kayit"]) or {}
                mesaj = r.get("icerik") or r.get("baslik")
            elif b.get("gorev"):
                mesaj = (self.v.getir("gorevler", b["gorev"]) or {}).get("baslik")
            if mesaj:
                mesaj = mesaj.rstrip(".")
        if t <= dt.datetime.now():
            from .zaman import AYLAR
            return Yanit(f"{t.day} {AYLAR[t.month - 1]} saat {t:%H.%M} geçmişte kalıyor, hatırlatma kurmadım. "
                         "Başka bir gün ya da saat söyler misin?", kategori="genel")
        kayit, yeni = self.zaman.hatirlatma_ekle(t, mesaj)
        self.son_hatirlatma = kayit["kimlik"]
        if not yeni:
            return "Bu hatırlatma zaten kayıtlı: " + teyit_metni(kayit, "oluşturmuştun")
        return teyit_metni(kayit)

    def _son_hatirlatma(self):
        h = self.zaman.bul(getattr(self, "son_hatirlatma", None)) if getattr(self, "son_hatirlatma", None) else None
        return h or self.zaman.son_saatli()

    def _n_hatirlatma_goster(self, p):
        from .zaman import teyit_metni
        h = self._son_hatirlatma()
        if not h:
            return "Kurulu bir saatli hatırlatma yok."
        self.son_hatirlatma = h["kimlik"]
        return "Son hatırlatman: " + teyit_metni(h, "kurmuştuk").replace(" hatırlatmasını kurmuştuk.", " hatırlatması.") \
            .replace(" hatırlatmayı kurmuştuk.", " hatırlatma.")

    def _n_toplanti_durumu(self, p):
        t = self.modlar.toplanti()
        if not t:
            return "Toplantı modu kapalı."
        try:
            dk = int((dt.datetime.now() - dt.datetime.fromisoformat(t["baslangic"])).total_seconds() // 60)
            return f"Toplantı modu açık, {dk} dakikadır. Bitirmek için 'toplantı bitti' de."
        except Exception:
            return "Toplantı modu açık. Bitirmek için 'toplantı bitti' de."

    def _n_hatirlatma_duzelt(self, p):
        """Son hatırlatmanın saatini/gününü/konusunu SİLMEDEN değiştirir."""
        h = self._son_hatirlatma()
        if not h:
            return "Düzeltilecek bir hatırlatma bulamadım."
        degisim = self._hatirlatma_degisimi(p.get("sorgu") or p.get("_metin") or "")
        if not degisim:
            kimlik = h["kimlik"]
            self._bekle("girdi", sure=60, fn=lambda m: self._hatirlatma_uygula(kimlik, self._hatirlatma_degisimi(m)),
                        kategori="hatirlatma", yeni_komut_mu=_yeni_hatirlatma_komutu_mu)
            return Yanit("Neyi değiştireyim? Saati, günü ya da konuyu söyleyebilirsin.", takip=True, kategori="genel")
        yeni_mi = time.time() - max(h.get("eklenme", 0), h.get("guncelleme", 0)) < 15 * 60
        if p.get("duzeltme") and not yeni_mi:  # "yarın değil pazartesi" ama yakın zamanda hatırlatma kurulmadı
            from .zaman import teyit_metni
            kimlik = h["kimlik"]
            return self._sor_onay("Son hatırlatman şu: " + teyit_metni(h, "kurmuştun") + " Bunu mu değiştireyim?",
                                  lambda: self._hatirlatma_uygula(kimlik, degisim), eylem="degistir",
                                  hedef=("hatirlatma", kimlik), kategori="hatirlatma")
        return self._hatirlatma_uygula(h["kimlik"], degisim)

    def _hatirlatma_degisimi(self, metin):
        """Düzeltme cümlesinden {saat, dakika, tarih, mesaj} çıkarır (bulduklarını)."""
        import re as _re
        from .niyet import zaman_bul
        from .zaman import _varsayilan_saat
        S = sade(metin)
        d = {}
        m = _re.search(r"\b(\d{1,2})[.:](\d{2})\b", metin or "")
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            d["saat"], d["dakika"] = int(m.group(1)), int(m.group(2))
        sonra = S.split(" degil ", 1)[1] if " degil " in f" {S} " and len(S.split(" degil ", 1)) > 1 else S
        z = zaman_bul(sonra)
        if z:
            sa, dk, nitelik, tarih = z
            saat_acik = bool(_re.search(r"\bsaat\b|\d+\s?(de|da|te|ta|e|a|ye|ya)\b|\b(sabah|aksam|ogle|ogleden|gece)\b|"
                                        r"\b(bucuk|ceyrek)\b", sonra))
            if saat_acik and "saat" not in d:
                d["saat"], d["dakika"] = _varsayilan_saat(sa, nitelik), dk
            if tarih:
                d["tarih"] = tarih
        m = _re.search(r"konusunu\s+(.+?)\s+(yap|olarak|olsun|degistir)", metin or "", _re.I)
        if m:
            d["mesaj"] = m.group(1).strip()
        return d

    def _hatirlatma_uygula(self, kimlik, degisim):
        from .zaman import tarih_hesapla, teyit_metni
        h = self.zaman.bul(kimlik)
        if not h:
            return "Bu hatırlatma artık kayıtlı değil (zamanı gelmiş ya da silinmiş olabilir)."
        if not degisim:
            return "Ne değiştireceğimi anlayamadım; hatırlatmaya dokunmadım."
        eski = dt.datetime.fromtimestamp(h["bitis"])
        sa, dk = degisim.get("saat", eski.hour), degisim.get("dakika", eski.minute)
        if degisim.get("tarih"):
            yeni = tarih_hesapla(degisim["tarih"], sa, dk)
        else:
            yeni = eski.replace(hour=sa, minute=dk)
            if yeni <= dt.datetime.now():
                return Yanit(f"Saat {sa:02d}.{dk:02d} bugün için geçmişte kalıyor. Günü de söyler misin?",
                             kategori="genel")
        if yeni <= dt.datetime.now():
            return Yanit("Bu tarih geçmişte kalıyor; hatırlatmaya dokunmadım.", kategori="genel")
        h2 = self.zaman.guncelle(kimlik, bitis=yeni.timestamp(), mesaj=degisim.get("mesaj"))
        self.son_hatirlatma = kimlik
        return Yanit("Tamam. " + teyit_metni(h2, "güncelledim"), kategori="hatirlatma")

    # ---------- Bilgi (salt okunur) ----------
    def _n_vikipedi(self, p):
        konu = p.get("konu") or ""
        hafizadan = self.isler.hafizada_ara(p.get("_metin") or konu, esik=0.6)
        if hafizadan:
            return self.isler.hafizadan_cevap(p.get("_metin") or konu, esik=0.6)
        try:
            sonuc = bilgi.vikipedi(konu)
        except Exception:
            log.exception("Vikipedi")
            sonuc = None
        if sonuc and sonuc[1]:
            return f"Vikipedi'ye göre: {sonuc[1]}"
        return self._internette_aramayi_oner(p.get("_metin") or konu, f"Vikipedi'de {konu} bulamadım.")

    def _n_doviz(self, p):
        """Kur alınamazsa son kayıtlı kuru TARİHİYLE söyler."""
        try:
            c = bilgi.doviz_cumlesi(tuple(p.get("kodlar") or ("USD", "EUR")))
            if c:
                metin = f"{bilgi.SON_KAYNAK} kuruna göre {c[0].lower() + c[1:]}"
                durum_yaz(son_doviz={"zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "metin": metin})
                return metin
            return "Bu kuru bulamadım."
        except Exception as e:
            if not isinstance(e, ag.AgKapali):
                log.warning("Döviz alınamadı: %s", type(e).__name__)
            son = durum_oku().get("son_doviz")
            neden = "Çevrimdışı moddayım" if isinstance(e, ag.AgKapali) else "Güncel kura şu an ulaşamadım"
            if son:
                return f"{neden}. Son kayıtlı bilgi {son['zaman']} tarihli: {son['metin']}"
            return f"{neden} ve kayıtlı bir kur bilgim yok."

    def _n_haber(self, p):
        try:
            h = bilgi.haber_basliklari(self.ayar.get("haber_rss"), 5)
        except Exception:
            log.exception("Haberler")
            h = []
        if not h:
            return "Haber başlıklarına şu an ulaşamadım."
        kaynak = self.ayar.get("haber_kaynagi_adi") or "Haber"
        return f"{kaynak}'ndan son başlıklar. " + ". ".join(h) + "." if kaynak.endswith("Ajansı") \
            else f"{kaynak} başlıkları. " + ". ".join(h) + "."

    # ---------- Günlük kendiliğinden hatırlatmalar ----------
    def _n_aliskanlik(self, p):
        d = p.get("durum")
        if d == "bugun_kapat":
            durum_yaz(aliskanlik_kapali_gun=dt.date.today().isoformat())
            return "Peki, bugün kendiliğimden bir şey söylemeyeceğim. Sen çağırırsan buradayım."
        if d == "kapat":
            self.ayar["aliskanliklar_acik"] = False
            ayarlari_kaydet(self.ayar)
            return "Günlük hatırlatmaları kapattım. İstediğinde 'günlük hatırlatmaları aç' demen yeterli."
        self.ayar["aliskanliklar_acik"] = True
        ayarlari_kaydet(self.ayar)
        durum_yaz(aliskanlik_kapali_gun=None)
        return "Günlük hatırlatmalar açık. Su, yemek, molalar ve özel günler benden sorulur."

    # ---------- Hafıza ----------
    # Notlar: yonetici2 (veritabanı). Doğum günleri ve yıldönümleri ozel_gunler.json'da kalır.
    def _n_kisi_tarih_kaydet(self, p):
        return self.hafiza.tarih_kaydet(p["ad"], p["ay"], p["gun"])

    def _n_kisi_tarih_sor(self, p):
        return self.hafiza.tarih_sor(p.get("kisi") or "") or \
            "Bunu bilmiyorum. 'Ahmet'in doğum günü 12 Mart' diyerek ekleyebilirsin."

    def _n_kisi_tarih_sil(self, p):
        return self.hafiza.tarih_sil(p.get("kisi") or "") or "Böyle bir kayıt bulamadım."

    def _n_kisi_tarih_eksik(self, p):
        return "Tarihi de söyler misin? Mesela 'Ahmet'in doğum günü 12 Mart'."

    def _n_dogum_gunleri(self, p):
        return self.hafiza.yaklasan_dogum_gunleri()

    # ---------- Akıllı uyarılar ----------
    def _n_doviz_alarm(self, p):
        from .bilgi import KUR_ADLARI, doviz_kurlari, tl_soyle
        self.uyarilar.alarm_ekle(p["kod"], p["yon"], p["deger"])
        ad = KUR_ADLARI.get(p["kod"], p["kod"])
        cumle = (f"Tamam, {ad} {esik_kosulu(p['deger'], p['yon'])} haber vereceğim. "
                 "Merkez Bankası kuru günde bir kez, öğleden sonra açıklanıyor; ona bakacağım.")
        try:
            _, kurlar = doviz_kurlari()
            k = kurlar.get(p["kod"])
            if k is not None:
                cumle += f" Şu an {tl_soyle(k)}."
        except Exception:
            pass
        return cumle

    def _n_doviz_alarm_eksik(self, p):
        return "Hangi değeri bekleyeyim? Mesela 'dolar 51 lirayı geçerse haber ver' diyebilirsin."

    def _n_doviz_alarm_listele(self, p):
        from .bilgi import KUR_ADLARI
        liste = self.uyarilar.alarmlar()
        if not liste:
            return "Kurulu bir döviz alarmı yok."
        return "Döviz alarmların: " + "; ".join(
            f"{KUR_ADLARI.get(x['kod'], x['kod'])} {esik_kosulu(x['deger'], x['yon'])}" for x in liste) + "."

    def _n_doviz_alarm_sil(self, p):
        n = self.uyarilar.alarm_sil()
        return "Döviz alarmlarını sildim." if n else "Kurulu bir döviz alarmı yoktu."

    def _n_bilgisayar_durumu(self, p):
        return bilgisayar_durumu()

    # ---------- Dikte ----------
    def _n_dikte(self, p):
        if p.get("icerik"):
            return Yanit("", icerik=p["icerik"])
        return Yanit("Dinliyorum. Konuşman bitince iki saniye sus, yazayım.", dikte=True)

    # ---------- Rutinler ----------
    def _n_rutin(self, p):
        r = self.rutinler.get(p.get("ad"))
        if not r:
            return "Bu rutini bulamadım."
        for adim in r.get("adimlar") or []:
            try:
                self._rutin_adimi(adim)
            except Exception:
                log.exception("Rutin adımı çalışmadı: %s", ", ".join(adim))
        return ""

    def _rutin_adimi(self, a):
        if "soyle" in a:
            self.konus(a["soyle"])
        elif "program" in a:
            self.acici._hazir.wait(timeout=15)
            ad = str(a["program"])
            parca = sade(ad).split()
            program, puan = self.acici.program_bul(parca, " ".join(parca))
            if program and puan >= 0.62:
                self.acici._baslat(program[2], program[1])
            else:
                log.warning("Rutin: program bulunamadı: %s", ad)
        elif "klasor" in a or "dosya" in a:
            yol = genislet(a.get("klasor") or a.get("dosya"))
            if yol.exists():
                os.startfile(str(yol))
            else:
                log.warning("Rutin: yol yok: %s", yol)
        elif "site" in a:
            ag.tarayici_ac(a["site"], "rutin sitesi")
        elif "muzik" in a:
            self._youtube_cal(a["muzik"])
        elif "medya" in a:
            {"duraklat": self.medya.duraklat, "devam": self.medya.devam}.get(a["medya"], lambda: None)()
        elif "ses" in a:
            if a["ses"] == "sessiz":
                self.ses.sessiz(True)
            elif a["ses"] == "sesli":
                self.ses.sessiz(False)
            else:
                self.ses.ayarla(int(a["ses"]))
        elif "brifing" in a:
            self.konus(self.raporlar.brifing(), "brifing")
        elif "toplanti" in a:
            self.konus(self._toplanti_basla() if a["toplanti"] == "basla" else self._toplanti_bitir(), "toplanti")
        elif "gun_sonu" in a:
            self.konus(self.raporlar.gun_sonu(), "rapor")
        elif "alan" in a:
            self.modlar.alan_ayarla(a["alan"])
        elif "zamanlayici" in a:
            self.zaman.kur(float(a["zamanlayici"]) * 60, a.get("mesaj"), duz=True)
        elif "bekle" in a:
            time.sleep(float(a["bekle"]))

    # ---------- Bilgi ----------
    def _n_brifing(self, p):
        return self.raporlar.brifing(ayrintili=bool(p.get("ayrintili")) or self.modlar.konusma() == "ayrintili")

    def _n_hava(self, p):
        """Varsayılan konum ya da soruda geçen şehir; başka şehir sorusu varsayılanı değiştirmez.
        Güncel hava alınamazsa (çevrimdışı / bağlantı yok) aynı konumun kayıtlı bilgisini TARİHİYLE söyler."""
        from . import konum
        sehir = p.get("sehir") or konum.sorudaki_sehir(p.get("_metin") or "")
        return self.raporlar.hava(sehir, int(p.get("gun") or 0))

    def _n_ozel_gunler(self, p):
        bugun = dt.date.today()
        ay = p.get("ay")
        if ay:  # ARYA 5.2: "bu ayın / Kasım ayındaki önemli günler"
            if ay.startswith("ay:"):
                n = int(ay[3:])
                yil = bugun.year if n >= bugun.month else bugun.year + 1
            else:
                n = bugun.month + int(ay)
                yil = bugun.year + (n - 1) // 12
                n = (n - 1) % 12 + 1
            return brf.ay_ozel_gunleri_yaniti(bugun, yil, n)
        return brf.ozel_gunler_yaniti(bugun, 30)

    def _n_gun_hesapla(self, p):
        """ARYA 5.2: 'Mayıs ayının 9. günü hangi güne denk geliyor?' (yıl yoksa sıradaki 9 Mayıs)."""
        from .niyet import GUN_ADI_TR
        bugun = dt.date.today()
        ay, gun, yil = p.get("ay"), p.get("gun"), p.get("yil")
        aylar = brf.AYLAR
        try:
            t = dt.date(yil or bugun.year, ay, gun)
        except (TypeError, ValueError):
            return Yanit(f"{aylar[ay - 1] if ay else 'O ay'} ayında {gun} diye bir gün yok.", kategori="genel")
        if yil is None and t < bugun:
            try:
                t = dt.date(bugun.year + 1, ay, gun)
            except ValueError:
                pass
        gecmis = t < bugun
        fiil = "denk geliyordu" if gecmis else ("bugün" if t == bugun else "denk geliyor")
        if t == bugun:
            return Yanit(f"{gun} {aylar[ay - 1]} {t.year} bugün, {GUN_ADI_TR[t.weekday()]}.", kategori="genel")
        return Yanit(f"{gun} {aylar[ay - 1]} {t.year} {GUN_ADI_TR[t.weekday()]} gününe {fiil}.", kategori="genel")

    # ---------- Ses ----------
    def _n_ses(self, p):
        mod = p.get("mod")
        if mod == "sessiz":
            self.ses.sessiz(True)
            return ""
        if mod == "sesli":
            self.ses.sessiz(False)
            return "Ses açıldı."
        if mod == "yuzde":
            s = self.ses.ayarla(p["deger"])
            return f"Ses yüzde {s}." if s is not None else "Sesi ayarlayamadım."
        if mod == "sor":
            s = self.ses.seviye()
            return f"Ses şu an yüzde {s}." if s is not None else "Ses seviyesini okuyamadım."
        fark = p.get("adim", 10) * (1 if mod == "yukari" else -1)
        if mod == "yukari" and self.ses.sessiz_mi():
            self.ses.sessiz(False)
        s = self.ses.degistir(fark)
        return f"Ses yüzde {s}." if s is not None else ""

    # ---------- Medya ----------
    def _n_medya(self, p):
        e = p.get("eylem")
        if e == "duraklat":
            self.medya.duraklat()
            return ""
        if e == "devam":
            self.konus("Devam ediyorum.")
            self.medya.devam()
            return ""
        if e == "sonraki":
            self.medya.sonraki()
            return ""
        if e == "onceki":
            self.medya.onceki()
            return ""
        if e == "kapat":
            # ARYA 5.2: "filmi / videoyu kapat": önce durdurur; YouTube sekmesi güvenle bulunursa yalnız onu kapatır
            caliyordu = self.medya.durum() == "caliyor"
            if caliyordu:
                self.medya.duraklat()
            from . import pencere
            if pencere.video_sekmesini_kapat():
                return "Kapattım."
            return "Durdurdum." if caliyordu else "Açık bir video sekmesi bulamadım."
        if e == "ne_caliyor":
            b = self.medya.ne_caliyor()
            if not b or not b[0]:
                return "Şu an çalan bir şey göremiyorum."
            baslik = muzik.baslik_temizle(b[0])
            return f"Şu an {b[1]}, {baslik} çalıyor." if b[1] and b[1].lower() not in baslik.lower() \
                else f"Şu an {baslik} çalıyor."
        return ""

    def _n_youtube_ac(self, p):
        ag.tarayici_ac("https://www.youtube.com", "YouTube")
        return "YouTube açılıyor."

    def _n_tanilama(self, p):
        t = getattr(self, "tanilama", None)
        if t is None:
            return Yanit("Komut tanılama bu çalıştırmada yok.", kategori="genel")
        if p.get("eylem") == "durdur":
            t.durdur()
            return Yanit("Komut tanılamayı durdurdum; söylediklerinin metnini sildim.", kategori="genel")
        t.baslat(15)
        try:
            self.panel_ac("tanilama")
        except Exception:
            pass
        return Yanit("Komut tanılamayı 15 dakika açtım. Söylediklerin maskelenmiş olarak yalnız bellekte tutulacak; "
                     "panelde her komutun yolunu görebilirsin.", kategori="genel")

    def _n_site_ac(self, p):
        """ARYA 5.1: söylenen web adresini tarayıcıda açar ('hürriyet.com.tr' → hurriyet.com.tr)."""
        adres = (p.get("adres") or "").strip().lower()
        adres = adres.translate(str.maketrans("çğıöşü", "cgiosu"))
        if not re.fullmatch(r"(www\.)?[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", adres):
            return Yanit("Adresi anlayamadım; yazarak söyler misin?", kategori="genel")
        ag.tarayici_ac("https://" + adres, adres)
        return Yanit(f"{adres} açılıyor.", kategori="genel")

    def _sarki_cevabi(self, metin):
        """'Hangi şarkıyı açayım?' sorusundan sonra gelen cevap şarkı adıdır (başka açık bir komut değilse)."""
        b = getattr(self, "_muzik_bekliyor", None)
        if not b:
            return None
        self._muzik_bekliyor = None
        if time.time() - b[0] > 60 or not metin.strip():
            return None
        from .anlama import vazgec_mi
        if vazgec_mi(metin):
            return Yanit("Tamam.", kategori="genel")
        n = coz(metin, self.ayar.get("uyandirma_kelimeleri") or [])
        if n is not None and n.tur not in ("bilinmiyor", "muzik", "ac", "yz_sor", "hafiza_sor", "vikipedi", "web_ara"):
            return None  # başka bir komut: normal yoldan işlenir
        if n is not None and n.tur == "muzik" and n.p.get("sorgu"):
            sorgu = n.p["sorgu"]
        else:
            sorgu = re.sub(r"(?i)\b(aç|ac|açar mısın|açsana|çal|çalar mısın|çalsana|lütfen|şarkısını|şarkısı|şarkı|"
                           r"videosunu|videosu)\b", " ", metin)
            sorgu = re.sub(r"\s+", " ", sorgu).strip(" .,!?")
        if not sorgu:
            return Yanit("Şarkının adını söyler misin?", kategori="genel", takip=True)
        engel = self._ag_kapisi("muzik")
        if engel:
            return Yanit(engel, kategori="genel")
        return Yanit(self._youtube_cal(sorgu, video=b[1]), kategori="genel")

    def _n_muzik(self, p):
        if p.get("sor"):
            self._muzik_bekliyor = (time.time(), bool(p.get("video")))
            return Yanit("Hangi videoyu açayım?" if p.get("video") else "Hangi şarkıyı açayım?", kategori="genel",
                         takip=True)
        sorgu = p.get("sorgu")
        if not sorgu:
            if self.medya.durum() == "duraklatildi":
                self.medya.devam()
                return ""
            from .dil import ingilizce
            sorgu = self.ayar.get("varsayilan_muzik") or ("relaxing music" if ingilizce() else "Türkçe pop yeni çıkan şarkılar")
        return self._youtube_cal(sorgu, video=p.get("video"), karisik=p.get("karisik"))

    def _youtube_cal(self, sorgu, video=False, karisik=False, on_soz=""):
        sonuc = muzik.youtube_ara(sorgu)
        if not sonuc:
            return f"YouTube'da {sorgu} için bir şey bulamadım. İnternet bağlantını kontrol eder misin?"
        vid, baslik = sonuc
        if self.medya.durum() == "caliyor":
            self.medya.duraklat()
            time.sleep(0.2)
        karisik_liste = karisik or (not video and self.ayar.get("youtube_karisik_liste", True))
        muzik.youtube_ac(vid, karisik_liste)
        self.muzik_calindi(muzik.baslik_temizle(baslik), vid)  # ARYA 5.3: müzik hafızası (yalnız başlık, yerel)
        return f"{on_soz}{muzik.baslik_temizle(baslik)} geliyor."

    # ---------- Aç ----------
    def _n_ac(self, p):
        onceki = (self.acici.son_acilan, self.acici.son_acilan_zaman)
        cumle, youtube = self.acici.ac(p)
        if (self.acici.son_acilan, self.acici.son_acilan_zaman) != onceki and self.acici.son_acilan:
            self.isler.baglam["dosya"] = self.acici.son_acilan
            self._dosya_olayi(self.acici.son_acilan)
        elif p.get("hedef_turu") == "dosya" and cumle and "bulamadım" in cumle and self.dizin.hazir.is_set():
            r = self.dizin.ara(p.get("hedef") or "", sinir=1)
            if r and r[0]["puan"] >= 0.75:
                yol = r[0]["yol"]
                self.acici._ac_kaydet(yol)
                self.isler.baglam["dosya"] = yol
                self._dosya_olayi(yol)
                ek = " İçeriğinde geçtiği için bunu seçtim." if r[0]["eslesme"] == "içerik" else ""
                return f"{r[0]['ad']} açılıyor.{ek}"
        elif p.get("hedef_turu") == "klasor" and cumle and "bulamadım" in cumle:
            y = self._klasor_dizinden(p)
            if y:
                return y
        if cumle and "kurulu görünmüyor" in cumle:
            alt = self._ofis_alternatifi(p)
            if alt is not None:
                return alt
        if cumle:
            return cumle
        if youtube and self.dizin.hazir.is_set():  # dosya dizininde adıyla güçlü bir eşleşme var mı?
            r = self.dizin.ara(p.get("hedef") or youtube, sinir=1, icerik_ile=False)
            if r and r[0]["puan"] >= 0.95:
                yol = r[0]["yol"]
                self.acici._ac_kaydet(yol)
                self.isler.baglam["dosya"] = yol
                self._dosya_olayi(yol)
                return f"{r[0]['ad']} açılıyor."
        if youtube:
            # ARYA 5.2: "Excel sayfası aç" / "Top sayfası aç" YouTube'da eğitim videosu açıyordu. Kendiliğinden
            # YouTube'a yalnız film/dizi/video/şarkı gibi bir medya isteğinde gidilir; diğerlerinde sorulur.
            # ARYA 5.3: yalnız ad söylendiyse ("Sezen Aksu Gülümse aç") müziktir, YouTube'a gidilir; "sayfası, dosyası,
            # programı" gibi bilgisayardaki bir şeyi anlatan sözcük varsa ("Top sayfası aç") önce sorulur
            yerel_soz = re.search(r"(sayfa|dosya|belge|program|uygulama|klasör|klasor|tablo|sunum|rapor|excel|word|"
                                  r"powerpoint|pdf|döküman|doküman|dokuman)", (p.get("hedef") or youtube).lower())
            if not yerel_soz:
                return self._youtube_cal(youtube, on_soz="Bilgisayarında bulamadım, YouTube'da açıyorum. ")
            ad = (p.get("hedef") or youtube).strip()

            def yt():
                return self._youtube_cal(youtube)
            return self._sor_onay(f"Bilgisayarında {ad} diye bir program ya da dosya bulamadım. "
                                  "YouTube'da aramamı ister misin?", yt, eylem="ara")
        return "Neyi açmamı istediğini anlayamadım."

    OFIS_WEB = {"excel": ("Excel", "https://www.office.com/launch/excel", "calc"),
                "word": ("Word", "https://www.office.com/launch/word", "writer"),
                "vord": ("Word", "https://www.office.com/launch/word", "writer"),
                "powerpoint": ("PowerPoint", "https://www.office.com/launch/powerpoint", "impress")}

    def _ofis_alternatifi(self, p):
        """ARYA 5.3: Excel/Word/PowerPoint kurulu değilse: bilgisayarda LibreOffice varsa onu, yoksa (internet
        varsa) Office'in ücretsiz internet sürümünü ÖNERİR; sormadan açmaz."""
        tok = [sade(t) for t in (p.get("tokenler") or [])]
        ad = next((v for k, v in self.OFIS_WEB.items() if any(t.startswith(k) for t in tok)), None)
        if not ad:
            return None
        ofis, url, lo = ad
        program, puan = self.acici.program_bul(["libreoffice", lo], f"libreoffice {lo}")
        if not program or puan < 0.62:
            program, puan = self.acici.program_bul(["libreoffice"], "libreoffice")
        if program and puan >= 0.62:
            def lo_ac():
                self.acici._baslat(program[2], program[1])
                return f"{program[0]} açılıyor."
            return self._sor_onay(f"{ofis} bu bilgisayarda kurulu değil. Onun yerine kurulu olan {program[0]} "
                                  "programını açayım mı?", lo_ac, eylem="ac")
        if self.modlar.yerel_mi():
            return Yanit(f"{ofis} bu bilgisayarda kurulu değil. İnternet sürümü için hibrit moda geçmen gerekir.",
                         kategori="genel")

        def web_ac():
            ag.tarayici_ac(url, f"{ofis} internet sürümü")
            return f"{ofis}'in internet sürümünü açtım; Microsoft hesabınla giriş yapman gerekebilir."
        return self._sor_onay(f"{ofis} bu bilgisayarda kurulu değil. İstersen {ofis}'in ücretsiz internet "
                              "sürümünü tarayıcıda açayım. Açayım mı?", web_ac, eylem="ac")

    def _klasor_benzer(self, tokenler, yerler):
        """Söylenen adın boşluksuz biçimine en çok benzeyen klasör (benzerlik ≥ 0,8). Önce söylenen konumun ilk iki
        düzeyine, sonra dosya dizinindeki klasörlere bakılır. Yalnız klasör ADLARI karşılaştırılır."""
        import difflib
        hedef = "".join(t for t in tokenler if not t.startswith("klasor"))
        hedef = re.sub(r"[^a-z0-9]", "", sade(hedef))
        if len(hedef) < 4:
            return None
        adaylar = []
        for y in yerler:
            try:
                for e in os.scandir(y):
                    if e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                        adaylar.append((e.name, e.path))
                        try:
                            for e2 in os.scandir(e.path):
                                if e2.is_dir(follow_symlinks=False) and not e2.name.startswith("."):
                                    adaylar.append((e2.name, e2.path))
                        except OSError:
                            pass
            except OSError:
                continue
        if not adaylar and self.dizin.hazir.is_set():
            try:
                with self.dizin._kilit:
                    adaylar = [(r[0], r[1]) for r in self.dizin.db.execute(
                        "SELECT ad, yol FROM dosyalar WHERE klasor_mu=1")]
            except Exception:
                adaylar = []
        en_iyi, puan = None, 0.0
        for ad, yol in adaylar:
            a = re.sub(r"[^a-z0-9]", "", sade(ad))
            if not a or abs(len(a) - len(hedef)) > max(3, len(hedef) // 3):
                continue
            s = difflib.SequenceMatcher(None, hedef, a).ratio()
            if s > puan:
                en_iyi, puan = yol, s
        return en_iyi if puan >= 0.8 else None

    def _klasor_dizinden(self, p):
        """ARYA 5.2: klasör hızlı listede yoksa dosya dizininde aranır (Masaüstü dizinleniyorsa hızlı liste onu atlar).
        Konum söylendiyse ('masaüstündeki') önce orada aranır; hiç bulunamazsa o konumun klasörü açılır."""
        from .acici import GENEL_KELIME, ozel_klasor_yollari
        kapsam = p.get("kapsam")
        yerler = ozel_klasor_yollari(kapsam) if kapsam else []
        hedef = (p.get("hedef") or "").strip()
        # "yeni", "son", "klasörünü" gibi genel sözcükler klasör adında zorunlu aranmaz
        anahtar = [t for t in (p.get("tokenler") or []) if t not in GENEL_KELIME] or (p.get("tokenler") or [])
        if self.dizin.hazir.is_set() and hedef:
            try:
                r = self.dizin.ara(" ".join(anahtar) or hedef, sinir=10, sadece_klasor=True, icerik_ile=False)
            except Exception:
                r = []
            if yerler:
                ic = [x for x in r if any(x["yol"].lower().startswith(y) for y in yerler)]
                r = ic or r
            if r and r[0]["puan"] >= 0.7:
                self.acici._ac_kaydet(r[0]["yol"])
                self.isler.baglam["dosya"] = r[0]["yol"]
                return f"{r[0]['ad']} klasörünü açıyorum."
        # ARYA 5.2: bitişik/yakın yazılmış ad ("proje klasoru" → 'projeklasoru'): sözcükler birleştirilip benzerlik aranır
        yol = self._klasor_benzer(p.get("tokenler") or [], yerler)
        if yol:
            self.acici._ac_kaydet(yol)
            self.isler.baglam["dosya"] = yol
            return f"{os.path.basename(yol.rstrip(os.sep))} klasörünü açıyorum."
        if kapsam:
            ad = {"masaustu": "Masaüstü", "indirilenler": "İndirilenler", "belgeler": "Belgeler"}[kapsam]
            hedef = " ".join(w for w in hedef.split() if not sade(w).startswith("klasor"))
            from .acici import OZEL_KLASOR
            self.acici._baslat(OZEL_KLASOR[{"masaustu": "masaustu", "indirilenler": "indirilenler",
                                            "belgeler": "belgeler"}[kapsam]], "klasor_kabuk")
            if not hedef:
                return f"{ad} klasörünü açtım."
            return f"{ad} içinde {hedef} adında bir klasör bulamadım; {ad} klasörünü açtım, oradan bakabilirsin."
        return None

    def _n_web_ara(self, p):
        sorgu = p.get("sorgu")
        if not sorgu:
            return "Neyi aramamı istersin?"
        ag.tarayici_ac("https://www.google.com/search?" + urllib.parse.urlencode({"q": sorgu}), "web araması")
        return f"{sorgu} için arama sonuçlarını açıyorum."

    def _n_program_kapat(self, p):
        """ARYA 5.2: programı/pencereyi NORMAL yoldan kapatır (X düğmesi gibi; zorla sonlandırmaz). Kaydedilmemiş işi olan
        program kaydetmeyi kendisi sorar. Masaüstü, görev çubuğu ve ARYA'nın kendisi kapatılmaz."""
        from . import pencere
        tokenler = p.get("tokenler") or []
        if not tokenler:
            self._kapat_bekliyor = time.time()
            return Yanit("Hangi programı kapatayım?", kategori="genel", takip=True)
        ad, liste = pencere.kapatilacaklari_bul(tokenler)
        if not liste and self._calan_eslesiyor(tokenler):
            # ARYA 5.2: "Tarkan'ın Şımarık'ını kapat" — çalan şarkının adı söylendi: durdurulur
            self.medya.duraklat()
            return Yanit("Durdurdum.", kategori="genel")
        if not liste:
            if pencere.pencere_istegi_mi([sade(t) for t in tokenler]):
                return Yanit("Kapatılacak bir pencere bulamadım.", kategori="genel")
            self._kapat_bekliyor = time.time()
            return Yanit(f"Açık bir {p.get('hedef') or 'program'} bulamadım. Hangi programı kapatayım?",
                         kategori="genel", takip=True)
        n = pencere.kapat(liste)
        if not n:
            return Yanit(f"{ad} kapanmadı; pencereye ulaşamadım.", kategori="genel")
        log.info("Program kapatma iletisi gönderildi (%d pencere)", n)
        if any(x.get("surec") in pencere.TARAYICILAR or x.get("surec") == "explorer.exe" for x in liste):
            return Yanit(f"{ad} kapatılıyor.", kategori="genel")
        return Yanit(f"{ad} kapatılıyor. Kaydedilmemiş işin varsa program sana soracak.", kategori="genel")

    def _calan_eslesiyor(self, tokenler):
        """Söylenen sözcüklerden biri şu an çalan parçanın adında/sanatçısında geçiyor mu (ilk 5 harf)?"""
        try:
            if self.medya.durum() != "caliyor":
                return False
            b = self.medya.ne_caliyor() or ("", "")
        except Exception:
            return False
        baslik = sade(" ".join(x for x in b if x))
        sozler = {w[:5] for w in re.findall(r"[a-z0-9]+", baslik) if len(w) >= 4}
        return any(len(t) >= 4 and sade(t)[:5] in sozler for t in tokenler)

    def _kapat_cevabi(self, metin):
        """'Hangi programı kapatayım?' sorusundan sonra gelen cevap program adıdır."""
        b = getattr(self, "_kapat_bekliyor", None)
        if not b:
            return None
        self._kapat_bekliyor = None
        if time.time() - b > 60 or not metin.strip():
            return None
        from .anlama import vazgec_mi
        if vazgec_mi(metin):
            return Yanit("Tamam.", kategori="genel")
        n = coz(metin, self.ayar.get("uyandirma_kelimeleri") or [])
        if n is not None and n.tur == "program_kapat":
            return None
        if n is not None and n.tur not in ("bilinmiyor", "ac"):
            return None
        from .turkce import kelimelere_ayir
        tokenler = [k.s for k in kelimelere_ayir(metin) if k.s not in {"onu", "bunu", "su", "lutfen", "kapat"}]
        return self._n_program_kapat({"tokenler": tokenler, "hedef": metin.strip(" .?!")})

    def _n_site_ara(self, p):
        """ARYA 5.2: adresi söylenmeyen site ('HD Film Cehennemi sitesini aç') → arama sonuçları açılır, kullanıcı seçer.
        İlk sonuca kendiliğinden gidilmez (taklit sitelere düşmemek için)."""
        ad = (p.get("ad") or "").strip()
        if not ad:
            return Yanit("Hangi siteyi açayım?", kategori="genel")
        ag.tarayici_ac("https://www.google.com/search?" + urllib.parse.urlencode({"q": ad}), "site araması")
        ek = " Sitenin içinde gezinmeyi henüz yapamıyorum; oradan sen devam edebilirsin." if p.get("devami") else ""
        return Yanit(f"{ad} için arama sonuçlarını açtım, siteyi oradan seçebilirsin.{ek}", kategori="genel")

    def _n_bilinmiyor(self, p):
        """Tanınmayan cümle: önce hafızaya bakar; hatırlatmaya benziyorsa doğal bir açıklama sorusu sorar; yerel model
        açıksa yapılandırılmış bir işlem ÖNERİSİ alır (onaysız çalıştırmaz). Soru ise internette aramayı ÖNERİR."""
        # ARYA 5.3: sesli kanalda tek sözcük ("söyleriz") notları sesli okutmuştu: en az iki anahtar sözcüklü soru gerekir
        from .hafiza import anahtar_kelimeler
        S_ = sade(p.get("_metin") or "")
        hafiza_uygun = getattr(self, "_kanal", "ses") != "ses" or (
            p.get("soru") and (len(anahtar_kelimeler(p.get("_metin") or "", soru=True)) >= 2 or re.search(
                r"\b(ne|neyi|neler|nerede|nereye|kim|kimi|hangi|kac|nasil|neydi|nedir)\b", S_)))
        if p.get("_metin") and hafiza_uygun and self.isler.hafizada_ara(p["_metin"], esik=0.6):
            return Yanit(self.isler.hafizadan_cevap(p["_metin"], esik=0.6), kategori="hafiza")
        metin = (p.get("_metin") or "").strip()
        from .anlama_yz import aciklama_sorusu, yz_onerisi
        y = aciklama_sorusu(self, metin)
        if y is not None:
            self._tani("aciklama", "hatirlatma_mi")
            return y
        sesli = getattr(self, "_kanal", "ses") == "ses"
        tek_cumle = len([c for c in re.split(r"[.!?]+", metin) if c.strip()]) <= 1
        if sesli and p.get("soru") and len(metin.split()) >= 4 and tek_cumle:
            # Düzgün kurulmuş gerçek bir soru: uydurmak yerine internette aramayı sorar (onay ister)
            return self._internette_aramayi_oner(metin, "Bunun cevabını bilmiyorum.")
        if sesli:
            # ARYA 5.1: sesli kanalda anlaşılmayan cümle yerel modele GÖNDERİLMEZ (gerçek kullanımda TV/ortam
            # konuşmasına ve yanlış yazıya çevrilmiş cümlelere uydurma cevaplar veriyordu). Ne yapılacağına arya.py
            # karar verir: kullanıcı açıkça seslendiyse bir kez "tekrar söyler misin" der, değilse sessiz kalır.
            self._tani("anlasilmadi", "bilinmiyor")
            return Yanit("Anlayamadım, tekrar söyler misin?", kategori="genel", anlasilmadi=True)
        y = yz_onerisi(self, metin)
        if y is not None:
            self._tani("yz_onerisi", "onay_bekliyor")
            return y
        if p.get("soru") and len(metin.split()) >= 3:
            return self._internette_aramayi_oner(metin, "Bunun cevabını bilmiyorum.")
        self._tani("anlasilmadi", "bilinmiyor")
        return Yanit("Bunu tam anlayamadım. Bir hatırlatma mı kuralım, bir dosya mı arayalım, yoksa not mu alayım?",
                     kategori="genel", takip=True, anlasilmadi=True)

    def _internette_aramayi_oner(self, sorgu, giris):
        if self.modlar.yerel_mi():
            return Yanit(f"{giris} Çevrimdışı moddayım, internette de arayamam.", kategori="genel")

        def ara():
            ag.tarayici_ac("https://www.google.com/search?" + urllib.parse.urlencode({"q": sorgu}), "web araması")
            return "Arama sonuçlarını açıyorum."
        return self._sor_onay(f"{giris} İnternette araştırmamı ister misin?", ara, eylem="ara")


# İsteğe bağlı: Smart Project Vault Community Edition bağlantısı (yapılandırılmamışsa hiçbir şey yapmaz)
try:
    from .spv_arac import bagla as _spv_bagla
    _spv_bagla(Yonetici, Yanit)
except Exception:
    logging.getLogger("arya.spv").exception("SPV bağlantısı yüklenemedi")

# İngilizce katmanı (yalnız İngilizce modda etkin): SPV katmanının da önünde, en dışta
try:
    from .ingilizce import bagla as _ingilizce_bagla
    _ingilizce_bagla(Yonetici, Yanit)
except Exception:
    logging.getLogger("arya.ingilizce").exception("İngilizce katmanı yüklenemedi")
