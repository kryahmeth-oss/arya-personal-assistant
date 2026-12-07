"""ARYA 6 — Akıllı Proje Beyni: Proje Radarı, Geliştirme Defteri, Kreatif Stüdyo, Bilgi Kütüphanesi, Karar Defteri,
görevler, sürüm kilitleri ve görev kartlarının ÜSTÜNDE ortak proje bilgi katmanı. Yeni bir veritabanı kurmaz; mevcut
tabloları okur. Kesin bilgi ile öneri ayrı tutulur: yalnız kullanıcının kaydettiği / onayladığı ilişkiler "kesin",
ad benzerliği ve keşif eşleşmeleri "öneri"dir. Geliştirme geçmişinden kendiliğinden "tamamlandı" kararı ÜRETİLMEZ."""

import datetime as dt
import json
import logging
import re
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.proje_beyni")
GENEL = {"isi", "proje", "projesi", "projes", "yeni", "son", "ve", "icin", "the", "and", "app", "web", "site",
         "sitesi", "uygulama", "uygulamasi", "rapor", "raporu", "hazirla", "incele", "durum", "durumu", "nerede", "kalmistik",
         "en", "bir", "bu", "su", "ile", "arya", "hazirlik", "hazirliklarimizi", "hazirliklari", "eksikleri", "belirle",
         "kontrol", "dosyasi", "olustur", "yap", "baslayalim", "icin", "fuari", "fuar"}
_DEGISEN = re.compile(r"(?i)değiş|eklendi|eklenen|yeni özellik|güncellen|modül|yazıldı|kuruldu|entegre")
_KAPANAN = re.compile(r"(?i)düzeltildi|giderildi|çözüldü|kapandı|tamamlandı|geçti|✓|✅|\bfixed\b|\bdone\b")
_BEKLEYEN = re.compile(r"(?i)bilinen (sorun|eksik)|eksik|yapılmadı|tamamlanmadı|kontrol bekl|açık sorun|sınırlama|todo|"
                       r"yapılacak|kanıtlanmadı|denenmedi|doğrulanmadı|bekliyor|\bkalan\b|known issue|not tested")


def ayirt_edici(metin):
    return [t for t in sade(metin or "").replace("_", " ").replace("-", " ").split() if len(t) > 2 and t not in GENEL]


class ProjeBeyni:
    def __init__(self, yonetici):
        self.y = yonetici
        self.v = yonetici.v

    def _tablo(self, ad):
        return bool(self.v.sorgu("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (ad,)))

    # ------------------------------------------------------------ bul
    def bul(self, metin, tur=None):
        """Söylenen projeyi bulur. Döner: {"tur": "proje"|"gelistirme"|"kreatif", "id", "ad", "kayit", "guven", "adaylar"}
        ya da None. tur="gelistirme" verilirse yazılım projesi öncelikli."""
        adaylar = []
        anahtar = ayirt_edici(metin)
        if not anahtar:
            return self._arya_kendisi(metin)
        try:
            p, esitler = self.y.isler.proje_eslestir(metin or "", esik=2)
        except Exception:
            p, esitler = None, []
        if p:
            adaylar.append((10 + (2 if tur != "gelistirme" else 0), "proje", p))

        def puan(ad):
            a = set(ayirt_edici(ad))
            if not a:
                return 0
            ortak = sum(1 for k in anahtar if any(x.startswith(k[:5]) or k.startswith(x[:5]) for x in a))
            return ortak / max(len(anahtar), 1) * 8 + ortak
        for p_ in self.v.sorgu("SELECT * FROM projeler WHERE silindi=0"):
            s = puan(p_["ad"])
            if s >= 4 and (not p or p_["id"] != p["id"]):
                adaylar.append((s, "proje", p_))
        if self._tablo("gelistirme"):
            for g in self.v.sorgu("SELECT * FROM gelistirme"):
                s = puan(g["ad"] or Path(g["yol"] or "").name)
                if s >= 4:
                    adaylar.append((s + (3 if tur == "gelistirme" else 0), "gelistirme", g))
        if self._tablo("kreatif"):
            for g in self.v.sorgu("SELECT DISTINCT grup FROM kreatif"):
                s = puan(g["grup"] or "")
                if s >= 5:
                    adaylar.append((s - 1, "kreatif", {"ad": g["grup"], "id": None}))
        if not adaylar:
            return self._arya_kendisi(metin)
        adaylar.sort(key=lambda a: a[0], reverse=True)
        s, t, k = adaylar[0]
        return {"tur": t, "id": k.get("id"), "ad": k.get("ad") or Path(k.get("yol") or "").name, "kayit": dict(k),
                "guven": "kesin" if t == "proje" and s >= 10 else "olası",
                "gelistirme_aday": next((k_.get("id") for s_, t_, k_ in adaylar if t_ == "gelistirme" and s_ >= 4), None),
                "adaylar": [{"tur": t_, "ad": k_.get("ad") or Path(k_.get("yol") or "").name, "puan": round(s_, 1)}
                            for s_, t_, k_ in adaylar[:5]]}

    def _arya_kendisi(self, metin):
        """'arya' sözcüğü her komutta geçtiği için ayırt edici sayılmaz. 'ARYA projesi / ARYA'nın son raporu' gibi açık bir
        yazılım sorusu başka hiçbir projeyle eşleşmezse ARYA'nın kendi kurulum klasörü (geliştirme raporlarıyla) hedef alınır."""
        s = sade(metin or "")
        if not re.search(r"\barya\w*", s):
            return None
        if not (re.search(r"proje|gelistirme|yazilim|kod|surum|rapor", s) or len(s.split()) <= 2):  # "ARYA" / "ARYA asistanı" tek başına
            return None
        from .yollar import KOK
        kayit = {"ad": "ARYA", "yol": str(KOK), "proje_id": None}
        return {"tur": "gelistirme", "id": None, "ad": "ARYA", "kayit": kayit, "guven": "kesin", "gelistirme_aday": None,
                "adaylar": [{"tur": "gelistirme", "ad": "ARYA (kurulum klasörü)", "puan": 0}]}

    # ------------------------------------------------------------ harita
    def klasorler(self, hedef):
        """[(yol, 'kesin'|'öneri')]"""
        sonuc = []
        k = hedef.get("kayit") or {}
        if hedef["tur"] == "gelistirme" and k.get("yol"):
            sonuc.append((k["yol"], "kesin"))
        if hedef["tur"] == "proje":
            try:
                for y_ in json.loads(k.get("klasorler") or "[]"):
                    sonuc.append((y_ if isinstance(y_, str) else y_.get("yol"), "kesin"))
            except Exception:
                pass
            if self._tablo("proje_baglantilari"):
                for b in self.v.sorgu("SELECT yol, onay FROM proje_baglantilari WHERE proje_id=? AND onay>=0", (hedef["id"],)):
                    sonuc.append((b["yol"], "kesin" if b["onay"] == 1 else "öneri"))
            for g in self.v.sorgu("SELECT yol FROM gelistirme WHERE proje_id=?", (hedef["id"],)) if self._tablo("gelistirme") else []:
                sonuc.append((g["yol"], "kesin"))
            # ARYA 6.1: kullanıcının onayladığı klasör bağları proje_dosyalari'na da yazılıyor; klasör olanlar kesin kök sayılır
            for r in self.v.sorgu("SELECT yol FROM proje_dosyalari WHERE proje_id=?", (hedef["id"],)):
                try:
                    if Path(r["yol"]).is_dir():
                        sonuc.append((r["yol"], "kesin"))
                except OSError:
                    pass
        if hedef["tur"] == "kreatif" and self._tablo("kreatif"):
            ust = {}
            for r in self.v.sorgu("SELECT yol FROM kreatif WHERE grup=?", (hedef["ad"],)):
                ust[str(Path(r["yol"]).parent)] = 1
            sonuc += [(y_, "öneri") for y_ in list(ust)[:5]]
        gorulen, temiz = set(), []
        for y_, g in sonuc:
            if y_ and y_ not in gorulen:
                gorulen.add(y_)
                temiz.append((y_, g))
        return temiz

    def dosyalar(self, hedef, azami=400, durdu=None):
        """[{"yol", "ad", "uz", "mtime", "guven"}] — kayıtlı dosyalar + klasörlerin içi (derinlik 4)."""
        sonuc = {}
        if hedef["tur"] == "proje":
            for r in self.v.sorgu("SELECT yol FROM proje_dosyalari WHERE proje_id=?", (hedef["id"],)):
                p = Path(r["yol"])
                if p.is_file():  # klasörler klasorler() üzerinden taranır
                    sonuc[str(p)] = {"yol": str(p), "ad": p.name, "uz": p.suffix.lower(), "mtime": p.stat().st_mtime, "guven": "kesin"}
        import os
        for kok, guven in self.klasorler(hedef):
            kp = Path(kok)
            if not kp.is_dir():
                continue
            for k_, dizinler, adlar in os.walk(kp):
                if durdu and durdu():
                    break
                derinlik = len(Path(k_).relative_to(kp).parts)
                dizinler[:] = [d for d in dizinler if not d.startswith((".", "node_modules", "__pycache__", "venv", ".venv"))
                               and d not in ("dist", "build") and derinlik < 4]
                for a in adlar:
                    if a.startswith(("~$", ".")):
                        continue
                    p = Path(k_) / a
                    try:
                        sonuc.setdefault(str(p), {"yol": str(p), "ad": a, "uz": p.suffix.lower(), "mtime": p.stat().st_mtime,
                                                  "guven": guven})
                    except OSError:
                        continue
                    if len(sonuc) >= azami:
                        break
                if len(sonuc) >= azami:
                    break
        if len(sonuc) < 3 and hedef["tur"] != "gelistirme":
            anahtar = ayirt_edici(hedef["ad"])[:3]
            try:
                for r in self.y.dizin.ara(" ".join(anahtar), sinir=25, icerik_ile=False):
                    ys = sade(r["yol"]).replace("_", " ").replace("-", " ")
                    if anahtar and all(k[:5] in ys for k in anahtar[:2]):
                        sonuc.setdefault(r["yol"], {"yol": r["yol"], "ad": r["ad"], "uz": Path(r["ad"]).suffix.lower(),
                                                    "mtime": r.get("mtime"), "guven": "öneri (ad benzerliği)"})
            except Exception:
                pass
        return sorted(sonuc.values(), key=lambda d: d.get("mtime") or 0, reverse=True)

    def harita(self, hedef, dosya_azami=400, durdu=None):
        pid = hedef["id"] if hedef["tur"] == "proje" else (hedef.get("kayit") or {}).get("proje_id")
        dosyalar = self.dosyalar(hedef, azami=dosya_azami, durdu=durdu)
        kilitli = {}
        if self._tablo("kilitler"):
            for r in self.v.sorgu("SELECT yol, onay_tarihi, sha256 FROM kilitler WHERE aktif=1"):
                kilitli[r["yol"]] = r
        surum_re = re.compile(r"(?i)(?<![a-z])(v|rev|r|sürüm|surum|versiyon)[\s_.-]?(\d+)")
        gruplar = {}
        for d in dosyalar:
            kok = re.sub(r"(?i)[\s_.-]*(v|rev|r|final|son|onay\w*|yeni|eski|kopya|copy|\(\d+\))[\s_.-]*\d*", "", Path(d["ad"]).stem)
            gruplar.setdefault((sade(kok)[:40], d["uz"]), []).append(d)
        surumler = []
        for (_, uz), liste in gruplar.items():
            if len(liste) > 1:
                liste = sorted(liste, key=lambda d: d.get("mtime") or 0, reverse=True)
                surumler.append({"son": liste[0], "eskiler": liste[1:6]})
        harita = {
            "ad": hedef["ad"], "tur": hedef["tur"], "guven": hedef.get("guven"),
            "kurum": (hedef.get("kayit") or {}).get("kurum"),
            "klasorler": [{"yol": y_, "guven": g} for y_, g in self.klasorler(hedef)],
            "dosya_sayisi": len(dosyalar), "dosyalar": dosyalar,
            "son_degisen": dosyalar[:15],
            "surumler": surumler[:30],
            "onayli": [{"yol": y_, "tarih": r["onay_tarihi"]} for y_, r in kilitli.items()
                       if any(y_ == d["yol"] for d in dosyalar)],
            "teslim_ipucu": [d for d in dosyalar if re.search(r"(?i)final|teslim|baski|baskı|print|onay|son ?surum", d["ad"])][:20],
            "gorseller": [d for d in dosyalar if d["uz"] in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".psd", ".ai", ".webp")][:40],
            "videolar": [d for d in dosyalar if d["uz"] in (".mp4", ".mov", ".m4v", ".mkv")][:20],
            "belgeler": [d for d in dosyalar if d["uz"] in (".pdf", ".docx", ".xlsx", ".pptx", ".md")][:60],
            "kararlar": [], "acik_gorevler": [], "tamamlanan": [], "teknik": [], "gelistirme": None, "gorev_kartlari": [],
            "kurallar": [],
        }
        if pid:
            try:
                harita["kararlar"] = [{"metin": k["icerik"], "tarih": (k.get("olusturma") or "")[:10]}
                                      for k in self.y.isler.kayitlar(kategori="karar", proje_id=pid, sinir=20)]
            except Exception:
                pass
            harita["acik_gorevler"] = [dict(g) for g in self.v.sorgu(
                "SELECT baslik, son_tarih, oncelik, durum FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' AND proje_id=?", (pid,))]
            harita["tamamlanan"] = [dict(g) for g in self.v.sorgu(
                "SELECT baslik, tamamlanma FROM gorevler WHERE silindi=0 AND durum='tamamlandi' AND proje_id=? "
                "ORDER BY tamamlanma DESC LIMIT 15", (pid,))]
            if self._tablo("kutuphane"):
                harita["teknik"] = [dict(r) for r in self.v.sorgu(
                    "SELECT ad, yol, onay_durumu FROM kutuphane WHERE silindi=0 AND proje_id=?", (pid,))]
            try:
                from .kule import kurallari_getir
                harita["kurallar"] = [{"anahtar": k, "deger": r["deger"], "aciklama": r.get("aciklama"), "kaynak": r.get("kaynak")}
                                      for k, r in kurallari_getir(self.v, pid, hedef["ad"]).items()]
            except Exception:
                pass
        elif hedef["ad"]:
            try:
                from .kule import kurallari_getir
                harita["kurallar"] = [{"anahtar": k, "deger": r["deger"], "aciklama": r.get("aciklama"), "kaynak": r.get("kaynak")}
                                      for k, r in kurallari_getir(self.v, None, hedef["ad"]).items()]
            except Exception:
                pass
        g = None
        if hedef["tur"] == "gelistirme":
            g = hedef["kayit"]
        elif pid and self._tablo("gelistirme"):
            r = self.v.sorgu("SELECT * FROM gelistirme WHERE proje_id=? ORDER BY son_degisim DESC LIMIT 1", (pid,))
            g = dict(r[0]) if r else None
        if not g and hedef.get("gelistirme_aday") and self._tablo("gelistirme"):
            r = self.v.sorgu("SELECT * FROM gelistirme WHERE id=?", (hedef["gelistirme_aday"],))
            if r:
                g = dict(r[0])
                harita["gelistirme_eslesme"] = "ad benzerliği (kesin bağ yok)"
        if g:
            harita["gelistirme"] = self.gelistirme_raporu(g)
            if g.get("yol") and not any(k["yol"] == g["yol"] for k in harita["klasorler"]):
                harita["klasorler"].append({"yol": g["yol"], "guven": "öneri" if harita.get("gelistirme_eslesme") else "kesin"})
        if self._tablo("gorev_kartlari"):
            harita["gorev_kartlari"] = [dict(r) for r in self.v.sorgu(
                "SELECT id, ad, durum, guncelleme FROM gorev_kartlari WHERE proje_adi=? ORDER BY id DESC LIMIT 10", (hedef["ad"],))]
        return harita

    # ------------------------------------------------------------ geliştirme raporu
    def gelistirme_raporu(self, g):
        """Son geliştirme raporunu GERÇEKTEN okur; değişen/kapanan/bekleyen maddeleri raporun kendi satırlarından çıkarır."""
        sonuc = {"ad": g.get("ad"), "yol": g.get("yol"), "surum": g.get("surum"), "teknoloji": g.get("teknoloji"),
                 "son_degisim": dt.datetime.fromtimestamp(g["son_degisim"]).strftime("%d.%m.%Y %H:%M") if g.get("son_degisim") else None,
                 "rapor": None, "degisen": [], "kapanan": [], "bekleyen": [], "testler": [], "yedekler": []}
        try:
            sonuc["testler"] = json.loads(g.get("test_raporu") or "[]")[:10]
            sonuc["yedekler"] = json.loads(g.get("yedekler") or "[]")[:10]
        except Exception:
            pass
        kok = Path(g.get("yol") or "")
        adaylar = []
        if g.get("son_rapor") and (kok / g["son_rapor"]).exists():
            adaylar.append(kok / g["son_rapor"])
        try:
            adaylar += sorted((p for p in kok.glob("*.md") if re.search(r"(?i)rapor|report|changelog|degisiklik|notlar|readme", p.name)),
                              key=lambda p: p.stat().st_mtime, reverse=True)[:3]
        except OSError:
            pass
        if not adaylar:
            return sonuc
        rapor = adaylar[0]
        try:
            metin = rapor.read_text(encoding="utf-8", errors="ignore")[:200_000]
        except OSError:
            return sonuc
        sonuc["rapor"] = {"ad": rapor.name, "yol": str(rapor),
                          "tarih": dt.datetime.fromtimestamp(rapor.stat().st_mtime).strftime("%d.%m.%Y %H:%M")}
        bolum = ""
        for satir in metin.splitlines():
            s = satir.strip()
            if not s:
                continue
            if s.startswith("#"):
                bolum = s.lstrip("# ").strip()
                continue
            if not re.match(r"^([-*•]|\d+[.)]|\|)", s) and len(s) > 220:
                continue
            temiz = re.sub(r"^([-*•]|\d+[.)])\s*", "", s).strip("| ").strip()
            if len(temiz) < 6 or set(temiz) <= set("-|: "):
                continue
            hedefler = []
            if _BEKLEYEN.search(bolum) or _BEKLEYEN.search(temiz):
                hedefler.append("bekleyen")
            elif _KAPANAN.search(bolum) or _KAPANAN.search(temiz):
                hedefler.append("kapanan")
            elif _DEGISEN.search(bolum) or _DEGISEN.search(temiz):
                hedefler.append("degisen")
            for h in hedefler:
                if len(sonuc[h]) < 12 and temiz[:240] not in sonuc[h]:
                    sonuc[h].append(temiz[:240])
        return sonuc

    # ------------------------------------------------------------ "nerede kalmıştık?"
    def son_durum(self, metin):
        hedef = self.bul(metin)
        if not hedef:
            return None, None
        h = self.harita(hedef, dosya_azami=300)
        parca = []
        g = h.get("gelistirme")
        if g and g.get("rapor"):
            parca.append(f"Bu projenin son geliştirme raporunu buldum: {g['rapor']['ad']} ({g['rapor']['tarih']})"
                         + (", yazılım klasörünü ad benzerliğiyle eşleştirdim" if h.get("gelistirme_eslesme") else "") + ".")
            if g["degisen"]:
                parca.append("Değişenler: " + "; ".join(x[:90] for x in g["degisen"][:3]) + ".")
            if g["kapanan"]:
                parca.append("Kapananlar: " + "; ".join(x[:90] for x in g["kapanan"][:3]) + ".")
            if g["bekleyen"]:
                parca.append("Hâlâ kontrol bekleyen: " + "; ".join(x[:90] for x in g["bekleyen"][:3]) + ".")
        elif h["son_degisen"]:
            d = h["son_degisen"][0]
            parca.append(f"Geliştirme raporu bulamadım. En son değişen dosya {d['ad']} "
                         f"({dt.datetime.fromtimestamp(d['mtime']).strftime('%d.%m.%Y') if d.get('mtime') else '?'})"
                         + (" — bu dosyanın projeye ait olduğu kesin değil." if d["guven"] != "kesin" else "."))
        if h["acik_gorevler"]:
            parca.append(f"{len(h['acik_gorevler'])} açık görev var; ilki: {h['acik_gorevler'][0]['baslik']}.")
        elif hedef["tur"] == "proje":
            parca.append("Bu projede açık görev kaydı yok.")
        if h["kararlar"]:
            parca.append(f"Son karar: {h['kararlar'][0]['metin'][:120]}.")
        if not parca:
            parca.append("Bu proje için okuyabildiğim bir rapor, dosya ya da görev kaydı bulamadım.")
        if hedef.get("guven") != "kesin":
            parca.insert(0, f"“{hedef['ad']}” olarak eşleştirdim (emin değilim).")
        return " ".join(parca), h

    # ------------------------------------------------------------ toplu ilişki önerileri
    def iliski_onerileri(self, azami=100):
        if not self._tablo("proje_baglantilari"):
            return []
        r = self.v.sorgu("SELECT b.id, b.yol, b.guven, b.dosya_sayisi, b.son_degisim, p.ad proje FROM proje_baglantilari b "
                         "JOIN projeler p ON p.id=b.proje_id WHERE b.onay=0 AND p.silindi=0 ORDER BY b.guven DESC LIMIT ?", (azami,))
        return [dict(x) for x in r]

    def iliskileri_onayla(self, kimlikler, onay=True):
        from .veri import simdi
        n = 0
        for k in kimlikler:
            k = int(k)
            if onay:
                self.v.calistir("UPDATE proje_baglantilari SET onay=1 WHERE id=?", (k,))
                b = self.v.sorgu("SELECT proje_id, yol FROM proje_baglantilari WHERE id=?", (k,))
                if b:
                    self.v.calistir("INSERT OR IGNORE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                                    (b[0]["proje_id"], b[0]["yol"], "kullanici", simdi()))
            else:
                self.v.calistir("UPDATE proje_baglantilari SET onay=-1 WHERE id=?", (k,))
            n += 1
        return n


def bag_sayilari(v):
    """Gerçek veritabanındaki proje bağları (yalnız sayılar): onaylı klasör/dosya bağı, öneri, reddedilen."""
    def say(sql):
        try:
            return v.sorgu(sql)[0]["n"]
        except Exception:
            return None
    return {"onayli_baglanti": say("SELECT COUNT(*) n FROM proje_baglantilari WHERE onay=1"),
            "bekleyen_oneri": say("SELECT COUNT(*) n FROM proje_baglantilari WHERE onay=0"),
            "reddedilen": say("SELECT COUNT(*) n FROM proje_baglantilari WHERE onay=-1"),
            "proje_dosyalari": say("SELECT COUNT(*) n FROM proje_dosyalari"),
            "kullanici_onayli_kayit": say("SELECT COUNT(*) n FROM proje_dosyalari WHERE kaynak='kullanici'"),
            "baglantili_proje": say("SELECT COUNT(DISTINCT proje_id) n FROM proje_baglantilari WHERE onay=1"),
            "proje": say("SELECT COUNT(*) n FROM projeler WHERE silindi=0")}
