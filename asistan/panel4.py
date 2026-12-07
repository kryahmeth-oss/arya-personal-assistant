"""ARYA 4 panel uç noktaları: konum, mikrofon ve ses.

GET  /api/konum                  → varsayılan konum (il, ilçe, ülke, koordinat) ve son hava bilgisi
POST /api/konum/ara {ad}         → yer adayları (internet gerekir; varsayılanı değiştirmez)
POST /api/konum/sec {konum}      → varsayılan konumu değiştirir (yalnız konuma bağlı önbellek sıfırlanır)
GET  /api/mikrofon               → seçili mikrofon, çalışıyor mu, canlı seviye, gürültü, eşik, hassasiyet, sayaçlar
POST /api/mikrofon/kalibre       → {konusarak: bool} 3 sn ölçüm (ham ses kaydedilmez)
POST /api/mikrofon/cihaz         → {ad, api} kalıcı mikrofon seçimi (aygıt sırası değişse de doğru mikrofon)
POST /api/mikrofon/hassasiyet    → {hassasiyet: dusuk|normal|yuksek}
"""
import datetime as dt

from .yollar import ayarlari_kaydet, durum_oku, durum_yaz


def api4(sunucu, yontem, a, kimlik, eylem, q, g):
    y = sunucu.y
    if a == "konum":
        return _konum(y, yontem, eylem, g)
    if a == "mikrofon":
        return _mikrofon(y, yontem, eylem, g)
    if a == "masa" and yontem == "GET":
        return y.calisma_masasi(q.get("q") or "")
    if a == "kararlar4" and yontem == "GET":
        sonuc = []
        for k in y.isler.kayitlar(kategori="karar", sinir=200):
            p = y.v.getir("projeler", k["proje_id"]) if k.get("proje_id") else None
            sonuc.append({"id": k["id"], "icerik": k.get("icerik"), "tarih": (k.get("olusturma") or "")[:16],
                          "proje": (p or {}).get("ad"), "kaynak": k.get("kaynak")})
        return {"kararlar": sonuc}
    if a == "yeniden_baslat" and yontem == "POST":
        f = getattr(y, "yeniden_baslat", None)
        if not f:
            return {"tamam": False, "hata": "Yeniden başlatma bu çalıştırmada kullanılamıyor."}
        import threading
        threading.Timer(0.8, f).start()  # önce cevap dönsün
        return {"tamam": True, "mesaj": "ARYA yeniden başlatılıyor; panel birkaç saniye sonra yeni adresle açılmalı."}
    if a == "tanilama":  # ARYA 5: Komut Tanılama (yalnız bellek)
        t = getattr(y, "tanilama", None)
        if t is None:
            return {"hata": "Tanılama bu çalıştırmada yok."}
        if yontem == "POST":
            e = g.get("eylem")
            if e == "baslat":
                t.baslat(int(g.get("dakika") or 15))
            elif e == "durdur":
                t.durdur()
            elif e == "temizle":
                t.temizle()
            elif e == "ogrenilen_sil" and g.get("id"):
                y.v.calistir("DELETE FROM komut_ogrenme WHERE id=?", (int(g["id"]),))
        sonuc = t.liste()
        try:
            sonuc["ogrenilen"] = y.v.sorgu("SELECT id, kalip, niyet, sayi, son_kullanim FROM komut_ogrenme "
                                          "ORDER BY son_kullanim DESC LIMIT 50")
        except Exception:
            sonuc["ogrenilen"] = []
        d = getattr(y, "diyalog", None)
        b = getattr(d, "bekleyen", None) if d else None
        sonuc["bekleyen"] = ({"tur": b.get("tur"), "bekledigi": b.get("bekledigi"), "konu_var": bool(b.get("konu")),
                              "tarih_var": bool(b.get("tarih")), "saat_var": bool(b.get("saat"))} if b else None)
        try:  # 6.2: kararlılık özeti (son 24 saat; metin içermez) + şu an kilitli anlama motorları
            from . import kararlilik
            from .anlama_groq import GroqAnlama
            sira_ = [f"{a_}/{m_}" for a_, m_ in GroqAnlama(y).motorlar()]
            sonuc["kararlilik"] = kararlilik.ozet(24, motorlar=sira_)
            b_ = getattr(y, "_bulut_nesnesi", None)
            kil = getattr(b_, "_model_bekle", {}) or {}
            import time as _t
            sonuc["kararlilik"]["kilitli"] = [{"motor": f"{a_}/{m_}", "kalan_sn": int(z_ - _t.time())}
                                              for (a_, m_), z_ in list(kil.items()) if z_ > _t.time()]
            sonuc["kararlilik"]["sira"] = sira_
        except Exception as e_:
            sonuc["kararlilik"] = {"hata": str(e_)[:120]}
        sonuc["ses"] = {"kimlik": y.konusmaci.yerel_ses.kimlik() if hasattr(y.konusmaci, "yerel_ses") else None,
                        "son_motor": getattr(y.konusmaci, "son_motor", None),
                        "son_ilk_ses_sn": getattr(y.konusmaci, "son_ilk_ses_sn", None)}
        return sonuc
    if a == "hatirlatmalar5" and yontem == "GET":  # ARYA 5: durumlarıyla hatırlatmalar
        import datetime as _dt
        z = y.zaman
        liste = z.listele(durumlar=("bekliyor", "ertelendi", "tetiklendi", "tamamlandi", "iptal"), sinir=100,
                          bas=(_dt.datetime.now() - _dt.timedelta(days=7)).timestamp())
        from .zaman import DURUM_ADI
        from .zaman_ifade import tekrar_metni
        return {"hatirlatmalar": [{"kimlik": h["kimlik"], "mesaj": h.get("mesaj"), "tur": h.get("tur"),
                                   "zaman": _dt.datetime.fromtimestamp(h["bitis"]).strftime("%Y-%m-%d %H:%M"),
                                   "durum": h.get("durum"), "durum_adi": DURUM_ADI.get(h.get("durum"), h.get("durum")),
                                   "tekrar": tekrar_metni(h.get("tekrar")), "ertele": h.get("ertele_sayisi") or 0}
                                  for h in liste]}
    if a == "gelistirme4" and yontem == "GET":
        return {"gruplar": y.gelistirme_gruplari()}
    if a == "filmler" and yontem == "GET":
        return {"filmler": y.film_projeleri(), "sablonlar": y.SABLONLAR}
    if a == "kutuphane4":
        if eylem == "denetim":
            return {"rapor": y.kutuphane.denetim_raporu()}
        if eylem == "onayla" and kimlik is not None and yontem == "POST":
            return y.kutuphane.onayla(kimlik, g.get("durum") or "kullanici_onayli", g.get("notlar"))
    return None


def _konum(y, yontem, eylem, g):
    from . import konum
    if yontem == "GET":
        k = konum.varsayilan(y.ayar)
        son = durum_oku().get("son_hava") or {}
        return {"konum": k, "gorunen": konum.gorunen(k), "son_hava": son if son.get("konum") == konum.anahtar(k) else None}
    if eylem == "ara":
        ad = (g.get("ad") or "").strip()
        if not ad:
            raise ValueError("Yer adı boş")
        from .brifing import _json_al
        import urllib.parse
        adres = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
            {"name": ad, "count": 6, "language": __import__("asistan.dil", fromlist=["dil"]).dil(), "format": "json"})
        sonuc = _json_al(adres).get("results") or []
        return {"adaylar": [{"ad": s.get("name"), "ilce": s.get("admin2") or s.get("name"), "il": s.get("admin1"),
                             "ulke": s.get("country"), "ulke_kodu": s.get("country_code"), "enlem": s["latitude"],
                             "boylam": s["longitude"], "saat_dilimi": s.get("timezone") or "Europe/Istanbul"}
                            for s in sonuc]}
    if eylem == "sec":
        k = g.get("konum") or {}
        try:
            enlem, boylam = float(k["enlem"]), float(k["boylam"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Geçersiz konum")
        if not (-90 <= enlem <= 90 and -180 <= boylam <= 180):
            raise ValueError("Geçersiz koordinat")
        yeni = {"ad": str(k.get("ad") or k.get("ilce") or "")[:60], "ilce": str(k.get("ilce") or "")[:60],
                "il": str(k.get("il") or "")[:60], "ulke": str(k.get("ulke") or "")[:60],
                "ulke_kodu": str(k.get("ulke_kodu") or "")[:4], "enlem": enlem, "boylam": boylam,
                "saat_dilimi": str(k.get("saat_dilimi") or "Europe/Istanbul")[:40],
                "kaynak": f"Kullanıcı (panel, {dt.date.today():%d.%m.%Y})"}
        y.ayar["konum"], y.ayar["sehir"] = yeni, yeni["ad"]
        ayarlari_kaydet(y.ayar)
        degisen = konum.durum_gecisi(durum_oku(), yeni)
        if degisen:
            durum_yaz(**degisen)
        return {"konum": yeni, "gorunen": konum.gorunen(yeni)}
    raise KeyError("konum")


def _mikrofon(y, yontem, eylem, g):
    d = getattr(y, "dinleyici", None)
    if d is None:
        raise RuntimeError("Dinleme henüz başlamadı")
    from .dinleme import HASSASIYET, mikrofon_listesi
    if yontem == "GET":
        sonuc = d.durum()
        try:
            sonuc["cihazlar"] = mikrofon_listesi()
        except Exception as e:
            sonuc["cihazlar"], sonuc["uyari"] = [], f"Mikrofon listesi alınamadı ({type(e).__name__})"
        sonuc["olcum"] = durum_oku().get("mikrofon_olcum")
        sonuc["ses"] = {"motor": getattr(y.konusmaci, "son_motor", None),
                        "yerel": (y.ayar.get("yerel_ses_motoru") or "otomatik"),
                        "kimlik": y.konusmaci.yerel_ses.kimlik() if hasattr(y.konusmaci, "yerel_ses") else None,
                        "ses_adi": y.ayar.get("yerel_ses_adi") or "female-01",
                        "ilk_ses_sn": getattr(y.konusmaci, "son_ilk_ses_sn", None),
                        "cevap_modu": y.ayar.get("cevap_modu") or "sesli_yazili"}
        return sonuc
    if eylem == "kalibre":
        konusarak = bool(g.get("konusarak"))
        r = d.kalibre(3.0, konusarak=konusarak)
        if r.get("tamam"):
            olcum = dict(durum_oku().get("mikrofon_olcum") or {})
            olcum.update({("konusma" if konusarak else "gurultu"): r.get("konusma" if konusarak else "gurultu"),
                          "zaman": dt.datetime.now().strftime("%Y-%m-%d %H:%M")})
            if konusarak and r.get("onerilen_esik"):
                y.ayar["ses_esigi"] = int(r["onerilen_esik"])
                ayarlari_kaydet(y.ayar)
                olcum["esik"] = int(r["onerilen_esik"])
            durum_yaz(mikrofon_olcum=olcum)
        return r
    if eylem == "cihaz":
        if not g.get("ad"):
            y.ayar["mikrofon"] = None
        else:
            y.ayar["mikrofon"] = {"ad": str(g["ad"])[:120], "api": str(g.get("api") or "")[:40] or None}
        ayarlari_kaydet(y.ayar)
        return {"tamam": True, "mesaj": "Mikrofon kaydedildi. ARYA'yı yeniden başlatınca bu mikrofonla dinler."}
    if eylem == "hassasiyet":
        h = g.get("hassasiyet")
        if h not in HASSASIYET:
            raise ValueError("geçersiz hassasiyet")
        y.ayar["uyandirma_hassasiyeti"] = h
        ayarlari_kaydet(y.ayar)
        return {"hassasiyet": h}
    raise KeyError("mikrofon")
