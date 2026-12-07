"""ARYA 6 panel uç noktaları: Yapay Zekâ (yerel + ücretsiz bulut), Görev Yönetmeni, Ekran Arkadaşım, Yayın Kontrol
Kulesi, Proje Beyni. Panelin genel güvenliği panel.py'dedir (yalnız 127.0.0.1, açılış anahtarı, Host denetimi).
API anahtarları hiçbir yanıtta geri gönderilmez."""
import logging
import re

log = logging.getLogger("arya.panel6")


def api6(sunucu, yontem, a, kimlik, eylem, q, g):
    y = sunucu.y
    if a == "bulut":
        return _bulut(y, yontem, eylem, g)
    if a == "gorevyon":
        return _gorevyon(y, yontem, kimlik, eylem, g)
    if a == "ekran6":
        return _ekran6(sunucu, y, yontem, eylem, g)
    if a == "kule6":
        return _kule6(sunucu, y, yontem, eylem, q, g)
    if a == "beyin6":
        return _beyin6(y, yontem, eylem, q, g)
    f = getattr(y, "panel6_ek", None)  # sonraki modüller (görev, ekran, kule, proje beyni) kendi uçlarını ekler
    if f:
        return f(sunucu, yontem, a, kimlik, eylem, q, g)
    return None


def _bulut(y, yontem, eylem, g):
    from .bulut_yz import MODLAR, SAGLAYICILAR
    b = y.bulut
    if yontem == "GET" or not eylem:
        o = b.ozet()
        try:
            o["yerel"] = y.beyin.durum()
        except Exception:
            o["yerel"] = {}
        o["ag_yerel_mod"] = y.modlar.yerel_mi()
        o["test_suruyor"] = bool(getattr(y, "_bulut_test_suruyor", False))
        return o
    ad = g.get("saglayici")
    if ad is not None and ad not in SAGLAYICILAR:
        raise ValueError("bilinmeyen sağlayıcı")
    if eylem == "mod":
        m = g.get("mod")
        if m not in MODLAR:
            raise ValueError("geçersiz mod")
        if m == "otomatik_genel" and g.get("onay") is not True:
            raise PermissionError("Otomatik bulut kullanımı için onay gerekli")
        b.ayarlar()["mod"] = m
        b._ayar_kaydet()
        log.info("Bulut YZ modu: %s", m)
        return b.ozet()
    if eylem == "saglayici":
        a = b.saglayici_ayar(ad)
        if "acik" in g:
            a["acik"] = bool(g["acik"])
        if "model" in g:
            model = str(g["model"] or "").strip()
            if model and not b.ucretsiz_model_mi(ad, model):
                raise PermissionError("Bu model ücretsiz değil; ARYA yalnız ücretsiz modelleri kullanır (OpenRouter: ':free').")
            a["model"] = model or None
        if "gunluk_sinir" in g:
            a["gunluk_sinir"] = max(1, min(int(g["gunluk_sinir"]), SAGLAYICILAR[ad]["arya_gunluk_sinir"]))
        if "faturasiz_onay" in g:
            if g["faturasiz_onay"] and g.get("onay") is not True:
                raise PermissionError("Bu onay için açık onay gerekli")
            a["faturasiz_onay"] = bool(g["faturasiz_onay"])
        if g.get("odeme_engelini_kaldir") is True and g.get("onay") is True:
            a.pop("odeme_engeli", None)
        b._ayar_kaydet()
        return b.ozet()
    if eylem == "anahtar":
        b.anahtar_kaydet(ad, g.get("anahtar") or "", g.get("hesap"))
        a = b.saglayici_ayar(ad)
        a.setdefault("acik", True)
        b._ayar_kaydet()
        return b.ozet()
    if eylem == "anahtar_sil":
        if g.get("onay") is not True:
            raise PermissionError("Anahtarı silmek için onay gerekli")
        b.anahtar_sil(ad)
        return b.ozet()
    if eylem == "dene":
        from .bulut_yz import BulutKapali
        try:
            r = b.sor("Merhaba. Türkçe tek cümleyle kendini tanıt ve hangi modeli kullandığını söyle.", azami=80, sicaklik=0.2,
                      saglayici=ad)
            return {"tamam": True, "cevap": r["metin"][:400], "model": r["model"], "sure": r["sure"], "token": r["token"],
                    "ozet": b.ozet()}
        except BulutKapali as e:
            hata = str(e)
            with b._kilit:
                son = b._s(ad).get("son_hata") or ""
            tani = None
            if re.search(r"HTTP (404|410)|bağlantı", hata + " " + son):
                try:
                    tani = b.tanila(ad)  # anahtar mı, model mi, hesap izni mi — kendisi ayırt eder
                except BulutKapali as e2:
                    tani = {"durum": "kapali", "mesaj": str(e2)}
            if tani and tani.get("durum") == "tamam":
                try:
                    r = b.sor("Merhaba. Türkçe tek cümleyle kendini tanıt.", azami=80, sicaklik=0.2, saglayici=ad)
                    return {"tamam": True, "cevap": r["metin"][:400], "model": r["model"], "sure": r["sure"], "token": r["token"],
                            "tani": tani["mesaj"], "ozet": b.ozet()}
                except BulutKapali as e3:
                    hata = str(e3)
            return {"tamam": False, "hata": (tani or {}).get("mesaj") or (son or hata), "tani": tani, "ozet": b.ozet()}
    if eylem == "test":
        basladi = y.bulut_test_baslat(saglayicilar=[ad] if ad else None, yerel_dahil=bool(g.get("yerel", True)))
        return {"basladi": basladi}
    if eylem == "modeller":  # yalnız anahtarla model ADLARI alınır; hiçbir metin gönderilmez
        try:
            from .bulut_yz import sohbet_adaylari
            liste = b.model_listesi(ad)
            sohbet = sohbet_adaylari(liste, azami=40)
            return {"onerilen": sohbet or SAGLAYICILAR[ad]["onerilen_modeller"], "toplam": len(liste)}
        except Exception as e:
            return {"onerilen": SAGLAYICILAR[ad]["onerilen_modeller"], "hata": str(e)[:120]}
    raise KeyError("bilinmeyen bulut isteği")


# ================================================================ Görev Yönetmeni
def _kart_ozet(k):
    k = dict(k)
    v = k.pop("veri", None) or {}
    k["kopyala"] = v.get("kopyala")
    if k.get("sablon") == "ajan":  # ARYA 6.1: planı kim yaptı, ne gönderildi, hangi adım hangi araçla
        yz = v.get("yz") or {}
        k["ajan"] = {"planlayici": yz.get("kaynak"), "model": yz.get("model"), "sure": yz.get("sure"), "duzeltme": yz.get("duzeltme"),
                     "gonderilen": yz.get("gonderilen"), "yeniden_plan": yz.get("yeniden_plan") or [],
                     "denemeler": [{"saglayici": d.get("saglayici"), "sonuc": d.get("hata") or ("geçerli plan" if not d.get("hatalar") else
                                                                                               "plan hatalı: " + "; ".join(d["hatalar"][:2]))}
                                   for d in yz.get("denemeler") or []][:8],
                     "dosyalar": [{"ad": d["yol"].replace("\\", "/").split("/")[-1], "nereden": d.get("nereden"), "kimlik": d.get("kimlik")}
                                  for d in v.get("dosyalar") or []],
                     "eksik_bilgi": (v.get("plan") or {}).get("eksik_bilgi") or []}
    return k


def _gorevyon(y, yontem, kimlik, eylem, g):
    from .gorev_yonetmeni import DURUM_ADI, SABLONLAR
    gy = y.gorev_yonetmeni
    if yontem == "GET" and kimlik is None:
        kartlar = [_kart_ozet(gy.getir(k["id"]) if k.get("sablon") == "ajan" else k) for k in gy.liste(sinir=60)]  # ajan: plan bilgisi veri'de
        return {"kartlar": kartlar, "sablonlar": SABLONLAR, "durum_adi": DURUM_ADI}
    if yontem == "GET":
        k = gy.getir(kimlik)
        if not k:
            raise KeyError("görev kartı yok")
        return _kart_ozet(k)
    if kimlik is None:  # yeni iş
        talimat = (g.get("talimat") or "").strip()
        if len(talimat) < 6:
            raise ValueError("İşi bir cümleyle anlat.")
        sablon = g.get("sablon") or None
        if not sablon:  # ARYA 6.1: hazır iş akışına uymayan ya da dosya üzerinde serbest iş → yapay zekâ planlı ajan
            from .gorev_yonetmeni import sablon_sec
            from .niyet6 import ajan_mi
            from .turkce import sade
            sablon = "ajan" if (ajan_mi(sade(talimat)) or not sablon_sec(talimat)) else None
        kid = gy.baslat(talimat, sablon=sablon)
        if not kid:
            raise ValueError("Bu işi hangi türden görev olarak yapacağımı anlayamadım; listeden bir tür seç.")
        return {"id": kid}
    if eylem == "durdur":
        return {"id": gy.durdur(kimlik)}
    if eylem == "devam":
        return {"id": gy.devam(kimlik)}
    if eylem == "iptal":
        if g.get("onay") is not True:
            raise PermissionError("İptal için onay gerekli")
        return {"tamam": gy.iptal(kimlik)}
    if eylem == "bilgi":
        dosya = g.get("dosya_secimi")
        if dosya:  # ajan: kullanıcı panelde dosya yolu verdi (yalnız var olan, şifre adlı olmayan dosyalar)
            from pathlib import Path
            from .ekran import HASSAS_AD
            yollar = [str(x).strip().strip('"') for x in (dosya if isinstance(dosya, list) else str(dosya).split(";")) if str(x).strip()]
            for x in yollar:
                if not Path(x).is_file():
                    raise FileNotFoundError(f"Dosya bulunamadı: {x}")
                if HASSAS_AD.search(x):
                    raise PermissionError("Şifre/anahtar adlı dosyalar işlenmez.")
            k = gy.getir(kimlik)
            onceki = ((k or {}).get("veri") or {}).get("dosya_secimi") or []
            return {"id": gy.bilgi_ver(kimlik, dosya_secimi=list(dict.fromkeys(onceki + yollar))[:8])}
        secim = (g.get("proje_secimi") or "").strip()
        if not secim:
            raise ValueError("Proje adını yaz.")
        return {"id": gy.bilgi_ver(kimlik, proje_secimi=secim)}
    raise KeyError("bilinmeyen görev isteği")


# ================================================================ Ekran Arkadaşım (yalnız istenince; sürekli izleme yok)
def _izinli_belge(sunucu, y, yol):
    """Panelden gelen yol yalnız şu an açık belgelerden biri ya da ARYA'nın zaten bildiği bir dosya olabilir."""
    from pathlib import Path
    from .ekran import acik_belgeler
    if not yol or not Path(yol).exists():
        raise FileNotFoundError("Dosya yerinde değil")
    acik = {a.get("yol") for a in acik_belgeler(y)}
    if yol in acik or sunucu._bilinen_yol(yol):
        return yol
    raise PermissionError("Bu dosya açık belgeler arasında değil ve ARYA'nın bildiği bir dosya da değil; incelemiyorum.")


def _ekran6(sunucu, y, yontem, eylem, g):
    from . import ekran
    if yontem == "GET":
        acik = ekran.acik_belgeler(y)
        for a in acik:
            if not a.get("yol"):
                try:
                    a["yol"] = y._ada_gore_yol(a["ad"])
                except Exception:
                    pass
        return {"acik": acik}
    yol = _izinli_belge(sunucu, y, g.get("yol"))
    if eylem == "excel":
        r, c = ekran.excel_raporu(yol)
        return {"ozet": r["ozet"], "bulgular": r["bulgular"][:60], "ciktilar": c}
    if eylem in ("ozet", "kararlar"):
        r, c = ekran.belge_raporu(yol, kip="ozet" if eylem == "ozet" else "karar")
        oz = r.get("ozet")
        return {"ozet": oz if isinstance(oz, str) else " ".join((oz or {}).get("ozet", [])[:4]),
                "kararlar": [k["cumle"] for k in (r.get("kararlar") or [])][:30], "ciktilar": c}
    if eylem in ("sunum_tutarlilik", "sunum_notlari"):
        r, c = ekran.sunum_raporu(yol, kip="notlar" if eylem == "sunum_notlari" else "tutarlilik")
        if eylem == "sunum_notlari":
            return {"ozet": f"{len(r)} slayt için anlatım notu hazırlandı.", "ciktilar": c}
        return {"ozet": f"{len(r['celiskiler'])} etikette farklı değer bulundu.",
                "bulgular": [{"baslik": x["etiket"], "aciklama": x["kaynak"], "seviye": "uyari"} for x in r["celiskiler"]], "ciktilar": c}
    if eylem == "karsilastir":
        from .yonetici6 import onceki_surum
        eski = g.get("eski") or onceki_surum(yol)
        if not eski:
            raise FileNotFoundError("Aynı klasörde önceki sürüm bulamadım; eski dosyayı seç.")
        eski = _izinli_belge(sunucu, y, eski)
        f, c = ekran.karsilastirma_raporu(eski, yol)
        return {"ozet": f"{len(f['eklenen'])} eklenen, {len(f['cikan'])} çıkan, {len(f['degisen'])} değişen paragraf; "
                        f"{len(f['sayi_degisimi'])} paragrafta sayı değişmiş.", "ciktilar": c}
    raise KeyError("bilinmeyen ekran isteği")


# ================================================================ Yayın Kontrol Kulesi
def _kule6(sunucu, y, yontem, eylem, q, g):
    from .kule import Kule, kurallari_hazirla
    from .veri import simdi
    kurallari_hazirla(y.v)
    if yontem == "GET" and eylem == "kurallar" or (yontem == "GET" and not eylem):
        return {"kurallar": y.v.sorgu("SELECT * FROM proje_kurallari WHERE silindi=0 ORDER BY proje_adi, id")}
    if eylem == "denetle":
        yol = _izinli_belge(sunucu, y, g.get("yol"))
        r = Kule(y).denetle(yol)
        return {"sonuc": r}
    if eylem == "proje":
        metin = (g.get("proje") or "").strip()
        if not metin:
            raise ValueError("Proje adını yaz.")
        sablon = "fuar_kontrol" if g.get("fuar") else "belge_kontrol"
        kid = y.gorev_yonetmeni.baslat(f"{metin} teslim kontrolü", sablon=sablon, proje=metin)
        return {"id": kid}
    if eylem == "kural":  # kullanıcının beyan ettiği kural (yalnız o projeye/eşleşmeye uygulanır)
        for alan in ("proje_adi", "anahtar", "deger"):
            if not (g.get(alan) or "").strip():
                raise ValueError("Proje adı, kural ve değer gerekli.")
        y.v.calistir("INSERT INTO proje_kurallari (proje_id, proje_adi, anahtar, deger, aciklama, kaynak, eslesme, olusturma) "
                     "VALUES (?,?,?,?,?,?,?,?)", (g.get("proje_id"), g["proje_adi"].strip(), g["anahtar"].strip(), g["deger"].strip(),
                                                  (g.get("aciklama") or "").strip() or None, "Kullanıcı (panel)",
                                                  (g.get("eslesme") or g["proje_adi"]).strip().lower(), simdi()))
        return {"tamam": True}
    if eylem == "kural_sil":
        if g.get("onay") is not True:
            raise PermissionError("Onay gerekli")
        y.v.calistir("UPDATE proje_kurallari SET silindi=1 WHERE id=?", (int(g["id"]),))
        return {"tamam": True}
    if eylem == "onayla":  # gerçek onay = kullanıcının sürüm kilidi (dosya adı değil)
        if g.get("onay") is not True:
            raise PermissionError("Onay gerekli")
        yol = _izinli_belge(sunucu, y, g.get("yol"))
        y.kilitler.kilitle(yol)
        return {"tamam": True}
    raise KeyError("bilinmeyen kule isteği")


# ================================================================ Proje Beyni
def _beyin6(y, yontem, eylem, q, g):
    pb = y.proje_beyni
    if yontem == "GET" and eylem == "oneriler":
        return {"oneriler": pb.iliski_onerileri()}
    if yontem == "GET":
        metin = (q.get("q") or "").strip()
        if not metin:
            return {"hedef": None}
        h = pb.bul(metin)
        if not h:
            return {"hedef": None}
        hz = pb.harita(h, dosya_azami=300)
        hz.pop("dosyalar", None)
        return {"hedef": {k: v for k, v in h.items() if k != "kayit"}, "harita": hz}
    if eylem == "iliski":
        ids = [int(x) for x in (g.get("kimlikler") or [])][:500]
        return {"islenen": pb.iliskileri_onayla(ids, onay=bool(g.get("onay")))}
    raise KeyError("bilinmeyen proje beyni isteği")
