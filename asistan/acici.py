"""Akıllı açıcı: programları (Başlat menüsü) ve dosyaları/klasörleri bulup açar."""

import difflib
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from .turkce import buyuk_bas, sade
from .yollar import genislet

log = logging.getLogger("arya.acici")
PENCERESIZ = 0x08000000 if os.name == "nt" else 0

DOSYA_UZANTI = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".csv", ".pptx", ".ppt",
                ".txt", ".md", ".html", ".htm", ".rtf", ".odt", ".ods", ".odp",
                ".jpg", ".jpeg", ".png", ".webp", ".svg", ".gif", ".heic",
                ".ai", ".psd", ".indd", ".eps", ".cdr", ".mp4", ".mov", ".mp3", ".wav", ".zip", ".rar"}
ATLA_KLASOR = {"node_modules", "__pycache__", ".git", ".venv", "venv", "env", "site-packages",
               "appdata", "$recycle.bin", ".cache", ".idea", ".vscode", "dist-packages"}

TAKMA_ADLAR = {  # sade ad -> (tür, değer)
    "hesap makinesi": ("komut", "calc.exe"), "hesap makinesini": ("komut", "calc.exe"),
    "not defteri": ("komut", "notepad.exe"), "not defterini": ("komut", "notepad.exe"),
    "dosya gezgini": ("komut", "explorer.exe"), "dosya gezginini": ("komut", "explorer.exe"),
    "bilgisayarim": ("komut", "explorer.exe"), "gezgin": ("komut", "explorer.exe"),
    "ayarlar": ("komut", "ms-settings:"), "ayarlari": ("komut", "ms-settings:"),
    "gorev yoneticisi": ("komut", "taskmgr.exe"), "gorev yoneticisini": ("komut", "taskmgr.exe"),
    "denetim masasi": ("komut", "control.exe"), "denetim masasini": ("komut", "control.exe"),
    "paint": ("komut", "mspaint.exe"), "painti": ("komut", "mspaint.exe"),
    "komut istemi": ("komut", "cmd.exe"), "komut istemini": ("komut", "cmd.exe"),
    "krom": ("ara", "chrome"), "kromu": ("ara", "chrome"), "google chrome": ("ara", "chrome"),
    "vs code": ("ara", "visual studio code"), "vscode": ("ara", "visual studio code"),
    "kod": ("ara", "visual studio code"),
    "power point": ("ara", "powerpoint"), "pover point": ("ara", "powerpoint"),
    "vord": ("ara", "word"), "vordu": ("ara", "word"), "eksel": ("ara", "excel"), "ekseli": ("ara", "excel"),
}
SITELER = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "facebook": "https://www.facebook.com",
    "twitter": "https://x.com", "whatsapp web": "https://web.whatsapp.com",
    "haritalar": "https://maps.google.com", "harita": "https://maps.google.com",
    "drive": "https://drive.google.com", "google drive": "https://drive.google.com",
    "netflix": "https://www.netflix.com", "canva": "https://www.canva.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
}
_BILINEN_KLASOR = {"masaustu": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
                   "indirilenler": "{374DE290-123F-4565-9164-39C4925E467B}",
                   "belgeler": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"}
_YEDEK_KLASOR = {"masaustu": ["~/Desktop", "~/OneDrive/Desktop", "~/OneDrive/Masaüstü"],
                 "indirilenler": ["~/Downloads"],
                 "belgeler": ["~/Documents", "~/OneDrive/Documents", "~/OneDrive/Belgeler"]}


def ozel_klasor_yollari(kapsam):
    """ARYA 5.2: Masaüstü/İndirilenler/Belgeler'in GERÇEK yolları (OneDrive'a taşınmış olabilir), küçük harf ve
    sonunda ayraçla. Windows'un bilinen klasör kaydından okunur; okunamazsa olağan yollar denenir."""
    yollar = []
    if os.name == "nt" and kapsam in _BILINEN_KLASOR:
        try:
            import ctypes
            import uuid
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]
            g = uuid.UUID(_BILINEN_KLASOR[kapsam])
            guid = GUID(g.time_low, g.time_mid, g.time_hi_version, (ctypes.c_ubyte * 8)(*g.bytes[8:]))
            ptr = ctypes.c_void_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0:
                yollar.append(ctypes.wstring_at(ptr.value))
                ctypes.windll.ole32.CoTaskMemFree(ptr)
        except Exception:
            log.warning("Bilinen klasör yolu okunamadı")
    yollar += [str(genislet(y)) for y in _YEDEK_KLASOR.get(kapsam, [])]
    sonuc = []
    for y in yollar:
        y = y.rstrip("\\/").lower() + os.sep
        if y not in sonuc:
            sonuc.append(y)
    return sonuc


OZEL_KLASOR = {
    "indirilenler": "shell:Downloads", "indirilen": "shell:Downloads", "indirmeler": "shell:Downloads",
    "masaustu": "shell:Desktop", "masaustunu": "shell:Desktop",
    "belgeler": "shell:Personal", "belgelerim": "shell:Personal", "belgelerimi": "shell:Personal",
    "resimler": "shell:My Pictures", "resimlerim": "shell:My Pictures",
    "muzikler": "shell:My Music", "muziklerim": "shell:My Music",
    "videolar": "shell:My Video", "videolarim": "shell:My Video",
    "geri donusum": "shell:RecycleBinFolder", "cop kutusu": "shell:RecycleBinFolder",
}
CEVIRI = {"projeler": "projects", "araclar": "tools", "belgeler": "documents",
          "indirilenler": "downloads", "masaustu": "desktop", "resimler": "pictures"}
BILINEN_PROGRAMLAR = {"photoshop", "illustrator", "indesign", "premiere", "after effects", "lightroom",
                      "acrobat", "teams", "zoom", "discord", "steam", "spotify", "whatsapp", "telegram",
                      "outlook", "excel", "word", "powerpoint", "onenote", "chrome", "firefox", "edge",
                      "opera", "brave", "vlc", "figma", "slack", "skype", "anydesk", "teamviewer", "obs",
                      "winrar", "7zip", "notepad", "visual studio", "android studio", "blender",
                      "autocad", "sketchup", "coreldraw", "capcut", "davinci", "audacity", "gimp"}
GENEL_KELIME = {"dosya", "dosyasi", "dosyasini", "dosyayi", "dosyami", "dosyalari", "klasor", "klasoru",
                "klasorunu", "klasorum", "klasorumu", "son", "en", "yeni", "guncel", "sonuncu",
                "indirdigim", "indirilen", "indirdigin", "masaustundeki", "masaustunde",
                "kaydettigim", "olan", "programi", "programini", "uygulamasi", "uygulamasini",
                "uygulama", "program", "pdf", "pdfi", "pdfini", "excel", "word", "powerpoint",
                "tablo", "tabloyu", "tablosu", "tablosunu", "belge", "belgesi", "belgesini", "belgeyi",
                "resim", "resmi", "resmini", "fotograf", "fotografi", "fotografini", "gorsel",
                "gorseli", "gorselini", "slayt", "slaytlari",
                # ARYA 5.2: "Excel sayfası aç", "boş Word belgesi aç" → programın kendisi
                "sayfa", "sayfasi", "sayfasini", "bos", "dokuman", "dokumani", "calisma", "kitabi"}
SAYFA_KELIME = {"sayfa", "sayfasi", "sayfasini", "bos", "yeni", "dokuman", "dokumani", "belge", "belgesi", "belgesini",
                "calisma", "kitabi", "dosyasi", "dosyasini"}
SECMELI = ("sunum", "katalog", "rapor", "teklif", "fatura", "sozlesme", "brosur", "afis", "logo")


def _parcala(ad):
    return [t for t in re.split(r"[^0-9a-z]+", sade(ad)) if t]


DILLER = {"ingilizce": "ingilizce|en|eng|english", "turkce": "turkce|tr|turkish",
          "yunanca": "yunanca|gr|el|greek", "almanca": "almanca|de|ger|german",
          "rusca": "rusca|ru|rus|russian", "arapca": "arapca|ar|arabic", "fransizca": "fransizca|fr|french",
          "ispanyolca": "ispanyolca|es|spanish", "italyanca": "italyanca|it|italian"}


def _dil_genislet(t):
    for k, v in DILLER.items():
        if t.startswith(k):
            return v
    return t


def _kelime_eslesir(q, n):
    if "|" in q:
        return any(_kelime_eslesir(a, n) for a in q.split("|"))
    if q == n:
        return True
    if len(n) >= 3 and q.startswith(n) and len(q) - len(n) <= 6:
        return True
    if len(q) >= 4 and n.startswith(q):
        return True
    # Türkçe ünsüz yumuşaması: kitap->kitabı, renk->rengi
    yumusak = {"p": "b", "t": "d", "k": "g", "c": "c"}
    if len(n) >= 4 and n[-1] in yumusak and q.startswith(n[:-1] + yumusak[n[-1]]):
        return True
    if len(q) >= 5 and len(n) >= 5 and difflib.SequenceMatcher(None, q, n).ratio() >= 0.85:
        return True
    return False


def _kapsama(sorgu, ad_parcalari):
    if not sorgu:
        return 0.0, 0.0
    eslesen = sum(1 for q in sorgu if any(_kelime_eslesir(q, n) for n in ad_parcalari))
    return eslesen / len(sorgu), eslesen / max(1, len(ad_parcalari))


class Acici:
    def __init__(self, ayar):
        self.ayar = ayar
        self.programlar = []   # [(ad, parcalar, tur, deger)]
        self.dosyalar = []     # [(yol, ad_parcalari, uzanti, mtime, klasor_mu)]
        self._hazir = threading.Event()
        self.son_acilan = None
        self.son_acilan_zaman = 0.0
        self.dizin_kokleri = lambda: []  # ARYA 2 dosya dizininin kapsadığı klasörler (iki kez taranmaz)

    # ---------- Dizin oluşturma ----------
    def arka_planda_hazirla(self):
        def _is():
            while True:
                try:
                    self._programlari_yukle()
                    self._dosyalari_tara()
                except Exception:
                    log.exception("Dizin oluşturulamadı")
                self._hazir.set()
                time.sleep(30 * 60)
        threading.Thread(target=_is, daemon=True, name="dizin").start()

    def _programlari_yukle(self):
        liste = []
        if os.name == "nt":
            try:
                komut = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                         "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
                c = subprocess.run(["powershell", "-NoProfile", "-Command", komut], capture_output=True,
                                   timeout=40, creationflags=PENCERESIZ)
                veri = json.loads(c.stdout.decode("utf-8-sig", "ignore").strip() or "[]")
                if isinstance(veri, dict):
                    veri = [veri]
                for v in veri:
                    if v.get("Name") and v.get("AppID"):
                        liste.append((v["Name"], _parcala(v["Name"]), "uygulama", v["AppID"]))
            except Exception:
                log.exception("Get-StartApps okunamadı")
            if not liste:
                for kok in (os.path.join(os.environ.get("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
                            os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")):
                    for y in Path(kok).rglob("*.lnk"):
                        liste.append((y.stem, _parcala(y.stem), "kisayol", str(y)))
        self.programlar = liste
        log.info("%d program bulundu", len(liste))

    def _dosyalari_tara(self):
        kokler, gorulen = [], set()
        try:
            dizin = [str(Path(k).resolve()).lower() for k in self.dizin_kokleri()]
        except Exception:
            dizin = []
        for k in self.ayar.get("arama_klasorleri") or []:
            p = genislet(k)
            try:
                r = p.resolve()
            except Exception:
                continue
            rs = str(r).lower()
            if any(rs == d or rs.startswith(d.rstrip("\\/") + os.sep) for d in dizin):
                continue  # bu klasörü dosya dizini zaten tarıyor
            if p.exists() and str(r).lower() not in gorulen:
                gorulen.add(str(r).lower())
                kokler.append(p)
        dosyalar, sinir = [], 150_000

        try:
            from .dizin import HARIC_AD, HARIC_UZANTI
            from .turkce import sade as _sade
            haric_ek = [_sade(x) for x in (self.ayar.get("dizin_haric") or []) if x]
        except Exception:
            HARIC_AD, HARIC_UZANTI, haric_ek = (), set(), []

            def _sade(x):
                return x.lower()

        def haric(ad, klasor_mu):
            s = _sade(ad)
            if not klasor_mu and os.path.splitext(ad)[1].lower() in HARIC_UZANTI:
                return True
            return any(h in s for h in HARIC_AD) or any(h in s for h in haric_ek)

        def gez(klasor, derinlik):
            if derinlik > 7 or len(dosyalar) >= sinir:
                return
            try:
                with os.scandir(klasor) as it:
                    for e in it:
                        ad = e.name
                        if ad.startswith(".") or ad.startswith("~$"):
                            continue
                        try:
                            if haric(ad, e.is_dir(follow_symlinks=False)):
                                continue  # şifre kasaları ve güvenlik klasörleri listelenmez
                            if e.is_dir(follow_symlinks=False):
                                if ad.lower() in ATLA_KLASOR:
                                    continue
                                dosyalar.append((e.path, _parcala(ad), "", e.stat().st_mtime, True))
                                gez(e.path, derinlik + 1)
                            else:
                                uz = os.path.splitext(ad)[1].lower()
                                if uz in DOSYA_UZANTI:
                                    dosyalar.append((e.path, _parcala(os.path.splitext(ad)[0]), uz,
                                                     e.stat().st_mtime, False))
                        except OSError:
                            continue
            except OSError:
                return

        for k in kokler:
            try:
                dosyalar.append((str(k), _parcala(k.name), "", k.stat().st_mtime, True))
            except OSError:
                pass
            gez(str(k), 0)
        self.dosyalar = dosyalar
        log.info("%d dosya/klasör dizinlendi", len(dosyalar))

    # ---------- Açma ----------
    @staticmethod
    def _baslat(deger, tur):
        if tur == "uygulama":
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{deger}"], creationflags=PENCERESIZ)
        elif tur == "komut":
            if deger.endswith(":"):
                os.startfile(deger)
            else:
                subprocess.Popen([deger], creationflags=PENCERESIZ if deger != "cmd.exe" else 0)
        elif tur == "klasor_kabuk":
            subprocess.Popen(["explorer.exe", deger])
        else:
            os.startfile(deger)

    def _ac_kaydet(self, yol):
        """Dosya/klasörü açar ve 'son açılan' olarak hatırlar (bağlam için)."""
        self.son_acilan = yol
        self.son_acilan_zaman = time.time()
        self._baslat(yol, "dosya")

    def program_bul(self, sorgu_parca, sorgu_metin):
        en_iyi, puan = None, 0.0
        for ad, parcalar, tur, deger in self.programlar:
            a = " ".join(parcalar)
            if a == sorgu_metin:
                p = 1.0
            else:
                kq, ka = _kapsama(sorgu_parca, parcalar)
                p = max(0.65 * kq + 0.35 * ka, difflib.SequenceMatcher(None, sorgu_metin, a).ratio() * 0.9)
                p -= 0.01 * len(parcalar)
            if p > puan:
                en_iyi, puan = (ad, tur, deger), p
        return en_iyi, puan

    def dosya_bul(self, gerekli, secmeli, uzantilar, en_son=False, kapsam=None, sadece_klasor=False):
        adaylar = []
        kapsam_yollari = ozel_klasor_yollari(kapsam) if kapsam else []
        for yol, parcalar, uz, mt, klasor_mu in self.dosyalar:
            if sadece_klasor != klasor_mu:
                continue
            if kapsam_yollari and not any(yol.lower().startswith(k) for k in kapsam_yollari):
                continue
            if gerekli:
                kq, ka = _kapsama(gerekli, parcalar)
                if kq < 0.5:
                    continue
                p = kq + 0.15 * ka
            else:
                p = 0.5
            if secmeli and any(any(_kelime_eslesir(s, n) for n in parcalar) for s in secmeli):
                p += 0.15
            if uzantilar:
                p += 0.2 if uz in uzantilar else -0.3
            if not gerekli and not secmeli and uzantilar and uz not in uzantilar:
                continue
            if not gerekli and secmeli and not uzantilar and not any(
                    any(_kelime_eslesir(s, n) for n in parcalar) for s in secmeli) and not kapsam:
                continue
            adaylar.append((p, mt, yol))
        if not adaylar:
            return None, 0.0
        en_yuksek = max(a[0] for a in adaylar)
        esik = (0.15 if en_son or not gerekli else 0.06) + 1e-6
        yakinlar = [a for a in adaylar if a[0] >= en_yuksek - esik]
        secilen = max(yakinlar, key=lambda a: a[1])  # puanı yakın olanlardan en yenisi
        return secilen[2], secilen[0]

    def ac(self, p):
        """(söylenecek_cümle, youtube_sorgusu_veya_None) döner."""
        self._hazir.wait(timeout=15)
        hedef_metin = p.get("hedef") or ""
        tokenler = [t for t in (p.get("tokenler") or []) if t]
        sorgu_metin = " ".join(tokenler)
        tur = p.get("hedef_turu")

        # Özel klasörler (İndirilenler, Masaüstü...)
        for t in tokenler:
            if t in OZEL_KLASOR and (tur == "klasor" or len(tokenler) <= 2):
                if not (tur == "dosya" or p.get("en_son")):
                    self._baslat(OZEL_KLASOR[t], "klasor_kabuk")
                    return "Açıyorum.", None

        temiz = [_dil_genislet(t) for t in tokenler if t not in GENEL_KELIME]
        gerekli = [t for t in temiz if not t.startswith(SECMELI)]
        secmeli = [t for t in temiz if t.startswith(SECMELI)]
        uzantilar = set(p.get("uzantilar") or [])

        if tur == "klasor":
            aranan = [CEVIRI.get(t, t) for t in temiz] or temiz
            kapsam = p.get("kapsam")
            yol, puan = self.dosya_bul(aranan, [], set(), sadece_klasor=True, kapsam=kapsam)
            if not yol and aranan != temiz:
                yol, puan = self.dosya_bul(temiz, [], set(), sadece_klasor=True, kapsam=kapsam)
            if not yol and kapsam:  # söylenen konumda yoksa başka yerde olabilir
                yol, puan = self.dosya_bul(aranan, [], set(), sadece_klasor=True)
                if yol and puan < 0.9:
                    yol = None
            if yol:
                self._ac_kaydet(yol)
                return f"{Path(yol).name} klasörünü açıyorum.", None
            return f"{buyuk_bas(hedef_metin)} bulamadım.", None

        # ARYA 5.2: "boş Word belgesi aç", "yeni Excel dosyası aç" → programın kendisi (en yeni dosya değil)
        if set(tokenler) & {"bos", "yeni"} and not set(tokenler) & {"en", "son", "sonuncu"} and \
                any(t.startswith(("excel", "word", "powerpoint", "vord")) for t in tokenler):
            prog = [t for t in tokenler if t.startswith(("excel", "word", "powerpoint", "vord"))]
            program, puan = self.program_bul(prog, " ".join(prog))
            if program and puan >= 0.62:
                self._baslat(program[2], program[1])
                return f"{program[0]} açılıyor.", None
        if tur == "dosya":
            yol, puan = self.dosya_bul(gerekli, secmeli, uzantilar, p.get("en_son"), p.get("kapsam"))
            if yol:
                self._ac_kaydet(yol)
                return f"{_okunur_ad(yol)} açılıyor.", None
            if not self.dosyalar and not self._hazir.is_set():
                return "Dosyalarını hâlâ tarıyorum, birazdan tekrar dener misin?", None
            # ARYA 5.2: hızlı liste boş olabilir (klasörler dosya dizinine bırakıldıysa): "bulamadım" denir,
            # yonetici dosya dizininde arar. Eskiden burada her seferinde "hâlâ tarıyorum" deniyordu.
            return f"Bilgisayarında {hedef_metin} bulamadım.", None

        # Genel: önce takma ad, sonra program, site, dosya; hiçbiri değilse YouTube
        if sorgu_metin in TAKMA_ADLAR:
            t, d = TAKMA_ADLAR[sorgu_metin]
            if t == "komut":
                self._baslat(d, "komut")
                return "Açıyorum.", None
            sorgu_metin, gerekli = d, d.split()
        # ARYA 5.2: "Excel sayfası aç", "boş Word belgesi aç": programın adı dışındaki sözcükler programda aranmaz
        prog_tok = [t for t in tokenler if t not in SAYFA_KELIME] or tokenler
        program, puan = self.program_bul(gerekli or prog_tok, " ".join(gerekli) or " ".join(prog_tok))
        if program and puan >= 0.62:
            self._baslat(program[2], program[1])
            return f"{program[0]} açılıyor.", None
        site = SITELER.get(" ".join(gerekli)) or SITELER.get(sorgu_metin)
        if site:
            from . import ag
            try:
                ag.tarayici_ac(site, "site")
            except ag.AgKapali:
                return "Çevrimdışı moddayım; internet sitelerini açmıyorum.", None
            return f"{hedef_metin} açılıyor.", None
        if gerekli:
            yol, puan = self.dosya_bul(gerekli, secmeli, uzantilar)
            if yol and puan >= 0.9:
                self._ac_kaydet(yol)
                return f"{_okunur_ad(yol)} açılıyor.", None
            yol, puan = self.dosya_bul(gerekli, [], set(), sadece_klasor=True)
            if yol and puan >= 0.9:
                self._ac_kaydet(yol)
                return f"{Path(yol).name} klasörünü açıyorum.", None
        bilinen = " ".join(gerekli) or sorgu_metin
        if bilinen and any(b in bilinen or (len(bilinen) >= 4 and bilinen in b) for b in BILINEN_PROGRAMLAR):
            return f"Bilgisayarında {hedef_metin} kurulu görünmüyor.", None
        return None, hedef_metin


def _okunur_ad(yol):
    ad = Path(yol).stem.replace("_", " ").replace("-", " ")
    ad = re.sub(r"\s+", " ", ad).strip()
    return ad[:60]
