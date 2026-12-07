"""ARYA 5.3 komutları: hesap, birim çevirme, gün sayma, müzik hafızası, son kullanılanlar, pencere düzeni,
bilgisayar gücü (onaylı)."""
import datetime as dt
import logging
import os
import random
import time

from . import muzik, pencere
from . import ozellik53 as oz
from .hesap import birim_cevir, gun_say, hesapla

log = logging.getLogger("arya.yonetici5")


def _Y(metin, **kv):
    from .yonetici import Yanit
    kv.setdefault("kategori", "genel")
    return Yanit(metin, **kv)


def eski_calmalar_raporlardan():
    """ARYA'nın kendi yerel konuşma inceleme raporlarındaki (kayitlar\\arya5_konusma_incelemesi_*.md) gerçek müzik çalmaları.
    Yalnız kullanıcının şarkı/müzik istediği ve ARYA'nın "… geliyor." dediği satırlar; "bulamadım, YouTube'da açıyorum"
    yanlış açılışları ve soru cümlelerine (eski hatayla) açılan şarkılar alınmaz. Döner: [{"b", "z"}]."""
    import re
    from .yollar import KAYITLAR
    sonuc, gorulen = [], set()
    for yol in sorted(KAYITLAR.glob("arya5_konusma_incelemesi_*.md")):
        m = re.search(r"_(\d{4})-\d{2}-\d{2}_", yol.name)
        yil = int(m.group(1)) if m else dt.date.today().year
        try:
            satirlar = yol.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for st in satirlar:
            p = [x.strip() for x in st.strip().strip("|").split("|")]
            if len(p) < 4 or not re.fullmatch(r"\d{2}-\d{2} \d{2}:\d{2}", p[0]):
                continue
            kullanici, cevap = p[2], p[3]
            c = re.fullmatch(r"(.{2,90}?) geliyor\.", cevap)
            if not c or "bulamadım" in cevap:
                continue
            k = kullanici.lower()
            if not re.search(r"şarkı|sarki|müzik|muzik|dinle|çal\b|çalsana", k) or \
                    re.search(r"hangisi|hangi |\bne\b|\?", k):
                continue
            try:
                z = dt.datetime.strptime(f"{yil}-{p[0]}", "%Y-%m-%d %H:%M").timestamp()
            except ValueError:
                continue
            anahtar = (p[0], c.group(1))
            if anahtar in gorulen:
                continue
            gorulen.add(anahtar)
            sonuc.append({"b": c.group(1), "z": z})
    return sonuc


class Yonetici5Mixin:
    # ------------------------------------------------------------------ hesap
    def _n_hesap(self, p):
        r = hesapla(p.get("_metin") or "")
        return _Y(r or "Bu hesabı anlayamadım. Mesela '450 çarpı 12' ya da '1250'nin yüzde 18'i' diyebilirsin.")

    def _n_birim(self, p):
        r = birim_cevir(p.get("_metin") or "")
        return _Y(r or "Bu birimleri çeviremedim. Mesela '3 inç kaç santim' diyebilirsin.")

    def _n_gun_say(self, p):
        bugun = dt.date.today()
        try:
            from . import brifing as brf
            oz_gunler = brf.gunleri_listele(bugun, 400)
        except Exception:
            oz_gunler = []
        r = gun_say(p.get("_metin") or "", bugun, oz_gunler)
        return _Y(r or "Hangi tarihe kadar sayayım? Mesela 'yılbaşına kaç gün kaldı' ya da '15 Aralık'a kaç gün var'.")

    # ------------------------------------------------------------------ müzik hafızası
    @property
    def muzik_hafiza(self):
        if getattr(self, "_muzik_hafiza", None) is None:
            self._muzik_hafiza = oz.MuzikHafizasi()
            try:  # bir kezlik: yazışma geçmişindeki eski çalmalar (yalnız ARYA'nın "… geliyor." cevapları)
                bas = (dt.datetime.now() - dt.timedelta(days=90)).strftime("%Y-%m-%d")
                satirlar = self.v.sorgu("SELECT zaman, rol, metin FROM sohbet WHERE zaman >= ? AND rol != 'kullanici' "
                                        "AND metin LIKE '% geliyor.' ORDER BY id", (bas,))
                n = self._muzik_hafiza.ice_aktar(satirlar)
                if n:
                    log.info("Müzik hafızasına yazışma geçmişinden %d eski çalma alındı", n)
            except Exception:
                log.debug("Müzik geçmişi içe aktarılamadı", exc_info=True)
            try:  # 6.2: sohbet geçmişi temizlenmişse eski çalmalar yerel konuşma inceleme raporlarından (bir kez)
                n = self._muzik_hafiza.eski_kayitlari_ekle(eski_calmalar_raporlardan())
                if n:
                    log.info("Müzik hafızasına yerel konuşma raporlarından %d eski çalma eklendi", n)
            except Exception:
                log.debug("Raporlardan müzik geçmişi alınamadı", exc_info=True)
        return self._muzik_hafiza

    def muzik_calindi(self, baslik, video_id):
        try:
            self.muzik_hafiza.kaydet(baslik, video_id)
        except Exception:
            log.debug("Müzik hafızasına yazılamadı", exc_info=True)

    def _calan_ya_da_son(self):
        """Şu an çalan parçanın başlığı (medya bilgisinden) ya da ARYA'nın son açtığı: (başlık, video_id)."""
        try:
            if self.medya.durum() == "caliyor":
                b = self.medya.ne_caliyor() or ("", "")
                baslik = muzik.baslik_temizle(" - ".join(x for x in (b[1], b[0]) if x) if b[1] and b[1] not in b[0]
                                              else b[0])
                if baslik:
                    son = self.muzik_hafiza.son()
                    vid = son.get("v") if son and self.muzik_hafiza._anahtar(son["b"]) == \
                        self.muzik_hafiza._anahtar(baslik) else None
                    return baslik, vid
        except Exception:
            pass
        son = self.muzik_hafiza.son()
        return (son["b"], son.get("v")) if son else (None, None)

    def _video_ac(self, baslik, vid):
        if self.modlar.yerel_mi():
            return "Çevrimdışı moddayım; YouTube için hibrit moda geçmen gerekir."
        if vid:
            if self.medya.durum() == "caliyor":
                self.medya.duraklat()
                time.sleep(0.2)
            muzik.youtube_ac(vid, bool(self.ayar.get("youtube_karisik_liste", True)))
            self.muzik_calindi(baslik, vid)
            return f"{baslik} geliyor."
        return self._youtube_cal(baslik)

    def _n_muzik_hafiza(self, p):
        e = p.get("eylem")
        h = self.muzik_hafiza
        if e in ("en_cok", "en_cok_cal"):
            liste = h.en_cok(3)
            if not liste:  # soru da işlem de: şarkı uydurulmaz, "hangi şarkıyı açayım" diye sorulmaz
                return _Y("Müzik geçmişimde hiç kayıt yok; benden açtırdığın şarkıları kaydediyorum, YouTube hesabının "
                          "kendi geçmişine erişimim yok.")
            if e == "en_cok_cal":
                b, c, vid = liste[0]
                return _Y(self._video_ac(b, vid))
            if liste[0][1] == 1:  # hepsi bir kez: "en çok" yok, dürüstçe söyle
                son = [x["b"] for x in reversed(h._al()["gecmis"])]
                tekil = list(dict.fromkeys(son))[:4]
                return _Y(f"Henüz bir şarkıyı birden fazla açtırmadın. Benden açtırdıkların ({h.sayi()} kayıt): "
                          + "; ".join(tekil) + ".")
            ilk = liste[0]
            metin = f"Benden en çok açtırdığın: {ilk[0]}, {ilk[1]} kez."
            if len(liste) > 1:
                metin += " Ardından " + "; ".join(f"{b} ({c} kez)" for b, c, _ in liste[1:]) + "."
            return _Y(metin + " (YouTube hesabının kendi geçmişine erişimim yok; yalnız benim açtıklarımı sayıyorum.)")
        if e == "son":
            s = h.son()
            return _Y(f"Son açtığım: {s['b']}." if s else "Müzik geçmişimde hiç kayıt yok.")
        if e == "tekrar":
            s = h.son()
            if not s:
                return _Y("Daha önce açtığım bir şarkı yok.")
            return _Y(self._video_ac(s["b"], s.get("v")))
        if e == "fav_ekle":
            baslik, vid = self._calan_ya_da_son()
            if not baslik:
                return _Y("Şu an çalan ya da az önce açtığım bir şarkı bulamadım.")
            return _Y(f"{baslik} favorilerine eklendi." if h.favori_ekle(baslik, vid) else
                      f"{baslik} zaten favorilerinde.")
        if e == "fav_cikar":
            baslik, _ = self._calan_ya_da_son()
            if baslik and h.favori_cikar(baslik):
                return _Y(f"{baslik} favorilerden çıkarıldı.")
            return _Y("Bu şarkı favorilerinde değil.")
        if e == "fav_liste":
            f = h.favoriler()
            if not f:
                return _Y("Favori listen boş. Bir şarkı çalarken 'bunu favorilere ekle' diyebilirsin.")
            return _Y(f"{len(f)} favorin var: " + "; ".join(x["b"] for x in f[-8:]) + ".")
        if e == "fav_cal":
            f = h.favoriler()
            if not f:
                return _Y("Favori listen boş. Bir şarkı çalarken 'bunu favorilere ekle' diyebilirsin.")
            x = random.choice(f)
            return _Y(self._video_ac(x["b"], x.get("v")))
        if e == "gecmis_sil":
            def sil():
                n = h.gecmisi_sil()
                return f"Müzik geçmişini sildim ({n} kayıt). Favorilerine dokunmadım."
            return self._sor_onay("ARYA'nın açtığı şarkıların listesini sileyim mi? Favorilerin kalır. "
                                  "Silmek için 'evet, sil' de.", sil, eylem="sil")
        return _Y("Bunu anlayamadım.")

    # ------------------------------------------------------------------ son kullanılanlar
    def _n_son_kullanilan(self, p):
        cesit, ac = p.get("cesit"), p.get("ac")
        if cesit == "indirilen":
            from .acici import ozel_klasor_yollari
            yerler = ozel_klasor_yollari("indirilenler")
            r = oz.son_indirilen(yerler)
            if not r:
                return _Y("İndirilenler klasöründe dosya bulamadım.")
            yol, ad = r
            if not ac:
                return self._sor_onay(f"Son indirdiğin dosya: {ad}. Açayım mı?", lambda: self._son_indirileni_ac(yol, ad),
                                      eylem="ac")
            return _Y(self._son_indirileni_ac(yol, ad))
        liste = oz.son_kullanilanlar(cesit, 1)
        ad_tur = "klasör" if cesit == "klasor" else "dosya"
        if not liste:
            return _Y(f"Windows'un son kullanılanlar listesinde bir {ad_tur} bulamadım.")
        ad, lnk, _ = liste[0]

        def ac_():
            self.acici._baslat(lnk, "dosya")
            return f"{ad} açılıyor."
        if ac:
            return _Y(ac_())
        return self._sor_onay(f"En son kullandığın {ad_tur}: {ad}. Açayım mı?", ac_, eylem="ac")

    def _son_indirileni_ac(self, yol, ad):
        if oz.calistirilabilir_mi(ad):
            # İndirilmiş program/betik kendiliğinden çalıştırılmaz; klasörü gösterilir
            self.acici._baslat(os.path.dirname(yol), "klasor_kabuk")
            return (f"Son indirdiğin dosya {ad} bir program ya da komut dosyası; güvenlik için onu ben çalıştırmıyorum. "
                    "İndirilenler klasörünü açtım.")
        self.acici._ac_kaydet(yol)
        return f"{ad} açılıyor."

    # ------------------------------------------------------------------ pencere düzeni
    def _n_pencere(self, p):
        e = p.get("eylem")
        if p.get("hedef"):  # ARYA 5.4: adıyla ("Claude penceresini aç", "Excel ile Chrome'u yan yana koy")
            ad_soz = " ".join(p["hedef"])
            a = pencere.bul(p["hedef"])
            if e == "yan_yana":
                b = pencere.bul(p.get("hedef2") or [])
                if not a or not b:
                    eksik = ad_soz if not a else " ".join(p.get("hedef2") or [])
                    return _Y(f"Açık bir {eksik} penceresi bulamadım.")
                adlar = pencere.yan_yana_adli(a, b)
                return _Y(f"{adlar[0]} solda, {adlar[1]} sağda." if adlar else "İkisi aynı pencere; yan yana dizemedim.")
            if not a:
                return _Y(f"Açık bir {ad_soz} penceresi bulamadım.")
            if e == "one":
                return _Y(f"{pencere.one_getir(a)} önde.")
            if e in ("sol", "sag"):
                return _Y(f"{pencere.yarim_adli(a, e)} {'sol' if e == 'sol' else 'sağ'} yarıda.")
            ad = pencere.boyut_adli(a, e)
            return _Y({"kucult": f"{ad} küçültüldü.", "buyut": f"{ad} büyütüldü.", "normal": f"{ad} eski boyutunda."}[e])
        if e == "hepsi_kucult":
            n = pencere.hepsini_kucult()
            return _Y("Masaüstü açık. Pencereleri geri getirmek için 'pencereleri geri getir' de." if n else
                      "Küçültülecek açık pencere yok.")
        if e == "geri_getir":
            n = pencere.geri_getir()
            return _Y(f"{n} pencereyi geri getirdim." if n else "Geri getirilecek pencere yok; az önce küçültmemiştim.")
        if e == "yan_yana":
            adlar = pencere.yan_yana()
            return _Y(f"{adlar[0]} solda, {adlar[1]} sağda." if adlar else "Yan yana dizmek için en az iki açık pencere gerek.")
        if e in ("sol", "sag"):
            ad = pencere.yarim(e)
            return _Y(f"{ad} {'sol' if e == 'sol' else 'sağ'} yarıda." if ad else "Taşınacak açık bir pencere bulamadım.")
        ad = pencere.boyut(e)
        if not ad:
            return _Y("Açık bir pencere bulamadım.")
        return _Y({"kucult": f"{ad} küçültüldü.", "buyut": f"{ad} büyütüldü.", "normal": f"{ad} eski boyutunda."}[e])

    # ------------------------------------------------------------------ bilgisayar gücü
    def _n_guc(self, p):
        e = p.get("eylem")
        if e == "iptal":
            return _Y("Tamam, kapatma ya da yeniden başlatma iptal edildi." if oz.iptal() else
                      "İptal edilecek bir kapatma bulamadım.")
        soru = {"uyku": "Bilgisayarı uyku moduna alayım mı?",
                "yeniden": "Bilgisayarı yeniden başlatayım mı? Kaydedilmemiş işlerin kaybolabilir; 60 saniye "
                           "içinde 'iptal et' diyerek vazgeçebilirsin.",
                "kapat": "Bilgisayarı kapatayım mı? Kaydedilmemiş işlerin kaybolabilir; 60 saniye içinde 'iptal et' "
                         "diyerek vazgeçebilirsin."}[e]

        def yap():
            if e == "uyku":
                return "Uyku moduna alıyorum." if oz.uyku() else "Uyku moduna alamadım."
            if e == "yeniden":
                return ("Bilgisayar 60 saniye içinde yeniden başlayacak. Vazgeçersen 'iptal et' de." if
                        oz.yeniden_baslat() else "Yeniden başlatma komutu çalışmadı.")
            return ("Bilgisayar 60 saniye içinde kapanacak. Vazgeçersen 'iptal et' de." if oz.kapat() else
                    "Kapatma komutu çalışmadı.")
        return self._sor_onay(soru, yap, eylem="guc")

    # ================================================================== ARYA 5.4
    # ------------------------------------------------------------------ kronometre
    def _n_kronometre(self, p):
        e = p.get("eylem")
        k = getattr(self, "_krono", None) or {"bas": None, "birikim": 0.0}
        self._krono = k
        gecen = k["birikim"] + (time.time() - k["bas"] if k["bas"] else 0.0)
        if e == "baslat":
            if k["bas"]:
                return _Y(f"Kronometre zaten çalışıyor: {_sure(gecen)}.")
            k["bas"] = time.time()
            return _Y("Kronometre başladı." if not k["birikim"] else f"Kronometre {_sure(gecen)} üzerinden devam ediyor.")
        if e == "durdur":
            if not k["bas"]:
                return _Y(f"Kronometre zaten durmuş: {_sure(gecen)}." if gecen else "Kronometre çalışmıyor.")
            k["birikim"], k["bas"] = gecen, None
            return _Y(f"Kronometre durdu: {_sure(gecen)}.")
        if e == "sifirla":
            self._krono = {"bas": None, "birikim": 0.0}
            return _Y("Kronometre sıfırlandı.")
        if not gecen:
            return _Y("Kronometre çalışmıyor. 'Kronometreyi başlat' diyebilirsin.")
        return _Y(f"{_sure(gecen)} oldu{'' if k['bas'] else ', kronometre durmuş durumda'}.")

    # ------------------------------------------------------------------ şans
    def _n_sans(self, p):
        import re as _re
        from .hesap import sadelestir, sayilari_coz
        e = p.get("eylem")
        r = random.SystemRandom()
        sayilar = [int(x) for x in sayilari_coz(sadelestir(p.get("_metin") or "")) if isinstance(x, float)]
        if e == "yazi_tura":
            return _Y(r.choice(["Yazı geldi.", "Tura geldi."]))
        if e == "zar":
            adet = max(1, min(6, sayilar[0])) if sayilar else (2 if _re.search(r"\b(iki|2)\b", p.get("_metin") or "") else 1)
            atis = [r.randint(1, 6) for _ in range(adet)]
            if adet == 1:
                return _Y(f"Zar: {atis[0]}.")
            return _Y(f"Zarlar: {', '.join(map(str, atis))}. Toplam {sum(atis)}.")
        alt, ust = (min(sayilar[:2]), max(sayilar[:2])) if len(sayilar) >= 2 else (1, sayilar[0] if sayilar else 100)
        if ust - alt > 10 ** 9:
            return _Y("Bu aralık çok büyük.")
        return _Y(f"{alt} ile {ust} arasında: {r.randint(alt, ust)}.")

    # ------------------------------------------------------------------ parlaklık
    def _n_parlaklik(self, p):
        from .hesap import sadelestir, sayilari_coz
        e = p.get("eylem")
        simdi = oz.parlaklik_oku()
        if simdi is None:
            return _Y("Bu ekranın parlaklığını okuyamıyorum. Windows yalnız dizüstü bilgisayarın kendi ekranında buna "
                      "izin veriyor; harici monitörde monitörün tuşlarını kullanman gerekir.")
        if e == "oku":
            return _Y(f"Ekran parlaklığı yüzde {simdi}.")
        if e == "ayarla":
            sayi = [x for x in sayilari_coz(sadelestir(p.get("_metin") or "")) if isinstance(x, float)]
            hedef = int(sayi[0]) if sayi else simdi
        else:
            hedef = simdi + (20 if e == "artir" else -20)
        hedef = max(5, min(100, hedef))  # tamamen karartmaz
        r = oz.parlaklik_ayarla(hedef)
        return _Y(f"Parlaklık yüzde {r}." if r is not None else "Parlaklığı değiştiremedim.")

    # ------------------------------------------------------------------ mikrofon
    def _n_mikrofon(self, p):
        """6.2: kapatma ARYA'nın kendi dinlemesini durdurur (kesin) + Windows mikrofonunu sessize almayı dener.
        Durum kalıcıdır (ARYA yeniden başlasa da kapalı kalır). Açmak: küreye tıklamak, Ctrl+Alt+A ya da yazılı komut."""
        from .yollar import durum_yaz
        if p.get("eylem") == "kapat":
            self.mikrofon_arya_kapatti = True
            durum_yaz(mikrofon_kapali=True)
            oz.mikrofon_sessiz(True)  # her aygıtta işe yaramıyor; asıl kapatma ARYA'nın dinlemeyi bırakması
            return _Y("Mikrofonu kapattım, artık seni duyamam. Açmak için küreye tıkla ya da Ctrl+Alt+A'ya bas.")
        self.mikrofon_arya_kapatti = False
        durum_yaz(mikrofon_kapali=False)
        oz.mikrofon_sessiz(False)
        return _Y("Mikrofon açık.")

    # ------------------------------------------------------------------ pil / internet
    def _n_pil(self, p):
        d = oz.pil_durumu()
        if not d:
            return _Y("Bu bilgisayarda pil bilgisi yok; masaüstü bilgisayar olabilir.")
        m = f"Pil yüzde {d['yuzde']}, {'şarja takılı' if d['sarjda'] else 'şarjda değil'}."
        if d["kalan_dk"] and not d["sarjda"]:
            sa, dk = divmod(d["kalan_dk"], 60)
            m += f" Yaklaşık {str(sa) + ' saat ' if sa else ''}{dk} dakika yeter."
        if d["yuzde"] <= 15 and not d["sarjda"]:
            m += " Şarja takmanı öneririm."
        return _Y(m)

    def _n_internet(self, p):
        w = oz.wifi_durumu()
        wifi = (f"Wi-Fi ağın: {w['ad']}" + (f", sinyal yüzde {w['sinyal']}" if w.get("sinyal") is not None else "") + ". "
                ) if w else ""
        if self.modlar.yerel_mi():
            return _Y(wifi + "Çevrimdışı moddayım; internete kendim çıkmıyorum. Denetlememi istersen 'hibrit moda geç' de.")
        var = self.modlar.internet_var(zorla=True)  # kullanıcı istedi: kısa bir bağlantı denemesi
        return _Y(wifi + ("İnternet bağlantısı var." if var else "İnternete ulaşamıyorum; bağlantı yok gibi görünüyor."))

    # ------------------------------------------------------------------ pano / çeviri
    def _n_pano(self, p):
        t = oz.pano_oku()
        if not t or not t.strip():
            return _Y("Panoda metin yok.")
        if p.get("eylem") == "say":
            kel = len(t.split())
            return _Y(f"Panodaki metin {kel} kelime, {len(t)} karakter.")
        if oz.hassas_gibi(t):
            return _Y("Panoda şifre, anahtar ya da kart bilgisi gibi duran bir şey var; onu sesli okumuyorum.")
        kisa = " ".join(t.split())
        ek = ""
        if len(kisa) > 350:
            kisa = kisa[:350].rsplit(" ", 1)[0]
            ek = f" … Devamı var; toplam {len(t.split())} kelime."
        # Pano her şeyi içerebilir: buluta gitmeden, yerel kadın sesiyle okunur
        return _Y(f"Panoda şu yazıyor: {kisa}{ek}", kategori="yerel")

    def _n_ceviri(self, p):
        from .ozellik53 import DILLER
        dil = p.get("dil") or "ingilizce"
        dil_ad = DILLER.get(dil, ("en", "İngilizce"))[1]
        if not p.get("pano") and not (p.get("metin") or "").strip():
            # ARYA 5.4.1: yalnız "İngilizceye çevir" denince panoda metin varsa onu önerir (yine sorar)
            try:
                _t = oz.pano_oku()
            except Exception:
                _t = None
            if _t and _t.strip():
                p = dict(p, pano=True)
        if p.get("pano"):
            t = oz.pano_oku()
            if not t or not t.strip():
                return _Y("Panoda çevrilecek metin yok. Önce metni kopyala.")
            if oz.hassas_gibi(t):
                return _Y("Panodaki içerik şifre ya da kart bilgisi gibi duruyor; onu Google'a göndermiyorum.")

            def ac():
                ag_ac(oz.ceviri_adresi(t[:4500], dil))
                return f"Google Çeviri'de {dil_ad} çevirisini açtım."
            return self._sor_onay(f"Panodaki metni ({len(t.split())} kelime) Google Çeviri'de {dil_ad}ye çevireyim mi? "
                                  "Metin Google'a gider.", ac, eylem="cevir")
        metin = (p.get("metin") or "").strip()
        if not metin:
            return _Y(f"Neyi {dil_ad}ye çevireyim? Örneğin 'günaydını {dil_ad}ye çevir' de ya da metni kopyalayıp "
                      f"'panodakini {dil_ad}ye çevir' de.")
        if oz.hassas_gibi(metin):  # söylenen metin de şifre/IBAN/kart gibiyse Google'a gitmez (pano ile aynı kural)
            return _Y("Bu şifre ya da kart bilgisi gibi duruyor; onu Google'a göndermiyorum.")
        ag_ac(oz.ceviri_adresi(metin, dil))
        return _Y(f"'{metin}' için {dil_ad} çeviriyi Google Çeviri'de açtım.")


def _sure(sn):
    sn = int(round(sn))
    sa, kalan = divmod(sn, 3600)
    dk, s = divmod(kalan, 60)
    parca = []
    if sa:
        parca.append(f"{sa} saat")
    if dk:
        parca.append(f"{dk} dakika")
    if s or not parca:
        parca.append(f"{s} saniye")
    return " ".join(parca)


def ag_ac(adres):
    from . import ag
    ag.tarayici_ac(adres, "Google Çeviri")
