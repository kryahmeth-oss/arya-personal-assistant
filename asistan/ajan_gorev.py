"""ARYA 6.1 — Serbest görev (ajan) adımlarının Görev Yönetmeni kartında yürütülmesi.

Kart adımları: [İsteği anla] [İş planı hazırla] + planın her adımı + [Çıktıları doğrula].
Plan oluşunca kartın adım listesi genişler; her adımın ara sonucu görev klasöründe saklanır, böylece ARYA yeniden
başlasa da 'devam et' kaldığı adımdan sürer. Kartta her adımın hangi araçla, yapay zekâ kullanılıp kullanılmadan
yapıldığı yazılır."""

import json
import logging
import re
from pathlib import Path

from .ajan import (Maskeleyici, _kayitli_adlar, _ozet, adimi_calistir, dosya_yapisi, dosyalari_coz, istenen_ciktilar, plan_uret,
                   proje_coz, DOSYA_UZ)
from .araclar import ARACLAR, AracBaglami, AracHatasi

log = logging.getLogger("arya.ajan_gorev")

ARAC_ETIKET = {
    "dosya_bul": "Dosya bul", "klasor_listele": "Klasörü listele", "excel_oku": "Excel'i oku", "csv_oku": "CSV'yi oku",
    "word_oku": "Word'ü oku", "pdf_oku": "PDF'i oku", "metin_oku": "Metni oku", "pptx_oku": "Sunumu oku",
    "belge_ozetle": "Belgeyi özetle", "kararlari_cikar": "Kararları çıkar", "metin_karsilastir": "Belge sürümlerini karşılaştır",
    "sunum_anlatim": "Sayfa sayfa anlatım", "tablo_ozetle": "Tabloyu analiz et", "tablo_karsilastir": "Tabloları karşılaştır",
    "grupla_topla": "Grupla ve topla", "sirala": "Sırala", "filtrele": "Filtrele", "hesapla": "Hesapla",
    "grafik_olustur": "Grafik çiz", "tablo_kontrol": "Veri kalitesini denetle", "yayin_kontrol": "Yayın kontrolü",
    "gorsel_bilgi": "Görsel teknik bilgisi", "proje_bilgisi": "Proje Beyni", "karar_defteri": "Karar Defteri",
    "teknik_kaynak_bul": "Teknik kaynakları bul", "sablon_gorevi": "Hazır iş akışı", "rapor_yaz": "Raporu yaz",
    "excel_yaz": "Excel'e yaz", "dosya_dogrula": "Dosyayı doğrula",
}
BAS = 2  # plan adımlarından önceki sabit adım sayısı


def _etiket(a):
    return f"{ARAC_ETIKET.get(a['arac'], a['arac'])}" + (f" — {a['neden'][:70]}" if a.get("neden") else "")


def ajan_adimlari(kart):
    plan = (kart.get("veri") or {}).get("plan") or {}
    adimlar = [("İsteği anla, dosyaları ve çıktıları belirle", _anla), ("İş planı hazırla (yapay zekâ planlayıcı)", _planla)]
    for n, a in enumerate(plan.get("adimlar") or []):
        adimlar.append((_etiket(a), _adim_fn(n)))
    adimlar.append(("Çıktıları yeniden açıp doğrula", _dogrula))
    return adimlar


# ---------------------------------------------------------------- yardımcılar
def _klasor(b):
    k = b.klasor() / "ara_sonuclar"
    k.mkdir(parents=True, exist_ok=True)
    return k


def _json_kodla(x):
    """Ara sonuç kaydı: Decimal ve tarih türlerini KAYIPSIZ saklar (6.2: default=str ile Decimal metne dönüşüyor, yeniden
    başlatmadan sonra rapor tutarları metin olarak yazılıyordu)."""
    from decimal import Decimal
    import datetime as _dt
    if isinstance(x, Decimal):
        return {"__ondalik__": str(x)}
    if isinstance(x, _dt.datetime):
        return {"__zaman__": x.isoformat()}
    if isinstance(x, _dt.date):
        return {"__tarih__": x.isoformat()}
    if isinstance(x, set):
        return sorted(x, key=str)
    return str(x)


def _json_coz(o):
    from decimal import Decimal
    import datetime as _dt
    if len(o) == 1:
        if "__ondalik__" in o:
            return Decimal(o["__ondalik__"])
        if "__tarih__" in o:
            return _dt.date.fromisoformat(o["__tarih__"])
        if "__zaman__" in o:
            return _dt.datetime.fromisoformat(o["__zaman__"])
    return o


def _degerler(b):
    if getattr(b, "_ajan_degerler", None) is None:
        d = {}
        for ad in b.veri.get("uretilen", []):
            f = _klasor(b) / f"{ad}.json"
            if f.exists():
                try:
                    d[ad] = json.loads(f.read_text(encoding="utf-8"), object_hook=_json_coz)
                except Exception:
                    log.warning("Ara sonuç okunamadı: %s", ad)
        b._ajan_degerler = d
    return b._ajan_degerler


def _sakla(b, ad, deger):
    (_klasor(b) / f"{ad}.json").write_text(json.dumps(deger, ensure_ascii=False, default=_json_kodla), encoding="utf-8")
    _degerler(b)[ad] = deger
    if ad not in b.veri.setdefault("uretilen", []):
        b.veri["uretilen"].append(ad)


def _maske(b):
    m = Maskeleyici(_kayitli_adlar(b.y))
    m.harita = dict(b.veri.get("maske") or {})
    return m


def _bulut(b):
    y = b.y
    try:
        if b.veri.get("yerel_zorunlu") or y.modlar.yerel_mi() or not bool(y.ayar.get("ajan_bulut_plan", True)):
            return None
        bl = y.bulut
        return bl if bl.mod() != "kapali" and bl.sirali() else None
    except Exception:
        return None


def _yerel(b):
    beyin = getattr(b.y, "beyin", None)
    if beyin is None or not beyin.kurulu_mu() or not bool(b.y.ayar.get("ajan_yerel_plan", True)):
        return None
    return lambda istem: beyin.sor(istem, "", azami=1100, sicaklik=0.1, zaman_asimi=int(b.y.ayar.get("ajan_yerel_sure") or 150))


def _tur(deger):
    if isinstance(deger, dict):
        return deger.get("tur") or "nesne"
    if isinstance(deger, list):
        return "dosyalar"
    return type(deger).__name__


# ---------------------------------------------------------------- 1) Anla
def _anla(b):
    from .gorev_yonetmeni import BilgiGerekli
    y, v, talimat = b.y, b.veri, b.kart["talimat"]
    verilen = [p for p in (v.get("dosya_secimi") or v.get("dosya_ipucu") or []) if p]
    bulunan, adet = ([(str(Path(p)), "kullanıcının verdiği dosya") for p in verilen if Path(p).exists()], len(verilen) or 1) if verilen \
        else dosyalari_coz(y, talimat)
    proje = proje_coz(y, talimat) if not bulunan or "proje" in talimat.lower() else None
    if proje and proje.get("guven") not in ("kesin", None) and not v.get("proje_onay"):
        b.bulgu("kontrol", f"Proje “{proje['ad']}” ad benzerliğiyle seçildi (kesin eşleşme değil).")
    istenen = istenen_ciktilar(talimat)
    dosya_gerek = any(k in talimat.lower() for k in ("bu ", "şu ", "su ", "dosya", "excel", "sunum", "tablo", "belge", "not", "veri"))
    if not bulunan and not proje and re.search(r"(?i)\bproje", talimat) and not re.search(r"(?i)\b(bu|şu|su) (dosya|excel|belge|sunum|tablo)", talimat):
        raise BilgiGerekli("Hangi projeyi kastettiğini kayıtlarda bulamadım. Proje adını söyler misin? (Panelde karta dosya yolunu da yazabilirsin.)")
    if not bulunan and not proje and dosya_gerek:
        raise BilgiGerekli("Hangi dosya üzerinde çalışacağımı belirleyemedim: açık bir pencere, istekte adı geçen ya da son incelediğim bir dosya "
                           "yok. Dosyayı aç ya da adını söyle; panelde karta dosya yolunu da yazabilirsin.")
    if adet >= 2 and len(bulunan) < adet:
        raise BilgiGerekli(f"Bu iş için {adet} dosya gerekiyor ama yalnız {len(bulunan)} tanesini belirleyebildim"
                           + (f" ({Path(bulunan[0][0]).name})" if bulunan else "") + ". Diğer dosyayı da açar ya da adını söyler misin?")
    v["dosyalar"] = [{"kimlik": f"dosya_{i}", "yol": yol, "nereden": nereden, "tur": DOSYA_UZ.get(Path(yol).suffix.lower(), "diger")}
                     for i, (yol, nereden) in enumerate(bulunan, 1)]
    for d in v["dosyalar"]:
        b.kaynak(Path(d["yol"]).name, d["yol"], tur=d["tur"], guven="kesin" if "verdiği" in d["nereden"] or "istekte" in d["nereden"] else "olası",
                 aciklama=f"{d['kimlik']} · {d['nereden']}")
    v["proje"] = {k: proje.get(k) for k in ("tur", "id", "ad", "guven")} if proje else None
    if proje:
        b.kart["proje_adi"], b.kart["proje_tur"], b.kart["proje_id"] = proje["ad"], proje["tur"], proje.get("id")
    v["istenen"] = istenen
    parca = [f"{len(bulunan)} dosya: " + ", ".join(Path(p).name for p, _ in bulunan)] if bulunan else []
    if proje:
        parca.append(f"proje: {proje['ad']}")
    parca.append("istenen: " + ", ".join(istenen))
    return "; ".join(parca)


# ---------------------------------------------------------------- 2) Planla
def _planla(b):
    from .gorev_yonetmeni import BilgiGerekli
    v = b.veri
    maske = _maske(b)
    yapi = [dosya_yapisi(d["yol"], d["kimlik"], maske) for d in v["dosyalar"]]
    bulut = _bulut(b)
    plan = plan_uret(bulut, b.kart["talimat"], yapi, yerel=_yerel(b), istenen=v["istenen"], proje=v.get("proje"), maske=maske)
    v["maske"] = maske.harita
    v["dosya_yapisi"] = yapi
    if not plan.get("adimlar"):
        raise BilgiGerekli("Bu isteği mevcut araçlarla yürütülebilir adımlara bölemedim. Ne üretmemi istediğini (ör. Word rapor, Excel "
                           "tablo, grafik) ve hangi dosyadan biraz daha açık söyler misin?")
    v["plan"] = {"amac": maske.ac(plan.get("amac") or ""), "adimlar": plan["adimlar"], "eksik_bilgi": [maske.ac(x) for x in plan.get("eksik_bilgi") or []]}
    yz = {"kaynak": plan["kaynak"], "model": plan.get("model"), "sure": plan.get("sure"), "duzeltme": plan.get("duzeltme", 0),
          "denemeler": plan.get("denemeler", []), "gonderilen": "anonim istek cümlesi + araç kataloğu + dosya yapısı (sayfa/sütun adı, satır sayısı)"
          if plan["kaynak"] not in ("kural", "yerel") else "hiçbir şey dışarı gönderilmedi"}
    v["yz"] = yz
    for x in v["plan"]["eksik_bilgi"]:
        b.bulgu("kontrol", f"Planlayıcının eksik bulduğu bilgi: {x}")
    if plan.get("kural_hatalari"):
        b.bulgu("kontrol", "Kural tabanlı planda uyarı: " + "; ".join(plan["kural_hatalari"][:3]))
    # kart adımlarını planla genişlet (doğrulama adımı sona kayar)
    yeni = [{"ad": _etiket(a), "durum": "bekliyor", "arac": a["arac"], "yz": False} for a in plan["adimlar"]]
    b.kart["adimlar"][BAS:BAS] = yeni
    b.kart["adimlar"][1]["yz"] = plan["kaynak"] not in ("kural",)
    ad = {"groq": "Groq", "nvidia": "NVIDIA", "gemini": "Gemini", "openrouter": "OpenRouter", "yerel": "yerel model", "kural": "ARYA kural tabanlı planlayıcı"}
    ozet = f"Plan: {ad.get(plan['kaynak'], plan['kaynak'])}"
    if plan.get("model") and plan["kaynak"] not in ("kural",):
        ozet += f" ({plan['model']}, {plan.get('sure')} sn" + (", 1 düzeltme" if plan.get("duzeltme") else "") + ")"
    ozet += f" · {len(plan['adimlar'])} adım: " + " → ".join(a["arac"] for a in plan["adimlar"])
    if plan["kaynak"] == "kural" and plan.get("denemeler"):
        ozet += " · bulut/yerel plan alınamadı: " + "; ".join(f"{d['saglayici']}: {d.get('hata') or ', '.join(d.get('hatalar') or [])}"
                                                               for d in plan["denemeler"][:3])[:200]
    return ozet


# ---------------------------------------------------------------- 3) Plan adımı
def _arac_baglami(b):
    v = b.veri
    c = AracBaglami(b.y, b.klasor(), {d["kimlik"]: d["yol"] for d in v.get("dosyalar", [])}, durdu=b.durdu)
    c.izin_ver(v.get("izinli") or [])
    c.kaynaklar = [{"ad": k.get("ad"), "yol": k.get("yol"), "tur": k.get("tur"), "aciklama": k.get("aciklama")} for k in b.kart["kaynaklar"] if k.get("yol")]
    c.sayac = int(v.get("sayac") or 0)
    return c


def _esitle(b, c, onceki_kaynak):
    for k in c.kaynaklar[onceki_kaynak:]:
        b.kaynak(k["ad"], k["yol"], tur=k.get("tur") or "dosya", guven="kesin", aciklama=k.get("aciklama"))
    b.cikti(c.ciktilar)
    for x in c.bulgular:
        b.bulgu(x.get("seviye", "bilgi"), x.get("metin", ""), x.get("kaynak"))
    b.veri["izinli"] = sorted(c.izinli)[:3000]
    b.veri["sayac"] = c.sayac


def _hazirla_girdi(adim, degerler):
    """Yazıcı adımlarda üretilmemiş (başarısız) içerik referanslarını atar; diğerlerinde dokunmaz."""
    g = dict(adim.get("girdi") or {})
    atilan = []
    for alan in ("icerik", "tablolar"):
        if adim["arac"] in ("rapor_yaz", "excel_yaz") and isinstance(g.get(alan), list):
            kalan = []
            for x in g[alan]:
                if isinstance(x, str) and x.startswith("$") and x[1:] not in degerler:
                    atilan.append(x)
                else:
                    kalan.append(x)
            g[alan] = kalan
    return dict(adim, girdi=g), atilan


def _alternatif(adim):
    """Aracın alternatifi için girdi uyarlaması; yoksa None."""
    ad = adim["arac"]
    g = adim.get("girdi") or {}
    if ad == "excel_oku":
        return {"arac": "csv_oku", "girdi": {"dosya": g.get("dosya")}}
    if ad == "rapor_yaz":
        return {"arac": "excel_yaz", "girdi": {"ad": g.get("baslik") or "rapor", "tablolar": g.get("icerik")}}
    if ad == "grafik_olustur" and g.get("tur") not in (None, "cubuk"):
        return {"arac": "grafik_olustur", "girdi": dict(g, tur="cubuk")}
    if ad == "tablo_karsilastir" and (g.get("anahtar") or g.get("deger")):
        return {"arac": "tablo_karsilastir", "girdi": {"a": g.get("a"), "b": g.get("b")}}
    return None


def _yeniden_planla(b, n, hata, degerler):
    """Bulut açıksa ve daha önce yapılmadıysa kalan işi, eldeki çıktılarla yeniden planlatır."""
    v = b.veri
    bulut = _bulut(b)
    if v.get("yeniden_planlandi") or bulut is None:
        return False
    v["yeniden_planlandi"] = True
    maske = _maske(b)
    adim = v["plan"]["adimlar"][n]
    mevcut = {ad: _tur(d) for ad, d in degerler.items()}
    kalan = v["plan"]["adimlar"][n + 1:]
    p = plan_uret(bulut, b.kart["talimat"], v.get("dosya_yapisi") or [], istenen=v["istenen"], proje=v.get("proje"), maske=maske,
                  kural=False, mevcut=mevcut,
                  ek_not=f"YENİDEN PLANLAMA: '{adim['arac']}' adımı başarısız oldu ({maske.maskele(str(hata))[:160]}). Kalan plan şuydu: "
                         f"{maske.maskele(json.dumps(kalan, ensure_ascii=False))[:1500]}. Yalnız KALAN işi, eldeki çıktıları kullanarak "
                         "planla; tamamlanmış dosya yazma adımlarını TEKRARLAMA.")  # 6.2 (B05): kalan plan da maskelenir
    v["maske"] = maske.harita
    # 6.2 (B18): önceki adımlarda başarıyla yazılmış rapor/Excel yeniden yazılmaz (üzerine yazma + çift kayıt oluyordu)
    yazilmis = {json.dumps([a["arac"], a.get("girdi")], sort_keys=True, ensure_ascii=False, default=str)
                for a in v["plan"]["adimlar"][:n] if a["arac"] in ("rapor_yaz", "excel_yaz") and a.get("cikti") in degerler}
    if p.get("adimlar"):
        once = len(p["adimlar"])
        p["adimlar"] = [a for a in p["adimlar"] if not (a["arac"] in ("rapor_yaz", "excel_yaz") and
                        (json.dumps([a["arac"], a.get("girdi")], sort_keys=True, ensure_ascii=False, default=str) in yazilmis))]
        if len(p["adimlar"]) < once:
            b.bulgu("bilgi", f"Yeniden planda {once - len(p['adimlar'])} rapor yazma adımı, rapor zaten üretildiği için çıkarıldı.")
    if not p.get("adimlar"):
        return False
    v["plan"]["adimlar"] = v["plan"]["adimlar"][:n + 1] + p["adimlar"]
    yeni = [{"ad": _etiket(a), "durum": "bekliyor", "arac": a["arac"], "yz": False} for a in p["adimlar"]]
    b.kart["adimlar"][BAS + n + 1:BAS + n + 1 + len(kalan)] = yeni
    v["yz"].setdefault("yeniden_plan", []).append({"adim": n + 1, "kaynak": p["kaynak"], "model": p.get("model"), "sure": p.get("sure")})
    b.bulgu("bilgi", f"{n + 1}. adım başarısız oldu; kalan iş {p['kaynak']} ile yeniden planlandı ({len(p['adimlar'])} adım).")
    return True


def _adim_fn(n):
    def calis(b):
        v = b.veri
        adim = v["plan"]["adimlar"][n]
        degerler = _degerler(b)
        maske = _maske(b)
        c = _arac_baglami(b)
        bas_kaynak = len(c.kaynaklar)
        adim2, atilan = _hazirla_girdi(adim, degerler)
        if adim["arac"] in ("rapor_yaz", "excel_yaz"):
            alan = "icerik" if adim["arac"] == "rapor_yaz" else "tablolar"
            kalan = [x for x in (adim2["girdi"].get(alan) or []) if isinstance(x, str) and x.startswith("$")]
            if not kalan:  # planın verdiği içeriklerin hiçbiri üretilemedi: üretilmiş bütün analiz/tablo/grafikler rapora girer
                hazir = [f"${ad}" for ad in b.veri.get("uretilen", []) if isinstance(degerler.get(ad), dict) and
                         degerler[ad].get("tur") in ("analiz", "tablo", "grafik")]
                if hazir:
                    adim2["girdi"][alan] = hazir
                    b.bulgu("kontrol", "Plandaki rapor içeriği üretilemediği için elde edilen bütün sonuçlar rapora kondu: " + ", ".join(hazir))
        if adim["arac"] == "rapor_yaz":
            adim2["girdi"]["yz_notu"] = _yontem_notu(b)
        denenen = []
        for deneme in [adim2] + ([_alternatif(adim2)] if _alternatif(adim2) else []):
            try:
                cikti, arac = adimi_calistir(c, deneme, degerler, maske)
            except AracHatasi as e:
                denenen.append(f"{deneme['arac']}: {e}")
                continue
            _sakla(b, adim["cikti"], cikti)
            _esitle(b, c, bas_kaynak)
            notu = f" (alternatif araç: {arac})" if arac != adim["arac"] or deneme is not adim2 else ""
            if atilan:
                notu += f" · üretilemeyen içerik atlandı: {', '.join(atilan)}"
                b.bulgu("kontrol", f"Rapora şu ara sonuçlar konamadı (önceki adım başarısız): {', '.join(atilan)}")
            return f"{_ozet(cikti)}{notu}"
        hata = " | ".join(denenen)[:300]
        _esitle(b, c, bas_kaynak)
        if _yeniden_planla(b, n, hata, degerler):
            return (f"başarısız: {hata} → kalan iş yeniden planlandı", "atlandi")
        b.bulgu("kontrol", f"{n + 1}. adım ({adim['arac']}) yapılamadı: {hata}")
        return (f"yapılamadı: {hata}", "atlandi")
    return calis


def _yontem_notu(b):
    yz = b.veri.get("yz") or {}
    kaynak = yz.get("kaynak")
    ad = {"groq": "Groq", "nvidia": "NVIDIA", "gemini": "Gemini", "openrouter": "OpenRouter"}.get(kaynak)
    if ad:
        bas = f"İş planı {ad} ({yz.get('model')}) tarafından hazırlandı; plana yalnız anonimleştirilmiş istek cümlesi ve dosyaların yapısı " \
              "(sayfa/sütun adları, satır sayıları) gönderildi, dosya içeriği gönderilmedi."
    elif kaynak == "yerel":
        bas = "İş planı bilgisayardaki yerel modelle hazırlandı; hiçbir veri dışarı gönderilmedi."
    else:
        bas = "İş planı ARYA'nın kural tabanlı planlayıcısıyla hazırlandı; yapay zekâ kullanılmadı."
    return bas + " Bütün okuma, hesaplama, karşılaştırma ve grafikler bilgisayarda Python araçlarıyla, kaynak dosyalardaki gerçek " \
                 "değerlerden yapıldı; boş ya da okunamayan değerler tahmin edilmedi. Kaynak dosyalar değiştirilmedi."


# ---------------------------------------------------------------- 4) Doğrula
def _dogrula(b):
    from .belge_yaz import dogrula
    k = b.kart
    gecerli = []
    for c in k["ciktilar"]:
        if not c.get("yol"):  # 6.2 (B25): üretilemeyen biçim (yol=None) Path('')='.' olup 'doğrulandı' sayılıyordu
            c["dogrulandi"] = False
            continue
        p = Path(c.get("yol"))
        if not p.exists() or p.is_dir():
            c["dogrulandi"] = False
            continue
        try:
            dogrula(p)
            c["dogrulandi"] = True
            gecerli.append(p)
        except Exception as e:
            c["dogrulandi"] = False
            b.bulgu("kritik", f"{p.name} yeniden açılamadı: {type(e).__name__}")
    turler = {p.suffix.lower().lstrip(".") for p in gecerli}
    eksik = [t for t in b.veri.get("istenen", []) if t in ("docx", "xlsx", "pdf") and t not in turler]
    grafikler = [x for x in _degerler(b).values() if isinstance(x, dict) and x.get("tur") == "grafik"]
    grafikler += [g for x in _degerler(b).values() if isinstance(x, dict) and x.get("tur") == "analiz" for g in x.get("grafikler") or []]
    if "grafik" in b.veri.get("istenen", []) and not grafikler:
        eksik.append("grafik")
    for g in grafikler:
        if g.get("png") and Path(g["png"]).exists():
            k["ciktilar"].append({"tur": "png", "yol": g["png"], "dogrulandi": True, "aciklama": g.get("baslik")}) \
                if not any(c.get("yol") == g["png"] for c in k["ciktilar"]) else None
    for t in eksik:
        b.bulgu("kontrol", f"İstenen {t.upper()} çıktısı üretilemedi.")
    adimlar = [a for a in k["adimlar"][BAS:-1]]
    atlanan = sum(1 for a in adimlar if a["durum"] == "atlandi")
    yz = b.veri.get("yz") or {}
    plan_ad = {"groq": "Groq", "nvidia": "NVIDIA", "gemini": "Gemini", "openrouter": "OpenRouter", "yerel": "yerel model",
               "kural": "kural tabanlı planlayıcı"}.get(yz.get("kaynak"), yz.get("kaynak"))
    # 6.2 Kalite Denetçisi: ayrı aşama; yapay zekâya sorulmaz, Python ile yeniden okuma/yeniden hesaplama
    try:
        from .kalite_denetcisi import denetle
        kd = denetle(k["ciktilar"], _degerler(b), b.veri.get("istenen", []), [x for x in k.get("kaynaklar", []) if x.get("yol")],
                     [a["durum"] for a in adimlar])
    except Exception as e:
        log.exception("Kalite denetçisi")
        kd = {"etiket": "Tamamlandı ama bazı kontroller eksik", "kontroller": [], "ozet": f"kalite denetçisi çalışmadı ({type(e).__name__})"}
    if eksik and kd["etiket"] in ("Tamamlandı ve doğrulandı", "Tamamlandı ama bazı kontroller eksik"):
        kd["etiket"] = "Kısmen tamamlandı"
    k["kalite"] = kd
    k["durum_etiketi"] = kd["etiket"]
    b.veri["kalite"] = kd  # kart sözlüğü veritabanına sütun sütun yazılıyor; kalıcı alan veri içinde
    b.veri["durum_etiketi"] = kd["etiket"]
    for x in kd["kontroller"]:
        if x["sonuc"] == "kaldi":
            b.bulgu("kritik" if x["kritik"] else "kontrol", f"Kalite denetimi KALDI: {x['ad']} — {x['ayrinti']}")
    try:
        (b.klasor() / "kalite_denetimi.json").write_text(json.dumps(kd, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass
    k["sonuc"] = (f"{kd['etiket']}. Plan {plan_ad} ile hazırlandı; {len(adimlar) - atlanan}/{len(adimlar)} adım Python araçlarıyla yürütüldü"
                  + (f", {atlanan} adım yapılamadı" if atlanan else "") + f"; {len(gecerli)} dosya yeniden açılıp doğrulandı"
                  + (f"; eksik çıktı: {', '.join(eksik)}" if eksik else "") + f". Kalite denetimi: {kd['ozet'].split(' — ', 1)[-1]}.")
    if gecerli:
        k["sonraki"] = "Dosyalar görev klasöründe: " + str(b.klasor())
    yontem = {"talimat": k["talimat"], "plan": b.veri.get("plan"), "yz": yz, "dosyalar": b.veri.get("dosyalar"),
              "adimlar": [{"ad": a["ad"], "durum": a["durum"], "arac": a.get("arac"), "ozet": a.get("ozet")} for a in k["adimlar"]],
              "ciktilar": [str(p) for p in gecerli]}
    (b.klasor() / "ajan_plani.json").write_text(json.dumps(yontem, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return f"{kd['etiket']} · {len(gecerli)} dosya doğrulandı" + (f"; eksik: {', '.join(eksik)}" if eksik else "") + \
        f" · denetim: {kd['ozet'].split(' — ', 1)[-1]}"
