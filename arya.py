"""Arya — kişisel sesli asistan.

Kullanım:
  pythonw arya.py            Normal çalışma (küre + 'Hey Arya')
  python  arya.py --yazi     Mikrofonsuz deneme: komutları klavyeden yaz
  python  arya.py --kalibre  Mikrofon ve 'Hey Arya' ayarı
  python  arya.py --indir    Ses modellerini indir (kurulum kullanır)
  python  arya.py --dogrula  Windows doğrulaması (DPAPI, yedek, panel, çevrimdışı mod) — kişisel veriye dokunmaz
  python  arya.py --log-tara Eski günlüklerde hassas içerik izi ara (yalnızca sayılar gösterilir)
  python  arya.py --log-temizle maskele|sil   Günlükleri temizle (EVET yazarak onay istenir)
"""

import sys

sys.coinit_flags = 0  # COM'u çok iş parçacıklı başlat (pycaw + Windows medya birlikte çalışsın)

import argparse  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from asistan.yollar import (KOK, MODELLER, VOSK_ADRES, VOSK_KLASORU, ayarlari_kaydet,  # noqa: E402
                            ayarlari_yukle, kayit_baslat)
from asistan.dil import cevir, ingilizce, tr  # noqa: E402


def _kapi(metin):
    """Ses kapıları Türkçe kural motorunu kullanır: İngilizce modda komut önce Türkçe kalıba çevrilir."""
    if metin and ingilizce():
        try:
            from asistan.ingilizce import komuta_cevir
            return komuta_cevir(metin) or metin
        except Exception:  # noqa: BLE001
            return metin
    return metin

log = logging.getLogger("arya")


def efendim_metni_(hitap):
    if ingilizce():
        return f"Yes, {hitap}?" if hitap else "Yes?"
    return f"Efendim {hitap}." if hitap else "Efendim?"


def tek_kopya(bekle_sn=0):
    """Arya zaten çalışıyorsa ikinci kez açılmasın. Yeniden başlatmada eski kopyanın kapanması beklenir."""
    if os.name != "nt":
        return True
    import ctypes

    k = ctypes.windll.kernel32
    bitis = time.time() + bekle_sn
    while True:
        h = k.CreateMutexW(None, False, "Local\\AryaCommunityEdition")
        if k.GetLastError() != 183:
            return True  # tutamaç süreç boyunca açık kalır
        if h:
            k.CloseHandle(h)
        if time.time() >= bitis:
            return False
        time.sleep(0.5)


# ---------------------------------------------------------------- Normal çalışma
class _GorunmezArayuz:
    """tkinter yoksa küre olmadan çalışır."""
    def __init__(self):
        self._bitti = threading.Event()

    def durum(self, ad, yazi=None):
        if yazi:
            log.debug("Arayüz durumu: %s", ad)  # ekrandaki metin günlüğe yazılmaz

    def kapat(self):
        self._bitti.set()

    def calistir(self):
        self._bitti.wait()


def normal(ayar):
    try:
        from asistan.arayuz import Arayuz
    except Exception:
        log.exception("Arayüz yüklenemedi, küresiz çalışılıyor")
        Arayuz = None
    from asistan.dinleme import Dinleyici
    from asistan.konusma import Konusmaci
    from asistan.yonetici import Yonetici

    konusmaci = Konusmaci(ayar)
    dinleyici = Dinleyici(ayar, konusmaci)
    yonetici = Yonetici(ayar, konusmaci, dinleyici.gorev)
    kapaniyor = threading.Event()
    arya51_ayar_gecisi(ayar)
    gizlilik_bagla(ayar, konusmaci, yonetici)
    try:  # ARYA 5.1: seslenince anında "Efendim {hitap}"
        hitap_ = (ayar.get("hitap") or "").strip()
        hazir = [efendim_metni_(hitap_), "Anlayamadım, tekrar söyler misin?", "Hangi şarkıyı açayım?",
                 "Hangi videoyu açayım?", "Tekrar söyler misin?"]
        konusmaci.onceden_hazirla([tr(c) for c in hazir], konusmaci.yerel_mi)
    except Exception:
        log.warning("Hazır cümleler hazırlanamadı")
    yonetici.dinleyici = dinleyici  # panel: Mikrofon ve Ses durumu
    # 6.2: "mikrofonu kapat" ARYA'nın dinlemesini durdurur; durum ARYA yeniden başlasa da korunur
    try:
        from asistan.yollar import durum_oku as _durum_oku
        yonetici.mikrofon_arya_kapatti = bool(_durum_oku().get("mikrofon_kapali"))
    except Exception:
        yonetici.mikrofon_arya_kapatti = False
    dinleyici.sessiz_mi = lambda: bool(getattr(yonetici, "mikrofon_arya_kapatti", False))
    try:  # ARYA 5: Whisper'a yerel ad sözlüğü ipucu (ürün, kurum ve proje adları…)
        from asistan.sozluk import whisper_ipucu
        dinleyici.ipucu_metni = whisper_ipucu(yonetici.v)
    except Exception:
        log.warning("Ad sözlüğü ipucu hazırlanamadı")
    yonetici.arka_plan_cevap = lambda metin, kategori, motor=None: dinleyici.gorev.put(
        ("yz_cevap", (metin, kategori, motor)))
    panel = panel_kur(yonetici)
    if panel and not ayar.get("kurulum_tamam"):  # Community Edition: ilk açılışta kurulum sihirbazı panelde açılır
        threading.Timer(4.0, lambda: panel.ac("ana")).start()

    def cikis():
        kapaniyor.set()
        dinleyici.kapan.set()
        ui.kapat()

    def sessiz_degistir(acik):
        dinleyici.uyandirma_acik = not acik

    olaylar = {
        "uyandir": lambda: dinleyici.elle_uyandir.set(),
        "brifing": lambda: dinleyici.gorev.put(("brifing", None)),
        "sessiz_degistir": sessiz_degistir,
        "klasor": lambda: os.startfile(str(KOK)) if os.name == "nt" else None,
        "cikis": cikis,
        "yeniden": lambda: yeniden_baslat(),
    }
    yeniden_istendi = threading.Event()

    def yeniden_baslat():
        log.info("Yeniden başlatma istendi")
        yeniden_istendi.set()
        cikis()
    yonetici.yeniden_baslat = yeniden_baslat
    # COMMUNITY AKTARIM NOTU: kişisel ARYA'daki geliştirici "istek kutusu" kanalı (asistan/istek_kutusu.py) aktarılmadı.
    if panel:
        olaylar["panel"] = lambda: threading.Thread(target=panel.ac, daemon=True).start()
    olaylar["yz_isit"] = lambda: yonetici.beyin.isit() if ayar.get("yerel_yz", True) else None
    kisayol = {"ad": ""}

    def cevap_modu():
        mod = ayar.get("cevap_modu") or "sesli_yazili"
        if mod == "sesli_yazili" and ayar.get("is_modunda_yazili") and yonetici.modlar.alan() == "is":
            return "yazili"
        return mod

    def yazili_komut(metin, sesli=False):
        """Hızlı pencereden gelen yazı: sesli komutlarla aynı motor; ses yalnızca istenirse."""
        isleniyor.set()
        try:
            sonuc = yonetici.yazili_isle(metin, kanal="hizli")
        finally:
            isleniyor.clear()
        if sesli and sonuc.get("cevap") and cevap_modu() != "yazili":
            threading.Thread(target=konusmaci.soyle, args=(sonuc["cevap"], sonuc.get("kategori") or "kisisel"),
                             daemon=True).start()
        return sonuc
    olaylar["yazili_komut"] = yazili_komut
    olaylar["sesli_mi"] = lambda: cevap_modu() == "sesli_yazili" and not ayar.get("hizli_pencere_sessiz", True)
    olaylar["kisayol_adi"] = lambda: kisayol["ad"]
    ui = Arayuz(olaylar, goster=ayar.get("kure_goster", True)) if Arayuz else _GorunmezArayuz()

    def konus(metin, kategori="genel"):
        if not metin:
            return
        metin = cevir(metin)
        ui.durum("konusuyor", metin)
        if cevap_modu() == "yazili":  # yazılı mod: ses yok, cevap kürede ve sohbet geçmişinde
            time.sleep(min(6.0, 1.5 + len(metin) / 40))
            dinleyici.konusma_bitti(metin)
            return
        konusmaci.soyle(metin, kategori)
        # ARYA 5.2: konuşma sırasında gelen ses atılmaz, bellekte kenara alınır (kullanıcı ARYA'nın üstüne konuştuysa)
        dinleyici.konusma_bitti(metin)

    konusmaci.yaziya_dus = lambda m: ui.durum("konusuyor", m)
    yonetici.elle_dinle = lambda: dinleyici.elle_uyandir.set()

    def mikrofonu_ac(neden):
        """6.2: ARYA'nın kapattığı mikrofon küreye tıklayınca ve Ctrl+Alt+A kısayolunda yeniden açılır (kalıcı durum da)."""
        if not getattr(yonetici, "mikrofon_arya_kapatti", False):
            return False
        from asistan import ozellik53 as _oz
        from asistan.yollar import durum_yaz as _durum_yaz
        _oz.mikrofon_sessiz(False)
        yonetici.mikrofon_arya_kapatti = False
        _durum_yaz(mikrofon_kapali=False)
        log.info("Mikrofon yeniden açıldı (%s)", neden)
        return True

    def kisayol_basildi():
        if mikrofonu_ac("Ctrl+Alt+A"):
            ui.durum("uyku", "Mikrofon açık; 'Arya' diye seslenebilirsin.")
        ui.kuyruk.put(("__hizli__", None))

    if Arayuz:
        try:
            from asistan.kisayol import Kisayol
            k = Kisayol(kisayol_basildi, ayar.get("hizli_kisayol"))
            k.baslat()
            kisayol["ad"] = k.aktif or ""
        except Exception:
            log.exception("Kısayol kurulamadı")
        try:
            from asistan.yeniden import hizli_dinleyici_baslat
            hizli_dinleyici_baslat(lambda: ui.kuyruk.put(("__hizli__", None)), kapaniyor)
        except Exception:
            log.exception("Yazma penceresi başlatıcısı kurulamadı")

    def yazismaya_ekle(metin, kanal, motor, pencere_ac=False):
        """ARYA 6.2: hatırlatma, alışkanlık (yemek, su, mola) ve bildirimler yazışma geçmişine kaydedilir; yazışma
        penceresi açıksa oraya da düşer (yazılı modda pencere açılır). Önceden alışkanlık ve bildirimler yalnız küre
        balonunda ve seste görünüyordu, yazışmada hiç yer almıyordu."""
        metin = cevir(metin)
        try:
            yonetici.sohbet_kaydet("arya", metin, kanal, motor=motor)
        except Exception:
            log.warning("Kendiliğinden mesaj yazışmaya kaydedilemedi")
        if Arayuz:
            try:
                ui.kuyruk.put(("__hizli_mesaj__" if pencere_ac else "__hizli_ekle__", metin))
            except Exception:
                pass

    yonetici.yazismaya_ekle = yazismaya_ekle
    yonetici.konus = konus
    yonetici.aliskanlik.rahatsiz_etme = lambda: not dinleyici.uyandirma_acik

    def musait():
        """Proaktif konuşma için: başında mısın, sessiz modda mıyım?"""
        if not dinleyici.uyandirma_acik:
            return False
        try:
            from asistan.aliskanlik import BOSTA_ESIK, bosta_sn
            b = bosta_sn()
            return b is None or b < BOSTA_ESIK
        except Exception:
            return True
    yonetici.proaktif.musait = musait
    isleniyor = threading.Event()
    yonetici.dizin.mesgul = lambda: isleniyor.is_set() or konusmaci.mesgul() or getattr(yonetici.beyin, "uretiyor", False)

    def yaz(metin):
        from asistan import sistem
        try:
            sistem.yapistir(metin)
            konusmaci.bip("bitti")
            ui.durum("uyku", "✓ Yazıldı: " + (metin if len(metin) < 90 else metin[:87] + "…"))
        except Exception:
            log.exception("Yapıştırılamadı")
            konus("Yazamadım. Yazmak istediğin pencereye tıklayıp tekrar dener misin?")

    def dikte_et():
        from asistan.dinleme import DIKTE_IPUCU
        ui.durum("dinliyor", "Dikte: konuş, bitince 2 saniye sus.")
        kis = bool(ayar.get("dinlerken_sesi_kis", True))
        if kis:
            yonetici.ses.kis_baslat()
        try:
            konusmaci.bip("uyan")
            kayit, konustu = dinleyici.komut_kaydet([], bekleme=6.0, sessizlik=2.0, azami=90.0)
        finally:
            if kis:
                yonetici.ses.kis_bitir()
        if not konustu:
            konus("Bir şey duymadım.")
            return
        ui.durum("dusunuyor", "Yazıya çeviriyorum…")
        metin = dinleyici.yaziya_cevir(kayit, ipucu=DIKTE_IPUCU, vad=True)
        if not metin:
            konus("Anlayamadım, tekrar dener misin?")
            return
        log.info("Dikte: %d karakter", len(metin))
        yaz(metin)

    def kisa_ve_net(metin, cumle_siniri=1, sozcuk_siniri=10, guven_siniri=-0.8):
        """ARYA 5.1/5.3: çok cümleli, uzun ya da Whisper'ın emin olmadığı metin (çoğu zaman ortam sohbeti) komut sayılmaz.
        ("Kır. Hava yolu bitmez…" hava durumu okutmuştu.)"""
        import re as _re
        cumle = len([c for c in _re.split(r"[.!?]+", metin) if c.strip()])
        guven = (getattr(dinleyici, "son_tanima", None) or {}).get("guven")
        return not (cumle > cumle_siniri or len(metin.split()) > sozcuk_siniri
                    or (guven is not None and guven < guven_siniri))

    def zayif_red_nedeni(metin):
        """ARYA 5.4.1: zayıf çağrıdan sonra reddedilen komutun NEDENİ (metin değil; yalnız niyet adı ve sayılar)."""
        import re as _re
        from asistan.niyet import coz
        try:
            n = coz(_kapi(metin), ayar.get("uyandirma_kelimeleri") or [])
            niyet = n.tur if n is not None else "yok"
        except Exception:
            niyet = "hata"
        cumle = len([c for c in _re.split(r"[.!?]+", metin or "") if c.strip()])
        guven = (getattr(dinleyici, "son_tanima", None) or {}).get("guven")
        return niyet, len((metin or "").split()), cumle, guven

    def _kararlilik(tur, **alanlar):
        try:
            from asistan import kararlilik
            kararlilik.olay(tur, **alanlar)
        except Exception:
            pass

    def efendim_metni():
        return efendim_metni_((ayar.get("hitap") or "").strip())

    def dinle_ve_isle(onceki, takip=0, cagri=False, zayif=False):
        """cagri=True: kullanıcı tek başına 'Arya' dedi, ARYA 'Efendim {hitap}' dedi; şimdi yalnız komut dinlenir.
        Bu yolda uyandırma sözcüğü Whisper metninde aranmaz (komut ayrı kaydedildi)."""
        if takip == 0 and not cagri and getattr(onceki, "yalniz_cagri", False):
            # ARYA 5.1: "Arya" → "Efendim {hitap}" → komut
            # ARYA 5.3: "Arya"yı yalnız dilbilgisi tanıyıcısı duyduysa (zayıf çağrı) — 28.11 13:35–14:15 arası ortam
            # sohbetinde böyle 6 sahte çağrı oldu — yanlış uyanma freni devredeyken hiç cevap verilmez; değilse
            # "Efendim" denir ama arkasından gelen cümle açık bir komut değilse sessiz kalınır (tekrar sorulmaz).
            # ARYA 5.4: fren devredeyken de "Efendim {hitap}" denir (kullanıcı tercihi, 28.11 17:16); fren artık
            # algılamayı sıkılaştırmıyor — 17:05–17:17 arası kullanıcının gerçek çağrıları hiç algılanmamıştı.
            zayif = not getattr(onceki, "guclu", True)
            tani_ = getattr(yonetici, "tanilama", None)
            if tani_ is not None:
                tani_.yeni("ses", uyandirma="Arya → Efendim" + (" (zayıf çağrı)" if zayif else ""))
            if not zayif:
                dinleyici._olay("dogrulanan")
            konus(efendim_metni(), "genel")
            yonetici._uyandirma_sn = getattr(konusmaci, "son_ilk_ses_sn", None)  # 6.2 ölçüm: çağrı → "Efendim" ilk sesi
            return dinle_ve_isle([], 0, cagri=True, zayif=zayif)
        ui.durum("dinliyor", "Dinliyorum…" if takip == 0 else "Seni dinliyorum…")
        tani = getattr(yonetici, "tanilama", None)
        if tani is not None and not (cagri and takip == 0):
            tani.yeni("ses" if takip == 0 else "ses (devam)",
                      uyandirma=("sesle" if hasattr(onceki, "sonrasi_var") else "tıklama") if takip == 0 else "gerekmedi")
        kis = bool(ayar.get("dinlerken_sesi_kis", True))
        if kis:
            yonetici.ses.kis_baslat()
        sesle_uyandi = takip == 0 and not cagri and hasattr(onceki, "sonrasi_var")
        try:
            if cagri:
                kayit, konustu = dinleyici.komut_dinle(bekleme=6.0 if takip == 0 else 5.0)
            else:
                if takip == 0 and not getattr(onceki, "sonrasi_var", False):
                    konusmaci.bip("uyan")  # tek nefeste komutta bip konuşmanın üstüne binmesin
                kayit, konustu = dinleyici.komut_kaydet(onceki, bekleme=4.5 if takip == 0 else 5.0)
        finally:
            if kis:
                yonetici.ses.kis_bitir()
        from asistan.dinleme import IPUCU_KOMUT
        kurtarildi = False
        bas = time.time()
        if cagri and not konustu:
            # ARYA 5.2: eşik sesi kaçırmış ya da komut "Efendim"in üstüne söylenmiş olabilir. Kayıtta ortamdan
            # belirgin yüksek bir bölüm varsa Whisper'a bir kez daha sorulur; yoksa sessizce uykuya dönülür.
            kurtar = dinleyici.kurtarma_sesi(kayit)
            metin = ""
            if kurtar is not None:
                ui.durum("dusunuyor", "…")
                metin = dinleyici.efendim_ayikla(dinleyici.yaziya_cevir(kurtar, ipucu=IPUCU_KOMUT, vad=True),
                                                 getattr(dinleyici, "son_cumle", None))
                guven = (getattr(dinleyici, "son_tanima", None) or {}).get("guven")
                if metin and guven is not None and guven < -0.9:
                    metin = ""
            if not metin:
                log.info("Efendim'den sonra komut gelmedi")
                _kararlilik("red", kapi="efendim_sonrasi", neden="ses yok" if not konustu else "anlaşılır ses yok")
                if zayif and takip == 0:
                    dinleyici._olay("supheli")  # zayıf çağrı + ardından ses yok: büyük olasılıkla sahte uyanma
                ui.durum("uyku", None)
                return
            log.info("Efendim'den sonra eşiğin altında kalan komut tanındı")
            kurtarildi = True
        else:
            ui.durum("dusunuyor", "…")
            if not dinleyici.whisper_hazir.is_set():
                ui.durum("dusunuyor", "Konuşma tanıma hazırlanıyor, bir saniye…")
            metin = dinleyici.yaziya_cevir(kayit, ipucu=(IPUCU_KOMUT if (cagri or takip) else None))
            if cagri and getattr(dinleyici, "on_ek_eklendi", False):
                metin = dinleyici.efendim_ayikla(metin, getattr(dinleyici, "son_cumle", None))
        tanima_sn = round(time.time() - bas, 2)
        if tani is not None:
            tani.tanima(metin, time.time() - bas, getattr(dinleyici, "son_tanima", None))
        if dinleyici.whisper_hata is not None:
            konus("Konuşma tanıma modelini açamadım. Kurulumu yeniden çalıştırmak gerekebilir.")
            return
        duyuldu = True
        if sesle_uyandi:
            metin, duyuldu = dinleyici.uyandirma_sonrasi(metin)
            if not duyuldu:
                # Whisper uyandırma sözcüğünü duymadı: TV ya da başka konuşma olabilir. Yalnızca açık bir komutsa
                # uygulanır; anlaşılmayan cümle yapay zekâya gönderilmez, ARYA sessizce uykuya döner.
                # ARYA 5: açık hatırlatma istekleri ve süren soruya açık cevap da komuttur (asistan/anlama.acik_komut_mu)
                from asistan.anlama import acik_komut_mu
                try:
                    acik = acik_komut_mu(_kapi(metin), ayar.get("uyandirma_kelimeleri") or [],
                                         getattr(yonetici.diyalog, "bekleyen", None))
                except Exception:
                    log.exception("Açık komut denetimi yapılamadı")
                    acik = False
                if acik:
                    acik = kisa_ve_net(metin)
                if not acik and len(metin.split()) >= 2 and kisa_ve_net(metin, 3, 40, guven_siniri=-0.9):
                    # 6.2 (30.11 inceleme): bu kapı 23–30 Kasım'da 396 kez sessizce kapandı; yalnız eski kural motorunun
                    # tanıdığı kalıplar ve 10 sözcükten kısa tek cümle geçebiliyordu. Doğal söylenen komut (ya da iki kez
                    # söylenen komut) burada kayboluyordu. Artık kurallar tanımazsa Groq'a sorulur: yalnız "komut" ya da
                    # "takip" derse uygulanır; TV/ortam konuşması ("ortam", "sohbet") sessiz kalır.
                    g_tur = yonetici.groq_on_anla(metin)
                    acik = g_tur in ("komut", "takip")
                    if g_tur:
                        log.info("Şüpheli uyandırma: kurallar tanımadı, Groq anlama '%s' → %s", g_tur,
                                 "işleniyor" if acik else "yoksayılıyor")
                if not acik:
                    dinleyici._olay("supheli")
                    log.info("Şüpheli uyandırma yoksayıldı (komut yok)")
                    _kararlilik("yanlis_uyanma", kapi="supheli")
                    ui.durum("uyku", None)
                    return
            dinleyici._olay("dogrulanan")
        elif cagri and zayif and takip == 0:
            # ARYA 5.3: zayıf çağrıdan ("Arya"yı yalnız dilbilgisi tanıyıcısı duydu) sonra yalnız açık komut uygulanır
            # ARYA 5.4.1: kısa komutlarda ("Not al", "Pil kaç") Whisper'ın güven puanı düşük çıkabiliyor; tanınan bir
            # komut için güven sınırı gevşetildi (-0,8 → -1,2). 18:13–18:18 arası 7 gerçek komut sessizce düşmüştü.
            from asistan.anlama import acik_komut_mu
            try:
                acik = bool(metin) and acik_komut_mu(_kapi(metin), ayar.get("uyandirma_kelimeleri") or [],
                                                     getattr(yonetici.diyalog, "bekleyen", None)) \
                    and (kisa_ve_net(metin, 2, 14, guven_siniri=-1.2)
                         # ARYA 5.4.2: 29.11 11:00 — 4 cümlelik gerçek hatırlatma isteği (güven -0,33) düşmüştü:
                         # Whisper çok eminse uzun, tanınan komut da kabul edilir
                         or kisa_ve_net(metin, 5, 40, guven_siniri=-0.6))
            except Exception:
                log.exception("Açık komut denetimi yapılamadı")
                acik = False
            groq_tur = None
            if not acik and metin:
                # 6.2 kararlılık (30.11 23:35 gerçek): 7 cümlelik bir konuşmanın içindeki "mikrofonu kapat" uzun olduğu için
                # sessizce reddedilmişti. Susturma/kapatma istekleri (mikrofonu kapat, sus, uyu) zararsızdır: kurallar
                # tanıyorsa uzun olsa da yapılır (yanlışsa küre ya da Ctrl+Alt+A ile hemen geri açılır).
                try:
                    from asistan.niyet import coz as _coz
                    _n = _coz(metin, ayar.get("uyandirma_kelimeleri") or [])
                    if _n is not None and ((_n.tur == "mikrofon" and _n.p.get("eylem") == "kapat") or _n.tur == "uyu"):
                        acik = True
                        log.info("Zayıf çağrı: susturma isteği (%s) uzun konuşmada da yapılıyor", _n.tur)
                except Exception:
                    pass
            if not acik and metin and kisa_ve_net(metin, 8, 90, guven_siniri=-1.0):
                # 6.2 kararlılık: eskiden en çok 4 cümle / 50 sözcük modele soruluyordu; uzun ama gerçek istekler
                # kuralları geçemeyince SESSİZCE düşüyordu. Artık 8 cümle / 90 sözcüğe kadar anlama motoru karar verir.
                # 6.2 (30.11 gerçek ses): "Arya bana kısa yol öner" kurallarca tanınmadığı için ilk seferde "Anlayamadım"
                # denmişti. Kullanıcı ARYA'ya adıyla seslendi: kurallar tanımazsa Groq'a sorulur (cevap önbellekte kalır,
                # komut işlenirken ikinci istek yapılmaz). Groq "ortam" derse sessiz kalınır.
                groq_tur = yonetici.groq_on_anla(metin)
                if groq_tur in ("komut", "takip", "sohbet", "belirsiz"):
                    acik = True
                    log.info("Zayıf çağrı: kurallar tanımadı, Groq anlama '%s' dedi → işleniyor", groq_tur)
            if not acik:
                dinleyici._olay("supheli")
                niyet_, sozcuk_, cumle_, guven_ = zayif_red_nedeni(metin)
                log.info("Zayıf çağrıdan sonra açık komut gelmedi (niyet %s, %d sözcük, %d cümle, güven %s)",
                         niyet_, sozcuk_, cumle_, guven_)
                # Kısa, tek cümlelik ve Whisper'ın makul güvendiği bir cevap büyük olasılıkla kullanıcının "Efendim"e
                # verdiği komuttur: sessiz kalmak yerine BİR KEZ sorulur (ortam sohbeti çoğunlukla uzun/çok cümlelidir).
                # Tekrarı da anlaşılmazsa sessiz kalınır; haber/not okunmaz (sesli kanalda not araması gerçek soru ister).
                from asistan.anlama import zayif_cagri_karari
                if groq_tur != "ortam" and zayif_cagri_karari(metin, False, guven_) == "sor":
                    if tani is not None:
                        tani.sonuc("Anlayamadım, tekrar söyler misin? (zayıf çağrı)")
                    konus("Anlayamadım, tekrar söyler misin?", "genel")
                    return dinle_ve_isle([], 1, cagri=True)
                log.info("Zayıf çağrıdan sonra açık komut gelmedi: sessiz kalındı")
                _kararlilik("red", kapi="zayif_cagri", neden=f"niyet {niyet_}" + (", anlama: ortam" if groq_tur == "ortam" else ""))
                ui.durum("uyku", None)
                return
            dinleyici._olay("dogrulanan")
        from asistan.gizlilik import metin_ozeti
        log.info("Komut alındı (%s, konuştu=%s, tanıma %.1f sn)", metin_ozeti(metin), konustu, time.time() - bas)
        # 6.2: Groq anlama, ARYA'ya adıyla seslenilip seslenilmediğini bilsin (takip penceresindeki ortam konuşmasına iş yapılmasın)
        yonetici._ses_cagrili = bool(takip == 0 and (cagri or sesle_uyandi))
        isle_bas = time.time()
        yanit = yonetici.metni_isle(metin, kanal="ses") if metin else None
        uyandirma_sn = getattr(yonetici, "_uyandirma_sn", None) if (cagri and takip == 0) else None
        yonetici._uyandirma_sn = None

        def olcum_bitir(ses_sn=None):
            # 6.2: kullanıcının algıladığı süre = konuşması bitince (kayıt sonu) → ARYA'nın ilk sesi
            try:
                toplam = round((isle_bas - bas) + (time.time() - isle_bas if ses_sn is None else 0) +
                               ((konus_bas - isle_bas) + ses_sn if ses_sn is not None else 0), 2)
                yonetici.olcum_yaz(tanima_sn=tanima_sn, ses_sn=ses_sn, toplam_sn=toplam, uyandirma_sn=uyandirma_sn)
                log.info("Süreler: tanıma %.1f · anlama %s · işlem %s · ilk ses %s · toplam %.1f sn", tanima_sn,
                         (getattr(yonetici, "_son_anlama", None) or {}).get("sure"), round(konus_bas - isle_bas, 2)
                         if ses_sn is not None else "-", ses_sn, toplam)
            except Exception:
                log.debug("Süre ölçümü yazılamadı", exc_info=True)
        konus_bas = time.time()
        if metin and ayar.get("sesli_konusmalari_kaydet", True):
            try:  # sesli konuşmalar da yazışma geçmişinde görünür (maskelenmiş; günlüğe değil, panele)
                yonetici.sohbet_kaydet("kullanici", metin, "ses")
                if yanit is not None:
                    yonetici.sohbet_kaydet("arya", yanit.metin or yanit.icerik or "", "ses",
                                           motor=getattr(yanit, "motor", None) or "Komut motoru")
            except Exception:
                log.warning("Sohbet geçmişine yazılamadı")
        if yanit is None:
            if metin:
                olcum_bitir()
            if takip >= 1:
                yonetici.bekleyen = None  # cevap gelmedi: bekleyen onay iptal (hiçbir şey değiştirilmez)
                ui.durum("uyku", "")
                return
            dinleyici._olay("komut_bos")
            if cagri and not konustu:
                ui.durum("uyku", "")
                return
            konus("Tekrar söyler misin?" if (konustu and not metin) else efendim_metni())
            return dinle_ve_isle([], takip + 1, cagri=True)
        if getattr(yanit, "anlasilmadi", False):
            # ARYA 5.1: anlaşılmayan ses (çoğu zaman TV, ortam konuşması ya da yanlış yazıya çevirme) için
            # "anlayamadım" nutku ve yapay zekâ uydurması YOK. Yalnız kullanıcı ARYA'ya açıkça seslendiyse bir kez sorar.
            if tani is not None:
                tani.sonuc("(anlaşılmadı — sessiz kalındı)" if (takip >= 1 or kurtarildi or not (cagri or sesle_uyandi)) else
                           "Anlayamadım, tekrar söyler misin?")
            if takip == 0 and (cagri or sesle_uyandi) and not kurtarildi:
                konus_bas = time.time()
                konus("Anlayamadım, tekrar söyler misin?", "genel")
                olcum_bitir(getattr(konusmaci, "son_ilk_ses_sn", None))
                return dinle_ve_isle([], 1, cagri=True)
            olcum_bitir()
            log.info("Anlaşılmayan komut: sessiz kalındı")
            ui.durum("uyku", "")
            return
        ui.durum("dusunuyor", f"“{metin}”")
        if tani is not None:
            tani.sonuc(yanit.metin or yanit.icerik or "")
        if yanit.icerik:
            olcum_bitir()
            yaz(yanit.icerik)
            return
        if yanit.metin:
            konus_bas = time.time()
            konus(yanit.metin, yanit.kategori)
            olcum_bitir(getattr(konusmaci, "son_ilk_ses_sn", None))
        elif not yanit.dikte:
            olcum_bitir()
            konusmaci.bip("bitti")
        if yanit.takip:  # onay ya da devam bekleniyor: uyandırma kelimesi gerekmeden dinle
            return dinle_ve_isle([], 1, cagri=True)
        if yanit.dikte:
            dikte_et()
            return
        if yanit.cikis:
            cikis()
            return
        ui.durum("uyku", None)

    def gorev_isle(gorev):
        tur, veri = gorev
        if tur == "yz_cevap":  # arka planda hazırlanan yerel yapay zekâ cevabı
            metin, kategori, motor = veri
            ui.durum("konusuyor", metin)
            try:
                yonetici.sohbet_kaydet("arya", metin, "ses", motor=motor or "Yerel YZ")
            except Exception:
                pass
            if cevap_modu() == "yazili" and Arayuz:
                ui.kuyruk.put(("__hizli_mesaj__", metin))
            konus(metin, kategori)
            ui.durum("uyku", None)
            return
        if tur == "alarm":
            log.info("Hatırlatma tetiklendi")
            ui.durum("konusuyor", veri)
            konusmaci.bip("alarm")
            yazismaya_ekle("⏰ " + veri, "hatirlatma", "Hatırlatma", pencere_ac=cevap_modu() == "yazili")
            konus(veri, "hatirlatma")
            # 6.2: mikrofon kullanıcı isteğiyle kapalıysa hatırlatmadan sonra da dinlenmez
            if cevap_modu() != "yazili" and not kapaniyor.is_set() and not getattr(yonetici, "mikrofon_arya_kapatti", False):
                # ARYA 5: "hallettim" ya da "yarım saat ertele" için uyandırma sözcüğü gerekmeden kısa süre dinle
                try:
                    dinle_ve_isle([], 1, cagri=True)
                except Exception:
                    log.exception("Hatırlatma sonrası dinleme")
                return
        elif tur == "aliskanlik":
            ui.durum("konusuyor", veri)
            yazismaya_ekle("🔔 " + veri, "hatirlatma", "Alışkanlık hatırlatması", pencere_ac=cevap_modu() == "yazili")
            konusmaci.bip("hazir")
            time.sleep(0.5)
            konus(veri)
        elif tur == "brifing":
            ui.durum("dusunuyor", "Günün özeti hazırlanıyor…")
            konus(yonetici.raporlar.brifing(), "brifing")
        elif tur == "acilis_brifingi":
            ui.durum("dusunuyor", "Günün özeti hazırlanıyor…")
            konus(tr("Ben Arya, hazırım.") + " " + yonetici.raporlar.brifing(), "brifing")
        elif tur == "bildirim":
            from asistan.modlar import SEVIYE
            seviye, metin = veri
            if seviye == "kritik" or (yonetici.modlar.izin(seviye) and musait()):
                yonetici.proaktif.kaydet(seviye, metin, "söylendi")
                ui.durum("konusuyor", metin)
                yazismaya_ekle("🔔 " + metin, "hatirlatma", "Bildirim", pencere_ac=cevap_modu() == "yazili")
                konusmaci.bip("hazir")
                time.sleep(0.4)
                konus(metin, "bildirim")
            else:
                yonetici.modlar.ertele(seviye, metin)
                yonetici.proaktif.kaydet(seviye, metin, "ertelendi" if SEVIYE.get(seviye, 1) >= 2 else "atlandı")
        ui.durum("uyku", None)

    def beyin():
        try:
            dinleyici.baslat()
        except Exception as e:
            log.exception("Dinleme başlatılamadı")
            ui.durum("hata", f"Mikrofon ya da ses modeli açılamadı: {e}")
            konusmaci.soyle("Mikrofonu açamadım. Ayrıntıyı kayıt dosyasına yazdım.")
            return
        yonetici.baslat()
        konusmaci.onbellegi_isit()
        ui.durum("uyku", "Hazırım. “Hey Arya” de ya da bana tıkla.")
        konusmaci.bip("hazir")
        if yonetici.acilis_brifingi_gerekli_mi():
            threading.Timer(6.0, lambda: dinleyici.gorev.put(("acilis_brifingi", None))).start()
        for h in yonetici.zaman.kacirilanlar:
            m = h["mesaj"]
            dinleyici.gorev.put(("alarm", (f"While the computer was off: {m[0].upper() + m[1:]}." if ingilizce() else
                                           f"Bilgisayar kapalıyken: {m[0].upper() + m[1:]}.") if h.get("tur") == "duz"
                                 else (f"While the computer was off, I was going to remind you: {m}." if ingilizce()
                                       else f"Bilgisayar kapalıyken sana {m} hatırlatacaktım.")))
        while not kapaniyor.is_set():
            try:
                tur, veri = dinleyici.uyandirma_bekle()
                if tur == "kapan":
                    break
                isleniyor.set()
                try:
                    if tur == "gorev":
                        gorev_isle(dinleyici.gorev.get())
                        continue
                    if tur == "elle":
                        # ARYA 5.4: mikrofonu ARYA kapattıysa küreye tıklanınca önce mikrofon açılır
                        mikrofonu_ac("elle uyandırma")
                    dinle_ve_isle(veri)
                finally:
                    isleniyor.clear()
            except Exception:
                log.exception("Ana döngüde hata")
                ui.durum("hata", "Bir hata oldu, devam ediyorum.")
                time.sleep(1)
        dinleyici.durdur()

    threading.Thread(target=beyin, daemon=True, name="beyin").start()
    ui.calistir()
    kapaniyor.set()
    dinleyici.kapan.set()
    try:
        yonetici.ses.kis_bitir()
    except Exception:
        pass
    # Yardımcı süreçleri düzgün kapat (Windows'ta ayrıca süreç grubu, zorla kapatmada da kapatır)
    for kapat in (lambda: yonetici.beyin.kapat(), lambda: konusmaci.yerel_ses.kapat()):
        try:
            kapat()
        except Exception:
            pass
    log.info("Arya kapandı")
    if yeniden_istendi.is_set():
        try:
            from asistan.yeniden import yeni_kopya_baslat
            yeni_kopya_baslat(bekle=True)
            logging.shutdown()
            os._exit(0)  # kilit hemen bırakılsın; yeni kopya bekliyor
        except Exception:
            log.exception("Yeniden başlatılamadı")


def arya51_ayar_gecisi(ayar):
    """ARYA 5.1 tek seferlik ayar geçişi (kullanıcı kararı, 28.11.2026):
    - İnternet varken hassas olmayan HER cevap Emel kadın sesiyle (hızlı); hassas metin ve internet yokken yerel kadın sesi.
    - Uyandırma: "Arya" → "Efendim {hitap}" → komut."""
    if ayar.get("arya51_gecis"):
        return
    ayar["bulut_ses_kategorileri"] = ["hepsi"]
    ayar["arya51_gecis"] = "2026-11-28"
    try:
        from asistan.yollar import ayarlari_kaydet
        ayarlari_kaydet(ayar)
        log.info("ARYA 5.1 ayar geçişi yapıldı (bulut kadın sesi: hassas olmayan tüm cevaplar)")
    except Exception:
        log.warning("ARYA 5.1 ayar geçişi kaydedilemedi")


def gizlilik_bagla(ayar, konusmaci, yonetici):
    """Seslendirme gizlilik politikası: buluta (Edge/Emel) yalnızca izin verilen kategoriler gider.
    Varsayılan yalnızca 'genel'. Yerel modda ve hassas içerikte her zaman yerel ses."""
    from asistan.konusma import seslendirme_politikasi
    konusmaci.yerel_mi = seslendirme_politikasi(ayar, yonetici.modlar)


def panel_kur(yonetici):
    try:
        from asistan.panel import Panel
        panel = Panel(yonetici)
        panel.baslat()
        yonetici.panel_ac = panel.ac
        return panel
    except Exception:
        log.exception("Panel başlatılamadı")
        return None


# ---------------------------------------------------------------- Yazı modu
def yazi_modu(ayar):
    import queue

    from asistan.konusma import Konusmaci
    from asistan.yonetici import Yonetici

    konusmaci = Konusmaci(ayar)
    gorev = queue.Queue()
    yonetici = Yonetici(ayar, konusmaci, gorev)
    gizlilik_bagla(ayar, konusmaci, yonetici)
    panel = panel_kur(yonetici)
    yonetici.baslat()
    if panel:
        print(tr("Panel adresi (yalnızca bu bilgisayar):"), panel.adres())

    def alarm_dinle():
        while True:
            tur, veri = gorev.get()
            if tur == "bildirim":
                seviye, veri = veri
                if not (seviye == "kritik" or yonetici.modlar.izin(seviye)):
                    yonetici.modlar.ertele(seviye, veri)
                    continue
                yonetici.proaktif.kaydet(seviye, veri, "söylendi")
            elif tur in ("brifing", "acilis_brifingi"):
                veri = yonetici.raporlar.brifing()
            print(f"\n⏰ ARYA: {cevir(veri)}")
            konusmaci.bip("alarm")
            konusmaci.soyle(veri, "bildirim" if tur == "bildirim" else "hatirlatma" if tur == "alarm" else "genel")

    threading.Thread(target=alarm_dinle, daemon=True).start()
    print(tr("Arya yazı modu. Komut yaz (çıkmak için boş bırakıp Enter)."))
    while True:
        try:
            metin = input("\n" + tr("Sen: ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not metin:
            break
        yanit = yonetici.metni_isle(metin, kanal="yazi")
        if yanit is None:
            print("ARYA: " + efendim_metni_((ayar.get("hitap") or "").strip()))
            continue
        if yanit.icerik or yanit.dikte:
            print("ARYA: " + tr("(Dikte sesli modda çalışır; yazı modunda kullanılamaz.)"))
            continue
        print(f"ARYA: {cevir(yanit.metin) or tr('(sessizce yaptım)')}")
        konusmaci.soyle(yanit.metin, yanit.kategori)
        if yanit.cikis:
            break


# ---------------------------------------------------------------- Kalibrasyon
def kalibre(ayar):
    import json

    import numpy as np
    import sounddevice as sd
    import vosk

    from asistan.konusma import Konusmaci
    from asistan.turkce import sade

    print("\n=== Arya mikrofon ayarı ===\n")
    print("Mikrofonlar:")
    for i, c in enumerate(sd.query_devices()):
        if c["max_input_channels"] > 0:
            print(f"  [{i}] {c['name']}")
    varsayilan = sd.default.device[0]
    print(f"\nŞu an kullanılan: [{varsayilan}]")
    sec = input("Başka bir mikrofon kullanmak istersen numarasını yaz (aynı kalsın diye Enter): ").strip()
    if sec.isdigit():
        ayar["mikrofon"] = int(sec)

    vosk.SetLogLevel(-1)
    rec = vosk.KaldiRecognizer(vosk.Model(_ascii(VOSK_KLASORU)), 16000)
    k = Konusmaci(ayar)

    def kaydet(sure):
        veri = sd.rec(int(sure * 16000), samplerate=16000, channels=1, dtype="int16", device=ayar.get("mikrofon"))
        sd.wait()
        return veri[:, 0]

    print("\n1) Sessizlik ölçülüyor, 3 saniye konuşma…")
    sessiz = kaydet(3).astype(np.float32)
    gurultu = float(np.sqrt(np.mean(sessiz ** 2)))
    print(f"   Ortam gürültüsü: {gurultu:.0f}")

    duyulanlar, tepe = [], []
    for i in range(3):
        input(f"\n2.{i + 1}) Enter'a bas ve 2 saniye içinde normal sesle 'Hey Arya' de…")
        ses = kaydet(2.5)
        a = ses.astype(np.float32)
        bloklar = a[: len(a) // 1600 * 1600].reshape(-1, 1600)
        tepe.append(float(np.sqrt((bloklar ** 2).mean(axis=1)).max()))
        rec.Reset()
        rec.AcceptWaveform(ses.tobytes())
        metin = json.loads(rec.FinalResult()).get("text", "")
        print(f"   Duyulan: '{metin}'  (ses gücü: {tepe[-1]:.0f})")
        duyulanlar.append(metin)

    yeni = set(sade(v).replace(" ", "") for v in ayar.get("uyandirma_kelimeleri") or [])
    for m in duyulanlar:
        t = [x for x in sade(m).split() if x not in {"hey", "hay", "ey", "he", "hi", "hani"}]
        aday = "".join(t)
        if 3 <= len(aday) <= 9:
            yeni.add(aday)
    ayar["uyandirma_kelimeleri"] = sorted(yeni)
    konusma = float(np.median(tepe)) if tepe else 0
    if konusma > 0 and gurultu > 0:
        esik = max(150.0, min(gurultu * 2.5, konusma * 0.35))
        ayar["ses_esigi"] = int(esik)
    ayarlari_kaydet(ayar)
    print("\nKaydedildi. Arya artık şunları 'Arya' olarak kabul edecek:", ", ".join(ayar["uyandirma_kelimeleri"]))
    if konusma and konusma < gurultu * 2:
        print("Uyarı: Sesin ortam gürültüsüne göre zayıf. Mikrofona biraz daha yakın konuş "
              "ya da kulaklık mikrofonu kullan.")
    k.soyle("Ayarlar kaydedildi. Hazırım.")


def _ascii(p):
    from asistan.yollar import ascii_yol
    return ascii_yol(p)


# ---------------------------------------------------------------- İndirme
def indir(ayar):
    """Ses modellerini resmî kaynaklarından indirir: uyandırma sözcüğü için İngilizce ve Türkçe Vosk modelleri (dil
    sonradan değiştirilebilsin diye ikisi de) ve çok dilli Whisper konuşma tanıma modeli."""
    import urllib.request
    import zipfile

    from asistan.yollar import vosk_model

    MODELLER.mkdir(parents=True, exist_ok=True)

    def ilerleme(b, bs, toplam):
        if toplam > 0:
            print(f"\r   %{min(100, b * bs * 100 // toplam)}", end="", flush=True)

    for kod in ("en", "tr"):
        klasor, adres = vosk_model(kod)
        if (klasor / "conf").exists() or (klasor / "am").exists():
            print(f"✓ Wake-word model ({kod}) already present.")
            continue
        print(f"↓ Downloading wake-word model ({kod}, ~40 MB) from alphacephei.com…")
        hedef = MODELLER / f"vosk-{kod}.zip"
        urllib.request.urlretrieve(adres, hedef, ilerleme)
        print()
        with zipfile.ZipFile(hedef) as z:
            z.extractall(MODELLER)
        hedef.unlink()
        print("✓ Done.")
    ad = ayar.get("whisper_modeli") or "small"
    yerel = MODELLER / f"whisper-{ad}"
    if (yerel / "model.bin").exists():
        print("✓ Speech recognition model already present.")
    else:
        print(f"↓ Downloading speech recognition model (Whisper {ad}, ~500 MB) from Hugging Face, this may take a while…")
        from faster_whisper import download_model
        download_model(ad, output_dir=str(yerel))
        print("✓ Done.")


def log_islemi(yontem=None):
    """Eski günlükleri tarar; istenirse kullanıcının açık onayıyla temizler. İçerik ekrana yazılmaz."""
    from asistan.gizlilik import log_tara, log_temizle
    from asistan.yollar import KAYITLAR

    sonuc = log_tara(KAYITLAR)
    riskli = 0
    print("Günlük klasörü:", KAYITLAR)
    for x in sonuc:
        if x.get("hata"):
            print(f"  {x['dosya']}: okunamadı ({x['hata']})")
            continue
        r = x.get("riskler") or {}
        riskli += bool(r)
        print(f"  {x['dosya']} ({x['satir']} satır, {x['boyut'] // 1024} KB): " +
              (", ".join(f"{k}: {n} satır" for k, n in r.items()) if r else "risk bulunmadı"))
    if not yontem:
        print("\nHiçbir dosya değiştirilmedi. Temizlemek için: arya.py --log-temizle maskele  (ya da sil)")
        return 0
    if not riskli and yontem == "maskele":
        print("Maskelenecek bir şey yok.")
        return 0
    acik = {"maskele": "konuşma/komut satırları kaldırılacak, kalan hassas kalıplar maskelenecek",
            "sil": "bütün ARYA günlük dosyaları KALICI olarak silinecek"}[yontem]
    print(f"\nDİKKAT: {acik}. Bu işlem geri alınamaz.")
    if input("Onaylıyorsan büyük harflerle EVET yaz: ").strip() != "EVET":
        print("Vazgeçildi, hiçbir dosya değiştirilmedi.")
        return 1
    islenen = log_temizle(KAYITLAR, yontem, onay=True)
    print("İşlenen dosyalar:", ", ".join(islenen) or "-")
    return 0


def ana():
    ap = argparse.ArgumentParser(description="Arya kişisel asistan")
    ap.add_argument("--yazi", action="store_true")
    ap.add_argument("--kalibre", action="store_true")
    ap.add_argument("--indir", action="store_true")
    ap.add_argument("--dogrula", action="store_true")
    ap.add_argument("--log-tara", action="store_true")
    ap.add_argument("--log-temizle", choices=["maskele", "sil"])
    ap.add_argument("--arya3", action="store_true")
    ap.add_argument("--arya3-adim", default=None)
    ap.add_argument("--arya4", default=None)
    ap.add_argument("--kesif", action="store_true")
    ap.add_argument("--yeniden", action="store_true", help="eski kopyanın kapanmasını bekleyerek aç")
    ap.add_argument("--yeniden-baslat", action="store_true", help="çalışan ARYA'yı güvenle kapatıp yeniden aç")
    ap.add_argument("--hizli", action="store_true", help="çalışan ARYA'nın yazma penceresini aç")
    ap.add_argument("--kapat", action="store_true", help="bu klasördeki çalışan ARYA'yı kapat")
    a = ap.parse_args()
    if sys.stdout is None or sys.stderr is None:  # pythonw: konsol yok
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    else:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if a.hizli:
        from asistan.yeniden import hizli_pencere_iste
        return hizli_pencere_iste()
    if a.yeniden_baslat:
        from asistan.yeniden import disaridan_yeniden_baslat
        return disaridan_yeniden_baslat()
    if a.kapat:
        from asistan.yeniden import disaridan_kapat
        return disaridan_kapat()
    if a.log_tara or a.log_temizle:
        return log_islemi(a.log_temizle)
    kayit_baslat(konsol=False)
    if a.dogrula:
        from asistan.dogrulama import calistir
        return calistir()
    if a.arya4:
        from asistan.kurulum4 import calistir as calistir4
        return calistir4(a.arya4)
    # COMMUNITY AKTARIM NOTU: --arya5/--arya6/--arya61/--arya62 kişisel ölçüm araçlarıydı; modülleriyle birlikte çıkarıldı.
    if a.arya3 or a.arya3_adim:
        from asistan.kurulum3 import calistir
        return calistir(a.arya3_adim)
    if a.kesif:
        from asistan.kesif import calistir
        from asistan.veri import Veri
        ayar_ = ayarlari_yukle()
        calistir(Veri(), ayar_)
        ayarlari_kaydet(ayar_)
        return 0
    ayar = ayarlari_yukle()
    if a.indir:
        return indir(ayar)
    if a.kalibre:
        return kalibre(ayar)
    if a.yazi:
        return yazi_modu(ayar)
    if not tek_kopya(30 if a.yeniden else 0):
        log.info("Arya zaten çalışıyor.")
        if not a.yeniden:  # kısayola tekrar tıklanınca çalışan ARYA'nın küresini ve yazışma penceresini öne getir
            try:
                from asistan.yeniden import hizli_pencere_iste
                hizli_pencere_iste()
            except Exception:
                log.exception("Çalışan ARYA öne getirilemedi")
        return
    log.info("Arya başlıyor")
    normal(ayar)


if __name__ == "__main__":
    ana()
