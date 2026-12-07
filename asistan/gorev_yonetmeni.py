"""ARYA 6 — Görev Yönetmeni: kapsamlı bir işi adımlara bölen, kaynakları bulan, güvenli işlemleri yapan, GERÇEK
dosyalar üreten, sonucu denetleyen ve sunan iş akışı sistemi.

Akış: Planlayıcı → Kaynak Bulucu → Uygulayıcı → Kontrolcü → Sonuç Sunucu (büyük model gerekmez; Python işlevleri).
* Her iş bir GÖREV KARTIDIR (gorev_kartlari tablosu): ad, proje, talimat, kaynaklar, adımlar, devam eden adım,
  tamamlanan işlemler, üretilen dosyalar, kontrol gerektiren bulgular, sonuç, sonraki adım.
* Her adımdan sonra kart diske yazılır; program kapanırsa tamamlanan adımlar kaybolmaz. Yarım kalan iş açılışta
  KENDİLİĞİNDEN sürdürülmez: "durduruldu" olur, kullanıcı "devam et" deyince kaldığı adımdan sürer.
* Yalnız GÜVENLİ işlemler yapılır: dosya okuma, karşılaştırma, rapor/taslak yazma (ARYA'nın kendi rapor klasörüne).
  Kaynak dosyalar değiştirilmez, taşınmaz, silinmez; hiçbir şey yayınlanmaz ya da gönderilmez.
* Üretilen her dosya geri okunarak doğrulanır; üretilemeyen dosya "üretildi" diye gösterilmez.
* Tek iş parçacığı, düşük öncelik: sesli komutlar ve hatırlatmalar çalışmaya devam eder."""

import calendar
import datetime as dt
import json
import logging
import queue
import re
import threading
import time
import traceback
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.gorev_yonetmeni")

TABLO = """CREATE TABLE IF NOT EXISTS gorev_kartlari (
  id INTEGER PRIMARY KEY, ad TEXT NOT NULL, sablon TEXT, proje_adi TEXT, proje_tur TEXT, proje_id INTEGER, talimat TEXT,
  durum TEXT DEFAULT 'sirada', adimlar TEXT DEFAULT '[]', aktif_adim INTEGER DEFAULT 0, ilerleme REAL DEFAULT 0,
  kaynaklar TEXT DEFAULT '[]', ciktilar TEXT DEFAULT '[]', bulgular TEXT DEFAULT '[]', islemler TEXT DEFAULT '[]',
  sonuc TEXT, sonraki TEXT, veri TEXT DEFAULT '{}', klasor TEXT, hata TEXT, olusturma TEXT, guncelleme TEXT, bitis TEXT,
  silindi INTEGER DEFAULT 0)"""
DURUM_ADI = {"sirada": "sırada", "calisiyor": "çalışıyor", "durduruldu": "durduruldu", "tamamlandi": "tamamlandı",
             "hata": "hata", "iptal": "iptal edildi", "bilgi_bekliyor": "bilgi bekliyor"}
JSON_ALAN = ("adimlar", "kaynaklar", "ciktilar", "bulgular", "islemler", "veri")


def _simdi():
    return dt.datetime.now().isoformat(timespec="seconds")


def _tarih(ts):
    try:
        return dt.datetime.fromtimestamp(ts).strftime("%d.%m.%Y")
    except Exception:
        return ""


class Durduruldu(Exception):
    pass


class BilgiGerekli(Exception):
    """İş, kullanıcıdan bilgi olmadan sürdürülemez (ör. proje bulunamadı)."""


# ================================================================ Şablon seçimi (Planlayıcı)
SABLONLAR = {
    "icerik_takvimi": "Sosyal medya içerik takvimi",
    "fuar_kontrol": "Fuar hazırlık kontrolü",
    "katalog_hazirlik": "Katalog hazırlık dosyası",
    "proje_raporu": "Proje inceleme / ilerleme raporu",
    "belge_kontrol": "Yayın / teslim kontrolü",
    "karsilastirma": "Teknik belge karşılaştırma tablosu",
    "toplanti_kararlari": "Toplantı kararları belgesi",
    "claude_prompt": "Claude / Codex talimatı",
    "ajan": "Serbest görev (yapay zekâ planlı)",
}


def sablon_sec(talimat):
    s = " " + sade(talimat) + " "
    if re.search(r"sosyal medya|icerik takvim|icerik plan|paylasim plan|post plan", s) and re.search(r"plan|takvim|hazirla", s):
        return "icerik_takvimi"
    if re.search(r"(prompt|talimat|istem)", s) and re.search(r"claude|codex|chatgpt|yapay zeka", s):
        return "claude_prompt"
    if re.search(r"karsilastirma tablo|karsilastir", s) and re.search(r"teknik|belge|foy|tds|katalog|urun", s):
        return "karsilastirma"
    if re.search(r"toplanti", s) and re.search(r"karar|tutanak", s):
        return "toplanti_kararlari"
    if "katalog" in s and re.search(r"hazirlig|hazirlik|basla|yeni katalog", s):
        return "katalog_hazirlik"
    if re.search(r"fuar|expo|stand|panel", s) and re.search(r"hazirlik|eksik|kontrol|baski|panel|teslim|kart", s):
        return "fuar_kontrol"
    if re.search(r"(yayin|teslim|baski) kontrol|denetle|kontrol et|kontrol listesi", s):
        return "belge_kontrol"
    if re.search(r"rapor|incele|son durum|ilerleme|nerede kal|ozetle|durumu", s):
        return "proje_raporu"
    return None


def is_adi(sablon, talimat, proje=None):
    if sablon == "ajan":
        t = re.sub(r"\s+", " ", talimat or "").strip().rstrip(".")
        return (t[:70] + "…") if len(t) > 70 else (t or SABLONLAR["ajan"])
    p = f"{proje} — " if proje else ""
    return f"{p}{SABLONLAR.get(sablon, 'Görev')}"


# ================================================================ Bağlam
class Baglam:
    def __init__(self, ym, kart):
        self.ym = ym
        self.y = ym.y
        self.kart = kart
        self.veri = kart["veri"]

    def durdu(self):
        return self.ym._dur.get(self.kart["id"], False)

    def kontrol(self):
        if self.durdu():
            raise Durduruldu()

    def islem(self, metin):
        self.kart["islemler"].append({"zaman": _simdi(), "metin": metin})

    def kaynak(self, ad, yol=None, tur="dosya", guven="kesin", aciklama=None):
        if yol and any(k.get("yol") == yol for k in self.kart["kaynaklar"]):
            return
        self.kart["kaynaklar"].append({"ad": ad, "yol": yol, "tur": tur, "guven": guven, "aciklama": aciklama})

    def bulgu(self, seviye, metin, kaynak=None):
        self.kart["bulgular"].append({"seviye": seviye, "metin": metin, "kaynak": kaynak})

    def cikti(self, sonuclar):
        """6.2 (B18): aynı yol ikinci kez eklenmez (yeniden planlama/yeniden deneme çift kayıt üretmesin); son durum güncellenir."""
        for r in sonuclar:
            yol = r.get("yol") if isinstance(r, dict) else None
            eski = next((x for x in self.kart["ciktilar"] if yol and x.get("yol") == yol), None)
            if eski is not None:
                eski.update(r)
            else:
                self.kart["ciktilar"].append(r)

    def klasor(self):
        if not self.kart.get("klasor"):
            from .yollar import KOK
            from .belge_yaz import guvenli_ad
            k = KOK / "raporlar" / "gorevler" / f"{dt.datetime.now():%Y-%m-%d_%H%M}_{guvenli_ad(self.kart['ad'], 50)}"
            k.mkdir(parents=True, exist_ok=True)
            self.kart["klasor"] = str(k)
        return Path(self.kart["klasor"])

    def ara_ilerleme(self, oran):
        self.ym._ilerleme_yaz(self.kart, oran)


# ================================================================ Görev Yönetmeni
class GorevYonetmeni:
    def __init__(self, yonetici):
        self.y = yonetici
        self.v = yonetici.v
        self._kilit = threading.RLock()
        self._kuyruk = queue.Queue()
        self._dur = {}
        self._calisan = None
        self.v.db.execute(TABLO)
        self.v.db.commit()
        try:
            from .kule import kurallari_hazirla
            kurallari_hazirla(self.v)
        except Exception:
            log.exception("Proje kuralları tablosu hazırlanamadı")
        # Açılış: yarım kalan işler kendiliğinden sürdürülmez
        for k in self.v.sorgu("SELECT id FROM gorev_kartlari WHERE durum IN ('calisiyor','sirada') AND silindi=0"):
            self.v.calistir("UPDATE gorev_kartlari SET durum='durduruldu', sonraki=?, guncelleme=? WHERE id=?",
                            ("ARYA kapandığında yarım kaldı. Tamamlanan adımlar duruyor; 'devam et' dersen kaldığı adımdan "
                             "sürer.", _simdi(), k["id"]))
        threading.Thread(target=self._dongu, daemon=True, name="gorev-yonetmeni").start()

    # ---------------- kayıt
    def getir(self, kid):
        r = self.v.sorgu("SELECT * FROM gorev_kartlari WHERE id=? AND silindi=0", (kid,))
        if not r:
            return None
        k = dict(r[0])
        for a in JSON_ALAN:
            try:
                k[a] = json.loads(k.get(a) or ("{}" if a == "veri" else "[]"))
            except Exception:
                k[a] = {} if a == "veri" else []
        return k

    def liste(self, sinir=50):
        sonuc = []
        for r in self.v.sorgu("SELECT id FROM gorev_kartlari WHERE silindi=0 ORDER BY id DESC LIMIT ?", (sinir,)):
            k = self.getir(r["id"])
            k.pop("veri", None)
            sonuc.append(k)
        return sonuc

    def _yaz(self, k):
        k["guncelleme"] = _simdi()
        with self._kilit:
            self.v.calistir("UPDATE gorev_kartlari SET ad=?, sablon=?, proje_adi=?, proje_tur=?, proje_id=?, durum=?, adimlar=?, "
                            "aktif_adim=?, ilerleme=?, kaynaklar=?, ciktilar=?, bulgular=?, islemler=?, sonuc=?, sonraki=?, "
                            "veri=?, klasor=?, hata=?, guncelleme=?, bitis=? WHERE id=?",
                            (k["ad"], k["sablon"], k.get("proje_adi"), k.get("proje_tur"), k.get("proje_id"), k["durum"],
                             json.dumps(k["adimlar"], ensure_ascii=False), k.get("aktif_adim", 0), k.get("ilerleme", 0),
                             json.dumps(k["kaynaklar"], ensure_ascii=False, default=str),
                             json.dumps(k["ciktilar"], ensure_ascii=False, default=str),
                             json.dumps(k["bulgular"], ensure_ascii=False, default=str),
                             json.dumps(k["islemler"][-200:], ensure_ascii=False, default=str), k.get("sonuc"), k.get("sonraki"),
                             json.dumps(k["veri"], ensure_ascii=False, default=str), k.get("klasor"), k.get("hata"),
                             k["guncelleme"], k.get("bitis"), k["id"]))

    def _ilerleme_yaz(self, k, ara_oran):
        n = len(k["adimlar"]) or 1
        k["ilerleme"] = round(min(1.0, (k.get("aktif_adim", 0) + ara_oran) / n), 3)
        self._yaz(k)

    # ---------------- başlat / durdur / devam / iptal
    def baslat(self, talimat, sablon=None, proje=None, ek=None):
        sablon = sablon or sablon_sec(talimat)
        if not sablon:
            return None
        adimlar = [{"ad": ad, "durum": "bekliyor"} for ad, _ in adim_listesi({"sablon": sablon, "veri": {}})]
        simdi = _simdi()
        with self.v._kilit:
            imlec = self.v.db.execute("INSERT INTO gorev_kartlari (ad, sablon, talimat, durum, adimlar, veri, olusturma, guncelleme) "
                                      "VALUES (?,?,?,?,?,?,?,?)", (is_adi(sablon, talimat, proje), sablon, talimat, "sirada",
                                                                   json.dumps(adimlar, ensure_ascii=False),
                                                                   json.dumps(dict(ek or {}, proje_ipucu=proje), ensure_ascii=False),
                                                                   simdi, simdi))
            self.v.db.commit()
            kid = imlec.lastrowid
        self._kuyruk.put(kid)
        log.info("Görev kartı açıldı: #%s (%s)", kid, sablon)
        return kid

    def durdur(self, kid=None):
        kid = kid or self._calisan or self._son_aktif()
        if not kid:
            return None
        self._dur[kid] = True
        k = self.getir(kid)
        if k and k["durum"] == "sirada":
            k["durum"] = "durduruldu"
            k["sonraki"] = "Durdurdun; 'devam et' dersen başlar."
            self._yaz(k)
        return kid

    def devam(self, kid=None):
        kid = kid or self._son(("durduruldu", "hata", "bilgi_bekliyor"))
        if not kid:
            return None
        k = self.getir(kid)
        if k["durum"] not in ("durduruldu", "hata", "bilgi_bekliyor"):
            return None
        self._dur.pop(kid, None)
        k["durum"] = "sirada"
        k["hata"] = None
        for a in k["adimlar"]:
            if a["durum"] in ("calisiyor", "hata"):
                a["durum"] = "bekliyor"
        self._yaz(k)
        self._kuyruk.put(kid)
        return kid

    def iptal(self, kid):
        self._dur[kid] = True
        k = self.getir(kid)
        if k and k["durum"] != "tamamlandi":
            k["durum"] = "iptal"
            self._yaz(k)
        return bool(k)

    def bilgi_ver(self, kid, **bilgi):
        k = self.getir(kid)
        if not k:
            return None
        k["veri"].update(bilgi)
        self._yaz(k)
        return self.devam(kid)

    def _son_aktif(self):
        r = self.v.sorgu("SELECT id FROM gorev_kartlari WHERE durum IN ('calisiyor','sirada') AND silindi=0 ORDER BY id DESC LIMIT 1")
        return r[0]["id"] if r else None

    def _son(self, durumlar):
        r = self.v.sorgu(f"SELECT id FROM gorev_kartlari WHERE durum IN ({','.join('?' * len(durumlar))}) AND silindi=0 "
                         "ORDER BY id DESC LIMIT 1", tuple(durumlar))
        return r[0]["id"] if r else None

    # ---------------- yürütme
    def _dongu(self):
        while True:
            kid = self._kuyruk.get()
            try:
                self.calistir(kid)
            except Exception:
                log.exception("Görev kartı çalıştırılamadı: #%s", kid)

    def calistir(self, kid):
        """Kartı kaldığı adımdan sonuna kadar yürütür (testler doğrudan çağırabilir)."""
        k = self.getir(kid)
        if not k or k["durum"] not in ("sirada",):
            return k
        if self._dur.get(kid):
            return k
        self._calisan = kid
        k["durum"] = "calisiyor"
        self._yaz(k)
        b = Baglam(self, k)
        adimlar = adim_listesi(k)
        try:
            i = 0
            while i < len(adimlar):
                ad, fn = adimlar[i]
                if k["adimlar"][i]["durum"] in ("tamam", "atlandi"):
                    i += 1
                    continue
                b.kontrol()
                k["aktif_adim"] = i
                k["adimlar"][i].update(durum="calisiyor", baslangic=_simdi())
                self._ilerleme_yaz(k, 0)
                ozet = fn(b)
                durum = "tamam"
                if isinstance(ozet, tuple):  # (özet, durum): ajan adımı atlanmış olabilir
                    ozet, durum = ozet
                k["adimlar"][i].update(durum=durum, bitis=_simdi(), ozet=(ozet or "")[:400])
                k["aktif_adim"] = i + 1
                b.islem(f"{ad}: {ozet or 'tamam'}")
                self._ilerleme_yaz(k, 0)
                adimlar = adim_listesi(k)  # ajan: plan oluşunca adım listesi genişler
                i += 1
                time.sleep(0.05)
            k["durum"] = "tamamlandi"
            k["bitis"] = _simdi()
            k["ilerleme"] = 1.0
            self._yaz(k)
            self._haber(k)
        except Durduruldu:
            k["durum"] = "iptal" if self.getir(kid)["durum"] == "iptal" else "durduruldu"
            k["sonraki"] = k.get("sonraki") or "Durdurdun. Tamamlanan adımlar duruyor; 'devam et' dersen kaldığı yerden sürer."
            for a in k["adimlar"]:
                if a["durum"] == "calisiyor":
                    a["durum"] = "bekliyor"
            self._yaz(k)
        except BilgiGerekli as e:
            k["durum"] = "bilgi_bekliyor"
            k["sonraki"] = str(e)
            for a in k["adimlar"]:
                if a["durum"] == "calisiyor":
                    a["durum"] = "bekliyor"
            self._yaz(k)
            self._haber(k)
        except Exception as e:
            log.warning("Görev adımı hata verdi: #%s %s", kid, type(e).__name__)
            log.debug(traceback.format_exc())
            k["durum"] = "hata"
            k["hata"] = f"{type(e).__name__}: {str(e)[:200]}"
            for a in k["adimlar"]:
                if a["durum"] == "calisiyor":
                    a["durum"] = "hata"
            k["sonraki"] = "Bir adım hata verdi; ayrıntı kartta. 'devam et' dersen o adımı yeniden dener."
            self._yaz(k)
            self._haber(k)
        finally:
            self._calisan = None
            self._dur.pop(kid, None)
        return self.getir(kid)

    def _haber(self, k):
        try:
            if k["durum"] == "tamamlandi":
                n = sum(1 for c in k["ciktilar"] if c.get("dogrulandi"))
                m = f"{k['ad']} hazır: {n} dosya üretildi" + (f", {sum(1 for b in k['bulgular'] if b['seviye'] in ('kritik', 'kontrol'))} "
                                                               "konu kontrol bekliyor" if k["bulgular"] else "") + ". Panelde Görev Yönetmeni'nde."
            elif k["durum"] == "bilgi_bekliyor":
                m = f"{k['ad']}: {k['sonraki']}"
            else:
                m = f"{k['ad']} tamamlanamadı: {k.get('hata') or k.get('sonraki')}"
            self.y._bildir(m, "onemli")
        except Exception:
            pass

    def ozet_metin(self, k):
        if not k:
            return "Görev kartı bulunamadı."
        n = len(k["adimlar"])
        bitti = sum(1 for a in k["adimlar"] if a["durum"] == "tamam")
        m = f"{k['ad']}: {DURUM_ADI.get(k['durum'], k['durum'])}, {bitti}/{n} adım."
        if k["durum"] == "calisiyor" and k.get("aktif_adim", 0) < n:
            m += f" Şu an: {k['adimlar'][k['aktif_adim']]['ad']}."
        if k.get("sonuc"):
            m += " " + k["sonuc"]
        if k.get("sonraki") and k["durum"] != "tamamlandi":
            m += " " + k["sonraki"]
        return m


# ================================================================ Ortak adımlar
def _proje_bul(b, gerekli=True, tur=None):
    if b.veri.get("hedef"):
        return b.veri["hedef"]
    from .proje_beyni import ProjeBeyni
    pb = ProjeBeyni(b.y)
    ipucu = b.veri.get("proje_secimi") or b.veri.get("proje_ipucu") or b.kart["talimat"]
    h = pb.bul(ipucu, tur=tur)
    if not h:
        if gerekli:
            raise BilgiGerekli("Hangi projeyi kastettiğini kayıtlarda bulamadım. Proje adını ya da klasörünü söyler misin? "
                               "(Panelde karttaki 'Proje seç' alanına da yazabilirsin.)")
        return None
    h = {k: v for k, v in h.items() if k != "kayit"} | {"kayit": {k: v for k, v in (h.get("kayit") or {}).items()
                                                                  if isinstance(v, (str, int, float, type(None)))}}
    b.veri["hedef"] = h
    b.kart["proje_adi"] = h["ad"]
    b.kart["proje_tur"] = h["tur"]
    b.kart["proje_id"] = h["id"] if h["tur"] == "proje" else None
    b.kart["ad"] = is_adi(b.kart["sablon"], b.kart["talimat"], h["ad"])
    if h.get("guven") != "kesin":
        b.bulgu("kontrol", f"Projeyi “{h['ad']}” olarak eşleştirdim ama emin değilim. Diğer adaylar: " +
                ", ".join(a["ad"] for a in h.get("adaylar", [])[1:4]), "Proje Beyni")
    return h


def _harita(b, dosya_azami=400):
    if b.veri.get("harita_ozet"):
        return b.veri["harita_ozet"]
    from .proje_beyni import ProjeBeyni
    h = ProjeBeyni(b.y).harita(b.veri["hedef"], dosya_azami=dosya_azami, durdu=b.durdu)

    def kisa(d):
        return {"yol": d["yol"], "ad": d["ad"], "uz": d["uz"], "mtime": d.get("mtime"), "guven": d.get("guven")}
    oz = {k: h[k] for k in ("ad", "tur", "kurum", "klasorler", "dosya_sayisi", "kararlar", "acik_gorevler", "tamamlanan",
                            "teknik", "gelistirme", "gorev_kartlari", "kurallar", "onayli")}
    for k in ("son_degisen", "teslim_ipucu", "gorseller", "videolar", "belgeler"):
        oz[k] = [kisa(d) for d in h[k]]
    oz["surumler"] = [{"son": kisa(s["son"]), "eskiler": [kisa(e) for e in s["eskiler"]]} for s in h["surumler"]]
    oz["dosyalar"] = [kisa(d) for d in h["dosyalar"][:dosya_azami]]
    b.veri["harita_ozet"] = oz
    for kl in h["klasorler"]:
        b.kaynak(Path(kl["yol"]).name, kl["yol"], "klasör", kl["guven"])
    return oz


def _dogrula_ve_sun(b):
    """Kontrolcü + Sonuç Sunucu: üretilen dosyaları yeniden okur; doğrulanmayanı 'üretilmedi' sayar."""
    from .belge_yaz import dogrula
    tamam, olmayan = [], []
    for c in b.kart["ciktilar"]:
        if not c.get("yol"):
            olmayan.append(c)
            continue
        try:
            bilgi = dogrula(c["yol"])
            c["dogrulandi"] = True
            c["bilgi"] = bilgi
            tamam.append(c)
        except Exception as e:
            c["dogrulandi"] = False
            c["not"] = str(e)[:120]
            olmayan.append(c)
    b.kart["sonuc"] = (f"{len(tamam)} dosya üretildi ve açılarak doğrulandı" +
                       (f"; {len(olmayan)} biçim üretilemedi ({', '.join((c.get('tur') or '?') + ': ' + (c.get('not') or '') for c in olmayan)[:200]})"
                        if olmayan else "") + f". {len(b.kart['kaynaklar'])} kaynak kullanıldı.")
    kontrol = [x for x in b.kart["bulgular"] if x["seviye"] in ("kritik", "kontrol")]
    if not b.kart.get("sonraki"):
        b.kart["sonraki"] = ("Kontrol bekleyen konuları gözden geçir: " + "; ".join(x["metin"][:80] for x in kontrol[:3])) if kontrol \
            else "Dosyayı aç, gözden geçir; uygun bulursan düzenleyip kullan."
    return b.kart["sonuc"]


def _kaynak_blogu(b):
    return {"t": "kaynaklar", "ogeler": [{"ad": k["ad"], "yol": k.get("yol"), "aciklama": " · ".join(
        x for x in (k.get("tur"), k.get("guven") if k.get("guven") != "kesin" else None, k.get("aciklama")) if x)}
        for k in b.kart["kaynaklar"][:120]]}


def _kapak(b, alt):
    return {"t": "kapak", "baslik": b.kart["ad"], "alt": alt, "tarih": dt.datetime.now().strftime("%d.%m.%Y %H:%M"),
            "hazirlayan": "ARYA Görev Yönetmeni (taslak — kontrol et)",
            "aciklama": "Talimat: " + (b.kart["talimat"] or "")[:300]}


def _bulgu_tablosu(b):
    ad = {"kritik": "Kritik sorun", "kontrol": "Kontrol gerekiyor", "eksik": "Kaynak eksik", "onay": "Onay bekliyor",
          "bilgi": "Bilgi"}
    return {"t": "tablo", "basliklar": ["Durum", "Bulgu", "Kaynak"],
            "satirlar": [[ad.get(x["seviye"], x["seviye"]), x["metin"], x.get("kaynak") or ""] for x in b.kart["bulgular"]],
            "durum_sutunu": 0, "bos": "Kontrol gerektiren bulgu yok."}


# ================================================================ 1) Proje inceleme / ilerleme raporu
def pr_planla(b):
    h = _proje_bul(b)
    return f"Proje: {h['ad']} ({'kesin' if h.get('guven') == 'kesin' else 'olası eşleşme'})"


def pr_kaynak(b):
    hz = _harita(b)
    g = hz.get("gelistirme")
    if g and g.get("rapor"):
        b.kaynak(g["rapor"]["ad"], g["rapor"]["yol"], "geliştirme raporu", "kesin", g["rapor"]["tarih"])
    for d in hz["son_degisen"][:10]:
        b.kaynak(d["ad"], d["yol"], "dosya", d.get("guven") or "öneri", _tarih(d.get("mtime")))
    for t in hz.get("teknik", [])[:10]:
        b.kaynak(t["ad"], t["yol"], "teknik belge", "kesin" if t.get("onay_durumu") == "kullanici_onayli" else "onay bekliyor")
    return f"{hz['dosya_sayisi']} dosya, {len(hz['klasorler'])} klasör, {len(hz['acik_gorevler'])} açık görev, {len(hz['kararlar'])} karar"


def pr_oku(b):
    """Önemli belgelerin içeriğinden kısa alıntılar (yalnız okunur)."""
    from .ekran import belge_metni, kararlari_cikar, ozetle
    hz = b.veri["harita_ozet"]
    okunan = []
    adaylar = [d for d in hz["belgeler"] if d["uz"] in (".docx", ".pdf", ".md", ".pptx")][:6]
    for i, d in enumerate(adaylar):
        b.kontrol()
        b.ara_ilerleme(i / max(1, len(adaylar)))
        try:
            if d["uz"] == ".md":
                metin = Path(d["yol"]).read_text(encoding="utf-8", errors="ignore")[:60000]
                parcalar = [(d["ad"], p) for p in re.split(r"\n\s*\n", metin) if len(p.strip()) > 20]
            else:
                parcalar, _ = belge_metni(d["yol"])
                parcalar = [(f"{d['ad']} · {k}", p) for k, p in parcalar]
        except Exception:
            continue
        oz = ozetle(parcalar, cumle_sayisi=3)
        okunan.append({"ad": d["ad"], "yol": d["yol"], "ozet": oz["ozet"][:3],
                       "kararlar": [k["cumle"] for k in kararlari_cikar(parcalar, azami=5)]})
    b.veri["okunan"] = okunan
    return f"{len(okunan)} belge okundu"


def pr_kontrol(b):
    hz = b.veri["harita_ozet"]
    simdi = time.time()
    if hz["son_degisen"]:
        gun = (simdi - (hz["son_degisen"][0].get("mtime") or simdi)) / 86400
        if gun > 30:
            b.bulgu("kontrol", f"Projede {int(gun)} gündür dosya değişikliği yok.", "Dosya tarihleri")
    else:
        b.bulgu("eksik", "Bu projeye bağlı dosya bulamadım; Proje Radarı'ndan klasör eşleşmesini onaylarsan rapor güçlenir.",
                "Proje Beyni")
    onayli = {o["yol"] for o in hz.get("onayli", [])}
    final_onaysiz = [d for d in hz["teslim_ipucu"] if d["yol"] not in onayli]
    if final_onaysiz:
        b.bulgu("onay", f"Adında final/onay/teslim geçen {len(final_onaysiz)} dosyanın onay kaydı yok (ör. {final_onaysiz[0]['ad']}). "
                "Dosya adı onay sayılmaz.", "Sürüm kilitleri")
    for g in hz["acik_gorevler"]:
        if g.get("son_tarih") and str(g["son_tarih"])[:10] < dt.date.today().isoformat():
            b.bulgu("kritik", f"Teslim tarihi geçmiş görev: {g['baslik']} ({str(g['son_tarih'])[:10]})", "Görevler")
    if not hz["acik_gorevler"] and hz["tur"] == "proje":
        b.bulgu("bilgi", "Bu projede açık görev kaydı yok; yapılan iş görev olarak izlenmiyor.", "Görevler")
    g = hz.get("gelistirme")
    if g:
        for x in g.get("bekleyen", [])[:6]:
            b.bulgu("kontrol", f"Geliştirme raporunda bekleyen: {x[:160]}", g["rapor"]["ad"] if g.get("rapor") else "Geliştirme Defteri")
    for s in hz["surumler"][:5]:
        if s["eskiler"]:
            b.bulgu("bilgi", f"{s['son']['ad']} için {len(s['eskiler'])} eski sürüm var; en yenisi {_tarih(s['son'].get('mtime'))}.",
                    "Dosya adları (sürüm tahmini)")
    return f"{len(b.kart['bulgular'])} bulgu"


def pr_uret(b):
    from .belge_yaz import belge_seti
    hz = b.veri["harita_ozet"]
    g = hz.get("gelistirme") or {}
    bl = [_kapak(b, f"{hz['ad']} · {hz['tur']}"), {"t": "h1", "metin": "Özet"}]
    sayi = [f"{hz['dosya_sayisi']} dosya", f"{len(hz['acik_gorevler'])} açık görev", f"{len(hz['kararlar'])} kayıtlı karar",
            f"{len([x for x in b.kart['bulgular'] if x['seviye'] in ('kritik', 'kontrol')])} kontrol bekleyen konu"]
    bl.append({"t": "p", "metin": "Bu rapor ARYA'nın kayıtlarından ve dosyaların kendisinden hazırlandı: " + ", ".join(sayi) + "."})
    if hz.get("guven") != "kesin":
        bl.append({"t": "not", "tur": "uyari", "metin": "Proje eşleşmesi kesin değil; kaynakları kontrol et."})
    if g.get("rapor"):
        bl += [{"t": "h1", "metin": "Son geliştirme raporu"},
               {"t": "p", "metin": f"{g['rapor']['ad']} · {g['rapor']['tarih']}" + (f" · sürüm {g['surum']}" if g.get("surum") else "")}]
        for baslik, an in (("Değişenler", "degisen"), ("Kapananlar", "kapanan"), ("Kontrol bekleyenler", "bekleyen")):
            if g.get(an):
                bl += [{"t": "h2", "metin": baslik}, {"t": "madde", "ogeler": g[an]}]
        bl.append({"t": "not", "tur": "bilgi", "metin": "Bu maddeler raporun kendi satırlarıdır; ARYA 'tamamlandı' kararı vermez."})
    bl += [{"t": "h1", "metin": "Kontrol gerektiren konular"}, _bulgu_tablosu(b)]
    bl += [{"t": "h1", "metin": "Açık görevler"},
           {"t": "tablo", "basliklar": ["Görev", "Son tarih", "Öncelik"],
            "satirlar": [[x["baslik"], str(x.get("son_tarih") or "")[:10], x.get("oncelik")] for x in hz["acik_gorevler"]],
            "bos": "Açık görev kaydı yok."}]
    if hz["kararlar"]:
        bl += [{"t": "h1", "metin": "Kararlar"}, {"t": "madde", "ogeler": [f"{k['metin']} ({k['tarih']})" for k in hz["kararlar"][:15]]}]
    if b.veri.get("okunan"):
        bl.append({"t": "h1", "metin": "Belgelerden öne çıkanlar (aynen alıntı)"})
        for o in b.veri["okunan"]:
            bl += [{"t": "h3", "metin": o["ad"]}, {"t": "madde", "ogeler": (o["ozet"] + o["kararlar"])[:6] or ["Öne çıkan cümle bulunamadı."]}]
    bl += [{"t": "h1", "metin": "Son değişen dosyalar"},
           {"t": "tablo", "basliklar": ["Dosya", "Tarih", "Güven", "Yol"],
            "satirlar": [[d["ad"], _tarih(d.get("mtime")), d.get("guven"), d["yol"]] for d in hz["son_degisen"][:20]],
            "baglanti_sutunu": 3}]
    if hz.get("kurallar"):
        bl += [{"t": "h1", "metin": "Projeye kayıtlı kurallar"},
               {"t": "tablo", "basliklar": ["Kural", "Değer", "Kaynak"], "satirlar": [[k["aciklama"] or k["anahtar"], k["deger"], k["kaynak"]]
                                                                                    for k in hz["kurallar"]]}]
    bl += [{"t": "h1", "metin": "Sonraki adım önerisi"},
           {"t": "madde", "ogeler": ["Kritik ve kontrol bekleyen konuları kapat.", "Onay kaydı olmayan teslim dosyalarını gözden geçirip "
                                     "uygunsa 'bu sürüm kesinleşti' diyerek onayla.", "Açık görevleri güncelle."]},
           {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    excel = [{"ad": "Bulgular", "basliklar": ["Durum", "Bulgu", "Kaynak"], "satirlar": [[x["seviye"], x["metin"], x.get("kaynak")] for x in b.kart["bulgular"]], "durum_sutunu": 0},
             {"ad": "Dosyalar", "basliklar": ["Dosya", "Tür", "Tarih", "Güven", "Yol"],
              "satirlar": [[d["ad"], d["uz"], _tarih(d.get("mtime")), d.get("guven"), d["yol"]] for d in hz["dosyalar"][:400]], "baglanti_sutunu": 4},
             {"ad": "Görevler", "basliklar": ["Görev", "Son tarih", "Durum"],
              "satirlar": [[x["baslik"], str(x.get("son_tarih") or "")[:10], x.get("durum")] for x in hz["acik_gorevler"]] +
                          [[x["baslik"], "", f"tamamlandı {str(x.get('tamamlanma') or '')[:10]}"] for x in hz["tamamlanan"]]}]
    b.cikti(belge_seti(b.klasor(), f"{hz['ad']} durum raporu", bl, excel=excel, baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 2) Fuar hazırlık kontrolü
FUAR_KATEGORI = [
    ("Stand / panel görselleri", r"panel|stand|banner|roll ?up|totem|branda|duvar|backdrop"),
    ("Baskı dosyaları", r"baski|baskı|print|matbaa|pdf ?x|cmyk"),
    ("Katalog / broşür", r"katalog|catalog|brosur|broşür|brochure|leaflet|flyer"),
    ("Ürün tanıtım kartları", r"urun ?kart|ürün ?kart|product ?card|kart|card"),
    ("Çok dilli metinler", r"(?<![a-z])(en|fr|ar|ru|it|ing|eng|fransizca|arapca|ingilizce|french|arabic)(?![a-z])|ceviri|çeviri|translation"),
    ("Dijital içerik / video", r"\.mp4|\.mov|video|film|ekran|screen|loop"),
    ("Ziyaretçi sistemi / form", r"ziyaretci|ziyaretçi|visitor|form|qr"),
    ("Teslim tarihleri / plan", r"plan|takvim|termin|teslim|deadline|program"),
]


def fu_planla(b):
    h = _proje_bul(b)
    return f"Fuar projesi: {h['ad']}"


def fu_kaynak(b):
    hz = _harita(b, dosya_azami=600)
    from .kule import kurallari_getir
    kurallar = kurallari_getir(b.y.v, b.kart.get("proje_id"), hz["ad"] + " " + b.kart["talimat"])
    b.veri["kurallar"] = {k: {"deger": r["deger"], "aciklama": r.get("aciklama"), "kaynak": r.get("kaynak")} for k, r in kurallar.items()}
    if kurallar:
        b.kaynak("Proje baskı kuralları", None, "kural", "kesin", "; ".join(f"{r.get('aciklama') or k}: {r['deger']}" for k, r in kurallar.items()))
    else:
        b.bulgu("eksik", "Bu fuar için kayıtlı panel ölçüsü / çözünürlük kuralı yok; baskı uygunluğu değerlendirilemez. "
                "Ölçüleri söylersen projeye kaydederim.", "Proje kuralları")
    return f"{hz['dosya_sayisi']} dosya; {len(kurallar)} proje kuralı"


def fu_denetle(b):
    from .kule import DENETLENEBILIR, Kule
    hz = b.veri["harita_ozet"]
    dosyalar = [d["yol"] for d in hz["dosyalar"] if d["uz"] in DENETLENEBILIR][:120]
    k = Kule(b.y)
    sonuc = k.toplu(dosyalar, proje_id=b.kart.get("proje_id"), durdu=b.durdu,
                    ilerle=lambda i, n: b.ara_ilerleme(i / max(n, 1)) if i % 5 == 0 else None)
    b.kontrol()
    b.veri["kule"] = sonuc
    say = k.ozet(sonuc)
    for r in sonuc:
        if r["durum"] == "Kritik sorun":
            ilk = next((x for x in r["bulgular"] if x["seviye"] == "kritik"), None)
            b.bulgu("kritik", f"{r['ad']}: {ilk['baslik']} — {ilk['aciklama'][:160]}" if ilk else r["ad"], r["ad"])
    return ", ".join(f"{n} {d.lower()}" for d, n in say.items()) or "denetlenecek dosya yok"


def fu_eksik(b):
    hz = b.veri["harita_ozet"]
    adlar = " ".join(sade(d["ad"]) + d["uz"] for d in hz["dosyalar"])
    tablo = []
    for kat, desen in FUAR_KATEGORI:
        eslesen = [d for d in hz["dosyalar"] if re.search(desen, sade(d["ad"]) + d["uz"])]
        durum = "Var" if eslesen else "Bulunamadı"
        tablo.append([kat, durum, len(eslesen), ", ".join(d["ad"] for d in eslesen[:4])])
        if not eslesen:
            b.bulgu("eksik", f"{kat}: proje klasörlerinde bu türden dosya bulamadım (başka yerde olabilir).", "Dosya adları")
    b.veri["kategori"] = tablo
    _ = adlar
    hazir_degil = [r for r in b.veri.get("kule", []) if r["tur"] == "fuar_baski" and r["durum"] != "Uygun"]
    b.veri["hazir_degil"] = [{"ad": r["ad"], "durum": r["durum"], "neden": next((f"{x['baslik']}: {x['aciklama'][:140]}" for x in r["bulgular"]
                                                                                if x["seviye"] != "onay"), "onay kaydı yok"), "yol": r["yol"]}
                             for r in hazir_degil]
    return f"{sum(1 for r in tablo if r[1] != 'Var')} kategori eksik; baskıya hazır olmayan {len(hazir_degil)} dosya"


def fu_uret(b):
    from .belge_yaz import belge_seti
    from .kule import Kule
    hz = b.veri["harita_ozet"]
    kule = b.veri.get("kule", [])
    bl = [_kapak(b, hz["ad"]), {"t": "h1", "metin": "Özet"},
          {"t": "p", "metin": f"{len(kule)} dosya denetlendi. " + ", ".join(f"{n} {d.lower()}" for d, n in Kule.ozet(kule).items()) + "."}]
    if b.veri.get("kurallar"):
        bl += [{"t": "h2", "metin": "Uygulanan proje kuralları"},
               {"t": "tablo", "basliklar": ["Kural", "Değer", "Kaynak"],
                "satirlar": [[v.get("aciklama") or k, v["deger"], v.get("kaynak")] for k, v in b.veri["kurallar"].items()]}]
    bl += [{"t": "h1", "metin": "Baskıya hazır olmayan paneller"},
           {"t": "tablo", "basliklar": ["Dosya", "Durum", "Neden", "Yol"], "satirlar": [[x["ad"], x["durum"], x["neden"], x["yol"]]
                                                                                       for x in b.veri.get("hazir_degil", [])],
            "durum_sutunu": 1, "baglanti_sutunu": 3, "bos": "Baskı dosyası olarak tanınan ve sorunlu bir dosya yok."},
           {"t": "h1", "metin": "Hazırlık kategorileri"},
           {"t": "tablo", "basliklar": ["Kategori", "Durum", "Dosya sayısı", "Örnekler"], "satirlar": b.veri.get("kategori", []),
            "durum_sutunu": 1},
           {"t": "h1", "metin": "Eksikler ve belirsizlikler"}, _bulgu_tablosu(b),
           {"t": "not", "tur": "bilgi", "metin": "Fuar platformuna bağlantı yok; çevrimiçi sistemdeki kayıtlar "
                                                 "taranmadı. Değerlendirme bilgisayardaki dosyalara dayanır."},
           {"t": "h1", "metin": "Yapılacaklar (öneri)"},
           {"t": "madde", "ogeler": [f"{x['ad']}: {x['neden']}" for x in b.veri.get("hazir_degil", [])[:15]] +
            [f"{r[0]} dosyalarını hazırla ya da yerini göster." for r in b.veri.get("kategori", []) if r[1] != "Var"]},
           {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    excel = Kule.excel_sayfalari(kule)
    excel.insert(0, {"ad": "Kontrol Listesi", "basliklar": ["Kategori", "Durum", "Dosya sayısı", "Örnekler"],
                     "satirlar": b.veri.get("kategori", []), "durum_sutunu": 1})
    excel.append({"ad": "Yapılacaklar", "basliklar": ["İş", "Kaynak", "Durum"],
                  "satirlar": [[x["metin"], x.get("kaynak"), "Açık"] for x in b.kart["bulgular"] if x["seviye"] in ("kritik", "kontrol", "eksik")]})
    b.cikti(belge_seti(b.klasor(), f"{hz['ad']} fuar kontrol dosyası", bl, excel=excel, baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 3) Sosyal medya içerik takvimi
def it_planla(b):
    s = sade(b.kart["talimat"])
    bugun = dt.date.today()
    if "bu ay" in s:
        yil, ay = bugun.year, bugun.month
    else:
        yil, ay = (bugun.year + 1, 1) if bugun.month == 12 else (bugun.year, bugun.month + 1)
    b.veri["ay"] = [yil, ay]
    h = _proje_bul(b, gerekli=False)
    marka = h["ad"] if h else ""  # COMMUNITY: kurum adı kaldırıldı
    b.veri["marka"] = marka
    from .zaman import AYLAR
    return f"{AYLAR[ay - 1]} {yil} için takvim; marka: {marka or 'belirtilmedi'}"


def it_kaynak(b):
    from . import brifing
    yil, ay = b.veri["ay"]
    bas = dt.date(yil, ay, 1)
    son = dt.date(yil, ay, calendar.monthrange(yil, ay)[1])
    kisisel = {g.get("ad") for g in brifing._ozel_gun_verisi().get("kisisel", [])}
    gunler = [(t.isoformat(), a) for t, a in brifing.gunleri_listele(bas, (son - bas).days) if a not in kisisel]
    b.veri["ozel_gunler"] = gunler
    b.kaynak("Kayıtlı özel günler", None, "özel gün listesi", "kesin", f"{len(gunler)} gün (kişisel günler hariç)")
    plan = [dict(r) for r in b.y.v.sorgu("SELECT tarih, baslik, kanal, adim, notlar FROM icerik_plani WHERE silindi=0 AND "
                                         "tarih BETWEEN ? AND ? ORDER BY tarih", (bas.isoformat(), son.isoformat()))]
    b.veri["mevcut_plan"] = plan
    if plan:
        b.kaynak("İçerik planı (ARYA)", None, "kayıt", "kesin", f"{len(plan)} planlı içerik")
    from .kutuphane import URUN_ADLARI
    try:
        from .yonetici4 import URUNLER
    except Exception:
        URUNLER = []
    b.veri["urunler"] = list(URUNLER) or [u.title() for u in URUN_ADLARI[:6]]
    onayli = [dict(r) for r in b.y.v.sorgu("SELECT yol, ad, onay_tarihi FROM kilitler WHERE aktif=1")]
    gorsel = [o for o in onayli if Path(o["yol"]).suffix.lower() in (".jpg", ".jpeg", ".png", ".mp4", ".mov", ".webp")]
    b.veri["onayli_gorsel"] = [{"ad": o["ad"] or Path(o["yol"]).name, "yol": o["yol"]} for o in gorsel]
    for o in gorsel[:20]:
        b.kaynak(o["ad"] or Path(o["yol"]).name, o["yol"], "onaylı görsel", "kesin", f"onay {o.get('onay_tarihi') or ''}")
    acik = [dict(g) for g in b.y.v.sorgu("SELECT baslik, son_tarih FROM gorevler WHERE silindi=0 AND durum!='tamamlandi'")
            if re.search(r"(?i)sosyal|post|paylaş|instagram|linkedin|video|reels|içerik|icerik|film", g["baslik"] or "")]
    b.veri["acik_isler"] = acik
    if acik:
        b.kaynak("Açık içerik işleri", None, "görev", "kesin", f"{len(acik)} görev")
    if not gorsel:
        b.bulgu("eksik", "Onay kaydı olan görsel/video bulamadım; takvimdeki görseller 'seçilmeli' olarak bırakıldı.", "Sürüm kilitleri")
    return f"{len(gunler)} özel gün, {len(plan)} planlı içerik, {len(gorsel)} onaylı görsel, {len(acik)} açık iş"


def it_takvim(b):
    yil, ay = b.veri["ay"]
    gun_adi = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    satirlar = []
    for p in b.veri["mevcut_plan"]:
        t = dt.date.fromisoformat(p["tarih"][:10])
        satirlar.append([t.isoformat(), gun_adi[t.weekday()], p.get("kanal") or "", p["baslik"], "Planlı içerik",
                         "ARYA içerik planı", p.get("adim") or "planlı", "", p.get("notlar") or ""])
    for t_, ad in b.veri["ozel_gunler"]:
        t = dt.date.fromisoformat(t_)
        satirlar.append([t_, gun_adi[t.weekday()], "Instagram + LinkedIn", f"{ad} kutlama/anma paylaşımı", "Özel gün",
                         "Kayıtlı özel günler", "Öneri — onay gerekli", "Görsel seçilmeli", "Kurumsal dil; ürün iddiası yok"])
    urunler = b.veri["urunler"] or ["Ürün"]
    gorseller = b.veri["onayli_gorsel"]
    dolu = {r[0] for r in satirlar}
    i = 0
    for g in range(1, calendar.monthrange(yil, ay)[1] + 1):
        t = dt.date(yil, ay, g)
        if t.isoformat() in dolu:
            continue
        if t.weekday() == 1:  # Salı: ürün tanıtımı (LinkedIn)
            u = urunler[i % len(urunler)]
            gor = next((x["ad"] for x in gorseller if sade(u).split()[0] in sade(x["ad"])), "Onaylı ürün görseli seçilmeli")
            satirlar.append([t.isoformat(), gun_adi[t.weekday()], "LinkedIn", f"{u} — kullanım alanı / uygulama örneği",
                             "Ürün tanıtımı", "Ürün listesi", "Öneri — onay gerekli", gor,
                             "Teknik değer yazılacaksa yalnız onaylı föyden alınmalı"])
            i += 1
        elif t.weekday() == 3:  # Perşembe: kurumsal / proje
            satirlar.append([t.isoformat(), gun_adi[t.weekday()], "Instagram", "Kurumsal içerik: üretim, ekip ya da proje",
                             "Kurumsal", "Haftalık düzen önerisi", "Öneri — onay gerekli", "Görsel seçilmeli", ""])
    for g in b.veri["acik_isler"]:
        satirlar.append([str(g.get("son_tarih") or "")[:10] or "tarih yok", "", "", f"Bekleyen iş: {g['baslik']}",
                         "Açık iş", "Görevler", "Kontrol gerekiyor", "", "Takvime yerleştir"])
    satirlar.sort(key=lambda r: r[0])
    b.veri["takvim"] = satirlar
    return f"{len(satirlar)} satır (öneriler 'onay gerekli' işaretli)"


def it_uret(b):
    from .belge_yaz import belge_seti
    from .zaman import AYLAR
    yil, ay = b.veri["ay"]
    bas = ["Tarih", "Gün", "Kanal", "Konu", "Tür", "Kaynak", "Durum", "Görsel", "Not"]
    bl = [_kapak(b, f"{AYLAR[ay - 1]} {yil}" + (f" · {b.veri['marka']}" if b.veri.get("marka") else "")),
          {"t": "h1", "metin": "Nasıl hazırlandı"},
          {"t": "p", "metin": "Takvim; kayıtlı özel günler, ARYA'daki mevcut içerik planı, ürün listesi, onay kaydı olan görseller ve "
                              "açık içerik işlerinden kuruldu. 'Öneri' satırları senin onayını bekler; metinler yazılmadı, teknik değer "
                              "kullanılmadı."},
          {"t": "h1", "metin": "Takvim"},
          {"t": "tablo", "basliklar": bas, "satirlar": b.veri["takvim"], "durum_sutunu": 6},
          {"t": "h1", "metin": "Kontrol gerektirenler"}, _bulgu_tablosu(b),
          {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    excel = [{"ad": "İçerik Takvimi", "basliklar": bas, "satirlar": b.veri["takvim"], "durum_sutunu": 6,
              "genislik": [12, 11, 18, 46, 16, 22, 22, 30, 40]},
             {"ad": "Özel Günler", "basliklar": ["Tarih", "Gün"], "satirlar": [list(x) for x in b.veri["ozel_gunler"]]},
             {"ad": "Onaylı Görseller", "basliklar": ["Ad", "Yol"], "satirlar": [[g["ad"], g["yol"]] for g in b.veri["onayli_gorsel"]],
              "baglanti_sutunu": 1}]
    b.cikti(belge_seti(b.klasor(), f"Sosyal medya takvimi {AYLAR[ay - 1]} {yil}", bl, excel=excel, baslik=b.kart["ad"], pdf=False))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 4) Yayın / teslim kontrolü
def bk_kaynak(b):
    yol = b.veri.get("klasor_yolu")
    if yol and Path(yol).exists():
        p = Path(yol)
        dosyalar = [str(x) for x in (p.rglob("*") if p.is_dir() else [p]) if x.is_file()][:400]
        b.veri["hedef"] = {"tur": "klasor", "ad": p.name, "id": None}
        b.kart["proje_adi"] = p.name
        b.veri["dosyalar"] = dosyalar
        b.kaynak(p.name, str(p), "klasör", "kesin")
        return f"{len(dosyalar)} dosya ({p.name})"
    _proje_bul(b)
    hz = _harita(b)
    b.veri["dosyalar"] = [d["yol"] for d in hz["dosyalar"]]
    return f"{len(b.veri['dosyalar'])} dosya"


def bk_denetle(b):
    from .kule import Kule
    k = Kule(b.y)
    sonuc = k.toplu(b.veri["dosyalar"], proje_id=b.kart.get("proje_id"), durdu=b.durdu,
                    ilerle=lambda i, n: b.ara_ilerleme(i / max(n, 1)) if i % 5 == 0 else None)
    b.kontrol()
    b.veri["kule"] = sonuc
    for r in sonuc:
        if r["durum"] in ("Kritik sorun", "Kontrol gerekiyor"):
            ilk = next((x for x in r["bulgular"] if x["seviye"] in ("kritik", "uyari")), None)
            b.bulgu("kritik" if r["durum"] == "Kritik sorun" else "kontrol", f"{r['ad']}: {ilk['baslik']}" if ilk else r["ad"], r["ad"])
    return ", ".join(f"{n} {d.lower()}" for d, n in Kule.ozet(sonuc).items()) or "denetlenecek dosya yok"


def bk_uret(b):
    from .belge_yaz import belge_seti
    from .kule import Kule
    kule = b.veri.get("kule", [])
    ad = b.kart.get("proje_adi") or "Teslim"
    bl = [_kapak(b, ad), {"t": "h1", "metin": "Özet"},
          {"t": "p", "metin": f"{len(kule)} dosya denetlendi: " + (", ".join(f"{n} {d.lower()}" for d, n in Kule.ozet(kule).items()) or "—") +
                              ". ARYA hiçbir dosyayı düzeltmedi; amaç hatalı dosyanın teslime gitmesini önlemek."},
          {"t": "h1", "metin": "Dosyalar"},
          {"t": "tablo", "basliklar": ["Dosya", "Durum", "En önemli bulgu"], "durum_sutunu": 1,
           "satirlar": [[r["ad"], r["durum"], next((f"{x['baslik']}: {x['aciklama'][:150]}" for x in r["bulgular"] if x["seviye"] != "onay"),
                                                   "—")] for r in kule]},
          {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    b.cikti(belge_seti(b.klasor(), f"{ad} yayın kontrolü", bl, excel=Kule.excel_sayfalari(kule), baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 5) Katalog hazırlık (modüller birlikte)
def kt_planla(b):
    s = sade(b.kart["talimat"])
    from .kutuphane import URUN_ADLARI
    urun = next((u for u in URUN_ADLARI if u in s), None)
    b.veri["urun"] = urun
    h = _proje_bul(b, gerekli=False)
    return f"Ürün: {urun or 'belirtilmedi'}; proje: {h['ad'] if h else 'kayıtlı proje yok'}"


def kt_kaynak(b):
    """Bilgi Kütüphanesi + Evrak Masası + Kreatif Stüdyo + Proje Beyni."""
    urun = b.veri.get("urun") or ""
    kutup = []
    for r in b.y.v.sorgu("SELECT ad, yol, onay_durumu, surum FROM kutuphane WHERE silindi=0"):
        if not urun or urun.split()[0] in sade(r["ad"] or "") or urun in sade(r["yol"] or ""):
            kutup.append(dict(r))
    b.veri["kutuphane"] = kutup[:40]
    for k in kutup[:25]:
        b.kaynak(k["ad"], k["yol"], "teknik kaynak (Bilgi Kütüphanesi)", "kesin" if k.get("onay_durumu") == "kullanici_onayli"
                 else "onay bekliyor")
    if kutup and not any(k.get("onay_durumu") == "kullanici_onayli" for k in kutup):
        b.bulgu("onay", "Bu ürün için kütüphanedeki teknik belgelerin hiçbiri senin onayını taşımıyor; katalog değerleri onaylı "
                "kaynaktan alınmalı.", "Bilgi Kütüphanesi")
    if not kutup:
        b.bulgu("eksik", "Bilgi Kütüphanesi'nde bu ürüne ait teknik belge yok.", "Bilgi Kütüphanesi")
    evrak = [dict(r) for r in b.y.v.sorgu("SELECT ad, yol, ozet FROM evrak WHERE silindi=0") if not urun or urun.split()[0] in sade(r["ad"] or "")]
    b.veri["evrak"] = evrak[:20]
    for e in evrak[:10]:
        b.kaynak(e["ad"], e["yol"], "Evrak Masası belgesi", "kesin")
    gorsel = []
    if b.y.v.sorgu("SELECT name FROM sqlite_master WHERE name='kreatif'"):
        for r in b.y.v.sorgu("SELECT ad, yol, tur, oran FROM kreatif"):
            if urun and urun.split()[0] in sade(r["ad"] or "") + " " + sade(r["yol"] or ""):
                gorsel.append(dict(r))
    b.veri["gorseller"] = gorsel[:60]
    if b.veri.get("hedef"):
        hz = _harita(b)
        b.veri["proje_dosyalari"] = [d for d in hz["belgeler"]][:30]
    return f"{len(kutup)} teknik belge, {len(evrak)} evrak, {len(gorsel)} görsel/video"


def kt_kontrol(b):
    from .kule import Kule
    k = Kule(b.y)
    adaylar = [x["yol"] for x in b.veri.get("kutuphane", []) if Path(x["yol"]).exists()][:15]
    adaylar += [x["yol"] for x in b.veri.get("proje_dosyalari", []) if re.search(r"(?i)katalog|catalog", x["ad"])][:10]
    sonuc = k.toplu(adaylar, durdu=b.durdu)
    b.veri["kule"] = sonuc
    for r in sonuc:
        if r["durum"] == "Kritik sorun":
            b.bulgu("kritik", f"{r['ad']}: " + next((x["baslik"] for x in r["bulgular"] if x["seviye"] == "kritik"), ""), r["ad"])
    gorsel = [g for g in b.veri.get("gorseller", []) if Path(g["yol"]).exists()][:30]
    gk = k.toplu([g["yol"] for g in gorsel], durdu=b.durdu)
    b.veri["gorsel_kule"] = gk
    return f"{len(sonuc)} belge, {len(gk)} görsel denetlendi"


def kt_uret(b):
    from .belge_yaz import belge_seti
    from .kule import Kule
    urun = (b.veri.get("urun") or "Ürün").title()
    plan = ["Onaylı teknik föyü belirle (Bilgi Kütüphanesi'nde 'kullanıcı onaylı').",
            "Kataloğa girecek teknik değerleri yalnız onaylı föyden tabloya aktar; her değerin kaynağını yaz.",
            "Görsel adaylarından baskıya uygun olanları seç (çözünürlük tablosu aşağıda).",
            "Metinleri hazırla; ürün adlarını çeviride değiştirme.",
            "Taslağı Yayın Kontrol Kulesi'nde denetlet; sonra onayla."]
    bl = [_kapak(b, urun), {"t": "h1", "metin": "Durum"},
          {"t": "p", "metin": f"{len(b.veri.get('kutuphane', []))} teknik kaynak, {len(b.veri.get('evrak', []))} evrak, "
                              f"{len(b.veri.get('gorseller', []))} görsel/video adayı bulundu."},
          {"t": "h1", "metin": "Teknik kaynaklar"},
          {"t": "tablo", "basliklar": ["Belge", "Onay", "Sürüm", "Yol"], "baglanti_sutunu": 3,
           "satirlar": [[k["ad"], "Uygun" if k.get("onay_durumu") == "kullanici_onayli" else "Onay bekliyor", k.get("surum") or "",
                         k["yol"]] for k in b.veri.get("kutuphane", [])], "durum_sutunu": 1, "bos": "Teknik kaynak bulunamadı."},
          {"t": "h1", "metin": "Görsel adayları"},
          {"t": "tablo", "basliklar": ["Dosya", "Durum", "Ölçü", "Not"], "durum_sutunu": 1,
           "satirlar": [[r["ad"], r["durum"], r["bilgi"].get("piksel") or r["bilgi"].get("cozunurluk") or "",
                         next((x["baslik"] for x in r["bulgular"] if x["seviye"] != "onay"), "")] for r in b.veri.get("gorsel_kule", [])],
           "bos": "Ürün adıyla eşleşen görsel bulunamadı (Kreatif Stüdyo)."},
          {"t": "h1", "metin": "Kontrol gerektirenler"}, _bulgu_tablosu(b),
          {"t": "h1", "metin": "İş planı"}, {"t": "madde", "ogeler": plan},
          {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    excel = [{"ad": "İş Planı", "basliklar": ["Adım", "Durum", "Not"], "satirlar": [[p, "Açık", ""] for p in plan]},
             {"ad": "Teknik Kaynaklar", "basliklar": ["Belge", "Onay", "Yol"], "baglanti_sutunu": 2, "durum_sutunu": 1,
              "satirlar": [[k["ad"], "Uygun" if k.get("onay_durumu") == "kullanici_onayli" else "Onay bekliyor", k["yol"]]
                           for k in b.veri.get("kutuphane", [])]}] + Kule.excel_sayfalari(b.veri.get("kule", []) + b.veri.get("gorsel_kule", []))
    b.cikti(belge_seti(b.klasor(), f"{urun} katalog hazırlık dosyası", bl, excel=excel, baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 6) Teknik belge karşılaştırma tablosu
def ks_kaynak(b):
    s = sade(b.kart["talimat"])
    from .kutuphane import URUN_ADLARI
    urunler = [u for u in URUN_ADLARI if u in s]
    belgeler = []
    for r in b.y.v.sorgu("SELECT ad, yol, onay_durumu FROM kutuphane WHERE silindi=0"):
        if not urunler or any(u.split()[0] in sade(r["ad"] or "") for u in urunler):
            if Path(r["yol"]).exists():
                belgeler.append(dict(r))
    yollar = b.veri.get("yollar") or []
    for y_ in yollar:
        belgeler.append({"ad": Path(y_).name, "yol": y_, "onay_durumu": None})
    b.veri["belgeler"] = belgeler[:12]
    for d in b.veri["belgeler"]:
        b.kaynak(d["ad"], d["yol"], "teknik belge", "kesin" if d.get("onay_durumu") == "kullanici_onayli" else "onay bekliyor")
    if len(b.veri["belgeler"]) < 2:
        raise BilgiGerekli("Karşılaştırmak için en az iki teknik belge gerekiyor; Bilgi Kütüphanesi'ne ekle ya da dosyaları seç.")
    return f"{len(b.veri['belgeler'])} belge"


def ks_cikar(b):
    from .denetci import degerleri_cikar
    from .icerik import cikar
    tablo = {}
    for i, d in enumerate(b.veri["belgeler"]):
        b.kontrol()
        b.ara_ilerleme(i / len(b.veri["belgeler"]))
        try:
            for no, m in cikar(d["yol"]):
                for oz, sayi, birim, satir in degerleri_cikar(m):
                    tablo.setdefault(oz, {}).setdefault(d["ad"], []).append(f"{sayi:g} {birim} (s.{no})" if sayi is not None else satir[:40])
        except Exception:
            b.bulgu("eksik", f"{d['ad']} okunamadı.", d["ad"])
    b.veri["degerler"] = tablo
    for oz, belge in tablo.items():
        ilk = {v.split(" (")[0] for vs in belge.values() for v in vs[:1]}
        if len(ilk) > 1:
            b.bulgu("kontrol", f"{oz}: belgeler arasında farklı değerler ({', '.join(sorted(ilk))}).", "Karşılaştırma")
    return f"{len(tablo)} özellik"


def ks_uret(b):
    from .belge_yaz import belge_seti
    adlar = [d["ad"] for d in b.veri["belgeler"]]
    satirlar = [[oz] + ["; ".join(b.veri["degerler"][oz].get(a, ["—"])[:3]) for a in adlar] for oz in sorted(b.veri["degerler"])]
    bl = [_kapak(b, f"{len(adlar)} belge"), {"t": "h1", "metin": "Karşılaştırma"},
          {"t": "not", "tur": "bilgi", "metin": "Değerler belgelerden aynen alındı (sayfa numarasıyla). Yalnız birimiyle yazılmış "
                                                "yoğunluk, ısı iletkenliği ve sıcaklık değerleri otomatik çıkarılır; diğer özellikleri belgeden kontrol et."},
          {"t": "tablo", "basliklar": ["Özellik"] + adlar, "satirlar": satirlar, "bos": "Otomatik çıkarılabilen değer bulunamadı."},
          {"t": "h1", "metin": "Farklılıklar"}, _bulgu_tablosu(b), {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    b.cikti(belge_seti(b.klasor(), "Teknik karşılaştırma", bl, excel=[{"ad": "Karşılaştırma", "basliklar": ["Özellik"] + adlar,
                                                                     "satirlar": satirlar}], baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 7) Toplantı kararları
def tk_kaynak(b):
    r = b.y.v.sorgu("SELECT * FROM toplantilar ORDER BY id DESC LIMIT 1")
    yol = b.veri.get("yol")
    if yol:
        from .ekran import belge_metni, kararlari_cikar
        parcalar, _ = belge_metni(yol)
        b.veri["kararlar"] = [[k["tur"], k["cumle"], k["tarih"], k["kaynak"]] for k in kararlari_cikar(parcalar, azami=80)]
        b.kaynak(Path(yol).name, yol, "toplantı belgesi", "kesin")
        b.veri["baslik"] = Path(yol).stem
        return f"{len(b.veri['kararlar'])} karar/görev cümlesi"
    if not r:
        raise BilgiGerekli("Kayıtlı bir toplantı bulamadım. Toplantı notunun dosyasını seçersen kararları ondan çıkarırım.")
    t = dict(r[0])
    satirlar = []
    for alan, tur in (("kararlar", "Karar"), ("yapilacaklar", "Görev"), ("tarihler", "Tarih")):
        try:
            ogeler = json.loads(t.get(alan) or "[]")
        except Exception:
            ogeler = [x for x in (t.get(alan) or "").split("\n") if x.strip()]
        for o in ogeler:
            satirlar.append([tur, o if isinstance(o, str) else json.dumps(o, ensure_ascii=False), "", "ARYA toplantı kaydı"])
    b.veri["kararlar"] = satirlar
    b.veri["baslik"] = t.get("baslik") or "Toplantı"
    b.kaynak(f"Toplantı kaydı: {b.veri['baslik']}", None, "ARYA kaydı", "kesin", t.get("baslangic"))
    return f"{len(satirlar)} madde"


def tk_uret(b):
    from .belge_yaz import belge_seti
    bl = [_kapak(b, b.veri["baslik"]), {"t": "h1", "metin": "Kararlar ve görevler"},
          {"t": "tablo", "basliklar": ["Tür", "Madde (aynen)", "Tarih", "Kaynak"], "satirlar": b.veri["kararlar"],
           "bos": "Kayıtta karar ya da görev yok."},
          {"t": "h1", "metin": "Kaynaklar"}, _kaynak_blogu(b)]
    b.cikti(belge_seti(b.klasor(), f"{b.veri['baslik']} kararlar", bl, excel=None, baslik=b.kart["ad"]))
    return f"{len(b.kart['ciktilar'])} dosya yazıldı"


# ================================================================ 8) Claude / Codex talimatı
# Mevcut Geliştirme Defteri motoru (gelistirme_talimati) kullanılır; ikinci bir talimat motoru yazılmadı.
def cp_kaynak(b):
    h = _proje_bul(b, tur="gelistirme", gerekli=False)
    if h:
        hz = _harita(b, dosya_azami=300)
        g = hz.get("gelistirme") or {}
        if g.get("rapor"):
            b.kaynak(g["rapor"]["ad"], g["rapor"]["yol"], "son geliştirme raporu", "kesin", g["rapor"]["tarih"])
        else:
            b.bulgu("eksik", "Bu projede geliştirme raporu (.md) bulamadım; talimat dosya bilgisine dayanıyor.", "Geliştirme Defteri")
        return f"{h['ad']}: {hz['dosya_sayisi']} dosya"
    b.bulgu("eksik", "Projeyi Geliştirme Defteri'nde bulamadım; talimattaki proje satırını elle doldur.", "Geliştirme Defteri")
    return "proje bulunamadı"


def cp_uret(b):
    talimat, _g = b.y.gelistirme_talimati(b.kart["talimat"])
    yol = b.klasor() / "Claude_talimati.md"
    yol.write_text(talimat + "\n\n_ARYA bu talimatı projenin kayıtlarından hazırladı; göndermeden önce gözden geçir. "
                   "ARYA hiçbir dış yapay zekâ hesabına bağlanmadı._\n", encoding="utf-8")
    b.cikti([{"tur": "md", "yol": str(yol)}])
    b.veri["kopyala"] = talimat
    return "Talimat dosyası yazıldı"


ADIMLAR = {
    "proje_raporu": [("Planla: projeyi bul", pr_planla), ("Kaynakları bul", pr_kaynak), ("Belgeleri oku", pr_oku),
                     ("Kontrol et", pr_kontrol), ("Rapor dosyalarını üret", pr_uret), ("Doğrula ve sun", _dogrula_ve_sun)],
    "fuar_kontrol": [("Planla: fuarı bul", fu_planla), ("Kaynakları ve kuralları bul", fu_kaynak),
                     ("Dosyaları denetle (Kontrol Kulesi)", fu_denetle), ("Eksikleri sınıflandır", fu_eksik),
                     ("Kontrol dosyasını üret", fu_uret), ("Doğrula ve sun", _dogrula_ve_sun)],
    "icerik_takvimi": [("Planla: ay ve marka", it_planla), ("Kaynakları topla", it_kaynak), ("Takvimi kur", it_takvim),
                       ("Excel ve belge üret", it_uret), ("Doğrula ve sun", _dogrula_ve_sun)],
    "belge_kontrol": [("Dosyaları bul", bk_kaynak), ("Denetle (Kontrol Kulesi)", bk_denetle), ("Rapor üret", bk_uret),
                      ("Doğrula ve sun", _dogrula_ve_sun)],
    "katalog_hazirlik": [("Planla: ürün ve proje", kt_planla), ("Kaynakları topla (Kütüphane, Evrak, Kreatif)", kt_kaynak),
                         ("Denetle (Kontrol Kulesi)", kt_kontrol), ("Hazırlık dosyasını üret", kt_uret),
                         ("Doğrula ve sun", _dogrula_ve_sun)],
    "karsilastirma": [("Belgeleri bul", ks_kaynak), ("Değerleri çıkar", ks_cikar), ("Tabloyu üret", ks_uret),
                      ("Doğrula ve sun", _dogrula_ve_sun)],
    "toplanti_kararlari": [("Toplantıyı bul", tk_kaynak), ("Word dosyasını üret", tk_uret), ("Doğrula ve sun", _dogrula_ve_sun)],
    "claude_prompt": [("Projeyi ve son raporu bul", cp_kaynak), ("Talimatı yaz", cp_uret), ("Doğrula ve sun", _dogrula_ve_sun)],
}


def adim_listesi(kart):
    """Kartın adımları: sabit şablonlarda ADIMLAR, serbest görevde (ajan) plana göre dinamik."""
    if kart.get("sablon") == "ajan":
        from .ajan_gorev import ajan_adimlari
        return ajan_adimlari(kart)
    return ADIMLAR[kart["sablon"]]
