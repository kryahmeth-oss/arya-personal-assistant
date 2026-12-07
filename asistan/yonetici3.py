"""ARYA 3: yazışma (sohbet), yerel yapay zekâ, Proje Radarı, Zaman Makinesi, Geliştirme Defteri, toplantı
hazırlığı, Ajanda (salt okunur), Evrak Masası, Teknik Yayın Denetçisi, Fikir Kasası ve kişisel yaşam kayıtları.

Ortak komut motoru: sesli (mikrofon → Whisper) ve yazılı (panel, hızlı pencere) girişler aynı
`metni_isle()` yolundan geçer; güvenlik, onay ve hafıza kuralları ikisinde de aynıdır."""

import datetime as dt
import json
import logging
import re
import threading
import time
from pathlib import Path

from .turkce import sade
from .veri import simdi
from .zaman import AYLAR, GUNLER

log = logging.getLogger("arya.yonetici3")
CEVAP_MODLARI = {"sesli_yazili": "sesli ve yazılı", "yazili": "yalnızca yazılı", "sesli": "yalnızca sesli"}


def _tarih(t):
    t = dt.datetime.fromtimestamp(t) if isinstance(t, (int, float)) else t
    return f"{t.day} {AYLAR[t.month - 1]} {t.year}" if t.year != dt.date.today().year else f"{t.day} {AYLAR[t.month - 1]}"


def _bas_buyuk(m):
    return m[:1].upper() + m[1:] if m else m


def _gun_metni(g):
    bugun = dt.date.today()
    if g == bugun:
        return "bugün"
    if g == bugun - dt.timedelta(days=1):
        return "dün"
    return f"{g.day} {AYLAR[g.month - 1]} {GUNLER[g.weekday()]}"



def yaziya_uyarla(metin):
    """Seslendirme için yazılmış saatleri yazıda okunur yapar: "Saat 20 15." → "Saat 20:15."."""
    def _bicim(m):
        ek = m.group(4)
        return f"{m.group(1)} {m.group(2)}:{m.group(3)}" + (("'" + ek) if ek else "")
    return re.sub(r"\b([Ss]aat) (\d{1,2})[ .](\d{2})(?!\d)'?([a-zçğıöşü]*)", _bicim, metin or "")

class Yonetici3Mixin:
    # ================================================================ kurulum
    def _yonetici3_kur(self):
        from .beyin import Beyin
        from .denetci import Denetci
        from .evrak import Evrak
        self.beyin = Beyin(self.ayar)
        self.evrak = Evrak(self.v)
        self.denetci = Denetci(self.v, getattr(self, "kutuphane", None), getattr(self, "kilitler", None))
        self.baglam_belgeleri = []
        self.son_fikir_id = None
        self.sohbet_gecmisi = []

    # ================================================================ sohbet (yazışma)
    def sohbet_kaydet(self, rol, metin, kanal, motor=None, durum=None, ek=None):
        """Yazışma geçmişi: hassas değerler maskelenir, finansal giriş bilgisi hiç yazılmaz."""
        from .guvenlik import finansal_kimlik_mi, maskele
        metin = metin or ""
        if finansal_kimlik_mi(metin):
            metin = "[finansal giriş bilgisi içerdiği için kaydedilmedi]"
        else:
            metin = maskele(metin)[0]
        return self.v.ekle("sohbet", zaman=simdi(), rol=rol, metin=metin[:6000], kanal=kanal, motor=motor,
                           durum=durum, ek=json.dumps(ek, ensure_ascii=False) if ek else None)

    def sohbet_gecmis(self, sinir=80, once=None):
        if once:
            r = self.v.sorgu("SELECT * FROM sohbet WHERE id<? ORDER BY id DESC LIMIT ?", (once, sinir))
        else:
            r = self.v.sorgu("SELECT * FROM sohbet ORDER BY id DESC LIMIT ?", (sinir,))
        sonuc = []
        for x in reversed(r):
            x = dict(x)
            x["ek"] = json.loads(x["ek"]) if x.get("ek") else None
            sonuc.append(x)
        return sonuc

    def sohbet_temizle(self):
        n = self.v.sorgu("SELECT COUNT(*) n FROM sohbet")[0]["n"]
        self.v.calistir("DELETE FROM sohbet")
        self.v.olay("sohbet", f"Sohbet geçmişi temizlendi ({n} mesaj)", kaynak="kullanici")
        return n

    def yazili_isle(self, metin, kanal="sohbet"):
        """Panel sohbeti ve hızlı pencere için: komutu işler, cevabı kartlarıyla döndürür ve geçmişe yazar."""
        metin = (metin or "").strip()
        if not metin:
            return {"cevap": "", "motor": None}
        self.sohbet_kaydet("kullanici", metin, kanal)
        bas = time.time()
        t = getattr(self, "tanilama", None)
        if t is not None:
            t.yeni("yazı")
            t.tanima(metin)
        onceki_arama = self.isler.baglam.get("arama")  # ARYA 5: arama sonuçları silinmez ("öbürünü aç" için)
        y = self.metni_isle(metin, kanal=kanal)
        if y is None:
            y = self._n_bilinmiyor({"_metin": metin, "soru": "?" in metin or len(metin.split()) >= 3})
        cevap = yaziya_uyarla((y.metin or y.icerik or "").strip() if y else "")
        motor = getattr(y, "motor", None) or "Komut motoru"
        ek = dict(getattr(y, "ek", None) or {})
        if self.isler.baglam.get("arama") and self.isler.baglam.get("arama") is not onceki_arama:
            ek["dosyalar"] = [{"ad": r["ad"], "yol": r["yol"], "klasor": r.get("klasor"), "mtime": r.get("mtime")}
                              for r in self.isler.baglam["arama"][:5]]
        b = self.bekleyen
        if b and b.get("kanal") == kanal and b.get("tur") == "onay":
            ek["onay"] = {"eylem": b.get("eylem"), "hedef": b.get("hedef"), "kimlik": b.get("kimlik"),
                          "ornek": {"sil": "evet, sil", "arsivle": "evet, arşivle", "tamamla": "evet, tamamlandı"}
                          .get(b.get("eylem"), "evet")}
        if y and y.cikis:
            cevap = cevap or "Kapatmak için küredeki menüyü kullanabilirsin; yazışmadan ARYA'yı kapatmıyorum."
        durum = "onay bekliyor" if ek.get("onay") else ("takip" if y and y.takip else None)
        self.sohbet_kaydet("arya", cevap, kanal, motor=motor, durum=durum, ek=ek or None)
        if t is not None:
            t.sonuc(cevap)
        return {"cevap": cevap, "motor": motor, "ek": ek, "sure": round(time.time() - bas, 1),
                "kategori": getattr(y, "kategori", None), "takip": bool(y and y.takip)}

    def _n_cevap_modu(self, p):
        from .yollar import ayarlari_kaydet
        mod = p["mod"]
        self.ayar["cevap_modu"] = mod
        ayarlari_kaydet(self.ayar)
        ek = " Hatırlatmalarda yalnızca kısa bir uyarı sesi olur." if mod == "yazili" else ""
        return self._yanit3(f"Tamam, artık {CEVAP_MODLARI[mod]} cevap veriyorum.{ek}", "genel")

    def _yanit3(self, metin, kategori=None, motor=None, ek=None):
        from .yonetici import Yanit
        y = Yanit(metin, kategori=kategori)
        y.motor, y.ek = motor, ek
        return y

    # ================================================================ yerel yapay zekâ
    def _n_yz_sor(self, p):
        soru = (p.get("soru") or p.get("_metin") or "").strip()
        from .niyet4 import soru_turu
        tur = p.get("soru_turu") or soru_turu(soru)
        if tur == "teknik" and hasattr(self, "_n_teknik_soru"):
            return self._n_teknik_soru({"soru": soru, "_metin": soru})  # teknik değer: yalnız doğrulanmış kaynak
        self._soru_turu = tur
        return self.yz_sesli_ya_da_hemen(soru)

    def yz_sesli_ya_da_hemen(self, soru):
        """Sesli istekte yerel model ARKA PLANDA çalışır: ana döngü serbest kalır, mikrofon dinlemeye ve
        hatırlatmalar zamanında çalmaya devam eder; cevap hazır olunca söylenir. Yazılı kanallar zaten ayrı
        iş parçacığında çalıştığı için cevabı doğrudan bekler."""
        geri = getattr(self, "arka_plan_cevap", None)
        if getattr(self, "_kanal", "ses") != "ses" or not callable(geri) or not self.beyin.kurulu_mu():
            return self.yz_cevapla(soru)
        if getattr(self, "_yz_mesgul", False):
            return self._yanit3("Hâlâ bir önceki soruyu düşünüyorum; bitince söyleyeceğim.", "genel")
        self._yz_mesgul = True
        gecmis_kanal = self._kanal

        def calis():
            try:
                self._kanal = gecmis_kanal
                y = self.yz_cevapla(soru, _sessiz=True)
                geri(y.metin or "", getattr(y, "kategori", None) or "kisisel", getattr(y, "motor", None))
            except Exception:
                log.exception("Arka plan yapay zekâ cevabı")
                geri("Bunu düşünürken bir sorun çıktı.", "genel", "Yerel YZ (hata)")
            finally:
                self._yz_mesgul = False
        threading.Thread(target=calis, daemon=True, name="yz-arka-plan").start()
        return self._yanit3("Bir düşüneyim.", "genel")

    def yz_cevapla(self, soru, belge_ids=None, _sessiz=False):
        from .beyin import baglam_hazirla
        if not self.beyin.kurulu_mu() and re.search(r"planla|oncelik|hangi is", sade(soru)):
            return self._yanit3(self.isler.oncelikler(adet=5) + " (Yerel yapay zekâ kurulu olmadığı için öncelik "
                                "puanına göre sıraladım.)", "gorev", motor="Komut motoru")
        if not self.beyin.kurulu_mu():
            return self._yanit3("Bu tür değerlendirme ve fikir soruları için yerel yapay zekâ gerekiyor; henüz kurulu "
                                "değil. Kurulum tamamlanınca bu soruyu internete göndermeden cevaplayabileceğim.",
                                "genel", motor="Komut motoru")
        if belge_ids:
            self.baglam_belgeleri = [(self.evrak.getir(i)["ad"], self.evrak.tam_metin(i, 4000)) for i in belge_ids]
        elif re.search(r"\b(bu|şu|su) (katalog|belge|dosya|föy|foy|tds|doküman|dokuman)", soru, re.I) and \
                self.isler.baglam.get("dosya"):
            self.baglam_belgeleri = [self._dosya_metni(self.isler.baglam["dosya"])]
        else:
            self.baglam_belgeleri = []
        if not _sessiz and getattr(self, "_kanal", "ses") == "ses" and callable(getattr(self, "konus", None)):
            try:
                self.konus("Bir düşüneyim.", "genel")
            except Exception:
                pass
        baglam = baglam_hazirla(self, soru)
        sesli = getattr(self, "_kanal", "ses") == "ses"
        from .niyet4 import soru_turu
        tur = getattr(self, "_soru_turu", None) or soru_turu(soru)
        self._soru_turu = None
        kural = {"yaratici": "\n(Bu bir YARATICI istek: özgün, somut öneriler üret; 'kayıtlarımda bulamadım' DEME. "
                             "Teknik değer (ölçü, sıcaklık, yoğunluk vb.) uydurma; gerekiyorsa yalnız bağlamdakini kullan. "
                             "Önerilerin senin önerin olduğunu belli et.)",
                 "bilgi": "\n(Bu bir BİLGİ sorusu: yalnız BAĞLAM'daki kayıtlara dayan ve kaynağını söyle; bağlamda yoksa "
                          "'kayıtlarımda bulamadım' de.)"}.get(tur, "")
        cevap, sure = self.beyin.sor(soru + kural + ("\n(Sesli cevap: en fazla 4 kısa cümle.)" if sesli else ""), baglam,
                                     gecmis=self.sohbet_gecmisi[-4:], azami=220 if sesli else None)
        self.baglam_belgeleri = []
        if not cevap:
            return self._yanit3(f"Yerel yapay zekâ şu an cevap veremedi: {sure}", "genel", motor="Yerel YZ (hata)")
        self.sohbet_gecmisi += [("user", soru), ("assistant", cevap)]
        self.sohbet_gecmisi = self.sohbet_gecmisi[-8:]
        motor = f"Yerel YZ · {self.beyin.model_adi()} · {sure} sn"
        return self._yanit3(cevap, "kisisel", motor=motor)

    def _dosya_metni(self, yol):
        from .icerik import cikar
        try:
            return Path(yol).name, "\n".join(m for _, m in cikar(yol))[:4000]
        except Exception:
            return Path(yol).name, ""

    # ================================================================ Proje Radarı
    def radar_veri(self):
        v = self.v
        bugun = dt.date.today()
        projeler = []
        for p in v.sorgu("SELECT * FROM projeler WHERE silindi=0"):
            p = dict(p)
            pid = p["id"]
            son_olay = v.sorgu("SELECT MAX(zaman) z FROM olaylar WHERE proje_id=?", (pid,))[0]["z"]
            bag = v.sorgu("SELECT yol, son_degisim, onay, guven FROM proje_baglantilari WHERE proje_id=? AND onay>=0 "
                          "ORDER BY son_degisim DESC", (pid,))
            dosya_son = max([b["son_degisim"] or 0 for b in bag] or [0])
            acik = v.sorgu("SELECT COUNT(*) n, MIN(son_tarih) yakin FROM gorevler WHERE silindi=0 AND proje_id=? "
                           "AND durum!='tamamlandi'", (pid,))[0]
            karar_bekleyen = v.sorgu("SELECT COUNT(*) n FROM gorevler WHERE silindi=0 AND proje_id=? AND "
                                     "durum!='tamamlandi' AND (bekleyen IS NOT NULL AND bekleyen!='')", (pid,))[0]["n"]
            adaylar = [x for x in (p.get("son_calisma"), son_olay,
                                   dt.datetime.fromtimestamp(dosya_son).strftime("%Y-%m-%d %H:%M:%S") if dosya_son else None) if x]
            son = max(adaylar) if adaylar else None
            gun = (bugun - dt.date.fromisoformat(son[:10])).days if son else None
            sonraki = v.sorgu("SELECT baslik FROM gorevler WHERE silindi=0 AND proje_id=? AND durum!='tamamlandi' "
                              "ORDER BY oncelik, COALESCE(son_tarih,'9999') LIMIT 1", (pid,))
            projeler.append({"id": pid, "ad": p["ad"], "durum": p.get("durum"), "alan": p.get("alan"),
                             "son": son, "gun": gun, "kaynak": "dosya" if son and dosya_son and son.startswith(
                                 dt.datetime.fromtimestamp(dosya_son).strftime("%Y-%m-%d")) else "kayıt",
                             "acik_gorev": acik["n"], "yakin_teslim": acik["yakin"], "karar_bekleyen": karar_bekleyen,
                             "sonraki": sonraki[0]["baslik"] if sonraki else None,
                             "klasorler": [{"yol": b["yol"], "onay": b["onay"], "guven": b["guven"]} for b in bag[:4]]})
        aktif = [p for p in projeler if p["durum"] not in ("tamamlandi", "arsiv") and p["gun"] is not None and p["gun"] <= 14]
        bekleyen = [p for p in projeler if p["durum"] not in ("tamamlandi", "arsiv") and p["gun"] is not None and p["gun"] > 30]
        kayitsiz = [p for p in projeler if p["durum"] not in ("tamamlandi", "arsiv") and p["gun"] is None]
        son = sorted([p for p in projeler if p["son"]], key=lambda p: p["son"], reverse=True)[:8]
        teslim = v.sorgu("SELECT g.id, g.baslik, g.son_tarih, p.ad proje FROM gorevler g LEFT JOIN projeler p ON "
                         "p.id=g.proje_id WHERE g.silindi=0 AND g.durum!='tamamlandi' AND g.son_tarih IS NOT NULL AND "
                         "g.son_tarih <= ? ORDER BY g.son_tarih LIMIT 12",
                         ((bugun + dt.timedelta(days=14)).isoformat(),))
        karar = [p for p in projeler if p["karar_bekleyen"]]
        return {"aktif": sorted(aktif, key=lambda p: p["gun"]), "bekleyen": sorted(bekleyen, key=lambda p: -(p["gun"] or 9999)),
                "son": son, "teslimler": teslim, "karar_bekleyen": karar, "kayitsiz": kayitsiz,
                "acik_gorev": v.sorgu("SELECT COUNT(*) n FROM gorevler WHERE silindi=0 AND durum!='tamamlandi'")[0]["n"],
                "oneriler": v.sorgu("SELECT pb.id, pb.yol, pb.guven, p.ad proje FROM proje_baglantilari pb JOIN projeler p "
                                    "ON p.id=pb.proje_id WHERE pb.onay=0 ORDER BY pb.guven DESC LIMIT 30")}

    def _n_radar(self, p):
        r = self.radar_veri()
        tur = p.get("kapsam") or "aktif"
        if tur == "bekleyen":
            liste = r["bekleyen"]
            if not liste:
                ek = (f" {len(r['kayitsiz'])} projede ise henüz hiç kayıt ya da ilişkili klasör yok; onları bekleyen "
                      "saymıyorum.") if r["kayitsiz"] else ""
                return self._yanit3("30 günden uzun süredir hareketsiz bir proje görünmüyor." + ek, "proje",
                                    ek={"radar": "bekleyen"})
            satirlar = [f"{x['ad']} ({x['gun']} gündür hareket yok)" for x in liste[:6]]
            return self._yanit3(f"Uzun süredir bekleyen {len(liste)} proje var. İlk {len(satirlar)}: "
                                + "; ".join(satirlar) + ". Bu süreler ARYA kayıtları ve dosya değişikliklerine dayanıyor; "
                                "projenin bittiği ya da bırakıldığı anlamına gelmez.", "proje",
                                ek={"radar": "bekleyen"})
        liste = r["son"] if tur == "son" else r["aktif"]
        if not liste:
            return self._yanit3("Son iki haftada hareket gören bir proje kaydı yok.", "proje")
        return self._yanit3(("Son çalıştığın projeler: " if tur == "son" else "Aktif projeler: ")
                            + "; ".join(f"{x['ad']} (son {_tarih(dt.datetime.fromisoformat(x['son'][:19]))})"
                                        for x in liste[:6]) + ".", "proje", ek={"radar": tur})

    def _n_proje_nerede(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        proje, esitler = self.isler.proje_eslestir(metin, esik=3)
        if not proje:
            g = self._gelistirme_bul(metin)
            if g:
                return self._n_gelistirme({"sorgu": metin})
            return self._yanit3(self.isler.nerede_kalmistik(), "proje")
        ozet = self.isler.proje_ozeti(proje["id"], kisa=False)
        bag = self.v.sorgu("SELECT yol, son_degisim FROM proje_baglantilari WHERE proje_id=? ORDER BY son_degisim DESC "
                           "LIMIT 2", (proje["id"],))
        if bag and bag[0]["son_degisim"]:
            ozet += (f" İlgili klasörde son dosya değişikliği {_tarih(bag[0]['son_degisim'])} "
                     f"({Path(bag[0]['yol']).name}). Bu, o gün dosyanın değiştiğini gösterir; ne yapıldığını değil.")
        return self._yanit3(ozet, "proje", ek={"proje_id": proje["id"]})

    # ================================================================ Zaman Makinesi
    def _gun_coz(self, t):
        bugun = dt.date.today()
        if "gun" in t:
            return bugun + dt.timedelta(days=int(t["gun"]))
        if "hafta_gunu" in t:
            fark = (bugun.weekday() - t["hafta_gunu"]) % 7 or 7
            return bugun - dt.timedelta(days=fark)
        if "gun_no" in t:
            g = dt.date(bugun.year, t["ay"], t["gun_no"])
            return g if g <= bugun else dt.date(bugun.year - 1, t["ay"], t["gun_no"])
        return bugun

    def zaman_cizelgesi(self, gun):
        """O güne ait kayıtlar. 'yapilan' ARYA'ya kayıtlı işler; 'degisen_dosyalar' yalnızca değişiklik zamanı."""
        v, g = self.v, gun.isoformat()
        olaylar = [dict(o) for o in v.sorgu("SELECT zaman, tur, aciklama, proje_id FROM olaylar WHERE substr(zaman,1,10)=? "
                                           "AND tur NOT IN ('kesif','sohbet') ORDER BY zaman", (g,))]
        gorev_bitti = v.sorgu("SELECT baslik, tamamlanma FROM gorevler WHERE substr(tamamlanma,1,10)=?", (g,))
        notlar = v.sorgu("SELECT kategori, icerik, olusturma FROM kayitlar WHERE silindi=0 AND gizli IS NULL AND "
                         "substr(olusturma,1,10)=?", (g,))
        raporlar = v.sorgu("SELECT tur, ozet FROM raporlar WHERE tarih=?", (g,))
        dosyalar = []
        try:
            bas = dt.datetime.combine(gun, dt.time()).timestamp()
            dosyalar = [dict(d) for d in self.dizin.db.execute(
                "SELECT ad, yol, mtime FROM dosyalar WHERE mtime>=? AND mtime<? AND klasor_mu=0 ORDER BY mtime",
                (bas, bas + 86400)).fetchall()][:60]
        except Exception:
            pass
        ajanda = v.sorgu("SELECT saat, kurum, kisi, tur FROM ajanda WHERE tarih=? ORDER BY saat", (g,))
        return {"tarih": g, "gun_adi": _gun_metni(gun), "olaylar": olaylar, "tamamlanan": [dict(x) for x in gorev_bitti],
                "notlar": [dict(x) for x in notlar], "raporlar": [dict(x) for x in raporlar],
                "degisen_dosyalar": dosyalar, "gorusmeler": [dict(x) for x in ajanda]}

    def _n_zaman_makinesi(self, p):
        gun = self._gun_coz(p.get("tarih") or {"gun": -1})
        z = self.zaman_cizelgesi(gun)
        parca = []
        if z["olaylar"]:
            turler = {}
            for o in z["olaylar"]:
                turler.setdefault(o["tur"], []).append(o["aciklama"])
            parca.append("ARYA kayıtlarına göre: " + "; ".join(
                f"{len(a)} {t}" for t, a in turler.items()) + ".")
            ornek = [o["aciklama"] for o in z["olaylar"] if o["tur"] in ("not", "gorev", "fikir", "proje", "toplanti")][:3]
            if ornek:
                parca.append("Örnek: " + " | ".join(ornek) + ".")
        if z["tamamlanan"]:
            parca.append("Tamamlanan işler: " + ", ".join(x["baslik"] for x in z["tamamlanan"][:5]) + ".")
        if z["gorusmeler"]:
            parca.append("Ajandada: " + ", ".join(f"{x['saat'] or ''} {x['kurum'] or x['kisi'] or ''}".strip()
                                                  for x in z["gorusmeler"][:4]) + ".")
        if z["degisen_dosyalar"]:
            adlar = [d["ad"] for d in z["degisen_dosyalar"]]
            parca.append(f"O gün {len(adlar)} dosya değişmiş (ör. {', '.join(adlar[:4])}). Bu yalnızca değişiklik "
                         "zamanı; dosyada ne yaptığını bilmiyorum.")
        if not parca:
            return self._yanit3(f"{_bas_buyuk(_gun_metni(gun))} için ARYA'da kayıt ya da dizinlenmiş dosya değişikliği "
                                "bulamadım. Kayıt olmadan o gün ne yaptığını uyduramam.", "rapor",
                                ek={"zaman": z["tarih"]})
        return self._yanit3(f"{_bas_buyuk(_gun_metni(gun))}: " + " ".join(parca), "rapor", ek={"zaman": z["tarih"]})

    # ================================================================ Geliştirme Defteri
    def _gelistirme_bul(self, metin):
        S = sade(metin)
        en_iyi, puan = None, 0
        for g in self.v.sorgu("SELECT * FROM gelistirme"):
            kel = [k for k in re.split(r"[\s_\-.]+", sade(g["ad"])) if len(k) > 2 and not k.isdigit()]
            p = sum(1 for k in kel if k in S)
            if g["ad"] == "ARYA" and re.search(r"\barya(nin)? (kendi|son)", S):
                p += 3
            if p > puan:
                en_iyi, puan = g, p
        return dict(en_iyi) if en_iyi and puan else None

    def _n_gelistirme(self, p):
        metin = p.get("sorgu") or p.get("_metin") or ""
        g = self._gelistirme_bul(metin)
        if not g:
            n = self.v.sorgu("SELECT COUNT(*) n FROM gelistirme")[0]["n"]
            if not n:
                return self._yanit3("Geliştirme Defteri henüz boş; bilgisayar keşfi tamamlanınca yazılım projelerini "
                                    "tanıyacağım.", "proje")
            son = self.v.sorgu("SELECT ad, son_degisim FROM gelistirme ORDER BY son_degisim DESC LIMIT 5")
            return self._yanit3(f"Hangi proje? Defterde {n} yazılım projesi var; son değişenler: "
                                + ", ".join(f"{x['ad']} ({_tarih(x['son_degisim'])})" for x in son if x["son_degisim"])
                                + ".", "proje", ek={"gelistirme": True})
        parca = [f"{g['ad']} ({g['teknoloji'] or 'teknoloji belirsiz'}"
                 + (f", sürüm {g['surum']}" if g.get("surum") else "") + ")."]
        if g.get("git_son"):
            parca.append(f"Son kayıtlı değişiklik (git): {g['git_son']}.")
        if g.get("son_rapor"):
            parca.append(f"En yeni rapor: {g['son_rapor']}" + (f" — {g['son_rapor_ozet'][:220]}" if g.get("son_rapor_ozet") else "") + ".")
        son_dosya = json.loads(g.get("son_dosyalar") or "[]")
        if son_dosya:
            parca.append(f"Son değişen dosyalar: {', '.join(son_dosya[:4])} (son değişiklik {_tarih(g['son_degisim'])}).")
        test = json.loads(g.get("test_raporu") or "[]")
        if test:
            parca.append(f"Test/rapor dosyaları: {', '.join(test)}.")
        if not (g.get("git_son") or g.get("son_rapor")):
            parca.append("Bu projede değişiklik kaydı (git ya da rapor) bulamadım; yalnızca dosya tarihlerini görebiliyorum.")
        return self._yanit3(" ".join(parca), "proje", ek={"gelistirme_id": g["id"], "yol": g["yol"]})

    # ================================================================ Ajanda (salt okunur) ve görüşmeler
    def ajanda_iceri_al(self, yol=None):
        """Harici ajanda uygulamasının 'JSON yedek' dışa aktarımını salt okunur içeri alır.
        Uzak veritabanına bağlanılmaz; üretim veritabanına dokunulmaz."""
        from .yollar import genislet
        if not yol:
            adaylar = sorted(genislet("~/Downloads").glob("ajanda-yedek-*.json"),
                             key=lambda p: p.stat().st_mtime, reverse=True) if genislet("~/Downloads").exists() else []
            if not adaylar:
                return {"alinan": 0, "mesaj": "İndirilenler'de Ajanda yedeği (ajanda-yedek-*.json) bulamadım. "
                                              "Ajanda'da 'JSON dışa aktar' yaparsan otomatik alırım."}
            yol = adaylar[0]
        veri = json.loads(Path(yol).read_text(encoding="utf-8"))
        if veri.get("schema") != "executive-visit-agenda-backup":
            raise ValueError("Bu dosya Harici Ajanda yedeği değil.")
        n = 0
        for z in veri.get("visits") or []:
            self.v.calistir("INSERT OR REPLACE INTO ajanda (id, tarih, saat, kurum, kisi, tur, yer, durum, oncelik, notlar, "
                            "sonuc, kaynak_dosya, alinma) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (z.get("id"), z.get("date"), z.get("time"), z.get("company"), z.get("person"), z.get("type"),
                             z.get("location"), z.get("status"), z.get("priority"), (z.get("notes") or "")[:1000],
                             (z.get("resultNote") or "")[:1000], str(yol), simdi()))
            n += 1
        self.v.meta_yaz("ajanda_son_alinma", f"{simdi()} ({Path(yol).name})")
        return {"alinan": n, "mesaj": f"Ajanda yedeğinden {n} görüşme alındı ({Path(yol).name})."}

    def _gorusmeler(self, bas, bit):
        ajanda = [dict(x) for x in self.v.sorgu("SELECT * FROM ajanda WHERE tarih BETWEEN ? AND ? AND "
                                                "COALESCE(durum,'') NOT IN ('İptal','Iptal') ORDER BY tarih, saat",
                                                (bas.isoformat(), bit.isoformat()))]
        hatir = []
        for h in list(getattr(self.zaman, "_liste", [])):
            t = dt.datetime.fromtimestamp(h["bitis"])
            if bas <= t.date() <= bit and re.search(r"toplant|görüş|gorus|ziyaret|randevu|ara", h.get("mesaj") or "", re.I):
                hatir.append({"tarih": t.date().isoformat(), "saat": t.strftime("%H:%M"), "konu": h.get("mesaj")})
        return ajanda, hatir

    def _n_gorusmeler(self, p):
        bugun = dt.date.today()
        gun = int(p.get("gun") or 0)
        bas = bugun + dt.timedelta(days=1) if gun == 1 else bugun
        bit = bugun + dt.timedelta(days=7) if gun == 7 else bas
        if not self.v.sorgu("SELECT 1 FROM ajanda LIMIT 1"):
            try:
                self.ajanda_iceri_al()
            except Exception:
                pass
        ajanda, hatir = self._gorusmeler(bas, bit)
        if not ajanda and not hatir:
            alinma = self.v.meta("ajanda_son_alinma")
            return self._yanit3("Kayıtlı bir görüşme ya da toplantı hatırlatması yok." + (
                "" if alinma else " Harici Ajanda'ndan 'JSON dışa aktar' yaparsan görüşmelerini de görebilirim."),
                "toplanti")
        satir = [f"{x['saat'] or ''} {x['kurum'] or ''}{(' — ' + x['kisi']) if x.get('kisi') else ''}".strip()
                 for x in ajanda] + [f"{h['saat']} {h['konu']} (hatırlatma)" for h in hatir]
        ne = {0: "Bugün", 1: "Yarın", 7: "Bu hafta"}[gun]
        return self._yanit3(f"{ne} {len(satir)} görüşme/toplantı: " + "; ".join(satir[:8]) + ".", "toplanti",
                            ek={"gorusmeler": ajanda, "hatirlatmalar": hatir})

    def toplanti_hazirlik(self, gun=1, sorgu=""):
        hedef = dt.date.today() + dt.timedelta(days=gun)
        ajanda, hatir = self._gorusmeler(hedef, hedef)
        konular = [(x.get("kurum") or x.get("kisi") or "", x.get("notlar") or "") for x in ajanda] + \
                  [(h["konu"], "") for h in hatir]
        if not konular:
            return {"tarih": hedef.isoformat(), "toplantilar": [], "mesaj": f"{_bas_buyuk(_gun_metni(hedef))} için "
                    "kayıtlı toplantı bulamadım."}
        hazirlik = []
        for baslik, notlar in konular[:4]:
            S = sade(baslik + " " + notlar)
            kel = [k for k in S.split() if len(k) > 3][:5]
            onceki = []
            if kel:
                kosul = " OR ".join(["(COALESCE(baslik,'')||' '||COALESCE(kararlar,'')||' '||COALESCE(notlar,'')) LIKE ?"] * len(kel))
                onceki = [dict(x) for x in self.v.sorgu(f"SELECT baslangic, baslik, kararlar, yapilacaklar FROM toplantilar "
                                                        f"WHERE {kosul} ORDER BY baslangic DESC LIMIT 3",
                                                        [f"%{k}%" for k in kel])]
            ilgili_not = [dict(x) for x in self.v.sorgu(
                "SELECT icerik, olusturma FROM kayitlar WHERE silindi=0 AND gizli IS NULL AND (" +
                " OR ".join(["ara_metni LIKE ?"] * max(1, len(kel))) + ") ORDER BY id DESC LIMIT 5",
                [f"%{k}%" for k in kel] or ["%__yok__%"])]
            proje, _ = self.isler.proje_eslestir(baslik + " " + notlar, esik=3)
            gorev = [dict(x) for x in self.v.sorgu("SELECT baslik, son_tarih FROM gorevler WHERE silindi=0 AND "
                                                   "durum!='tamamlandi' AND proje_id=? LIMIT 6", (proje["id"],))] if proje else []
            belgeler = []
            try:
                belgeler = [{"ad": r["ad"], "yol": r["yol"]} for r in self.dizin.ara(" ".join(kel[:3]), sinir=4)] if kel else []
            except Exception:
                pass
            sorular = []
            if self.beyin.kurulu_mu():
                ctx = f"Toplantı: {baslik}. Notlar: {notlar[:400]}. Önceki kararlar: " + \
                      "; ".join((o.get("kararlar") or "")[:150] for o in onceki) + ". Açık işler: " + \
                      "; ".join(g["baslik"] for g in gorev)
                c, _ = self.beyin.sor("Bu toplantı için sorulacak en fazla 5 kısa soru yaz, madde madde.", ctx,
                                      azami=200, sicaklik=0.4)
                if c:
                    sorular = [s.strip("-•* ").strip() for s in c.splitlines() if s.strip()][:5]
            hazirlik.append({"baslik": baslik, "notlar": notlar, "onceki": onceki, "ilgili_notlar": ilgili_not,
                             "proje": proje["ad"] if proje else None, "acik_isler": gorev, "belgeler": belgeler,
                             "sorular": sorular, "sorular_kaynak": "Yerel YZ önerisi" if sorular else None})
        return {"tarih": hedef.isoformat(), "toplantilar": hazirlik}

    def _n_toplanti_hazirlik(self, p):
        h = self.toplanti_hazirlik(int(p.get("gun") or 0), p.get("sorgu") or "")
        if not h.get("toplantilar"):
            return self._yanit3(h.get("mesaj") or "Kayıtlı toplantı bulamadım.", "toplanti")
        t = h["toplantilar"][0]
        parca = [f"{len(h['toplantilar'])} toplantı için hazırlık ekranını oluşturdum. İlki: {t['baslik']}."]
        if t["onceki"]:
            parca.append(f"Önceki {len(t['onceki'])} görüşme kaydı var.")
        if t["acik_isler"]:
            parca.append(f"İlgili {len(t['acik_isler'])} açık iş var.")
        if t["belgeler"]:
            parca.append(f"{len(t['belgeler'])} ilgili belge buldum.")
        parca.append("Ayrıntılar panelde, Toplantı Hazırlığı ekranında.")
        return self._yanit3(" ".join(parca), "toplanti", ek={"toplanti_hazirlik": h["tarih"]})

    # ================================================================ Fikir Kasası
    def _n_gorev_sil(self, p):
        sorgu = (p.get("sorgu") or "").strip()
        S = sade(sorgu)
        if not S or S in {"son", "bu", "bunu", "su", "sunu", "o", "onu"}:
            son = self.v.listele("gorevler", sinir=1)
            aday = ("gorevler", son[0]) if son else None
        else:
            b = self.isler.hafizada_ara(sorgu, esik=0.5, tablolar=("gorevler",))
            aday = (b[1], b[2]) if b else None
        if not aday:
            return "Bununla eşleşen bir görev bulamadım. Görevin adından bir iki kelime söyler misin?"
        tablo, r = aday

        def evet():
            self.isler.sil_onayli(tablo, r["id"])
            return f"“{r['baslik']}” görevini sildim. Yanlışsa 'geri al' de; panelde çöp kutusundan da geri getirebilirsin."
        return self._sor_onay(f"“{r['baslik']}” görevini sileyim mi? Silmek için 'evet, sil' de.", evet,
                              eylem="sil", hedef=(tablo, r["id"]), kategori="gorev")

    def fikir_analizi(self, fid):
        """Benzer fikir, kategori önerisi ve (varsa) yapay zekâ geliştirme önerileri."""
        f = self.v.getir("fikirler", fid)
        if not f:
            return None
        kel = {k for k in sade(f["baslik"] + " " + (f.get("aciklama") or "")).split() if len(k) > 3}
        benzer = []
        for x in self.v.sorgu("SELECT id, baslik, aciklama FROM fikirler WHERE silindi=0 AND id!=?", (fid,)):
            k2 = {k for k in sade(x["baslik"] + " " + (x["aciklama"] or "")).split() if len(k) > 3}
            if kel and k2:
                oran = len(kel & k2) / len(kel | k2)
                if oran >= 0.35:
                    benzer.append({"id": x["id"], "baslik": x["baslik"], "oran": round(oran, 2)})
        S = " " + sade(f["baslik"] + " " + (f.get("aciklama") or "")) + " "
        kategoriler = {"sosyal medya": ("instagram", "linkedin", "paylasim", "reels", "sosyal", "post"),
                       "web": ("site", "web", "sayfa", "seo"), "video/film": ("film", "video", "sahne", "kurgu"),
                       "katalog/basılı": ("katalog", "brosur", "foy", "baski"), "etkinlik/fuar": ("fuar", "etkinlik", "stand"),
                       "yazılım": ("uygulama", "program", "panel", "otomasyon", "arya"),
                       "ürün": ("urun",), "kişisel": ("bahce", "ev", "araba")}
        kategori = next((k for k, a in kategoriler.items() if any(f" {x}" in S for x in a)), "genel")
        if not f.get("kategori"):
            self.v.guncelle("fikirler", fid, kategori=kategori)
        return {"benzer": sorted(benzer, key=lambda b: -b["oran"])[:3], "kategori": kategori}

    def _n_fikir_goreve(self, p):
        fid = self.son_fikir_id or (self.isler.baglam.get("kayit") or (None, None))[1]
        if not fid or not self.v.getir("fikirler", fid):
            return self._yanit3("Hangi fikri göreve dönüştüreyim? Önce fikri söyle ya da panelde Fikir Kasası'ndan seç.", "fikir")
        sonuc = self.isler.fikri_goreve_donustur(fid)
        return self._yanit3(sonuc if isinstance(sonuc, str) else "Fikri görevlere ekledim. Fikir onaylı proje sayılmadı.",
                            "fikir")

    def _n_fikir_gelistir(self, p):
        fid = self.son_fikir_id or (self.isler.baglam.get("kayit") or (None, None))[1]
        f = self.v.getir("fikirler", fid) if fid else None
        if not f:
            return self._yanit3("Geliştirilecek fikri bulamadım. Önce fikri söyle ya da yaz.", "fikir")
        if not self.beyin.kurulu_mu():
            return self._yanit3("Fikir geliştirme önerileri için yerel yapay zekâ gerekiyor; kurulunca hazır olacak.", "fikir")
        y = self.yz_cevapla(f"Şu fikri geliştir: 3 somut uygulama önerisi, olası risk ve ilk adım. Fikir: "
                            f"{f.get('aciklama') or f['baslik']}")
        if getattr(y, "metin", None) and "cevap veremedi" not in y.metin:
            notlar = ((f.get("gelistirme_notlari") or "") + f"\n[{dt.date.today():%d.%m.%Y} ARYA önerisi] " + y.metin)[-4000:]
            self.v.guncelle("fikirler", fid, gelistirme_notlari=notlar)
        return y

    # ================================================================ Kişisel yaşam
    def _n_yasam_kayit(self, p):
        metin = p.get("metin") or p.get("_metin") or ""
        from .guvenlik import koru_metin
        temiz, _ = koru_metin(metin)
        km = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,7})\s*(km|kilometre)", temiz, re.I)
        tutar = re.search(r"(\d{1,3}(?:[.\s]\d{3})*(?:,\d+)?|\d+(?:,\d+)?)\s*(tl|lira|₺)", temiz, re.I)
        kid = self.v.ekle("yasam", modul=p["modul"], tarih=dt.date.today().isoformat(), baslik=temiz[:160],
                          km=int(re.sub(r"\D", "", km.group(1))) if km else None,
                          tutar=float(tutar.group(1).replace(".", "").replace(" ", "").replace(",", ".")) if tutar else None,
                          notlar=temiz, olusturma=simdi())
        self.v.olay("yasam", f"{p['modul'].capitalize()} kaydı", kaynak="kullanici")
        ad = {"arac": "araç bakım", "bahce": "bahçe", "ev": "ev"}[p["modul"]]
        ek = (f" Kilometre: {km.group(1)}." if km else "") + (f" Tutar: {tutar.group(1)} TL." if tutar else "")
        return self._yanit3(f"Tamam, {ad} kaydına ekledim.{ek}", "kisisel", ek={"yasam_id": kid})

    def _n_yasam_goster(self, p):
        r = self.v.sorgu("SELECT tarih, baslik, km, tutar FROM yasam WHERE silindi=0 AND modul=? ORDER BY tarih DESC "
                         "LIMIT 5", (p["modul"],))
        if not r:
            return self._yanit3("Henüz kayıt yok. Örneğin 'Arabanın yağını değiştirdim, 210 bin km' diyebilirsin.",
                                "kisisel")
        return self._yanit3("Son kayıtlar: " + "; ".join(
            f"{dt.date.fromisoformat(x['tarih']).strftime('%d.%m.%Y')} {x['baslik'][:60]}" for x in r) + ".", "kisisel")

    # ================================================================ Teknik Yayın Denetçisi
    def denetle_yol(self, yol):
        from .icerik import cikar
        try:
            sayfalar = cikar(yol)
        except Exception:
            sayfalar = []
        return self.denetci.denetle(Path(yol).name, sayfalar, yol=yol)

    def denetle_evrak(self, eid):
        r = self.evrak.getir(eid)
        onceki = self.evrak.onceki_surum(eid)
        onceki_metin = self.evrak.tam_metin(onceki) if onceki else None
        return self.denetci.denetle(r["ad"], r["sayfalar"], yol=None, onceki_metin=onceki_metin)

    def _n_denetle(self, p):
        yol = self.isler.baglam.get("dosya")
        son_evrak = self.v.sorgu("SELECT id FROM evrak WHERE silindi=0 ORDER BY id DESC LIMIT 1")
        sorgu = re.sub(r"\b(denetle|denetler misin|kontrol et|dogrula|yayin oncesi|yayin acisindan|acisindan|yayina uygun mu|"
                       r"yayina|yayin|uygun mu|bu|son|foyu?|foyunu|belgeyi?|belgesini|dosyayi?|dosyasini|katalogu?|"
                       r"katalogunu|tds|tdsini|mi|mu|arya)\b", " ", sade(p.get("sorgu") or p.get("_metin") or ""))
        sorgu = re.sub(r"\s+", " ", sorgu).strip()
        if sorgu:
            bulunan = []
            ham_s = sade(p.get("sorgu") or p.get("_metin") or "")
            ipucu = " foy" if re.search(r"\b(foy|tds)", ham_s) else (" katalog" if "katalog" in ham_s else "")
            try:  # dosya aramasıyla aynı: önceki oturumun dizini açılışta hemen kullanılabilir
                ham = self.dizin.ara(sorgu + ipucu, sinir=8)
                bulunan = [r for r in ham if Path(str(r["yol"])).suffix.lower() in (".pdf", ".docx", ".xlsx", ".xlsm", ".pptx")]
                log.info("Denetim araması: %d aday, %d belge", len(ham), len(bulunan))  # yalnız sayı; ad/içerik yazılmaz
            except Exception as e:
                log.warning("Denetim için belge araması başarısız: %s", type(e).__name__)
                bulunan = []
            if bulunan:
                try:  # kütüphanedeki belge öncelikli
                    kut = {r["yol"] for r in self.v.sorgu("SELECT yol FROM kutuphane WHERE silindi=0")}
                    bulunan.sort(key=lambda r: r["yol"] not in kut)
                except Exception:
                    pass
                yol = bulunan[0]["yol"]
                self.isler.baglam["dosya"] = yol
            elif not (yol and sade(Path(yol).name).find(sorgu.split()[0]) >= 0):
                # Adı söylenen belge bulunamadıysa başka (son) belgeyi denetlemek yanıltıcı olur
                return self._yanit3(f"“{sorgu}” adlı bir PDF/Word/Excel belgesi bulamadım. Dosya adından bir kelime daha "
                                    "söyler misin, ya da dosyayı panelde Evrak Masası'na bırak.", "genel")
        if yol and Path(yol).exists():
            d = self.denetle_yol(yol)
        elif son_evrak and not sorgu:
            d = self.denetle_evrak(son_evrak[0]["id"])
        else:
            return self._yanit3("Hangi belgeyi denetleyeyim? Belgenin adını söyle (örn. “ürün föyünü yayın açısından "
                                "denetle”) ya da dosyayı panelde Evrak Masası'na bırak.", "genel")
        kritik = [b for b in d["bulgular"] if b["seviye"] == "kritik"][:2]
        ek = (" Kritik: " + " | ".join(f"{b['aciklama']} ({b['kaynak']})" for b in kritik) + ".") if kritik else ""
        return self._yanit3(d["ozet"] + ek, "genel", ek={"denetim": d})
