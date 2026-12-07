"""ARYA 6 komutları (Yonetici'ye karışım sınıfı olarak eklenir): yerel/bulut yapay zekâ yönlendirmesi, Görev Yönetmeni,
Ekran Arkadaşım, Yayın Kontrol Kulesi ve Proje Beyni komutları."""

import logging
import re
import threading
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.yonetici6")


class Yonetici6Mixin:
    # ================================================================ Bulut yapay zekâ (isteğe bağlı, ücretsiz kota)
    @property
    def bulut(self):
        b = getattr(self, "_bulut_nesnesi", None)
        if b is None:
            from .bulut_yz import BulutYZ
            b = self._bulut_nesnesi = BulutYZ(self.ayar)
        return b

    def _ek_adlar(self):
        """Gizlilik süzgeci için kayıtlı proje adlarının ayırt edici sözcükleri (dışarı gönderilmez)."""
        adlar = []
        try:
            for p in self.v.sorgu("SELECT ad FROM projeler WHERE silindi=0"):
                adlar += [w for w in re.split(r"\s+", (p["ad"] or "").lower()) if len(w) >= 5][:3]
        except Exception:
            pass
        return adlar

    def _bulut_karari(self, soru, belge_ids=None):
        """('yerel'|'sor'|'bulut', neden)"""
        b = self.bulut
        mod = b.mod()
        if mod == "kapali":
            return "yerel", "bulut kapalı"
        if self.modlar.yerel_mi():
            return "yerel", "çevrimdışı mod"
        if belge_ids or getattr(self, "baglam_belgeleri", None) or (re.search(r"\b(bu|şu|su) (katalog|belge|dosya|föy|foy|tds|doküman|dokuman|tablo|sunum)", soru, re.I)
                         and self.isler.baglam.get("dosya")):
            return "yerel", "belge içeriği gerekiyor"
        try:
            from .niyet4 import soru_turu
            tur = getattr(self, "_soru_turu", None) or soru_turu(soru)
        except Exception:
            tur = "genel"
        if tur == "bilgi":
            return "yerel", "kayıtlarına dayanan soru"
        if re.search(r"(?i)\b(benim|bizim|projem|notlarım|notum|hafıza|kayıtlarım|dosyalarım|müşterim|şirketim)\b", soru):
            return "yerel", "kişisel/şirket bağlamı"
        from .bulut_yz import gizlilik_denetimi
        uygun, neden = gizlilik_denetimi(soru, self._ek_adlar())
        if not uygun:
            return "yerel", neden
        if not b.hazir_mi():
            return "yerel", "kullanılabilir ücretsiz bulut sağlayıcısı yok"
        return ("sor" if mod == "sor" else "bulut"), ""

    def yz_cevapla(self, soru, belge_ids=None, _sessiz=False):
        karar, neden = self._bulut_karari(soru, belge_ids)
        self._son_yz_rotasi = (karar, neden)
        yerel = super().yz_cevapla
        if karar == "sor":
            ad = self.bulut.sirali()[0]
            from .bulut_yz import SAGLAYICILAR
            return self._sor_onay(f"Bu genel soruyu ücretsiz bulut modeline ({SAGLAYICILAR[ad]['ad'].split(' (')[0]}) göndereyim "
                                  "mi? Kişisel ya da şirket bilgisi içermiyor. 'Hayır' dersen yerel modelle cevaplarım.",
                                  lambda: self._bulut_cevap(soru, belge_ids),
                                  hayir_fn=lambda: yerel(soru, belge_ids=belge_ids, _sessiz=True), eylem="bulut")
        if karar == "bulut":
            return self._bulut_cevap(soru, belge_ids)
        return yerel(soru, belge_ids=belge_ids, _sessiz=_sessiz)

    def _bulut_cevap(self, soru, belge_ids=None):
        from .bulut_yz import BulutKapali, GENEL_SISTEM
        sesli = getattr(self, "_kanal", "ses") == "ses"
        try:
            r = self.bulut.sor(soru, sistem=GENEL_SISTEM + (" Sesli cevap: en fazla 4 kısa cümle." if sesli else ""),
                               azami=260 if sesli else 700, gizlilik_onayli=False)
        except BulutKapali as e:
            log.info("Bulut kullanılamadı, yerel modele dönülüyor: %s", str(e)[:80])
            y = super().yz_cevapla(soru, belge_ids=belge_ids, _sessiz=True)
            try:
                y.motor = (getattr(y, "motor", "") or "Yerel YZ") + f" (bulut kullanılamadı: {str(e)[:60]})"
            except Exception:
                pass
            return y
        if not r["metin"]:
            return super().yz_cevapla(soru, belge_ids=belge_ids, _sessiz=True)
        self.sohbet_gecmisi = (getattr(self, "sohbet_gecmisi", []) + [("user", soru), ("assistant", r["metin"])])[-8:]
        return self._yanit3(r["metin"], "genel", motor=f"Bulut YZ · {r['saglayici_adi'].split(' (')[0]} · {r['model']} · {r['sure']} sn")

    def bulut_test_baslat(self, saglayicilar=None, yerel_dahil=True):
        """Karşılaştırmalı testi arka planda çalıştırır (anonim örnekler). Sonuç bulut_yz_durum.json'a yazılır."""
        if getattr(self, "_bulut_test_suruyor", False):
            return False
        self._bulut_test_suruyor = True

        def calis():
            try:
                from .bulut_yz import karsilastirmali_test
                yerel = None
                if yerel_dahil and self.beyin.kurulu_mu():
                    def yerel(soru):
                        return self.beyin.sor(soru, "", azami=300, zaman_asimi=120)  # test takılıp kalmasın
                karsilastirmali_test(self.bulut, yerel_sor=yerel, saglayicilar=saglayicilar)
            except Exception:
                log.exception("Karşılaştırmalı test")
            finally:
                self._bulut_test_suruyor = False
        threading.Thread(target=calis, daemon=True, name="bulut-test").start()
        return True

    def _n_yz_durumu(self, p):
        o = self.bulut.ozet()
        acik = [s for s in o["saglayicilar"] if s["kullanilabilir"]]
        if o["mod"] == "kapali" or not acik:
            m = "Bulut yapay zekâ kapalı; her şey yerel modelle çalışıyor."
        else:
            m = (f"Bulut modu: {'her seferinde soruyorum' if o['mod'] == 'sor' else 'genel sorularda otomatik'}. Kullanılabilir: " +
                 ", ".join(f"{s['baslik'].split(' (')[0]} (bugün {s['bugun']['istek'] or 0}/{s['gunluk_sinir']})" for s in acik) + ".")
        return self._yanit3(m, "genel")

    # ================================================================ ARYA 6: Görev Yönetmeni / Proje Beyni
    @property
    def gorev_yonetmeni(self):
        g = getattr(self, "_gorev_yonetmeni", None)
        if g is None:
            with _KUR_KILIDI:
                g = getattr(self, "_gorev_yonetmeni", None)
                if g is None:
                    from .gorev_yonetmeni import GorevYonetmeni
                    g = self._gorev_yonetmeni = GorevYonetmeni(self)
        return g

    @property
    def proje_beyni(self):
        b = getattr(self, "_proje_beyni", None)
        if b is None:
            from .proje_beyni import ProjeBeyni
            b = self._proje_beyni = ProjeBeyni(self)
        return b

    def _n_gorev_baslat(self, p):
        from .gorev_yonetmeni import SABLONLAR
        talimat = p.get("talimat") or p.get("_metin") or ""
        kid = self.gorev_yonetmeni.baslat(talimat, sablon=p.get("sablon"))
        if not kid:
            return self._yanit3("Bu işi hangi türden bir görev olarak yapacağımı anlayamadım.", "genel")
        k = self.gorev_yonetmeni.getir(kid)
        self.isler.baglam["gorev_karti"] = kid
        return self._yanit3(f"Tamam, “{SABLONLAR.get(k['sablon'], k['ad'])}” görev kartını açtım. Kaynakları bulup dosyaları "
                            "üreteceğim; kaynak dosyalarına dokunmuyorum. Bitince haber veririm, panelde Görev Yönetmeni'nden "
                            "izleyebilirsin.", "proje", motor="Görev Yönetmeni", ek={"gorev_karti": kid})

    def _n_ajan_baslat(self, p):
        """ARYA 6.1: daha önce özel olarak programlanmamış belge/veri işini plan çıkarıp araçlarla yürütür."""
        talimat = p.get("talimat") or p.get("_metin") or ""
        kid = self.gorev_yonetmeni.baslat(talimat, sablon="ajan", ek={"dosya_ipucu": p.get("dosyalar") or []})
        self.isler.baglam["gorev_karti"] = kid
        planlayici = "kural tabanlı planlayıcı"
        try:
            b = self.bulut
            if b.mod() != "kapali" and not self.modlar.yerel_mi() and b.sirali() and bool(self.ayar.get("ajan_bulut_plan", True)):
                from .bulut_yz import SAGLAYICILAR
                planlayici = SAGLAYICILAR[b.sirali()[0]]["ad"].split(" (")[0]
            elif self.beyin.kurulu_mu():
                planlayici = "yerel model"
        except Exception:
            pass
        return self._yanit3(f"Tamam, bu iş için plan çıkarıp adım adım yürütüyorum: önce dosyaları belirleyeceğim, iş planını {planlayici} "
                            "hazırlayacak (dosya içeriği gönderilmez), okuma ve hesapları bilgisayarda yapacağım. Kaynak dosyalara "
                            "dokunmuyorum. Bitince haber veririm; panelde Görev Yönetmeni'nden izleyebilirsin.", "proje",
                            motor="Görev Yönetmeni · ajan", ek={"gorev_karti": kid})

    def _n_gorsel_yorum(self, p):
        """ARYA 6.1: görselin İÇERİĞİNİ ücretsiz görsel modele yorumlatır. Her görsel için ayrı, açık izin istenir;
        izin olmadan hiçbir görsel dışarı gönderilmez. Görsel teknik bilgisi (piksel, DPI) için bulut gerekmez (Kontrol Kulesi)."""
        from pathlib import Path
        from .bulut_yz import SAGLAYICILAR
        from .ekran import HASSAS_AD, acik_belgeler
        uz = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
        hedef = None
        for a in acik_belgeler(self):
            yol = a.get("yol")
            if not yol:
                try:
                    yol = self._ada_gore_yol(a["ad"])
                except Exception:
                    yol = None
            if yol and Path(yol).suffix.lower() in uz:
                hedef = yol
                break
        if not hedef:
            d = self.isler.baglam.get("dosya")
            if d and Path(d).suffix.lower() in uz:
                hedef = d
        if not hedef:
            return self._yanit3("Hangi görseli kastettiğini bulamadım. Görseli aç ya da dosya adını söyle (PNG, JPG ya da WEBP).", "genel")
        if HASSAS_AD.search(hedef):
            return self._yanit3("Bu dosya adı şifre ya da anahtar içeriyor gibi görünüyor; dışarı göndermiyorum.", "genel")
        b = self.bulut
        if b.mod() == "kapali" or self.modlar.yerel_mi():
            return self._yanit3("Görselin içeriğini yorumlamak için ücretsiz bulut modeli gerekiyor; bulut kapalı ya da çevrimdışı moddayım. "
                                "Görselin teknik bilgisini (piksel, DPI, baskı ölçüsü) internetsiz söyleyebilirim: 'bu görsel baskıya uygun mu' de.", "genel")
        adaylar = [a for a in b.sirali() if a in b.GORSEL_DESTEK and b.gorsel_model(a)]
        if not adaylar:
            return self._yanit3("Görsel anlayabilen ücretsiz bir model şu an ayarlı değil; o yüzden görselin içeriğini yorumlayamıyorum.", "genel")
        boyut = Path(hedef).stat().st_size
        if boyut > 7 * 2 ** 20:
            return self._yanit3(f"{Path(hedef).name} {boyut / 2 ** 20:.0f} MB; buluta göndermek için çok büyük (en fazla 7 MB). "
                                "Küçültülmüş bir kopyasını açarsan inceleyebilirim.", "genel")
        ad = adaylar[0]
        saglayici = SAGLAYICILAR[ad]["ad"].split(" (")[0]

        def gonder():
            from .bulut_yz import BulutKapali
            soru = ("Bu görseli Türkçe, kısa maddelerle anlat: ne görünüyor, hangi yazılar okunuyor, renkler ve yerleşim nasıl, "
                    "kenarlarda kesilen ya da okunması zor bir öğe var mı. Görmediğin şeyi uydurma; emin olmadığın yeri belirt.")
            try:
                r = b.gorsel_sor(soru, Path(hedef).read_bytes(), mime=uz[Path(hedef).suffix.lower()], saglayici=ad, azami=500, izinli=True)
            except BulutKapali as e:
                return self._yanit3(f"Görsel incelenemedi: {str(e)[:120]}", "genel")
            return self._yanit3(r["metin"], "genel", motor=f"Görsel analiz · {saglayici} · {r['model']} · {r['sure']} sn (kullanıcı izniyle)")
        return self._sor_onay(f"“{Path(hedef).name}” görselinin içeriğini incelemek için {saglayici}'ye göndereyim mi? Görsel bilgisayardan "
                              f"çıkar; ücretsiz katmanda sağlayıcı gönderilenleri hizmetini geliştirmek için kullanabilir. Şirket içi ya da "
                              "kişisel bir görselse 'hayır' de.", gonder, hayir_metin="Tamam, görseli göndermedim.", eylem="bulut")

    def _n_gorev_kart(self, p):
        gy = self.gorev_yonetmeni
        e = p.get("eylem") or "durum"
        if e == "durdur":
            kid = gy.durdur()
            return self._yanit3("Çalışan bir görev kartı yok." if not kid else
                                "Durduruyorum; tamamlanan adımlar kayıtlı kalır. 'Göreve devam et' dersen kaldığı yerden sürer.",
                                "proje", motor="Görev Yönetmeni")
        if e == "devam":
            kid = gy.devam()
            if not kid:
                return self._yanit3("Devam ettirilecek, durdurulmuş bir görev kartı yok.", "proje", motor="Görev Yönetmeni")
            return self._yanit3(f"Devam ediyorum: {gy.getir(kid)['ad']}.", "proje", motor="Görev Yönetmeni")
        if e == "iptal":
            kid = gy._son_aktif() or gy._son(("durduruldu", "bilgi_bekliyor", "hata"))
            if not kid:
                return self._yanit3("İptal edilecek görev kartı yok.", "proje")
            ad = gy.getir(kid)["ad"]

            def iptal():
                gy.iptal(kid)
                return f"{ad} iptal edildi. Üretilmiş dosyalar silinmedi."
            return self._sor_onay(f"“{ad}” iptal edilsin mi? Yarım iş kaldığı yerde bırakılır.", iptal, eylem="iptal")
        kartlar = gy.liste(sinir=6)
        if not kartlar:
            return self._yanit3("Görev Yönetmeni'nde kayıtlı iş yok. Örneğin 'Fuar 2027 hazırlıklarımızı incele ve "
                                "eksikleri belirle' diyebilirsin.", "proje", motor="Görev Yönetmeni")
        aktif = [k for k in kartlar if k["durum"] in ("calisiyor", "sirada", "durduruldu", "bilgi_bekliyor", "hata")]
        secilen = aktif[0] if aktif else kartlar[0]
        m = gy.ozet_metin(secilen)
        if len(aktif) > 1:
            m += f" Ayrıca {len(aktif) - 1} iş daha bekliyor."
        return self._yanit3(m, "proje", motor="Görev Yönetmeni", ek={"gorev_karti": secilen["id"]})

    def _n_proje_nerede(self, p):
        """ARYA 6: önce Proje Beyni son geliştirme raporunu OKUR; bulamazsa ARYA 3 davranışı."""
        metin = p.get("sorgu") or p.get("_metin") or ""
        try:
            cevap, h = self.proje_beyni.son_durum(metin)
        except Exception:
            log.exception("Proje Beyni")
            cevap, h = None, None
        if cevap and h and ((h.get("gelistirme") or {}).get("rapor") or h.get("acik_gorevler") or h.get("kararlar")):
            return self._yanit3(cevap, "proje", motor="Proje Beyni", ek={"proje": h["ad"]})
        return super()._n_proje_nerede(p)

    def gelistirme_talimati(self, soru):
        """Mevcut talimat motoru + Proje Beyni'nin son rapordan okuduğu bekleyen/korunacak maddeler."""
        talimat, g = super().gelistirme_talimati(soru)
        if not g:
            return talimat, g
        try:
            r = self.proje_beyni.gelistirme_raporu(dict(g))
        except Exception:
            return talimat, g
        ek = []
        if r.get("bekleyen"):
            ek += ["", "Son raporda hâlâ açık görünen konular (raporun kendi satırları):"] + [f"- {x}" for x in r["bekleyen"][:8]]
        korunan = r.get("kapanan") or r.get("degisen")
        if korunan:
            ek += ["", "Bozulmaması gereken, son raporda tamamlandı/değişti diye geçenler:"] + [f"- {x}" for x in korunan[:8]]
        if ek:
            parca = talimat.split("\nİstenenler:")
            talimat = parca[0].rstrip() + "\n" + "\n".join(ek) + ("\n\nİstenenler:" + parca[1] if len(parca) > 1 else "")
        return talimat, g

    # ================================================================ ARYA 6: Ekran Arkadaşım
    def _ekran_hedef(self, uzantilar):
        """Önce öndeki pencere, sonra diğer açık belgeler, sonra son incelenen dosya. Döner (yol, bilgi) ya da (None, açık_listesi)."""
        from .ekran import acik_belgeler
        try:
            acik = acik_belgeler(self)
        except Exception:
            acik = []
        for a in acik:
            if not a.get("yol") and hasattr(self, "_ada_gore_yol"):
                try:
                    a["yol"] = self._ada_gore_yol(a["ad"])  # ARYA 4'ün dizin + yaygın klasör araması
                except Exception:
                    pass
            if a.get("yol") and Path(a["yol"]).suffix.lower() in uzantilar:
                return a["yol"], a
        d = self.isler.baglam.get("dosya")
        if d and Path(d).suffix.lower() in uzantilar and Path(d).exists():
            return d, {"ad": Path(d).name, "nereden": "son incelenen dosya"}
        return None, acik

    def _ekran_yok(self, acik, tur):
        if acik:
            yolsuz = [a for a in acik if not a.get("yol")]
            if yolsuz:
                return self._yanit3(f"Açık pencerede “{yolsuz[0]['ad']}” görüyorum ama diskteki yerini bulamadım. Dosyayı Evrak "
                                    "Masası'na sürüklersen incelerim.", "dosya", motor="Ekran Arkadaşım")
            return self._yanit3(f"Açık belgeler arasında {tur} bulamadım. Açık olanlar: " +
                                ", ".join(f"{a['ad']} ({a['uygulama']})" for a in acik[:5]) + ".", "dosya", motor="Ekran Arkadaşım")
        return self._yanit3(f"Ekranda açık bir {tur} göremedim. Dosyayı açıp tekrar söyler misin? (Ekranı sürekli izlemiyorum; "
                            "yalnız sen isteyince açık pencerelerin adlarına bakıyorum.)", "dosya", motor="Ekran Arkadaşım")

    @staticmethod
    def _cikti_metni(ciktilar):
        tamam = [c for c in ciktilar if c.get("dogrulandi")]
        if not tamam:
            return " Rapor dosyası üretilemedi."
        return (f" Raporu {', '.join(c['tur'].upper() for c in tamam)} olarak kaydettim: "
                f"{str(Path(tamam[0]['yol']).parent)}")

    def _n_ekran_arkadasi(self, p):
        from . import ekran
        e = p.get("eylem") or "bak"
        if e == "bak":
            try:
                acik = ekran.acik_belgeler(self)
            except Exception:
                acik = []
            if not acik:
                return self._yanit3("Açık bir Office, PDF ya da görsel penceresi görmüyorum. (Ekran görüntüsü almıyorum; yalnız "
                                    "pencere adlarına baktım.)", "dosya", motor="Ekran Arkadaşım")
            self.isler.baglam["acik_belgeler"] = [a.get("yol") for a in acik]
            ilk = acik[0]
            m = (f"Önde {ilk['ad']} ({ilk['uygulama']}) açık" + (", kaydedilmemiş değişiklik var gibi" if ilk.get("kaydedilmemis") else "")
                 + ("" if ilk.get("yol") else ", ama diskteki yerini bulamadım") + ".")
            if len(acik) > 1:
                m += " Diğer açıklar: " + ", ".join(a["ad"] for a in acik[1:5]) + "."
            uz = Path(ilk.get("yol") or ilk["ad"]).suffix.lower()
            m += {".xlsx": " İstersen 'şu tablodaki eksikleri kontrol et' de.", ".xlsm": " İstersen 'şu tablodaki eksikleri kontrol et' de.",
                  ".csv": " İstersen 'şu tablodaki eksikleri kontrol et' de.", ".pptx": " İstersen 'sunumdaki veriler tutarlı mı' de.",
                  ".docx": " İstersen 'bu belgeyi özetle' ya da 'kararları çıkar' de.", ".pdf": " İstersen 'bu belgeyi özetle' de."}.get(uz, "")
            return self._yanit3(m, "dosya", motor="Ekran Arkadaşım", ek={"acik_belgeler": acik})
        if e == "excel":
            yol, bilgi = self._ekran_hedef({".xlsx", ".xlsm", ".csv"})
            if not yol:
                return self._ekran_yok(bilgi, "Excel tablosu")
            r, ciktilar = ekran.excel_raporu(yol)
            self.isler.baglam["dosya"] = str(yol)
            krit = [b for b in r["bulgular"] if b["seviye"] in ("kritik", "uyari")]
            m = r["ozet"]
            if krit:
                m += " Öne çıkanlar: " + "; ".join(f"{b['baslik']} ({b['aciklama'][:90]})" for b in krit[:3]) + "."
            m += (" Not: pencerede kaydedilmemiş değişiklik var; diskteki son KAYDEDİLMİŞ hâli inceledim." if (bilgi or {}).get("kaydedilmemis")
                  else " Diskteki son KAYDEDİLMİŞ hâli inceledim.")
            return self._yanit3(m + self._cikti_metni(ciktilar), "dosya", motor="Ekran Arkadaşım",
                                ek={"yol": str(yol), "ciktilar": ciktilar})
        if e in ("ozet", "kararlar"):
            yol, bilgi = self._ekran_hedef({".docx", ".pdf", ".pptx", ".md", ".txt"})
            if not yol:
                return self._ekran_yok(bilgi, "belge")
            r, ciktilar = ekran.belge_raporu(yol, kip="ozet" if e == "ozet" else "karar")
            self.isler.baglam["dosya"] = str(yol)
            if e == "ozet":
                oz = r.get("ozet")
                if isinstance(oz, str):
                    return self._yanit3(oz, "dosya", motor="Ekran Arkadaşım")
                ilk = [re.sub(r"\s*\([^)]*\)$", "", x) for x in oz["ozet"][:2]]
                m = f"{Path(yol).name} özeti (belgenin kendi cümleleri): " + " ".join(ilk)
            else:
                k = r.get("kararlar") or []
                m = (f"{Path(yol).name}: {len(k)} karar/görev cümlesi buldum" + (": " + "; ".join(x["cumle"][:90] for x in k[:3]) if k else "")
                     + ".")
            return self._yanit3(m + self._cikti_metni(ciktilar), "dosya", motor="Ekran Arkadaşım",
                                ek={"yol": str(yol), "ciktilar": ciktilar})
        if e in ("sunum_tutarlilik", "sunum_notlari"):
            yol, bilgi = self._ekran_hedef({".pptx"})
            if not yol:
                return self._ekran_yok(bilgi, "PowerPoint sunumu")
            r, ciktilar = ekran.sunum_raporu(yol, kip="notlar" if e == "sunum_notlari" else "tutarlilik")
            if e == "sunum_notlari":
                m = f"{Path(yol).name}: {len(r)} slayt için anlatım notu hazırladım (yalnız slaytlardaki bilgiden)."
            else:
                c = r["celiskiler"]
                m = (f"{Path(yol).name}: aynı etikete farklı değer verilen {len(c)} yer buldum: " +
                     "; ".join(f"{x['etiket']} ({x['kaynak']})" for x in c[:3]) + "." if c else
                     f"{Path(yol).name}: 'etiket: sayı' biçimindeki {r['sayili_etiket']} ifadede çelişki bulmadım. Grafik içindeki "
                     "sayıları okuyamıyorum.")
            return self._yanit3(m + self._cikti_metni(ciktilar), "dosya", motor="Ekran Arkadaşım",
                                ek={"yol": str(yol), "ciktilar": ciktilar})
        if e == "karsilastir":
            yol, bilgi = self._ekran_hedef({".docx", ".pdf", ".pptx", ".md", ".txt"})
            if not yol:
                return self._n_panel({"sayfa": "karsilastir"}) if hasattr(self, "_n_panel") else self._ekran_yok(bilgi, "belge")
            eski = onceki_surum(yol)
            if not eski:
                return self._yanit3(f"{Path(yol).name} için aynı klasörde önceki bir sürüm bulamadım. Panelde Karşılaştır "
                                    "sayfasından iki dosyayı seçebilirsin.", "dosya", motor="Ekran Arkadaşım")
            f, ciktilar = ekran.karsilastirma_raporu(eski, yol)
            m = (f"{Path(eski).name} ile {Path(yol).name} karşılaştırıldı: {len(f['eklenen'])} paragraf eklenmiş, "
                 f"{len(f['cikan'])} çıkarılmış, {len(f['degisen'])} değişmiş")
            m += (f"; {len(f['sayi_degisimi'])} paragrafta sayı değişmiş, onları kontrol et." if f["sayi_degisimi"] else ".")
            return self._yanit3(m + self._cikti_metni(ciktilar), "dosya", motor="Ekran Arkadaşım",
                                ek={"yol": str(yol), "ciktilar": ciktilar})
        return self._yanit3("Bunu henüz yapamıyorum.", "genel")

    # ================================================================ ARYA 6: Yayın Kontrol Kulesi
    def _n_kule(self, p):
        from .kule import DENETLENEBILIR, Kule
        metin = p.get("sorgu") or p.get("_metin") or ""
        S = sade(metin)
        tekil = re.search(r"\b(bu|su|acik|ekrandaki)\s+(gorsel|resim|fotograf|video|afis|panel|pdf|dosya|belge|sunum|katalog)", S)
        if not tekil:
            h = self.proje_beyni.bul(metin)
            if h and h.get("guven") == "kesin":
                sablon = "fuar_kontrol" if re.search(r"fuar|panel|stand|expo", S) else "belge_kontrol"
                return self._n_gorev_baslat({"talimat": metin, "sablon": sablon})
        yol, bilgi = self._ekran_hedef(DENETLENEBILIR)
        if not yol:
            return self._ekran_yok(bilgi, "denetlenebilir dosya (görsel, video, PDF, Office)")
        k = Kule(self)
        r = k.denetle(yol)
        ilk = next((x for x in r["bulgular"] if x["seviye"] in ("kritik", "uyari", "eksik")), None)
        m = f"{r['ad']}: {r['durum']}."
        if ilk:
            m += f" {ilk['baslik']}: {ilk['aciklama'][:160]}"
        from .ekran import rapor_uret
        bloklar = [{"t": "h1", "metin": "Sonuç"}, {"t": "p", "metin": m},
                   {"t": "tablo", "basliklar": ["Seviye", "Bulgu", "Açıklama"], "satirlar": [[x["seviye"], x["baslik"], x["aciklama"]]
                                                                                           for x in r["bulgular"]],
                    "bos": "Bulgu yok."},
                   {"t": "kaynaklar", "ogeler": [{"ad": r["ad"], "yol": str(yol), "aciklama": "denetlenen dosya (değiştirilmedi)"}]}]
        try:
            ciktilar = rapor_uret(f"Yayın kontrolü: {Path(yol).stem}", r["durum"], bloklar, excel=Kule.excel_sayfalari([r]))
        except Exception:
            ciktilar = []
        return self._yanit3(m + self._cikti_metni(ciktilar), "dosya", motor="Yayın Kontrol Kulesi",
                            ek={"yol": str(yol), "kule": r, "ciktilar": ciktilar})


_KUR_KILIDI = threading.Lock()
_SURUM_SOKU = re.compile(r"(?i)[\s_.-]*(v|rev|r|sürüm|surum|versiyon|final|son|onay\w*|yeni|eski|kopya|copy|taslak|draft)"
                         r"[\s_.-]*\d*|[\s_.-]*\(\d+\)|[\s_.-]*\d{1,3}$")


def onceki_surum(yol):
    """Aynı klasörde aynı adlı ailenin (sürüm ekleri atılmış) daha eski en yakın dosyası."""
    yol = Path(yol)
    try:
        kok = sade(_SURUM_SOKU.sub("", yol.stem))
        adaylar = [p for p in yol.parent.iterdir() if p.is_file() and p != yol and p.suffix.lower() == yol.suffix.lower()
                   and sade(_SURUM_SOKU.sub("", p.stem)) == kok and p.stat().st_mtime <= yol.stat().st_mtime]
    except OSError:
        return None
    return str(max(adaylar, key=lambda p: p.stat().st_mtime)) if adaylar else None
