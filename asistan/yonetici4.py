"""ARYA 4 yetenekleri (Yonetici'ye karışım sınıfı olarak eklenir).

Odak önerisi · Karar Defteri (çelişki uyarısı) · Proje Dedektifi · Açık dosyayı inceleme · Tek komutla çalışma masası ·
Geliştirme Defteri (son sürüm bulma, Claude/Codex talimatı) · Kreatif Stüdyo (film projeleri, sahneler, Gemini istemi) ·
Fikir Ortağı · Akıllı komut önerileri. Hepsi mevcut verilerle çalışır; kanıtlanamayan şey kesin hüküm olarak söylenmez.
"""
import datetime as dt
import json
import logging
import os
import re
from collections import Counter
from pathlib import Path

from .turkce import sade

log = logging.getLogger("arya.yonetici4")

OFIS = {"excel.exe": "Excel", "winword.exe": "Word", "powerpnt.exe": "PowerPoint", "acrord32.exe": "Acrobat",
        "acrobat.exe": "Acrobat", "foxitpdfreader.exe": "Foxit", "foxitreader.exe": "Foxit", "sumatrapdf.exe": "PDF",
        "msedge.exe": "Edge", "chrome.exe": "Chrome", "notepad.exe": "Not Defteri", "soffice.bin": "LibreOffice"}
DOSYA_ADI = re.compile(r"([^\\/:*?\"<>|]+?\.(xlsx|xlsm|xls|docx|doc|pptx|ppt|pdf|csv|txt|md))", re.I)
GECICI = re.compile(r"(tmp|temp|gecici|geçici|deneme|kopya|copy|yedek|backup|\bold\b|eski|arsiv|archive|tek_tikla|teslim)", re.I)
GENEL_SOZCUK = {"isi", "proje", "projesi", "projes", "yeni", "son", "v1", "v2", "ve", "icin", "the", "and"}
HASSAS_AD = re.compile(r"(sifre|şifre|parola|password|vault|kasa\.kdbx|\.kdbx|\.key$|\.pem$|\.pfx$|anahtar)", re.I)
URUNLER = []  # COMMUNITY: kişisel ARYA'daki kurum ürün adları kaldırıldı; kullanıcı ayarından gelmeli
DILLER = {"tr": "Türkçe", "en": "İngilizce", "eng": "İngilizce", "fr": "Fransızca", "it": "İtalyanca", "ru": "Rusça",
          "ar": "Arapça", "el": "Yunanca", "de": "Almanca"}


def _tarih(t):
    if not t:
        return "?"
    t = dt.datetime.fromtimestamp(t) if isinstance(t, (int, float)) else t
    if isinstance(t, str):
        try:
            t = dt.datetime.fromisoformat(t[:19])
        except ValueError:
            return t[:10]
    gun = (dt.date.today() - t.date()).days
    return "bugün" if gun == 0 else "dün" if gun == 1 else f"{gun} gün önce" if gun < 30 else t.strftime("%d.%m.%Y")


def acik_pencereler():
    """Ön plandan arkaya doğru görünür üst düzey pencereler: [(başlık, süreç_adı)]. Yalnızca istek anında okunur;
    sürekli izleme yapılmaz, ekran görüntüsü alınmaz."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    sonuc = []

    def surec_adi(hwnd):
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            tampon = ctypes.create_unicode_buffer(520)
            n = wintypes.DWORD(520)
            if k.QueryFullProcessImageNameW(h, 0, tampon, ctypes.byref(n)):
                return os.path.basename(tampon.value).lower()
        finally:
            k.CloseHandle(h)
        return ""

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def gez(hwnd, _):
        if u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd) > 0:
            tampon = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, tampon, 512)
            sonuc.append((tampon.value, surec_adi(hwnd)))
        return True
    u.EnumWindows(gez, 0)
    return sonuc


class Yonetici4Mixin:
    # ================================================================ Odak önerisi
    def _n_odak_onerisi(self, p):
        sirali = self.isler.sirali_gorevler(alan=self.modlar.alan()) if hasattr(self.isler, "sirali_gorevler") else []
        if not sirali:
            return self._yanit3("Kayıtlı açık bir görevin yok. Proje Radarı'ndaki aktif projelerden birine dönmek iyi "
                                "olabilir; 'proje radarı' dersen gösteririm.", "gorev")
        ilk = sirali[0]
        g = ilk.get("gorev", ilk) if isinstance(ilk, dict) else ilk
        neden = []
        if g.get("son_tarih"):
            try:
                kalan = (dt.date.fromisoformat(str(g["son_tarih"])[:10]) - dt.date.today()).days
                neden.append("teslimi geçti" if kalan < 0 else "teslimi bugün" if kalan == 0 else
                             "teslimi yarın" if kalan == 1 else f"teslimine {kalan} gün var")
            except ValueError:
                pass
        if (g.get("oncelik") or 3) <= 1:
            neden.append("önceliği yüksek")
        sonra = [x.get("gorev", x)["baslik"] if isinstance(x, dict) else str(x) for x in sirali[1:3]]
        metin = f"Şu an “{g['baslik']}” işine odaklanmanı öneririm" + (f" ({', '.join(neden)})" if neden else "") + "."
        if sonra:
            metin += " Ardından: " + "; ".join(sonra) + "."
        return self._yanit3(metin, "gorev", ek={"gorev_id": g.get("id")})

    # ================================================================ Karar Defteri
    def _n_karar_kaydet(self, p):
        icerik = (p.get("icerik") or "").strip()
        if not icerik:
            self._bekle("girdi", fn=lambda m: self.karar_kaydet(m))
            from .yonetici import Yanit
            return Yanit("Neyi kesinleştirdik? Kararı tek cümleyle söyler misin?", takip=True)
        return self.karar_kaydet(icerik)

    def karar_kaydet(self, icerik, kaynak="Kullanıcı"):
        """Kararı konu, tarih, proje ve kaynakla saklar; aynı konudaki önceki kararla çelişebilirse uyarır."""
        oncekiler = self.isler.kayitlar(kategori="karar", sinir=200)
        tur, kid, proje = self.isler.kaydet(icerik, kategori="karar", kaynak=kaynak)
        uyari = ""
        yeni = set(k for k in sade(icerik).split() if len(k) > 3)
        for r in oncekiler:
            eski = set(k for k in sade(r.get("icerik") or "").split() if len(k) > 3)
            if yeni and eski and len(yeni & eski) / max(1, len(yeni | eski)) >= 0.3 and sade(r["icerik"]) != sade(icerik):
                uyari = (f" Dikkat: aynı konuda {_tarih(r.get('olusturma'))} kaydedilmiş bir karar var: "
                         f"“{r['icerik'][:120]}”. Hangisinin geçerli olduğunu sen belirle; ikisini de sakladım.")
                break
        pr = f" ({proje['ad']} projesine bağlandı)" if proje else ""
        self.v.olay("karar", f"Karar Defteri: {icerik[:80]}", proje["id"] if proje else None, kaynak="kullanici")
        return self._yanit3(f"Karar Defteri'ne yazdım{pr}: “{icerik}”.{uyari}", "hafiza", ek={"karar_id": kid})

    def karar_celiski_kontrol(self, metin):
        """Yeni bir talimat/belge metni önceki kararlarla çelişiyor olabilir mi? [(karar, ortak_kelimeler)]"""
        yeni = set(k for k in sade(metin).split() if len(k) > 3)
        sonuc = []
        for r in self.isler.kayitlar(kategori="karar", sinir=200):
            eski = set(k for k in sade(r.get("icerik") or "").split() if len(k) > 3)
            ortak = yeni & eski
            if len(ortak) >= 2:
                sonuc.append((r, sorted(ortak)))
        return sonuc

    # ================================================================ Proje Dedektifi
    def _proje_bul(self, metin):
        p, esitler = self.isler.proje_eslestir(metin or "", esik=2)
        if not p and getattr(self.isler, "baglam", {}).get("proje"):
            pid = self.isler.baglam["proje"]
            p = self.v.getir("projeler", pid if isinstance(pid, int) else pid.get("id"))
        return p

    def proje_dosyalari(self, proje, sinir=40):
        """Projeye ait dosyalar: kayıtlı ilişkiler + (onaylı/önerilen) klasör eşleşmeleri + dizinde ad eşleşmesi."""
        dosyalar = {}
        for r in self.v.sorgu("SELECT * FROM proje_dosyalari WHERE proje_id=?", (proje["id"],)) if self._tablo_var("proje_dosyalari") else []:
            dosyalar[r.get("yol")] = {"yol": r.get("yol"), "ad": Path(r.get("yol") or "").name, "kaynak": "kayıtlı"}
        klasorler = []
        if self._tablo_var("proje_baglantilari"):
            for b in self.v.sorgu("SELECT * FROM proje_baglantilari WHERE proje_id=?", (proje["id"],)):
                klasorler.append((b.get("yol") or b.get("klasor"), "onaylı" if b.get("onay") == 1 else "öneri"))
        try:
            with self.dizin._kilit:
                for yol, durum in klasorler:
                    if not yol:
                        continue
                    for r in self.dizin.db.execute("SELECT yol, ad, mtime, uzanti FROM dosyalar WHERE klasor_mu=0 AND "
                                                   "yol LIKE ? ORDER BY mtime DESC LIMIT 60", (str(yol) + "%",)):
                        dosyalar.setdefault(r[0], {"yol": r[0], "ad": r[1], "mtime": r[2], "uzanti": r[3],
                                                   "kaynak": f"klasör ({durum})"})
        except Exception:
            pass
        if len(dosyalar) < 5:
            # Ad benzerliği yalnızca öneri: projenin AYIRT EDİCİ sözcüklerinin hepsi (en çok 2'si) dosya yolunda geçmeli.
            # Örn. "Örnek Yönetici Ajandası" için "..._YONETICI_RAPORU.docx" ("ajanda" yok) alınmaz.
            ayirt = [k[:5] for k in sade(proje["ad"] or "").split() if len(k) > 2 and k not in GENEL_SOZCUK]
            gerekli = min(2, len(ayirt))
            try:
                for r in self.dizin.ara(proje["ad"], sinir=15, icerik_ile=False):
                    yol_s = sade(r["yol"]).replace("_", " ").replace("-", " ")
                    if not ayirt or sum(1 for k in ayirt if k in yol_s) < gerekli:
                        continue
                    dosyalar.setdefault(r["yol"], {"yol": r["yol"], "ad": r["ad"], "mtime": r.get("mtime"),
                                                   "uzanti": r.get("uzanti"), "kaynak": "ad benzerliği (öneri)"})
            except Exception:
                pass
        return sorted(dosyalar.values(), key=lambda x: x.get("mtime") or 0, reverse=True)[:sinir]

    def _tablo_var(self, ad):
        try:
            return bool(self.v.sorgu("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (ad,)))
        except Exception:
            return False

    def proje_dedektifi(self, proje):
        gorevler = self.v.sorgu("SELECT * FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' AND proje_id=?",
                                (proje["id"],))
        kararlar = self.isler.kayitlar(kategori="karar", proje_id=proje["id"], sinir=10)
        dosyalar = self.proje_dosyalari(proje)
        kilitli = {r["yol"] for r in self.v.sorgu("SELECT yol FROM kilitler WHERE aktif=1")} if self._tablo_var("kilitler") else set()
        kesin, kontrol = [], []
        if gorevler:
            gecen = [g for g in gorevler if g.get("son_tarih") and str(g["son_tarih"])[:10] < dt.date.today().isoformat()]
            kesin.append(f"{len(gorevler)} açık görev" + (f", {len(gecen)} tanesinin teslimi geçmiş" if gecen else "")
                         + ": " + "; ".join(g["baslik"] for g in gorevler[:4]))
        # Kesin bilgi yalnızca kayıtlı ya da onaylı klasör eşleşmesinden; ad benzerliği/öneri klasörü "kontrol" bölümüne
        guvenli = [d for d in dosyalar if d["kaynak"] in ("kayıtlı", "klasör (onaylı)")]
        tahmini = [d for d in dosyalar if d not in guvenli]
        son = max([d.get("mtime") or 0 for d in guvenli] or [0])
        if son:
            gun = (dt.datetime.now() - dt.datetime.fromtimestamp(son)).days
            kesin.append(f"son dosya değişikliği {_tarih(son)}" + (" (uzun süredir dokunulmamış)" if gun > 30 else ""))
        elif tahmini:
            son_t = max(d.get("mtime") or 0 for d in tahmini)
            kontrol.append(f"projeye bağlı onaylı klasör yok; adı benzeyen {len(tahmini)} dosyaya göre son değişiklik "
                           f"{_tarih(son_t)} (bu dosyaların projeye ait olduğundan emin değilim)")
        belge = [d for d in dosyalar if (d.get("uzanti") or Path(d["ad"]).suffix.lower()) in (".pdf", ".docx", ".xlsx", ".pptx", ".indd", ".ai")]
        kilitsiz = [d for d in belge if d["yol"] not in kilitli]
        if belge and kilitsiz and len(kilitsiz) == len(belge):
            emin = "" if all(d in guvenli for d in belge) else " (bir kısmı yalnız ad benzerliğiyle bulundu)"
            kontrol.append(f"bu projede onaylı (kilitli) sürümü olan belge göremedim; {len(belge)} belge var{emin}, "
                           f"son biri: {kilitsiz[0]['ad']}")
        adlar = " ".join(sade(d["ad"]) for d in dosyalar)
        for tur, kelimeler in (("teknik föy / TDS", ("tds", "foy", "teknik")), ("sunum", ("sunum", ".pptx")),
                               ("katalog", ("katalog",))):
            if any(k in sade(proje.get("ad") or "") + " " + sade(proje.get("aciklama") or "") for k in kelimeler) and \
                    not any(k in adlar for k in kelimeler):
                kontrol.append(f"proje adı/açıklaması {tur} içeriyor ama ilişkili dosyalarda {tur} adlı bir dosya "
                               f"bulamadım (başka klasörde olabilir)")
        bekleyen = [k for k in kararlar if "bekl" in sade(k.get("icerik") or "")]
        if bekleyen:
            kontrol.append("karar bekleyen konu: " + "; ".join(k["icerik"][:80] for k in bekleyen[:3]))
        if not dosyalar:
            kontrol.append("bu projeyle ilişkilendirilmiş dosya yok; Proje Radarı'ndan klasör eşleşmesini onaylarsan "
                           "daha iyi değerlendirebilirim")
        return {"proje": proje["ad"], "kesin": kesin, "kontrol": kontrol, "kararlar": [k["icerik"] for k in kararlar[:5]],
                "dosyalar": [{"ad": d["ad"], "yol": d["yol"], "kaynak": d["kaynak"], "zaman": _tarih(d.get("mtime"))}
                             for d in dosyalar[:12]]}

    def _n_proje_dedektif(self, p):
        proje = self._proje_bul(p.get("sorgu") or p.get("_metin"))
        if not proje:
            return self._yanit3("Hangi projeyi kastettiğini çıkaramadım. Proje adını söyler misin? Örneğin "
                                "“Örnek projesinde ne eksik?”", "proje")
        r = self.proje_dedektifi(proje)
        metin = f"{r['proje']}: " + ("Kesin olanlar: " + "; ".join(r["kesin"]) + ". " if r["kesin"] else "")
        metin += ("Kontrol etmen iyi olabilecekler: " + "; ".join(r["kontrol"]) + "." if r["kontrol"] else
                  "Kayıtlardan kanıtlayabildiğim bir eksik görmedim; bu, eksik olmadığı anlamına gelmez.")
        return self._yanit3(metin, "proje", ek={"dedektif": r})

    # ================================================================ Açık dosyayı incele
    def acik_dosya_bul(self):
        """Ön plandaki Office/PDF penceresinden dosya adını, dizinden ya da yaygın klasörlerden yolunu bulur."""
        for baslik, surec in acik_pencereler():
            if surec in ("pythonw.exe", "python.exe") or "ARYA" in baslik:
                continue
            uygulama = OFIS.get(surec)
            m = DOSYA_ADI.search(baslik)
            if not (uygulama or m):
                continue
            ad = m.group(1).strip() if m else None
            if not ad and uygulama in ("Excel", "Word", "PowerPoint"):
                ad = re.split(r"\s[-—]\s", baslik)[0].strip()  # "Urun_TDS - Excel" (uzantı gizli)
            if not ad:
                continue
            kaydedilmemis = baslik.startswith("*") or "kaydedilmedi" in baslik.lower()
            return {"ad": ad.lstrip("* "), "uygulama": uygulama or surec, "baslik": baslik,
                    "yol": self._ada_gore_yol(ad.lstrip("* ")), "kaydedilmemis_isareti": kaydedilmemis}
        return None

    def _ada_gore_yol(self, ad):
        try:
            sade_ad = Path(ad).stem
            for r in self.dizin.ara(sade_ad, sinir=5, icerik_ile=False):
                if Path(r["ad"]).stem.lower() == sade_ad.lower() and (not Path(ad).suffix or r["ad"].lower() == ad.lower()):
                    return r["yol"]
        except Exception:
            pass
        for kok in ("~/Desktop", "~/Documents", "~/Downloads", "~/OneDrive"):
            k = Path(os.path.expanduser(kok))
            for p in list(k.glob(ad))[:1] + list(k.glob(f"*/{ad}"))[:1]:
                return str(p)
        return None

    def _n_acik_dosya(self, p):
        bilgi = self.acik_dosya_bul()
        if not bilgi:
            return self._yanit3("Önde açık bir Excel, Word, PowerPoint ya da PDF penceresi göremedim. Dosyayı öne getirip "
                                "tekrar söyler misin? Ya da dosyayı Evrak Masası'na sürükleyebilirsin.", "dosya")
        if not bilgi["yol"]:
            return self._yanit3(f"{bilgi['uygulama']} içinde “{bilgi['ad']}” açık ama dosyanın diskteki yerini "
                                "bulamadım (dizinlenen klasörlerde değil). Evrak Masası'na sürüklersen incelerim.", "dosya")
        return self.dosyayi_incele(bilgi["yol"], p.get("soru") or p.get("_metin") or "", bilgi)

    def dosyayi_incele(self, yol, soru, bilgi=None):
        """Dosyayı DEĞİŞTİRMEDEN inceler: Excel sütunları/eksik hücreler, sunum başlıkları, Word/PDF özeti."""
        from .icerik import cikar, xlsx_hucreler
        yol = Path(yol)
        S = sade(soru)
        uz = yol.suffix.lower()
        uyari = (" Not: diskteki son KAYDEDİLMİŞ hâlini inceledim; kaydedilmemiş değişikliklerin varsa onları "
                 "göremem, önce kaydetmen gerekir.")
        self.isler.baglam["dosya"] = str(yol)
        try:
            if uz in (".xlsx", ".xlsm"):
                h = xlsx_hucreler(yol)
                sayfalar = {}
                for anahtar, deger in h.items():
                    sayfa, ref = anahtar.split("!", 1)
                    sutun, satir = re.match(r"([A-Z]+)(\d+)", ref).groups()
                    sayfalar.setdefault(sayfa, {}).setdefault(int(satir), {})[sutun] = deger
                parca = []
                for sayfa, satirlar in list(sayfalar.items())[:4]:
                    ilk = min(satirlar)
                    basliklar = [str(v) for _, v in sorted(satirlar[ilk].items(), key=lambda x: (len(x[0]), x[0]))]
                    son_satir = max(satirlar)
                    bos = []
                    for s, (sutun_harf) in [(s, sh) for s in [ilk] for sh in sorted(satirlar[ilk], key=lambda x: (len(x), x))]:
                        dolu = sum(1 for r in range(ilk + 1, son_satir + 1) if satirlar.get(r, {}).get(sutun_harf) not in (None, ""))
                        eksik = (son_satir - ilk) - dolu
                        if eksik > 0:
                            bos.append(f"{satirlar[ilk][sutun_harf]}: {eksik} boş")
                    parca.append(f"“{sayfa}” sayfası: {son_satir - ilk} veri satırı; sütunlar: {', '.join(basliklar[:15])}"
                                 + (f". Boş hücreler — {'; '.join(bos[:6])}" if ("eksik" in S or "bos" in S) and bos else ""))
                return self._yanit3(f"{yol.name}: " + " · ".join(parca) + "." + uyari, "dosya", ek={"yol": str(yol)})
            sayfalar = cikar(yol)
            if not sayfalar or not any(m.strip() for _, m in sayfalar):
                return self._yanit3(f"{yol.name} içinden metin okuyamadım; taranmış görsel ya da resim tabanlı olabilir. "
                                    "Görsel içeriği okuyamıyorum.", "dosya", ek={"yol": str(yol)})
            if uz == ".pptx":
                basliklar = [f"{no}. {(m.strip().splitlines() or [''])[0][:70]}" for no, m in sayfalar if m.strip()]
                return self._yanit3(f"{yol.name}: {len(sayfalar)} slayt. Başlıklar: " + "; ".join(basliklar[:14]) + "." + uyari,
                                    "dosya", ek={"yol": str(yol)})
            metin = "\n".join(m for _, m in sayfalar)
            if self.beyin.kurulu_mu() and ("ozet" in S or "incele" in S or "degerlendir" in S):
                self.baglam_belgeleri = [(yol.name, metin[:4000])]
                y = self.yz_cevapla(f"Bu belgeyi kısaca özetle: ana konu, önemli noktalar, varsa eksikler.", _sessiz=True)
                return self._yanit3(f"{yol.name} ({len(sayfalar)} sayfa): {y.metin}" + uyari, "dosya",
                                    motor=getattr(y, "motor", None), ek={"yol": str(yol)})
            ilk = " ".join(metin.split())[:400]
            return self._yanit3(f"{yol.name} ({len(sayfalar)} sayfa). Başlangıcı: {ilk}…" + uyari, "dosya", ek={"yol": str(yol)})
        except Exception as e:
            log.warning("Dosya incelenemedi: %s", type(e).__name__)
            return self._yanit3(f"{yol.name} dosyasını okuyamadım ({type(e).__name__}). Dosya açıkken kilitli olabilir; "
                                "kapatıp tekrar dener misin?", "dosya")

    # ================================================================ Çalışma masası
    def calisma_masasi(self, sorgu):
        proje = self._proje_bul(sorgu)
        dosyalar = self.proje_dosyalari(proje) if proje else []
        if not dosyalar:
            try:
                dosyalar = [{"yol": r["yol"], "ad": r["ad"], "mtime": r.get("mtime"), "uzanti": r.get("uzanti"),
                             "kaynak": "arama"} for r in self.dizin.ara(sorgu, sinir=20)]
            except Exception:
                dosyalar = []
        excel = next((d for d in dosyalar if Path(d["ad"]).suffix.lower() in (".xlsx", ".xlsm", ".xls")), None)
        foy = next((d for d in dosyalar if Path(d["ad"]).suffix.lower() in (".pdf", ".docx")
                    and re.search(r"tds|foy|föy|teknik|datasheet", d["ad"], re.I)), None) or \
            next((d for d in dosyalar if Path(d["ad"]).suffix.lower() == ".pdf"), None)
        gorevler = self.v.sorgu("SELECT id, baslik, son_tarih FROM gorevler WHERE silindi=0 AND durum!='tamamlandi' AND "
                                "proje_id=? ORDER BY COALESCE(son_tarih,'9999')", (proje["id"],)) if proje else []
        kararlar = [k["icerik"] for k in self.isler.kayitlar(kategori="karar", proje_id=proje["id"], sinir=5)] if proje else []
        return {"baslik": proje["ad"] if proje else sorgu, "proje_id": proje["id"] if proje else None,
                "ozet": (proje.get("son_ozet") or proje.get("aciklama") or "") if proje else "",
                "excel": excel, "foy": foy, "gorevler": gorevler, "kararlar": kararlar,
                "dosyalar": [{"ad": d["ad"], "yol": d["yol"], "zaman": _tarih(d.get("mtime"))} for d in dosyalar[:10]]}

    def _n_calisma_masasi(self, p):
        sorgu = p.get("sorgu") or ""
        m = self.calisma_masasi(sorgu)
        parca = [f"{m['baslik']} çalışma masası hazır."]
        if m["excel"]:
            parca.append(f"Son Excel: {m['excel']['ad']}.")
        if m["foy"]:
            parca.append(f"Son teknik föy: {m['foy']['ad']}.")
        parca.append(f"{len(m['gorevler'])} açık görev" + (", son kararlar: " + "; ".join(k[:60] for k in m["kararlar"][:2]) if m["kararlar"] else "") + ".")
        acici = getattr(self, "panel_ac", None)
        if callable(acici):
            try:
                acici("masa", sorgu)
                parca.append("Panelde açtım.")
            except Exception:
                pass
        return self._yanit3(" ".join(parca), "proje", ek={"masa": m})

    # ================================================================ Geliştirme Defteri
    def gelistirme_bul_klasor(self, sorgu):
        """Defterde yoksa çalışma klasörlerinde (en çok 3 düzey) adı eşleşen proje klasörünü bulur.
        Yalnızca klasör adları ve sürüm/rapor dosyaları okunur; parola kasası ve anahtar dosyaları açılmaz."""
        S = [k for k in sade(sorgu).split() if len(k) > 2]
        if not S:
            return None
        en_iyi = None
        for kok in ("~/Desktop", "~/Documents", "~/Projects", "~/Tools", "~/Downloads", "~/OneDrive"):
            k = Path(os.path.expanduser(kok))
            if not k.exists():
                continue
            for derinlik, desen in ((1, "*"), (2, "*/*"), (3, "*/*/*")):
                try:
                    for p in k.glob(desen):
                        if p.is_dir() and all(s in sade(p.name) for s in S) and not HASSAS_AD.search(p.name):
                            m = p.stat().st_mtime
                            if not en_iyi or m > en_iyi[1]:
                                en_iyi = (p, m)
                except OSError:
                    continue
        if not en_iyi:
            return None
        p = en_iyi[0]
        surum, kaynak = None, None
        for ad in ("package.json", "pyproject.toml", "version.txt", "VERSION", "setup.py", "manifest.json"):
            f = p / ad
            if f.exists() and f.stat().st_size < 200_000:
                m = re.search(r'["\']?version["\']?\s*[:=]\s*["\']([^"\']+)', f.read_text("utf-8", "ignore"))
                if m:
                    surum, kaynak = m.group(1), ad
                    break
        if not surum:
            adlar = [x.name for x in p.iterdir() if re.search(r"v?\d+\.\d+(\.\d+)?", x.name) and not HASSAS_AD.search(x.name)]
            if adlar:
                surum = re.search(r"v?\d+\.\d+(\.\d+)?", sorted(adlar)[-1]).group(0)
                kaynak = "dosya adı"
        raporlar = sorted([x for x in p.glob("*.md") if not HASSAS_AD.search(x.name)], key=lambda x: x.stat().st_mtime)
        return {"ad": p.name, "yol": str(p), "surum": surum, "surum_kaynagi": kaynak,
                "son_rapor": raporlar[-1].name if raporlar else None, "son_degisim": en_iyi[1]}

    def gelistirme_gruplari(self):
        """Geliştirme Defteri'ni gerçek projelere indirger: aynı projenin sürüm/kopya klasörleri bir grupta,
        geçici/indirilmiş klasörler işaretli. Hiçbir klasör silinmez ya da taşınmaz."""
        kayitlar = [dict(r) for r in self.v.sorgu("SELECT * FROM gelistirme")] if self._tablo_var("gelistirme") else []

        def anahtar(ad):
            s = sade(ad or "")
            s = re.sub(r"\(\d+\)|\bv?\d+(?:[._-]\d+)*\b|\b(?:19|20)\d{2}(?:[-_.]?\d{1,2}){0,2}\b", " ", s)
            s = re.sub(r"\b(kopya|copy|yedek|backup|old|eski|final|son|yeni|new|tmp|temp|test|deneme|hotfix|sprint|fix|"
                       r"tek tikla ac|teslim|review|build|main|master|guncel|calisan)\b", " ", s)
            return re.sub(r"[\s_\-.]+", " ", s).strip() or sade(ad or "")
        gruplar = {}
        for g in kayitlar:
            gruplar.setdefault(anahtar(g["ad"]), []).append(g)
        sonuc = []
        for k, liste in gruplar.items():
            def gecici_mi(g):
                return bool(GECICI.search(g["ad"] or "")) or "\\downloads\\" in (g.get("yol") or "").lower() \
                    or "/downloads/" in (g.get("yol") or "").lower()
            liste.sort(key=lambda g: (gecici_mi(g), -(g.get("son_degisim") or 0)))
            alan = ("ad", "yol", "surum", "teknoloji", "son_degisim", "son_rapor", "git_son")
            sonuc.append({"proje": k, "ana": {a: liste[0].get(a) for a in alan},
                          "kopyalar": [{a: x.get(a) for a in alan} | {"gecici": gecici_mi(x)} for x in liste[1:]],
                          "gecici": gecici_mi(liste[0])})
        return sorted(sonuc, key=lambda x: -(x["ana"].get("son_degisim") or 0))

    def _n_gelistirme_bul(self, p):
        sorgu = p.get("sorgu") or ""
        g = self._gelistirme_bul(sorgu)
        if g:
            return self._yanit3(f"{g['ad']}: klasör {g['yol']}" + (f", sürüm {g['surum']}" if g.get("surum") else
                                ", sürüm bilgisi bulunamadı") + f", son değişiklik {_tarih(g.get('son_degisim'))}.", "proje",
                                ek={"yol": g["yol"]})
        k = self.gelistirme_bul_klasor(sorgu)
        if not k:
            return self._yanit3(f"“{sorgu}” adlı bir program klasörü bulamadım. Klasör adından bir kelime daha söyler misin?",
                                "proje")
        return self._yanit3(f"{k['ad']}: klasör {k['yol']}" + (f", sürüm {k['surum']} ({k['surum_kaynagi']})" if k["surum"]
                            else ", sürüm bilgisi bulamadım") + (f", son rapor {k['son_rapor']}" if k["son_rapor"] else "")
                            + f", son değişiklik {_tarih(k['son_degisim'])}. (Parola kasası ya da anahtar dosyalarını açmam.)",
                            "proje", ek={"yol": k["yol"]})

    def gelistirme_talimati(self, soru):
        """Claude/Codex için geliştirme talimatı: proje bilgisi + son rapor + bilinen sorunlar + kullanıcının hatası."""
        g = self._gelistirme_bul(soru) or (self.v.getir("gelistirme", self.isler.baglam.get("gelistirme_id"))
                                           if self.isler.baglam.get("gelistirme_id") else None)
        hata = re.sub(r"(?i)\b(claude|codex|chatgpt)['’]?(a|e|ya|ye)?\b|\bprompt\w*|\btalimat\w*|\bhazırla|\bhazirla|"
                      r"\byaz\b|\bbu hatayı|\bbu hatayi|\bdüzelttirmek için|\bduzelttirmek icin", " ", soru)
        hata = re.sub(r"\s+", " ", hata).strip(" .,:")
        satir = ["Rolün: Bu projenin sorumlu geliştiricisisin. Mevcut kodu sıfırdan yazma; çalışan özellikleri bozma."]
        if g:
            satir += [f"Proje: {g.get('ad')} — {g.get('yol')}", f"Teknoloji: {g.get('teknoloji') or 'belirsiz'}"
                      + (f" · Sürüm: {g.get('surum')}" if g.get("surum") else "")]
            if g.get("son_rapor"):
                satir.append(f"Son geliştirme raporu: {g['son_rapor']}" + (f" — özet: {g.get('son_rapor_ozet')[:300]}"
                                                                            if g.get("son_rapor_ozet") else ""))
            if g.get("git_son"):
                satir.append(f"Son kayıtlı değişiklik: {g['git_son']}")
        else:
            satir.append("Proje: (ARYA hangi proje olduğunu bulamadı — proje klasörünü buraya ekle)")
        sablon = "(hatayı burada ayrıntılı anlat: ne yaptın, ne bekledin, ne oldu, varsa hata mesajı)"
        # Proje adı ve "hata" sözcüğü çıkınca geriye bir şey kalmıyorsa sorun anlatılmamış demektir: şablon bırak
        geriye = re.sub(r"(?i)\b(hata\w*|sorun\w*|i[cç]in|bu|şu|su)\b", " ", hata)
        if g:
            for k in re.split(r"[\s_\-.]+", g.get("ad") or ""):
                if len(k) > 2 and not k.isdigit() and not re.fullmatch(r"v\d+", k, re.I):
                    geriye = re.sub(rf"(?i)\b{re.escape(k[:5])}\w*", " ", geriye)
        if len(re.findall(r"\w{3,}", geriye)) < 2:
            hata = (hata + "\n" if hata else "") + sablon
        satir += ["", "Sorun:", hata or sablon, "",
                  "İstenenler:", "1. Önce ilgili kodu ve son raporu incele; hatanın kök nedenini açıkla.",
                  "2. En küçük güvenli düzeltmeyi yap; kullanıcı verisini ve ayarlarını koru.",
                  "3. Bu hatayı yakalayan bir test ekle; tüm testleri çalıştır, geçmeyeni gizleme.",
                  "4. Değişen dosyaları ve gerçek ortamda nasıl doğrulanacağını kısa bir raporla bildir."]
        return "\n".join(satir), g

    def _n_gelistirme_prompt(self, p):
        talimat, g = self.gelistirme_talimati(p.get("soru") or p.get("_metin") or "")
        return self._yanit3(("Talimat hazır" + (f" ({g['ad']})" if g else "") + ". Kopyalayıp Claude'a yapıştırabilirsin:\n\n")
                            + talimat, "proje", ek={"kopyala": talimat})

    # ================================================================ Kreatif Stüdyo: film projeleri
    def film_projeleri(self):
        """Medya dosyalarını film projelerine gruplar: son sürüm, format (4:5 / 16:9 / 9:16), dil, sahneler."""
        satirlar = self.v.sorgu("SELECT * FROM kreatif") if self._tablo_var("kreatif") else []
        gruplar = {}
        for r in satirlar:
            g = gruplar.setdefault(r.get("grup") or Path(r.get("yol") or "").parent.name, {"dosyalar": []})
            g["dosyalar"].append(r)
        sonuc = []
        for ad, g in gruplar.items():
            d = g["dosyalar"]
            videolar = [x for x in d if (x.get("tur") or "") == "video" or Path(x["yol"]).suffix.lower() in (".mp4", ".mov")]
            sahneler = {}
            for x in d:
                m = re.search(r"(?:sahne|scene|sc|s)[\s_\-]?(\d{1,3})", sade(x["ad"]))
                if m:
                    no = int(m.group(1))
                    onay = bool(re.search(r"onay|final|approved|kesin", sade(x["ad"]) + " " + sade(x["yol"])))
                    sahneler.setdefault(no, {"no": no, "dosyalar": [], "onayli": False})
                    sahneler[no]["dosyalar"].append(x["ad"])
                    sahneler[no]["onayli"] |= onay
            nolar = sorted(sahneler)
            eksik = [n for n in range(1, max(nolar) + 1) if n not in sahneler] if nolar else []
            diller = sorted({DILLER[t] for x in d for t in re.split(r"[\s_\-.()]+", x["ad"].lower()) if t in DILLER})
            oranlar = Counter(x.get("oran") for x in videolar if x.get("oran"))
            son = max(d, key=lambda x: x.get("son_degisim") or 0)
            sonuc.append({"ad": ad, "dosya": len(d), "video": len(videolar), "son": son["ad"],
                          "son_zaman": _tarih(son.get("son_degisim")), "formatlar": dict(oranlar), "diller": diller,
                          "sahneler": [sahneler[n] for n in nolar], "eksik_sahne_numaralari": eksik,
                          "seslendirme": any(re.search(r"seslendir|voice|vo[_\-]|dublaj", sade(x["ad"])) for x in d)})
        return sorted(sonuc, key=lambda x: x["son_zaman"])

    def _n_film_sahne(self, p):
        sorgu = sade(p.get("sorgu") or "")
        filmler = [f for f in self.film_projeleri() if all(k in sade(f["ad"]) for k in sorgu.split() if len(k) > 2)] or \
            [f for f in self.film_projeleri() if any(k in sade(f["ad"]) for k in sorgu.split() if len(k) > 2)]
        if not filmler:
            return self._yanit3(f"“{p.get('sorgu')}” adlı bir film projesi bulamadım. Kreatif Stüdyo'da kayıtlı film "
                                "klasörleri bilgisayar keşfiyle bulunuyor; klasör adı farklı olabilir.", "proje")
        f = filmler[0]
        if p.get("kapsam") == "onayli":
            onayli = [s["no"] for s in f["sahneler"] if s["onayli"]]
            return self._yanit3(f"{f['ad']}: onaylı görünen sahneler {', '.join(map(str, onayli)) or 'yok'} "
                                "(dosya/klasör adında onay/final geçenler).", "proje", ek={"film": f})
        if not f["sahneler"]:
            return self._yanit3(f"{f['ad']}: {f['dosya']} dosya var ama dosya adlarında sahne numarası (sahne_01 gibi) "
                                "bulamadım, bu yüzden eksik sahneleri kesin söyleyemem.", "proje", ek={"film": f})
        eksik = f["eksik_sahne_numaralari"]
        onaysiz = [s["no"] for s in f["sahneler"] if not s["onayli"]]
        metin = f"{f['ad']}: {len(f['sahneler'])} sahne dosyası var"
        metin += (f"; numara sırasında boşluk olan sahneler: {', '.join(map(str, eksik))} (eksik olabilir)" if eksik else
                  "; numara sırasında boşluk yok")
        metin += (f"; onay/final işareti olmayanlar: {', '.join(map(str, onaysiz[:12]))}" if onaysiz else "") + "."
        return self._yanit3(metin, "proje", ek={"film": f})

    def gemini_istemi(self, istek):
        """Gemini (Veo) video istemi: ürün geometrisini ve onaylı görünümü koruyan, hareketi sınırlı tanımlı bir şablon."""
        urun = next((u for u in URUNLER if sade(u) in sade(istek)), None)
        sahne = re.sub(r"(?i)\b(gemini|video|promptu?|istemi|hazırla|hazirla|için|icin|bu|şu|su|sahnesi|sahne)\b", " ", istek)
        sahne = re.sub(r"\s+", " ", sahne).strip(" ,.")
        satir = [
            "SCENE: " + (f"Product shot of {urun}" if urun else "Product shot")
            + (f" — {sahne}" if sahne and sade(sahne) not in sade(urun or "") else ""),
            "CAMERA: slow, steady dolly-in (or slow orbit ≤ 20°); no handheld shake; no fast cuts.",
            "MOTION INTENSITY: low — only camera moves; the product itself stays still and unchanged.",
            "FRAMING: product centered, fully visible, at least 15% margin; aspect ratio 16:9 (also 4:5 version for social).",
            "PRODUCT GEOMETRY: keep EXACTLY the shape, dimensions, profile, color and surface texture shown in the "
            "approved reference image; do not add, remove, bend, melt or morph any part.",
            "REALISM: photorealistic studio lighting, soft shadows, true-to-life material; no CGI glow, no sparkles.",
            "FORBIDDEN: changing product form or color, adding text/logos/watermarks, extra products, people's hands "
            "deforming the product, liquids, explosions, unrealistic physics, label or brand changes.",
            "DURATION: 6–8 seconds, single continuous shot.",
        ]
        not_ = ("Not: Ürünün onaylı referans görselini Gemini'ye mutlaka ekle; teknik biçimi ben uydurmadım, şablon onu "
                "korumayı söylüyor." + ("" if urun else " Ürün adını cümlede bulamadım; SCENE satırına ekle."))
        return "\n".join(satir), not_

    def _n_gemini_prompt(self, p):
        istem, not_ = self.gemini_istemi(p.get("soru") or p.get("_metin") or "")
        return self._yanit3("Gemini video istemi hazır:\n\n" + istem + "\n\n" + not_, "proje", ek={"kopyala": istem})

    SABLONLAR = {
        "Sosyal medya paylaşımı": "Konu: …\nAna mesaj (tek cümle): …\nGörsel: …\nMetin (en çok 3 kısa cümle, abartısız):\n…\n"
                                  "Etiketler: #Marka #…\nYayın kanalı ve saati: …",
        "Kurumsal haber": "Başlık (bilgi veren, sade): …\nSpot (1 cümle: kim, ne, nerede, ne zaman): …\nGövde: 2–3 paragraf; "
                          "rakamlar yalnız onaylı kaynaktan\nAlıntı (isim, unvan): …\nŞirket hakkında: standart paragraf",
        "Tanıtım filmi": "Film: …  Süre: …  Format: 16:9 / 4:5  Dil: …\nAmaç: …\nSahne listesi: 1) … 2) … 3) …\n"
                         "Seslendirme metni: …\nKapanış: logo + tek cümle\nOnaylı ürün görselleri: …",
        "Ürün sunumu": "Ürün: …\n1. Kullanım alanı\n2. Öne çıkan özellikler (onaylı föyden)\n3. Teknik tablo (kaynak sayfa)\n"
                       "4. Uygulama görselleri\n5. İletişim",
        "Teknik katalog sayfası": "Ürün adı ve kodu: …\nKısa tanım: …\nTeknik değerler tablosu (her satır için kaynak föy ve sayfa): …\n"
                                  "Ölçüler/ambalaj: …\nSertifikalar/standartlar: …\nSürüm ve tarih: …",
    }

    # ================================================================ Fikir Ortağı
    def _n_fikir_ortagi(self, p):
        fid = getattr(self, "son_fikir_id", None)
        f = self.v.getir("fikirler", fid) if fid else None
        if not f:
            son = self.v.listele("fikirler", sinir=1)
            f = son[0] if son else None
        if not f:
            return self._yanit3("Kayıtlı bir fikir bulamadım. Önce “Aklıma bir fikir geldi: …” diye söyle.", "fikir")
        fikir = f.get("baslik") or f.get("aciklama") or ""
        if not self.beyin.kurulu_mu():
            return self._yanit3(f"“{fikir}” için şu soruları düşünebilirsin: kime fayda sağlar, en küçük deneme ne olur, "
                                "neye ihtiyaç var, ne ters gidebilir, ilk adım ne? (Yerel yapay zekâ kurulu değil.)", "fikir")
        y = self.yz_cevapla(f"Şu fikri değerlendir: “{fikir}”. Başlıklar: Avantajlar; Uygulama seçenekleri; Eksik noktalar; "
                            "Olası riskler; Sonraki adımlar. Her başlıkta en fazla 2 kısa madde.", _sessiz=True)
        return self._yanit3((y.metin or "") + "\n(Yerel küçük modelin önerisidir; güçlü bir strateji değil, başlangıç "
                            "listesi olarak değerlendir.)", "fikir", motor=getattr(y, "motor", None))

    # ================================================================ Akıllı komut önerileri
    def komut_onerileri(self, gun=30):
        """Sohbet geçmişinden sabah sık tekrarlanan 'aç' komutlarını bulur; rutin ÖNERİR, kendisi kurmaz."""
        from .niyet import coz
        bas = (dt.datetime.now() - dt.timedelta(days=gun)).isoformat(" ")
        sabah = Counter()
        for r in self.v.sorgu("SELECT metin, zaman FROM sohbet WHERE rol='kullanici' AND zaman>=?", (bas,)) \
                if self._tablo_var("sohbet") else []:
            try:
                saat = int(str(r["zaman"])[11:13])
            except ValueError:
                continue
            n = coz(r.get("metin") or "")
            if n and n.tur == "ac" and 6 <= saat <= 11:
                sabah[sade(n.p.get("hedef") or "")] += 1
        sik = [h for h, c in sabah.most_common(5) if c >= 3 and h]
        return sik

    def _n_komut_onerileri(self, p):
        """6.2: eskiden yalnız sohbet geçmişindeki sabah 'aç' komutlarına bakıyordu; geçmiş temizlenince hep "henüz düzenli
        tekrar eden bir komut görmedim" diyordu. Artık kalıcı kullanım sayacına göre kişiye özel kısayol önerir."""
        from . import komut_kullanim as kk
        try:
            kk.gunlukten_ice_aktar()
        except Exception:
            log.debug("Komut kullanımı günlükten alınamadı", exc_info=True)
        if p.get("tur_") == "istatistik":
            return self._yanit3(kk.istatistik_metni(), "genel")
        try:
            sik = self.komut_onerileri()
        except Exception:
            sik = []
        return self._yanit3(kk.oneriler(sik), "genel", ek={"oneri": sik} if sik else None)
