"""ARYA 6 — Yayın ve Teslimat Kontrol Kulesi.

Teknik föy, katalog, PDF, fuar paneli / baskı görseli, sosyal medya görseli, sunum, Word/Excel ve video teslim
dosyalarını YALNIZ OKUYARAK denetler; hiçbir dosyayı düzeltmez, yeniden örneklemez, taşımaz.
Durumlar: Uygun · Kontrol gerekiyor · Kritik sorun · Kaynak eksik · Onay bekliyor. Her bulgunun kaynağı (dosya,
sayfa, hücre ya da kural) yazılır.

Onay ilkesi: dosya adında "final / onay / son sürüm" geçmesi YALNIZ İPUCUDUR. Gerçek onay, kullanıcının "bu sürüm
kesinleşti" diyerek oluşturduğu sürüm kilidi kaydıdır (kilitler tablosu: tarih + SHA-256). Kilitten sonra değişen
dosya "Kritik sorun" sayılır.
Baskı kuralları projeye bağlıdır (proje_kurallari tablosu); bir projenin ölçüsü başka projeye UYGULANMAZ."""

import datetime as dt
import json
import logging
import re
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.kule")

DURUM_SIRA = {"Kritik sorun": 0, "Kontrol gerekiyor": 1, "Kaynak eksik": 2, "Onay bekliyor": 3, "Uygun": 4}
GORSEL_UZ = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".psd", ".webp", ".bmp", ".gif"}
VIDEO_UZ = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm"}
BELGE_UZ = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".ai"}
DENETLENEBILIR = GORSEL_UZ | VIDEO_UZ | BELGE_UZ
ONAY_IPUCU = re.compile(r"(?<![a-z])(final|onay\w*|approved|son surum|son versiyon|kesin|baskiya hazir|print ready)(?![a-z])")
# Sosyal medya ölçüleri: yaygın kullanılan piksel ölçüleri (platform önerileri zamanla değişebilir — ipucu niteliğinde)
SOSYAL = {"1:1": (1080, 1080), "4:5": (1080, 1350), "9:16": (1080, 1920), "16:9": (1920, 1080), "1.91:1": (1200, 628)}
CM_INCH = 2.54

TABLO = """CREATE TABLE IF NOT EXISTS proje_kurallari (
  id INTEGER PRIMARY KEY, proje_id INTEGER, proje_adi TEXT, anahtar TEXT NOT NULL, deger TEXT NOT NULL,
  aciklama TEXT, kaynak TEXT, eslesme TEXT, olusturma TEXT, silindi INTEGER DEFAULT 0)"""

# COMMUNITY AKTARIM NOTU: kişisel ARYA'da burada bir projeye özel baskı/panel kuralları tohumlanıyordu; kaldırıldı.
# Proje kuralları kullanıcı tarafından eklenir (proje_kurallari tablosu).
ORNEK_KURALLAR = []


def kurallari_hazirla(v):
    v.db.execute(TABLO)
    v.db.commit()


def kurallari_getir(v, proje_id=None, metin=None):
    """Bir projenin kuralları: proje_id ile ya da proje adı / dosya yolu metninde 'eslesme' sözcüklerinin hepsi geçiyorsa."""
    satirlar = v.sorgu("SELECT * FROM proje_kurallari WHERE silindi=0")
    s = " " + sade(metin or "").replace("_", " ").replace("-", " ") + " "
    sec = []
    for r in satirlar:
        if proje_id and r.get("proje_id") == proje_id:
            sec.append(r)
        elif metin and r.get("eslesme") and all(f" {k}" in s or f"{k} " in s for k in r["eslesme"].split()):
            sec.append(r)
    return {r["anahtar"]: r for r in sec}


def _cm_ciftle(deger):
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*[x×*]\s*(\d+(?:[.,]\d+)?)", str(deger or ""))
    return (float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))) if m else None


def onay_durumu(y, yol):
    """{"onayli": bool, "tarih", "degisti": bool|None, "ipucu": "final"|None}"""
    ad = sade(Path(yol).name)
    m = ONAY_IPUCU.search(ad.replace("_", " ").replace("-", " "))
    sonuc = {"onayli": False, "tarih": None, "degisti": None, "ipucu": m.group(1) if m else None}
    try:
        k = y.kilitler.bul(str(yol))
    except Exception:
        k = None
    if k:
        sonuc["onayli"] = True
        sonuc["tarih"] = k.get("onay_tarihi")
        try:
            from .kilit import sha256
            sonuc["degisti"] = bool(k.get("sha256")) and sha256(yol) != k.get("sha256")
        except Exception:
            sonuc["degisti"] = None
    return sonuc


class Kule:
    def __init__(self, yonetici):
        self.y = yonetici
        self.v = yonetici.v
        try:
            kurallari_hazirla(self.v)
        except Exception:
            log.exception("Proje kuralları tablosu hazırlanamadı")

    # ------------------------------------------------------------ tek dosya
    def denetle(self, yol, proje_id=None, kurallar=None, tur=None):
        yol = Path(yol)
        b = []

        def ekle(seviye, baslik, aciklama, kaynak=None):
            b.append({"seviye": seviye, "baslik": baslik, "aciklama": aciklama, "kaynak": kaynak or yol.name})
        if not yol.exists():
            return self._sonuc(yol, "bilinmiyor", [{"seviye": "eksik", "baslik": "Dosya yok", "aciklama": "Dosya yerinde değil.",
                                                     "kaynak": str(yol)}], {})
        uz = yol.suffix.lower()
        if kurallar is None:
            kurallar = kurallari_getir(self.v, proje_id, str(yol))
        bilgi = {"boyut_mb": round(yol.stat().st_size / 2 ** 20, 2),
                 "degisim": dt.datetime.fromtimestamp(yol.stat().st_mtime).strftime("%d.%m.%Y %H:%M")}
        tur = tur or self._tur(yol)
        try:
            if uz in GORSEL_UZ:
                self._gorsel(yol, kurallar, ekle, bilgi, tur)
            elif uz in VIDEO_UZ:
                self._video(yol, kurallar, ekle, bilgi)
            elif uz in (".pdf", ".ai"):
                self._pdf(yol, kurallar, ekle, bilgi, tur)
            elif uz == ".pptx":
                self._sunum(yol, ekle, bilgi)
            elif uz in (".docx", ".xlsx", ".xlsm"):
                self._metin_belgesi(yol, ekle, bilgi)
            else:
                ekle("eksik", "Desteklenmeyen tür", f"{uz} dosyalarını denetleyemiyorum.")
        except Exception as e:
            log.warning("Kule denetimi hata: %s", type(e).__name__)
            ekle("eksik", "Okunamadı", f"Dosya okunamadı: {e}" if str(e) else "Dosya okunamadı.")
        # Onay
        o = onay_durumu(self.y, yol)
        bilgi["onay"] = o
        if o["onayli"] and o["degisti"]:
            ekle("kritik", "Onaydan sonra değişmiş", f"Bu dosya {o['tarih'] or 'onay'} tarihinde kilitlenmişti ama içeriği "
                 "o tarihten sonra değişmiş. Teslimden önce farkı kontrol et.", "Sürüm kilidi")
        elif not o["onayli"]:
            if o["ipucu"]:
                ekle("onay", "Onay kaydı yok", f"Dosya adında '{o['ipucu']}' geçiyor ama bu bir onay kaydı değil. Gerçek onay "
                     "için dosyayı 'bu sürüm kesinleşti' diyerek kilitle.", "Dosya adı (yalnız ipucu)")
            else:
                ekle("onay", "Onay kaydı yok", "Bu dosyanın senin verdiğin bir onay kaydı (sürüm kilidi) yok.", "Sürüm kilidi")
        return self._sonuc(yol, tur, b, bilgi, kurallar)

    @staticmethod
    def _tur(yol):
        s = sade(str(yol)).replace("_", " ").replace("-", " ")
        uz = yol.suffix.lower()
        if uz in VIDEO_UZ:
            return "video"
        if uz in (".docx", ".xlsx", ".xlsm", ".csv"):  # Word/Excel baskı dosyası değildir (klasör adı 'Fuar' olsa da)
            ad = sade(yol.name).replace("_", " ").replace("-", " ")
            if re.search(r"(?<![a-z])(tds|teknik|foy|datasheet|data sheet)", ad):
                return "teknik"
            return "tablo" if uz != ".docx" else ("katalog" if "katalog" in ad else "belge")
        if re.search(r"(?<![a-z])(panel|stand|fuar|roll ?up|banner|afis|baski|print|branda|totem)", s):
            return "fuar_baski"
        if re.search(r"(?<![a-z])(instagram|insta|post|story|reels?|linkedin|facebook|sosyal|social)", s):
            return "sosyal"
        if re.search(r"(?<![a-z])(tds|teknik|foy|datasheet|data sheet)", s):
            return "teknik"
        if "katalog" in s or "catalog" in s or "brosur" in s:
            return "katalog"
        if uz == ".pptx":
            return "sunum"
        if uz in GORSEL_UZ:
            return "gorsel"
        return "belge"

    # ------------------------------------------------------------ görsel
    def _gorsel(self, yol, kurallar, ekle, bilgi, tur):
        from .belge_oku import gorsel_bilgi
        g = gorsel_bilgi(yol)
        w, h = g.get("genislik"), g.get("yukseklik")
        bilgi.update(piksel=f"{w}×{h}" if w else None, dpi_etiketi=g.get("dpi"), renk=g.get("renk"))
        if not (w and h):
            ekle("eksik", "Ölçü okunamadı", "Görselin piksel ölçüsünü okuyamadım.")
            return
        olcu = _cm_ciftle((kurallar.get("panel_olcu_cm") or {}).get("deger"))
        hedef_ppi = float((kurallar.get("hedef_ppi") or {}).get("deger") or 0) or None
        if olcu and tur in ("fuar_baski", "gorsel"):
            gw, gh = olcu
            if (w > h) != (gw > gh) and abs(w / h - 1) > 0.05:
                ekle("kritik", "Yön uyuşmuyor", f"Kural {gw:g}×{gh:g} cm ({'dikey' if gh > gw else 'yatay'}); görsel "
                     f"{'yatay' if w > h else 'dikey'} ({w}×{h} px).", "Proje kuralı: panel ölçüsü")
            oran_g, oran_k = w / h, gw / gh
            if abs(oran_g - oran_k) / oran_k > 0.02:
                ekle("uyari", "En-boy oranı farklı", f"Görsel oranı {oran_g:.3f}, panel oranı {oran_k:.3f}; baskıda kırpma ya "
                     "da boşluk olur.", "Proje kuralı: panel ölçüsü")
            ppi = min(w / (gw / CM_INCH), h / (gh / CM_INCH))
            bilgi["etkin_ppi"] = round(ppi)
            if hedef_ppi:
                if ppi < hedef_ppi * 0.9:
                    ekle("kritik", "Çözünürlük yetersiz", f"{gw:g}×{gh:g} cm'de etkin çözünürlük ~{ppi:.0f} PPI; hedef "
                         f"{hedef_ppi:g} PPI. Gereken yaklaşık {round(gw / CM_INCH * hedef_ppi)}×{round(gh / CM_INCH * hedef_ppi)} px. "
                         "Görseli büyütmek (yeniden örneklemek) ayrıntı eklemez; daha yüksek çözünürlüklü kaynak gerekir.",
                         "Proje kuralı: hedef PPI")
                elif ppi < hedef_ppi - 0.5:
                    ekle("uyari", "Çözünürlük sınırda", f"Etkin çözünürlük ~{ppi:.0f} PPI (hedef {hedef_ppi:g}).",
                         "Proje kuralı: hedef PPI")
            elif ppi < 100:
                ekle("uyari", "Çözünürlük düşük olabilir", f"Bu ölçüde ~{ppi:.0f} PPI.", "Proje kuralı: panel ölçüsü")
            if g.get("dpi") and g["dpi"][0] >= 150 and hedef_ppi and ppi < hedef_ppi * 0.9:
                ekle("bilgi", "DPI etiketi yanıltıcı", f"Dosyanın DPI etiketi {g['dpi'][0]} ama piksel sayısı yetersiz; DPI "
                     "etiketi baskı kalitesini belirlemez.")
            if g.get("renk") == "RGB":
                ekle("bilgi", "Renk modu RGB", "Matbaa CMYK isteyebilir; renk dönüşümünü baskı öncesi kontrol et.")
        elif tur == "fuar_baski":
            ekle("eksik", "Baskı kuralı yok", "Bu dosyanın ait olduğu projede panel ölçüsü/hedef PPI kaydı yok; çözünürlüğü "
                 "değerlendirmek için ölçüyü söyle (ör. 'bu projenin panel ölçüsü 95x240 cm').", "Proje kuralları")
            for ppi_ in (150, 300):
                bilgi[f"baski_cm_{ppi_}ppi"] = f"{w / ppi_ * CM_INCH:.0f}×{h / ppi_ * CM_INCH:.0f} cm"
        if tur == "sosyal" or (tur == "gorsel" and max(w, h) <= 2400):
            r = w / h
            yakin = min(SOSYAL.items(), key=lambda kv: abs(r - kv[1][0] / kv[1][1]))
            bilgi["sosyal_oran"] = yakin[0]
            hw, hh = yakin[1]
            if abs(r - hw / hh) / (hw / hh) > 0.02:
                ekle("uyari", "Oran standart değil", f"{w}×{h} px yaygın sosyal medya oranlarına (1:1, 4:5, 9:16, 16:9) uymuyor.",
                     "Kayıtlı sosyal medya ölçüleri (platformlar değiştirebilir)")
            elif w < hw * 0.95:
                ekle("uyari", "Çözünürlük düşük", f"{yakin[0]} için {hw}×{hh} px önerilir; görsel {w}×{h} px.",
                     "Kayıtlı sosyal medya ölçüleri (platformlar değiştirebilir)")
            if g.get("renk") == "CMYK":
                ekle("uyari", "CMYK görsel", "Ekran/sosyal medya için RGB beklenir; renkler soluk görünebilir.")

    # ------------------------------------------------------------ video
    def _video(self, yol, kurallar, ekle, bilgi):
        from .belge_oku import video_bilgi
        v = video_bilgi(yol)
        bilgi.update(sure=v.get("sure_sn"), cozunurluk=f"{v.get('genislik')}×{v.get('yukseklik')}" if v.get("genislik") else None,
                     kare_hizi=v.get("kare_hizi"), kodek=v.get("kodek"), ses=v.get("ses"))
        if not v.get("genislik"):
            ekle("eksik", "Video okunamadı", "Videonun çözünürlüğünü okuyamadım.")
            return
        w, h = v["genislik"], v["yukseklik"]
        if min(w, h) < 1080:
            ekle("uyari", "Çözünürlük 1080p altı", f"{w}×{h}; teslim formatı için yeterli mi kontrol et.")
        kh = v.get("kare_hizi")
        if kh and not any(abs(kh - s) < 0.05 for s in (23.976, 24, 25, 29.97, 30, 50, 59.94, 60)):
            ekle("uyari", "Kare hızı alışılmadık", f"{kh} fps.")
        if v.get("ses") == []:
            ekle("uyari", "Ses yok", "Videoda ses kanalı yok (bilerek sessizse yok say).")
        if v.get("sure_sn") is not None and v["sure_sn"] < 1:
            ekle("kritik", "Süre çok kısa", "Video 1 saniyeden kısa; dışa aktarma yarım kalmış olabilir.")
        if v.get("kodek") and v["kodek"] not in ("h264", "hevc", "prores", "vp9", "av1", "mpeg4"):
            ekle("bilgi", "Kodek", f"Kodek: {v['kodek']}; teslim yerinin kabul ettiğini kontrol et.")
        for uz in (".srt", ".vtt"):
            if yol.with_suffix(uz).exists():
                bilgi["altyazi"] = yol.with_suffix(uz).name
        bilgi["not"] = "Videonun görüntü içeriği incelenmedi; yalnız teknik bilgileri okundu."

    # ------------------------------------------------------------ PDF / Illustrator
    def _pdf(self, yol, kurallar, ekle, bilgi, tur):
        from .belge_oku import pdf_oku, OkunamadiHatasi
        try:
            sayfalar = pdf_oku(yol, azami_sayfa=120, konumlar=(tur == "fuar_baski"), gorseller=(tur == "fuar_baski"))
        except OkunamadiHatasi as e:
            if yol.suffix.lower() == ".ai":
                ekle("eksik", "Illustrator dosyası okunamadı", "Bu .ai dosyası 'PDF uyumlu' kaydedilmemiş olabilir; içeriğini ve "
                     "ölçüsünü okuyamıyorum. Baskı kontrolü için PDF çıktısını denetlet.")
                return
            raise e
        bilgi["sayfa"] = len(sayfalar)
        mb = sayfalar[0]["mediabox"] if sayfalar else None
        if mb:
            gw_cm, gh_cm = (mb[2] - mb[0]) / 72 * CM_INCH, (mb[3] - mb[1]) / 72 * CM_INCH
            bilgi["sayfa_olcu_cm"] = f"{gw_cm:.1f}×{gh_cm:.1f}"
        metin = "\n".join(s.get("metin") or "" for s in sayfalar)
        if tur == "fuar_baski" or _cm_ciftle((kurallar.get("panel_olcu_cm") or {}).get("deger")):
            self._baski_pdf(sayfalar, kurallar, ekle, bilgi)
        if len(metin.strip()) < 30 and tur not in ("fuar_baski",):
            ekle("eksik", "Metin okunamadı", "PDF'de seçilebilir metin yok (taranmış ya da metinler eğriye çevrilmiş olabilir); "
                 "içerik denetimi yapılamadı. Bu bilgisayarda görsel metin tanıma (OCR) yok.")
            return
        self._denetci(yol.name, [(s["no"], s.get("metin") or "") for s in sayfalar], yol, ekle)
        self._cok_dil(metin, ekle, yol)

    def _baski_pdf(self, sayfalar, kurallar, ekle, bilgi):
        if not sayfalar:
            return
        s = sayfalar[0]
        mb, tb = s["mediabox"], s["trimbox"]
        olcu = _cm_ciftle((kurallar.get("panel_olcu_cm") or {}).get("deger"))
        trim_w = (tb[2] - tb[0]) / 72 * CM_INCH if tb else None
        trim_h = (tb[3] - tb[1]) / 72 * CM_INCH if tb else None
        if not s.get("bleed_tanimli"):
            ekle("uyari", "Taşma payı tanımlı değil", "PDF'de BleedBox yok; matbaa taşma payı (genelde 3–5 mm ya da branda için "
                 "daha fazla) isteyebilir.", "PDF sayfa kutuları")
        if olcu and trim_w:
            gw, gh = olcu
            # Ölçek: büyük paneller çoğu zaman 1:10 tasarlanır — iki ölçeği de dene
            for olcek in (1, 10):
                if abs(trim_w * olcek - gw) <= 0.5 and abs(trim_h * olcek - gh) <= 0.5:
                    bilgi["olcek"] = f"1:{olcek}" if olcek > 1 else "1:1"
                    break
            else:
                ekle("kritik", "Ölçü uyuşmuyor", f"Sayfa (kesim) ölçüsü {trim_w:.1f}×{trim_h:.1f} cm; projede kayıtlı panel "
                     f"{gw:g}×{gh:g} cm (1:1 ya da 1:10 değil).", "Proje kuralı: panel ölçüsü")
        hedef_ppi = float((kurallar.get("hedef_ppi") or {}).get("deger") or 0) or None
        if s.get("gorseller") and olcu:
            en_buyuk = max(s["gorseller"], key=lambda g: (g.get("genislik") or 0) * (g.get("yukseklik") or 0))
            if en_buyuk.get("genislik"):
                ppi = en_buyuk["genislik"] / (olcu[0] / CM_INCH)
                bilgi["en_buyuk_gorsel_px"] = f"{en_buyuk['genislik']}×{en_buyuk['yukseklik']}"
                if hedef_ppi and ppi < hedef_ppi * 0.9 and en_buyuk["genislik"] < 5000:
                    ekle("uyari", "Gömülü görsel düşük çözünürlüklü olabilir",
                         f"En büyük gömülü görsel {en_buyuk['genislik']} px genişlikte; panelin tamamını kaplıyorsa ~{ppi:.0f} PPI "
                         f"(hedef {hedef_ppi:g}). Görselin paneldeki gerçek boyutunu kontrol et.", "PDF gömülü görseller")
        # Kesim sınırına yakın metin (5 mm, ölçekliyse ölçeğe göre)
        if tb and s.get("konumlar"):
            olcek = 10 if bilgi.get("olcek") == "1:10" else 1
            # Güvenli kenar: kuralda varsa o; yoksa küçük işlerde 5 mm, 1 m'yi aşan panellerde 30 mm (gerçek ölçüde)
            kenar_mm = float((kurallar.get("guvenli_kenar_mm") or {}).get("deger") or (30 if olcu and max(olcu) > 100 else 5))
            sinir_pt = kenar_mm / 25.4 * 72 / olcek
            bilgi["guvenli_kenar_mm"] = kenar_mm
            yakin = [m for x, y_, m in s["konumlar"]
                     if x - tb[0] < sinir_pt or tb[2] - x < sinir_pt or y_ - tb[1] < sinir_pt or tb[3] - y_ < sinir_pt]
            if yakin:
                ekle("uyari", "Metin kesim sınırına yakın", f"{len(yakin)} metin parçası kesim çizgisine çok yakın (ör. "
                     f"'{yakin[0][:40]}'). Metnin başlangıç noktası ölçüldü; satırın tamamını görsel olarak kontrol et.",
                     "PDF metin konumları (sayfa 1)")
        alt = float((kurallar.get("alt_sakin_alan_cm") or {}).get("deger") or 0)
        if alt and tb and s.get("konumlar") and olcu:
            olcek = 10 if bilgi.get("olcek") == "1:10" else 1
            esik = tb[1] + alt / olcek / CM_INCH * 72
            alttaki = [m for x, y_, m in s["konumlar"] if y_ < esik]
            if alttaki:
                ekle("uyari", "Alt sakin alanda metin", f"Alt {alt:g} cm'de {len(alttaki)} metin var (ör. '{alttaki[0][:40]}').",
                     "Proje kuralı: alt sakin alan")

    # ------------------------------------------------------------ sunum / belgeler
    def _sunum(self, yol, ekle, bilgi):
        from .belge_oku import pptx_oku
        from .ekran import sunum_tutarlilik
        sl = pptx_oku(yol)
        bilgi["slayt"] = len(sl)
        notsuz = [s["no"] for s in sl if not s["notlar"]]
        if sl and len(notsuz) == len(sl):
            ekle("bilgi", "Konuşmacı notu yok", "Hiçbir slaytta konuşmacı notu yok.")
        for t in sunum_tutarlilik(sl)["celiskiler"][:10]:
            ekle("kritik", "Sunum içinde farklı değer", t["aciklama"], t["kaynak"])
        self._denetci(yol.name, [(s["no"], "\n".join([s["baslik"]] + s["metinler"] + [" | ".join(r) for t in s["tablolar"] for r in t]))
                                 for s in sl], yol, ekle)

    def _metin_belgesi(self, yol, ekle, bilgi):
        from .icerik import cikar
        sayfalar = cikar(yol)
        if not sayfalar or not any((m or "").strip() for _, m in sayfalar):
            ekle("eksik", "İçerik yok", "Belgede okunabilir metin bulamadım.")
            return
        self._denetci(yol.name, sayfalar, yol, ekle)
        if yol.suffix.lower() in (".xlsx", ".xlsm"):
            from .ekran import excel_kontrol
            for x in excel_kontrol(yol)["bulgular"]:
                ekle(x["seviye"] if x["seviye"] in ("kritik", "uyari", "bilgi") else "uyari", x["baslik"], x["aciklama"], x["kaynak"])
        metin = "\n".join(m for _, m in sayfalar)
        self._cok_dil(metin, ekle, yol)
        if yol.suffix.lower() == ".docx" and re.search(r"[؀-ۿ]", metin):
            import zipfile
            with zipfile.ZipFile(yol) as z:
                x = z.read("word/document.xml").decode("utf-8", "ignore")
            if "<w:bidi" not in x and "<w:rtl" not in x:
                ekle("uyari", "Arapça metin sağdan sola işaretli değil", "Arapça paragraflar RTL (sağdan sola) olarak "
                     "biçimlenmemiş; satır sonları ve noktalama ters görünebilir.", "Word paragraf biçimi")

    def _denetci(self, ad, sayfalar, yol, ekle):
        try:
            from .denetci import Denetci
            d = Denetci(self.v, getattr(self.y, "kutuphane", None), getattr(self.y, "kilitler", None))
            r = d.denetle(ad, sayfalar, yol=str(yol))
        except Exception as e:
            log.warning("Denetçi çalışmadı: %s", type(e).__name__)
            return
        for x in r.get("bulgular", []):
            if x["seviye"] == "onay_bekliyor":
                continue  # onay ayrıca değerlendirilir
            sev = {"kritik": "kritik", "uyari": "uyari", "bilgi": "bilgi", "eksik_kaynak": "eksik",
                   "dogrulandi": "dogrulandi"}.get(x["seviye"], "uyari")
            ekle(sev, x["tur"], x["aciklama"], x.get("kaynak"))

    def _cok_dil(self, metin, ekle, yol):
        from .kutuphane import URUN_ADLARI
        arapca = len(re.findall(r"[؀-ۿ]", metin))
        if arapca > 20:
            urunler = [u for u in URUN_ADLARI if u in sade(metin)]
            if False:  # COMMUNITY: kurum ürün adı denetimi kaldırıldı (ürün adları ayardan gelmeli)
                ekle("uyari", "Ürün adı korunmamış olabilir", "Arapça metinde Latin harfli ürün adı bulamadım; "
                     "ürün adlarının çevrilmeden aynen kalması gerekir.", "Çok dilli metin kontrolü")
            if "?" in metin and "؟" not in metin:
                ekle("bilgi", "Arapça soru işareti", "Arapça metinde Latin soru işareti (?) var; Arapçada '؟' kullanılır.")

    # ------------------------------------------------------------ sonuç
    def _sonuc(self, yol, tur, bulgular, bilgi, kurallar=None):
        sev = {x["seviye"] for x in bulgular}
        if "kritik" in sev:
            durum = "Kritik sorun"
        elif "uyari" in sev:
            durum = "Kontrol gerekiyor"
        elif "eksik" in sev:
            durum = "Kaynak eksik"
        elif "onay" in sev:
            durum = "Onay bekliyor"
        else:
            durum = "Uygun"
        sira = {"kritik": 0, "uyari": 1, "eksik": 2, "onay": 3, "bilgi": 4, "dogrulandi": 5}
        bulgular.sort(key=lambda x: sira.get(x["seviye"], 9))
        return {"yol": str(yol), "ad": Path(yol).name, "tur": tur, "durum": durum, "bulgular": bulgular, "bilgi": bilgi,
                "kurallar": [{"anahtar": k, "deger": r["deger"], "kaynak": r.get("kaynak")} for k, r in (kurallar or {}).items()],
                "zaman": dt.datetime.now().isoformat(timespec="seconds")}

    # ------------------------------------------------------------ çoklu
    def toplu(self, yollar, proje_id=None, azami=150, durdu=None, ilerle=None):
        sonuc = []
        yollar = [Path(p) for p in yollar if Path(p).suffix.lower() in DENETLENEBILIR][:azami]
        for i, p in enumerate(yollar):
            if durdu and durdu():
                break
            sonuc.append(self.denetle(p, proje_id=proje_id))
            if ilerle:
                ilerle(i + 1, len(yollar))
        sonuc.sort(key=lambda r: (DURUM_SIRA.get(r["durum"], 9), r["ad"].lower()))
        return sonuc

    @staticmethod
    def ozet(sonuclar):
        say = {}
        for r in sonuclar:
            say[r["durum"]] = say.get(r["durum"], 0) + 1
        return say

    @staticmethod
    def excel_sayfalari(sonuclar):
        ana = {"ad": "Teslim Kontrolü", "basliklar": ["Dosya", "Tür", "Durum", "En önemli bulgu", "Bulgu sayısı", "Ölçü / bilgi",
                                                     "Onay", "Son değişiklik", "Yol"],
               "satirlar": [], "durum_sutunu": 2, "baglanti_sutunu": 8, "genislik": [34, 12, 18, 60, 10, 28, 26, 16, 12]}
        detay = {"ad": "Bulgular", "basliklar": ["Dosya", "Seviye", "Bulgu", "Açıklama", "Kaynak"], "satirlar": [],
                 "genislik": [34, 12, 26, 80, 34]}
        sev_ad = {"kritik": "Kritik", "uyari": "Kontrol", "eksik": "Kaynak eksik", "onay": "Onay bekliyor", "bilgi": "Bilgi",
                  "dogrulandi": "Doğrulandı"}
        for r in sonuclar:
            b = r["bilgi"]
            olcu = b.get("piksel") or b.get("sayfa_olcu_cm") or b.get("cozunurluk") or (f"{b['slayt']} slayt" if b.get("slayt") else "")
            if b.get("etkin_ppi"):
                olcu += f" · ~{b['etkin_ppi']} PPI"
            o = b.get("onay") or {}
            onay = (f"Onaylı ({o.get('tarih') or ''})" + (" — SONRA DEĞİŞMİŞ" if o.get("degisti") else "")) if o.get("onayli") \
                else ("Onay kaydı yok" + (f" (adında '{o['ipucu']}' var — ipucu)" if o.get("ipucu") else ""))
            ilk = next((x for x in r["bulgular"] if x["seviye"] != "onay"), None)
            ana["satirlar"].append([r["ad"], r["tur"], r["durum"], (f"{ilk['baslik']}: {ilk['aciklama']}" if ilk else "—"),
                                    len(r["bulgular"]), olcu, onay, b.get("degisim"), r["yol"]])
            for x in r["bulgular"]:
                detay["satirlar"].append([r["ad"], sev_ad.get(x["seviye"], x["seviye"]), x["baslik"], x["aciklama"], x.get("kaynak")])
        return [ana, detay]
