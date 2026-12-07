"""ARYA Paneli: yalnızca bu bilgisayardan erişilen (127.0.0.1) yerel web paneli.

Güvenlik:
- Sunucu yalnızca 127.0.0.1'i dinler; dışarıdan erişilemez.
- Her açılışta rastgele bir anahtar üretilir; API isteği bu anahtar olmadan reddedilir.
- Host başlığı denetlenir (DNS rebinding'e karşı). İnternete hiçbir veri gönderilmez.
- Kalıcı silme, içe aktarma ve dışa aktarma ayrıca onay ister; çalıştırılabilir dosyalar panelden açılmaz."""

import datetime as dt
import json
import logging
import os
import platform
import secrets
import shutil
import subprocess
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .guvenlik import HassasVeriReddedildi, SifrelemeHatasi, koru_metin, sifreleme_durumu
from .veri import KATEGORILER, simdi
from .yollar import KOK, ayarlari_kaydet, ayarlari_yukle, durum_oku

log = logging.getLogger("arya.panel")
PANEL_HTML = Path(__file__).resolve().parent / "panel.html"
# Panelden açılabilecek dosya türleri (izin listesi). Program, betik, kısayol, makrolu Office ve internet
# kısayolu gibi çalıştırılabilir ya da yönlendiren türler açılmaz; yalnızca klasörde gösterilebilir.
ACILABILIR = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv", ".pptx", ".ppt", ".txt", ".md", ".rtf", ".odt",
              ".ods", ".odp", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg", ".heic",
              ".mp4", ".mov", ".avi", ".mkv", ".mp3", ".wav", ".m4a", ".psd", ".ai", ".indd", ".eps", ".zip"}
AYAR_IZINLI = {"hitap", "sehir", "sessiz_saatler", "dizin_klasorleri", "kutuphane_klasorleri", "icerik_dizini",
               "otomatik_yedek_gun", "proaktif_uyarilar", "brifing_doviz", "brifing_haber", "aliskanliklar_acik",
               "hassas_metni_yerel_seslendir", "acilista_brifing", "toplanti_hatirlatma_dk", "bulut_ses_kategorileri",
               "dizin_haric", "tanilama_modu", "cevap_modu", "is_modunda_yazili", "hizli_pencere_sessiz",
               "sesli_konusmalari_kaydet", "yerel_yz", "yerel_ses_motoru", "yerel_ses_adi", "yz_bosta_kapat_sn",
               "uyandirma_hassasiyeti", "dil", "kurulum_tamam", "ses_en"}
# Gizliliği azaltabilecek ayarlar: değişiklik için istekte "onay": true gerekir (panel ayrıca pencereyle sorar)
AYAR_ONAYLI = {"bulut_ses_kategorileri", "tanilama_modu", "dizin_klasorleri", "hassas_metni_yerel_seslendir",
               "icerik_dizini", "kutuphane_klasorleri"}
PENCERESIZ = 0x08000000 if os.name == "nt" else 0


def panel_html_dilli():
    """panel.html + dil bilgisi (İngilizce modda arayüz sözlüğü). Kişisel ayar içermez."""
    import json as _json
    from . import dil as _dil
    _dil._DIL = None
    html = PANEL_HTML.read_text(encoding="utf-8")
    try:
        kurulum = bool(ayarlari_yukle().get("kurulum_tamam"))
    except Exception:  # noqa: BLE001
        kurulum = True
    veri = {"dil": _dil.dil(), "kurulum_tamam": kurulum,
            "sozluk": _dil.panel_sozlugu() if _dil.ingilizce() else {}}
    ek = ("<script>window.ARYA_DIL = " + _json.dumps(veri, ensure_ascii=False).replace("</", "<\\/") + ";</script>\n")
    return html.replace("<script>\n\"use strict\";", ek + "<script>\n\"use strict\";", 1).encode("utf-8")


def donanim_raporu():
    r = {"isletim": f"{platform.system()} {platform.release()}", "islemci": platform.processor() or "",
         "cekirdek": os.cpu_count()}
    try:
        import psutil
        r["ram_gb"] = round(psutil.virtual_memory().total / 2 ** 30, 1)
        r["disk_bos_gb"] = round(psutil.disk_usage(str(KOK)).free / 2 ** 30, 1)
    except Exception:
        pass
    if os.name == "nt":
        try:
            c = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '; '"],
                               capture_output=True, timeout=15, creationflags=PENCERESIZ)
            r["ekran_karti"] = c.stdout.decode("utf-8", "ignore").strip()
        except Exception:
            pass
    ollama = {"kurulu": bool(shutil.which("ollama")), "calisiyor": False, "modeller": []}
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as y:
            ollama["calisiyor"] = True
            ollama["modeller"] = [m.get("name") for m in json.loads(y.read()).get("models", [])]
    except Exception:
        pass
    r["ollama"] = ollama
    ram = r.get("ram_gb") or 0
    gpu = (r.get("ekran_karti") or "").lower()
    guclu_gpu = any(k in gpu for k in ("rtx", "radeon rx", "arc a"))
    if ram >= 32 and guclu_gpu:
        oneri = "Bu donanım 7–8 milyar parametreli yerel bir dil modelini rahat çalıştırabilir (ör. Ollama ile Qwen 2.5 7B ya da Llama 3.1 8B, yaklaşık 5 GB indirme)."
    elif ram >= 16:
        oneri = "Bu donanım 3–4 milyar parametreli küçük bir yerel modeli çalıştırabilir (ör. Qwen 2.5 3B ya da Llama 3.2 3B, yaklaşık 2 GB indirme); cevaplar birkaç saniye sürer."
    else:
        oneri = "Bu donanımda yerel dil modeli yavaş kalır; ARYA'nın kural tabanlı ve arama tabanlı yerel özellikleri yeterli."
    r["yerel_model_onerisi"] = oneri + " ARYA hiçbir modeli kendiliğinden indirmez; istersen kurulumu birlikte yaparız."
    return r


class Panel:
    def __init__(self, yonetici):
        self.y = yonetici
        self.anahtar = secrets.token_urlsafe(24)
        self.sunucu = None
        self.port = None
        self._donanim = None

    # ---------------- Sunucu ----------------
    def baslat(self):
        panel = self

        class Isleyici(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _host_dogru(self):
                """Host tam olarak bu sunucunun yerel adresi olmalı (DNS rebinding'e karşı); Origin varsa o da."""
                izinli = {f"127.0.0.1:{panel.port}", f"localhost:{panel.port}"}
                if (self.headers.get("Host") or "").strip().lower() not in izinli:
                    return False
                koken = self.headers.get("Origin")
                return koken is None or koken.strip().lower() in {f"http://{h}" for h in izinli}

            def _gonder(self, kod, govde, tur="application/json; charset=utf-8", ek=None):
                veri = govde if isinstance(govde, bytes) else json.dumps(govde, ensure_ascii=False, default=str).encode("utf-8")
                self.send_response(kod)
                self.send_header("Content-Type", tur)
                self.send_header("Content-Length", str(len(veri)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                for k, v in (ek or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(veri)

            def _yetkili(self):
                return secrets.compare_digest(self.headers.get("X-Arya-Anahtar") or "", panel.anahtar)

            def do_GET(self):
                if not self._host_dogru():
                    return self._gonder(403, {"hata": "izin yok"})
                u = urllib.parse.urlparse(self.path)
                if u.path in ("/", "/index.html"):
                    try:
                        html = panel_html_dilli()
                    except OSError:
                        return self._gonder(500, {"hata": "panel.html yok"})
                    return self._gonder(200, html, "text/html; charset=utf-8",
                                        {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                                    "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                                                    "connect-src 'self'; frame-ancestors 'none'"})
                if not u.path.startswith("/api/"):
                    return self._gonder(404, {"hata": "yok"})
                if not self._yetkili():
                    return self._gonder(401, {"hata": "anahtar gerekli"})
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                self._api("GET", u.path[5:], q, None)

            def do_POST(self):
                if not self._host_dogru():
                    return self._gonder(403, {"hata": "izin yok"})
                if not self._yetkili():
                    return self._gonder(401, {"hata": "anahtar gerekli"})
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    return self._gonder(415, {"hata": "JSON bekleniyor"})
                u = urllib.parse.urlparse(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    govde = json.loads(self.rfile.read(n) or b"{}") if n else {}
                except ValueError:
                    return self._gonder(400, {"hata": "geçersiz JSON"})
                self._api("POST", u.path[5:], {}, govde)

            def _api(self, yontem, yol, q, govde):
                try:
                    sonuc = panel.api(yontem, yol.strip("/"), q, govde or {})
                    if isinstance(sonuc, tuple) and sonuc[0] == "__dosya__":
                        return self._gonder(200, sonuc[1], sonuc[2], {"Content-Disposition": f'attachment; filename="{sonuc[3]}"'})
                    self._gonder(200, sonuc)
                except PermissionError as e:
                    self._gonder(403, {"hata": str(e)})
                except (HassasVeriReddedildi, SifrelemeHatasi) as e:
                    self._gonder(400, {"hata": panel.y._guvenlik_cevabi(e)})
                except (KeyError, ValueError, FileNotFoundError) as e:
                    self._gonder(400, {"hata": str(e) or e.__class__.__name__})
                except Exception as e:
                    log.exception("Panel API: %s %s", yontem, yol)
                    self._gonder(500, {"hata": f"Beklenmeyen hata: {e}"})

        port = int(self.y.ayar.get("panel_port") or 0)
        self.sunucu = ThreadingHTTPServer(("127.0.0.1", port), Isleyici)
        self.sunucu.daemon_threads = True
        self.port = self.sunucu.server_address[1]
        threading.Thread(target=self.sunucu.serve_forever, daemon=True, name="panel").start()
        log.info("Panel hazır: 127.0.0.1:%s", self.port)

    def adres(self, sayfa="ana", parametre=None):
        a = f"http://127.0.0.1:{self.port}/#anahtar={self.anahtar}&sayfa={sayfa}"
        if parametre is not None:
            a += f"&p={urllib.parse.quote(str(parametre))}"
        return a

    def ac(self, sayfa="ana", parametre=None):
        if not self.sunucu:
            self.baslat()
        adres = self.adres(sayfa, parametre)
        if os.name == "nt":
            for kok in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
                if not kok:
                    continue
                edge = Path(kok) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                if edge.exists():
                    subprocess.Popen([str(edge), f"--app={adres}", "--window-size=1320,880"],
                                     creationflags=PENCERESIZ)
                    return
        webbrowser.open(adres)

    # ---------------- API ----------------
    def api(self, yontem, yol, q, g):
        y = self.y
        v, isler = y.v, y.isler
        p = yol.split("/")
        a = p[0]
        kimlik = int(p[1]) if len(p) > 1 and p[1].isdigit() else None
        eylem = p[2] if len(p) > 2 else (p[1] if len(p) > 1 and not p[1].isdigit() else None)

        # ---- Ana sayfa ----
        if a == "ozet":
            d = y.raporlar.brifing_veri()
            d["bildirimler"] = y.proaktif.son_bildirimler[:15]
            d["istatistik"] = {
                "gorev": len(isler.acik_gorevler()), "proje": len(isler.projeler(dahil_arsiv=False)),
                "not": v.sorgu("SELECT count(*) n FROM kayitlar WHERE silindi=0")[0]["n"],
                "fikir": v.sorgu("SELECT count(*) n FROM fikirler WHERE silindi=0")[0]["n"],
                "kilit": len(y.kilitler.liste()), "dizin": y.dizin.istatistik(),
            }
            d["cevrimici"] = y.modlar.internet_var()
            d["son_yedek"] = v.meta("son_yedek")
            d["hitap"] = y.ayar.get("hitap")
            return d
        if a == "mod" and yontem == "POST":
            m = y.modlar
            if "alan" in g:
                m.alan_ayarla(g["alan"] or None)
            if "ag" in g:
                m.ag_ayarla(g["ag"])
            if "konusma" in g:
                m.konusma_ayarla(g["konusma"])
            if "esik" in g:
                m.esik_ayarla(g["esik"], g.get("sure", "gun"))
            if "odak" in g:
                m.odak_baslat(int(g["odak"])) if g["odak"] else m.odak_bitir()
            if "toplanti" in g:
                (y._toplanti_basla() if g["toplanti"] else y._toplanti_bitir())
            return m.ozet()

        # ---- Görevler ----
        if a == "gorevler":
            durum = q.get("durum", "acik")
            if durum == "acik":
                liste = isler.sirali_gorevler(alan=q.get("alan") or None)
            elif durum == "tamamlandi":
                liste = v.listele("gorevler", "durum='tamamlandi'", sira="tamamlanma DESC", sinir=200)
            else:
                liste = v.listele("gorevler", sinir=500)
            for x in liste:
                x["proje_adi"] = isler._proje_adi(x.get("proje_id"))
            return liste
        if a == "gorev":
            if yontem == "POST" and kimlik is None:
                metin = isler.gorev_ekle(g["baslik"], g.get("son_tarih") or None,
                                         int(g["oncelik"]) if g.get("oncelik") else None, kaynak="Panel",
                                         bugun_=bool(g.get("bugun")))
                if g.get("proje_id"):
                    v.guncelle("gorevler", isler.baglam["gorev"], proje_id=int(g["proje_id"]), proje_tahmin=0)
                return {"mesaj": metin}
            if eylem == "sil":
                v.sil("gorevler", kimlik)
                return {"tamam": True}
            if eylem == "tamamla":
                v.guncelle("gorevler", kimlik, durum="tamamlandi", tamamlanma=simdi())
                v.olay("gorev", f"Görev tamamlandı: {(v.getir('gorevler', kimlik) or {}).get('baslik')}",
                       (v.getir("gorevler", kimlik) or {}).get("proje_id"), kaynak="kullanici")
                return {"tamam": True}
            if eylem == "ac":
                v.guncelle("gorevler", kimlik, durum="acik", tamamlanma=None)
                return {"tamam": True}
            if yontem == "POST":
                alanlar = {k: g[k] for k in ("baslik", "aciklama", "son_tarih", "oncelik", "bugun", "durum", "proje_id",
                                             "bekleyen", "tahmini_dk") if k in g}
                for k in ("baslik", "aciklama", "bekleyen"):
                    if alanlar.get(k):
                        alanlar[k], _ = koru_metin(alanlar[k])
                if "proje_id" in alanlar:
                    alanlar["proje_tahmin"] = 0
                v.guncelle("gorevler", kimlik, **alanlar)
                return v.getir("gorevler", kimlik)
            return v.getir("gorevler", kimlik)

        # ---- Projeler ----
        if a == "projeler":
            liste = isler.projeler(dahil_arsiv=q.get("arsiv") == "1")
            acik = {r["proje_id"]: r["n"] for r in v.sorgu(
                "SELECT proje_id, count(*) n FROM gorevler WHERE silindi=0 AND durum IN ('acik','devam') GROUP BY proje_id")}
            for x in liste:
                x["acik_gorev"] = acik.get(x["id"], 0)
            return liste
        if a == "proje":
            if yontem == "POST" and kimlik is None:
                g["ad"], _ = koru_metin(g["ad"])
                if g.get("aciklama"):
                    g["aciklama"], _ = koru_metin(g["aciklama"])
                kw = [k.strip() for k in (g.get("anahtar_kelimeler") or "").split(",") if k.strip()]
                pid = v.ekle("projeler", ad=g["ad"], kategori=g.get("kategori"), alan=g.get("alan") or "is",
                             kurum=g.get("kurum"), aciklama=g.get("aciklama"), durum=g.get("durum") or "aktif",
                             anahtar_kelimeler={"ana": [s.lower() for s in kw] or [g["ad"].lower()], "yardimci": []},
                             kaynak=f"Panel ({dt.date.today().strftime('%d.%m.%Y')})", baslangic=dt.date.today().isoformat())
                v.olay("proje", f"Proje oluşturuldu: {g['ad']}", pid, kaynak="kullanici")
                return {"id": pid}
            if eylem == "dosya" and yontem == "POST":
                yol = str(Path(g["yol"]))
                v.calistir("INSERT OR REPLACE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                           (kimlik, yol, "kullanici", simdi()))
                return {"tamam": True}
            if eylem == "dosya_cikar" and yontem == "POST":
                v.calistir("DELETE FROM proje_dosyalari WHERE proje_id=? AND yol=?", (kimlik, g["yol"]))
                return {"tamam": True}
            if eylem == "klasor_oneri":
                pr = v.getir("projeler", kimlik)
                return y.dizin.proje_klasor_onerileri(pr) if pr else []
            if yontem == "POST":
                alanlar = {k: g[k] for k in ("ad", "kategori", "alan", "kurum", "aciklama", "durum", "oncelik", "son_ozet",
                                             "korunacaklar") if k in g}
                for k in ("ad", "aciklama", "son_ozet", "korunacaklar"):
                    if alanlar.get(k):
                        alanlar[k], _ = koru_metin(alanlar[k])
                if "anahtar_kelimeler" in g:
                    kw = g["anahtar_kelimeler"]
                    if isinstance(kw, str):
                        kw = {"ana": [s.strip().lower() for s in kw.split(",") if s.strip()], "yardimci": []}
                    alanlar["anahtar_kelimeler"] = kw
                if "durum" in alanlar:
                    v.olay("proje", f"Durum: {alanlar['durum']}", kimlik, kaynak="kullanici")
                v.guncelle("projeler", kimlik, **alanlar)
                return v.getir("projeler", kimlik)
            isler.baglam["proje_id"] = kimlik
            return isler.proje_veri(kimlik)

        # ---- Hafıza kayıtları ----
        if a == "kayitlar":
            kosul, par = ["1=1"], []
            if q.get("kategori"):
                kosul.append("kategori=?")
                par.append(q["kategori"])
            if q.get("proje_id"):
                kosul.append("proje_id=?")
                par.append(int(q["proje_id"]))
            k = " AND ".join(kosul)
            sil = q.get("silinen") == "1"
            if q.get("q"):
                from .turkce import sade
                kel = [x for x in sade(q["q"]).split() if len(x) > 1]
                k += "".join(" AND ara_metni LIKE ?" for _ in kel)
                par += [f"%{x[:6]}%" for x in kel]
            liste = v.listele("kayitlar", k, par, sinir=int(q.get("sinir") or 300), silinenler=sil)
            for x in liste:
                x["proje_adi"] = isler._proje_adi(x.get("proje_id"))
                x["gizli"] = bool(x.get("gizli"))
            return {"kayitlar": liste, "kategoriler": KATEGORILER}
        if a == "kayit":
            if yontem == "POST" and kimlik is None:
                from .guvenlik import finansal_kimlik_mi, maskele, sifrele
                if finansal_kimlik_mi(g["icerik"]):
                    raise HassasVeriReddedildi()
                gorunen, hassas = maskele(g["icerik"])
                gizli = sifrele(g["icerik"]) if hassas else None
                kid = v.ekle("kayitlar", kategori=g.get("kategori") or "not", baslik=g.get("baslik"), icerik=gorunen,
                             gizli=gizli,
                             proje_id=int(g["proje_id"]) if g.get("proje_id") else None, alan=g.get("alan") or "is",
                             kaynak=f"Panel ({dt.date.today().strftime('%d.%m.%Y')})",
                             dogrulama=g.get("dogrulama") or "kullanici", oncelik=int(g.get("oncelik") or 2))
                return {"id": kid}
            if eylem == "sil":
                v.sil("kayitlar", kimlik)
                return {"tamam": True}
            if eylem == "geri":
                v.geri_al("kayitlar", kimlik)
                return {"tamam": True}
            if eylem == "goster":  # şifreli notu yalnızca açıkça istenince çöz
                from .guvenlik import coz
                r = v.getir("kayitlar", kimlik) or {}
                if not r.get("gizli"):
                    return {"metin": r.get("icerik")}
                v.olay("hafiza", f"Şifreli not panelde gösterildi (#{kimlik})", kaynak="kullanici")
                return {"metin": coz(r["gizli"])}
            if eylem == "kalici":
                if g.get("onay") is not True:
                    raise PermissionError("Kalıcı silme için onay gerekli")
                v.kalici_sil("kayitlar", kimlik)
                return {"tamam": True}
            if yontem == "POST":
                alanlar = {k: g[k] for k in ("kategori", "baslik", "icerik", "proje_id", "alan", "dogrulama", "oncelik",
                                             "gecici_bitis") if k in g}
                if "icerik" in alanlar:
                    from .guvenlik import finansal_kimlik_mi, maskele, sifrele
                    if finansal_kimlik_mi(alanlar["icerik"]):
                        raise HassasVeriReddedildi()
                    gorunen, hassas = maskele(alanlar["icerik"])
                    mevcut = v.getir("kayitlar", kimlik) or {}
                    if hassas:
                        alanlar["icerik"], alanlar["gizli"] = gorunen, sifrele(alanlar["icerik"])
                    elif "••••" in alanlar["icerik"] and mevcut.get("gizli"):
                        pass  # maskeli metin aynen geri geldi: şifreli kısım korunur
                    else:
                        alanlar["gizli"] = None
                if "proje_id" in alanlar:
                    alanlar["proje_tahmin"] = 0
                v.guncelle("kayitlar", kimlik, **alanlar)
                return v.getir("kayitlar", kimlik)

        # ---- Fikirler ----
        if a == "fikirler":
            liste = isler.fikirler(metin=q.get("q") or None, durum=q.get("durum") or None, sinir=300)
            for x in liste:
                x["proje_adi"] = isler._proje_adi(x.get("proje_id"))
            return liste
        if a == "fikir":
            if yontem == "POST" and kimlik is None:
                _, fid, _ = isler.fikir_kaydet(g["metin"], kaynak="Panel")
                return {"id": fid}
            if eylem == "sil":
                v.sil("fikirler", kimlik)
                return {"tamam": True}
            if eylem == "gorev":
                return {"gorev_id": isler.fikri_goreve_donustur(kimlik)}
            if yontem == "POST":
                alanlar = {k: g[k] for k in ("baslik", "aciklama", "durum", "gelistirme_notlari", "proje_id", "alan") if k in g}
                for k in ("baslik", "aciklama", "gelistirme_notlari"):
                    if alanlar.get(k):
                        alanlar[k], _ = koru_metin(alanlar[k])
                v.guncelle("fikirler", kimlik, **alanlar)
                return v.getir("fikirler", kimlik)

        # ---- Raporlar ----
        if a == "raporlar":
            return v.listele("raporlar", sira="tarih DESC, id DESC", sinir=200)
        if a == "rapor":
            if eylem == "olustur":
                (y.raporlar.gun_sonu if g.get("tur") != "hafta" else y.raporlar.haftalik)(kaydet=True)
                return v.listele("raporlar", sira="id DESC", sinir=1)[0]
            if eylem == "disa":
                return {"dosyalar": y.raporlar.disa_aktar(kimlik, (g.get("bicim") or "md",))}
            r = v.getir("raporlar", kimlik)
            baslik, bolumler = y.raporlar.rapor_satirlari(r)
            return {"rapor": r, "baslik": baslik, "bolumler": bolumler}

        # ---- Dosya arama ----
        if a == "dosya_ara":
            from .isler import zaman_araligi
            from .turkce import sade
            aralik = zaman_araligi(sade(q.get("aralik") or "")) if q.get("aralik") else None
            sonuc = y.dizin.ara(q.get("q") or "", aralik=aralik[:2] if aralik else None, alan=q.get("alan") or None,
                                sinir=40)
            return {"sonuc": sonuc, "durum": y.dizin.istatistik()}
        if a == "son_dosyalar":
            return y.dizin.son_degisenler(int(q.get("adet") or 20))
        if a == "dizin" and eylem == "tara":
            threading.Thread(target=lambda: (y.dizin.tara(), y.dizin.icerik_isle()), daemon=True).start()
            return {"tamam": True}
        if a == "ac" and yontem == "POST":
            return self._dosya_ac(g["yol"], g.get("klasorde"))
        if a == "sec":
            return {"yol": self._sec(q.get("tur") or "klasor")}

        # ---- Kütüphane ----
        if a == "kutuphane":
            if yontem == "POST" and kimlik is None:
                kid = y.kutuphane.ekle(g["yol"], int(g.get("guven") or 3), g.get("surum"), g.get("notlar"))
                return {"id": kid}
            if eylem == "sil":
                v.sil("kutuphane", kimlik)
                return {"tamam": True}
            if yontem == "POST" and kimlik:
                v.guncelle("kutuphane", kimlik, **{k: g[k] for k in ("guven", "surum", "notlar") if k in g})
                return {"tamam": True}
            belgeler = y.kutuphane.belgeler()
            for b in belgeler:
                d = y.dizin.dosya(b["yol"]) or {}
                b["icerik_durum"] = d.get("icerik_durum") or "bekliyor"
                b["var"] = Path(b["yol"]).exists()
            return {"belgeler": belgeler, "klasorler": y.ayar.get("kutuphane_klasorleri") or []}
        if a == "kutuphane_soru":
            sonuc, _ = y.kutuphane.ara(q.get("q") or "")
            return {"cevap": y.kutuphane.cevapla(q.get("q") or ""), "kaynaklar": sonuc,
                    "celiski": y.kutuphane.celiskiler(sonuc, q.get("q") or "")}

        # ---- Sürüm kilidi ----
        if a == "kilitler":
            liste = y.kilitler.liste(aktif=q.get("hepsi") != "1")
            for k in liste:
                k.pop("metin", None)
                k.pop("hucreler", None)
            return liste
        if a == "kilit":
            if yontem == "POST" and kimlik is None:
                k, yeni = y.kilitler.kilitle(g["yol"], g.get("proje_id"), g.get("notlar"))
                return {"id": k["id"], "yeni": yeni}
            if eylem == "fark":
                k = v.getir("kilitler", kimlik)
                f = y.kilitler.kontrol(k)
                f["kilit"] = {x: k[x] for x in ("id", "ad", "yol", "onay_tarihi", "kopya_yolu", "sha256")}
                return f
            if eylem == "kaldir":
                if g.get("onay") is not True:
                    raise PermissionError("Onay gerekli")
                y.kilitler.kaldir(kimlik)
                return {"tamam": True}
            if eylem == "yenile":  # yeni onaylı sürüm (kullanıcı açıkça onaylar)
                if g.get("onay") is not True:
                    raise PermissionError("Onay gerekli")
                k = v.getir("kilitler", kimlik)
                yeni, _ = y.kilitler.kilitle(k["yol"], k.get("proje_id"), g.get("notlar") or k.get("notlar"))
                return {"id": yeni["id"]}
        if a == "karsilastir" and yontem == "POST":
            from .kilit import karsilastir
            for yol in (g["a"], g["b"]):
                if not Path(yol).is_file():
                    raise FileNotFoundError(yol)
            return karsilastir(g["a"], g["b"])

        # ---- Ajanda ve içerik takvimi ----
        if a == "ajanda":
            bugun = dt.date.today()
            from . import brifing as brf
            hat = [{"zaman": dt.datetime.fromtimestamp(h["bitis"]).strftime("%Y-%m-%d %H:%M"), "mesaj": h.get("mesaj") or "Alarm"}
                   for h in sorted(durum_oku().get("hatirlatmalar") or [], key=lambda x: x["bitis"])]
            return {
                "hatirlatmalar": hat,
                "gorevler": [g_ for g_ in isler.sirali_gorevler() if g_.get("son_tarih")],
                "ozel_gunler": [{"tarih": t.isoformat(), "ad": n} for t, n in brf.ozel_gunler_dilli(brf.gunleri_listele(bugun, 90))],
                "icerik": v.listele("icerik_plani", "tarih >= ?", ((bugun - dt.timedelta(days=30)).isoformat(),),
                                    sira="tarih", sinir=500),
                "toplantilar": v.sorgu("SELECT * FROM toplantilar ORDER BY id DESC LIMIT 20"),
                "yonetici_ajandasi": self._yonetici_ajandasi_ozet(),
            }
        if a == "icerik":
            for k in ("baslik", "notlar"):
                if g.get(k):
                    g[k], _ = koru_metin(g[k])
            if yontem == "POST" and kimlik is None:
                return {"id": v.ekle("icerik_plani", tarih=g["tarih"], baslik=g["baslik"], kanal=g.get("kanal"),
                                     adim=g.get("adim") or "tasarim", notlar=g.get("notlar"), ozel_gun=g.get("ozel_gun"))}
            if eylem == "sil":
                v.sil("icerik_plani", kimlik)
                return {"tamam": True}
            if yontem == "POST":
                v.guncelle("icerik_plani", kimlik, **{k: g[k] for k in ("tarih", "baslik", "kanal", "adim", "notlar") if k in g})
                return {"tamam": True}

        # ---- Ayarlar, yedek, dışa aktarma ----
        if a == "dil":
            from . import dil as _dil
            if yontem == "POST":
                kod = g.get("dil")
                if kod not in _dil.DILLER:
                    raise ValueError("Desteklenmeyen dil")
                y.ayar["dil"] = kod
                ayarlari_kaydet(y.ayar)
                _dil.ayarla(kod)
                return {"tamam": True, "dil": kod, "not": "Ses dili ARYA yeniden başlatılınca değişir."}
            return {"dil": _dil.dil(), "diller": _dil.DILLER, "kurulum_tamam": bool(y.ayar.get("kurulum_tamam"))}
        if a == "spv":
            from . import spv_arac
            if yontem == "POST":
                klasor = (g.get("spv_klasoru") or "").strip().strip('"')
                if klasor and not spv_arac.topluluk_klasoru_mu(klasor):
                    raise ValueError("Bu klasörde Smart Project Vault Community Edition bulunamadı (spv_bridge.py yok).")
                y.ayar["spv_klasoru"] = klasor
                ayarlari_kaydet(y.ayar)
            d = spv_arac.durum(y.ayar)
            d["ayar"] = y.ayar.get("spv_klasoru") or ""
            return d
        if a == "ayarlar":
            if yontem == "POST":
                onay = g.pop("onay", None) is True
                for k in g:
                    if k not in AYAR_IZINLI:
                        raise PermissionError(f"{k} panelden değiştirilemez")
                    if k in AYAR_ONAYLI and not onay and g[k] != y.ayar.get(k):
                        raise PermissionError(f"{k} gizliliği etkileyen bir ayar; değişiklik için onay gerekli")
                for k, deger in g.items():
                    y.ayar[k] = deger
                ayarlari_kaydet(y.ayar)
                return {"tamam": True}
            if self._donanim is None or q.get("yenile") == "1":
                self._donanim = donanim_raporu()
            from .yonetici2 import KATEGORI_ADI
            return {"ayarlar": {k: y.ayar.get(k) for k in sorted(AYAR_IZINLI | {"arama_klasorleri"})},
                    "ses_kategorileri": KATEGORI_ADI, "sifreleme": sifreleme_durumu(),
                    "modlar": y.modlar.ozet(), "donanim": self._donanim, "dizin": y.dizin.istatistik(),
                    "veri_klasoru": str(KOK / "veri"), "yedek_klasoru": str(KOK / "yedekler"),
                    "rapor_klasoru": str(KOK / "raporlar"), "yedekler": v.yedekleri_listele()[:20],
                    "son_yedek": v.meta("son_yedek"), "kok": str(KOK)}
        if a == "yedekle" and yontem == "POST":
            yol, dogru = v.yedekle(neden="panel")
            return {"yol": str(yol), "dogru": dogru}
        if a == "ice_aktar" and yontem == "POST":
            if g.get("onay") is not True:
                raise PermissionError("İçe aktarma için onay gerekli")
            onceki = v.ice_aktar(g["yol"], g.get("parola") or None)
            return {"onceki_yedek": str(onceki)}
        if a == "tasi" and yontem == "POST":  # parolalı, başka bilgisayara taşınabilir dışa aktarma
            if g.get("onay") is not True:
                raise PermissionError("Dışa aktarma için onay gerekli")
            parola = g.get("parola") or ""
            if not isinstance(parola, str) or len(parola) < 8:
                raise ValueError("Parola en az 8 karakter olmalı")
            alan = g.get("alan") if g.get("alan") in ("is", "kisisel") else None
            ad = f"arya_tasima_{dt.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}{'_' + alan if alan else ''}.aryatasi"
            v.yedek_klasoru.mkdir(parents=True, exist_ok=True)
            yol = v.tasinabilir_disa_aktar(v.yedek_klasoru / ad, parola, alan)
            v.olay("disa_aktarma", f"Parolalı taşınabilir dışa aktarma ({alan or 'tümü'})", kaynak="kullanici")
            return {"yol": str(yol)}
        if a == "dizin" and yontem == "GET":
            return {"klasorler": y.dizin.klasorler(), "istatistik": y.dizin.istatistik(),
                    "haric": y.ayar.get("dizin_haric") or []}
        if a == "dizin" and eylem == "pasif_sil" and yontem == "POST":
            return {"silinen": y.dizin.pasifleri_sil(onay=g.get("onay") is True)}
        if a == "log_tara":
            from .gizlilik import log_tara
            from .yollar import KAYITLAR
            return {"sonuc": log_tara(KAYITLAR)}
        if a == "log_temizle" and yontem == "POST":
            return {"islenen": self._log_temizle(g.get("yontem"), g.get("onay") is True)}
        if a == "disa_aktar":
            if q.get("onay") != "1":
                raise PermissionError("Dışa aktarma için onay gerekli")
            alan = q.get("alan") if q.get("alan") in ("is", "kisisel") else None
            alanli = {"projeler", "kayitlar", "fikirler", "gorevler"}
            veri = {t: (v.sorgu(f"SELECT * FROM {t} WHERE COALESCE(alan,'is')=?", (alan,)) if alan and t in alanli
                        else v.sorgu(f"SELECT * FROM {t}"))
                    for t in ("projeler", "kayitlar", "fikirler", "gorevler", "raporlar", "icerik_plani", "toplantilar",
                              "kutuphane") if not (alan and t not in alanli)}
            veri["_not"] = ("Hassas notların 'gizli' alanı bu bilgisayarın Windows DPAPI'siyle şifrelidir; başka "
                            "bilgisayarda açılamaz. Taşımak için parolalı taşınabilir dışa aktarmayı kullan.")
            veri["_bilgi"] = {"uygulama": "ARYA", "zaman": simdi()}
            govde = json.dumps(veri, ensure_ascii=False, indent=1, default=str).encode("utf-8")
            v.olay("disa_aktarma", "Hafıza panelden dışa aktarıldı", kaynak="kullanici")
            return ("__dosya__", govde, "application/json; charset=utf-8",
                    f"arya_hafiza_{dt.date.today()}{'_' + alan if alan else ''}.json")
        if a == "olaylar":
            return v.sorgu("SELECT * FROM olaylar ORDER BY id DESC LIMIT ?", (int(q.get("sinir") or 100),))
        if a == "komut" and yontem == "POST":  # panelden yazılı komut (ortak komut motoru, sohbet geçmişine yazılır)
            return y.yazili_isle(g["metin"], kanal="panel")
        from .panel6 import api6
        r6 = api6(self, yontem, a, kimlik, eylem, q, g)
        if r6 is not None:
            return r6
        from .panel4 import api4
        r4 = api4(self, yontem, a, kimlik, eylem, q, g)
        if r4 is not None:
            return r4
        r3 = self._api3(yontem, a, kimlik, eylem, q, g)
        if r3 is not None:
            return r3
        raise KeyError(f"Bilinmeyen istek: {yol}")

    def _api3(self, yontem, a, kimlik, eylem, q, g):
        """ARYA 3 uç noktaları: sohbet, radar, zaman makinesi, geliştirme defteri, kreatif stüdyo, evrak masası,
        denetçi, toplantı hazırlığı, ajanda, yaşam, sistem bilgisi, keşif, rehber."""
        y = self.y
        v = y.v
        if a == "sohbet":
            if yontem == "GET":
                return {"mesajlar": y.sohbet_gecmis(int(q.get("sinir") or 80), int(q["once"]) if q.get("once") else None),
                        "mod": y.ayar.get("cevap_modu") or "sesli_yazili", "yz": y.beyin.durum()}
            if eylem == "temizle":
                if g.get("onay") is not True:
                    raise PermissionError("Sohbet geçmişini silmek için onay gerekli")
                return {"silinen": y.sohbet_temizle()}
            if eylem == "mod":
                if g.get("mod") not in ("sesli_yazili", "yazili", "sesli"):
                    raise ValueError("geçersiz mod")
                y.ayar["cevap_modu"] = g["mod"]
                if "is_modunda_yazili" in g:
                    y.ayar["is_modunda_yazili"] = bool(g["is_modunda_yazili"])
                ayarlari_kaydet(y.ayar)
                return {"mod": g["mod"]}
            metin = (g.get("metin") or "").strip()
            if not metin:
                raise ValueError("boş mesaj")
            sonuc = y.yazili_isle(metin, kanal="panel")
            if g.get("sesli") and sonuc.get("cevap") and (y.ayar.get("cevap_modu") or "sesli_yazili") != "yazili":
                threading.Thread(target=y.konusmaci.soyle, args=(sonuc["cevap"], sonuc.get("kategori") or "kisisel"),
                                 daemon=True).start()
            return sonuc
        if a == "dinle" and yontem == "POST":
            f = getattr(y, "elle_dinle", None)
            if not f:
                raise ValueError("Mikrofon bu çalışma biçiminde kullanılamıyor")
            f()
            return {"tamam": True}
        if a == "yz":
            if eylem == "sor" and yontem == "POST":
                r = y.yz_cevapla(g.get("soru") or "", belge_ids=g.get("belgeler"))
                return {"cevap": r.metin, "motor": r.motor}
            return y.beyin.durum()
        if a == "radar":
            return y.radar_veri()
        if a == "proje_baglanti" and yontem == "POST":
            if eylem == "onayla":
                v.calistir("UPDATE proje_baglantilari SET onay=1 WHERE id=?", (kimlik,))
                b = v.sorgu("SELECT proje_id, yol FROM proje_baglantilari WHERE id=?", (kimlik,))
                if b:
                    v.calistir("INSERT OR IGNORE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                               (b[0]["proje_id"], b[0]["yol"], "kullanici", simdi()))
                return {"tamam": True}
            if eylem == "reddet":
                v.calistir("UPDATE proje_baglantilari SET onay=-1 WHERE id=?", (kimlik,))
                return {"tamam": True}
        if a == "zaman":
            gun = dt.date.fromisoformat(q.get("tarih") or (dt.date.today() - dt.timedelta(days=1)).isoformat())
            return y.zaman_cizelgesi(gun)
        if a == "gelistirme":
            r = [dict(x) for x in v.sorgu("SELECT * FROM gelistirme ORDER BY son_degisim DESC")]
            for x in r:
                for k in ("test_raporu", "yedekler", "son_dosyalar"):
                    x[k] = json.loads(x[k] or "[]")
            return r
        if a == "kreatif":
            return {"dosyalar": [dict(x) for x in v.sorgu("SELECT * FROM kreatif ORDER BY son_degisim DESC LIMIT 400")],
                    "gruplar": [dict(x) for x in v.sorgu(
                        "SELECT grup, COUNT(*) adet, SUM(tur='video') video, SUM(tur='tasarim') tasarim, MAX(son_degisim) son, "
                        "GROUP_CONCAT(DISTINCT oran) oranlar, GROUP_CONCAT(DISTINCT dil) diller FROM kreatif "
                        "GROUP BY grup ORDER BY son DESC LIMIT 60")]}
        if a == "evrak":
            if yontem == "GET" and not kimlik:
                return y.evrak.liste()
            if yontem == "GET" and kimlik:
                r = y.evrak.getir(kimlik)
                r["metin"] = None
                r["sayfa_sayisi"] = len(r.pop("sayfalar"))
                return r
            if yontem == "POST" and not kimlik:
                eid, yeni = y.evrak.ekle_b64(g["ad"], g["veri"])
                r = y.evrak.getir(eid)
                return {"id": eid, "yeni": yeni, "okundu": bool(r["okundu"]), "ad": r["ad"],
                        "onceki": y.evrak.onceki_surum(eid)}
            if eylem == "ozetle":
                return y.evrak.ozetle(kimlik, y.beyin, y)
            if eylem == "ara":
                return {"sonuc": y.evrak.ara(kimlik, g.get("sorgu") or "")}
            if eylem == "sor":
                r = y.yz_cevapla(g.get("soru") or "", belge_ids=[kimlik] + list(g.get("diger") or []))
                return {"cevap": r.metin, "motor": r.motor}
            if eylem == "proje":
                y.evrak.projeye_bagla(kimlik, int(g["proje_id"]))
                return {"tamam": True}
            if eylem == "karsilastir":
                eski = g.get("eski_id") or y.evrak.onceki_surum(kimlik)
                if not eski:
                    return {"ozet": "Karşılaştırılacak önceki sürüm bulamadım; ikinci dosyayı da Evrak Masası'na bırak.",
                            "satirlar": []}
                return y.evrak.karsilastir(kimlik, int(eski))
            if eylem == "denetle":
                return y.denetle_evrak(kimlik)
            if eylem == "kutuphane":
                r = y.evrak.getir(kimlik)
                kid = y.kutuphane.ekle(r["yol"], guven=int(g.get("guven") or 3), notlar="Evrak Masası'ndan")
                return {"kutuphane_id": kid}
            if eylem == "kilitle":
                r = y.evrak.getir(kimlik)
                y.kilitler.kilitle(r["yol"], notlar="Evrak Masası'ndan onaylı sürüm")
                return {"tamam": True}
            if eylem == "kaldir":
                y.evrak.kaldir(kimlik)
                return {"tamam": True}
        if a == "denetle" and yontem == "POST":
            yol = g.get("yol")
            if not yol or not self._bilinen_yol(yol):
                raise PermissionError("Yalnızca ARYA'nın bildiği dosyalar denetlenebilir")
            return y.denetle_yol(yol)
        if a == "toplanti_hazirlik":
            return y.toplanti_hazirlik(int(q.get("gun") or 1))
        if a == "yonetici_ajandasi":
            if yontem == "POST" and eylem == "iceri_al":
                return y.ajanda_iceri_al()
            bugun = dt.date.today()
            return {"gorusmeler": [dict(x) for x in v.sorgu("SELECT * FROM ajanda WHERE tarih>=? ORDER BY tarih, saat "
                                                            "LIMIT 60", (bugun.isoformat(),))],
                    "son_alinma": v.meta("ajanda_son_alinma")}
        if a == "yasam":
            if yontem == "POST":
                if eylem == "sil" and kimlik:
                    v.guncelle("yasam", kimlik, silindi=1)
                    return {"tamam": True}
                kid = v.ekle("yasam", modul=g["modul"], tarih=g.get("tarih") or dt.date.today().isoformat(),
                             baslik=(g.get("baslik") or "")[:200], km=g.get("km"), tutar=g.get("tutar"),
                             notlar=g.get("notlar"), olusturma=simdi())
                return {"id": kid}
            return {m: [dict(x) for x in v.sorgu("SELECT * FROM yasam WHERE silindi=0 AND modul=? ORDER BY tarih DESC "
                                                 "LIMIT 100", (m,))] for m in ("arac", "bahce", "ev")}
        if a == "sistem":
            from .kesif import kesif_ozeti, sistem_bilgisi
            ozet = kesif_ozeti() or {}
            ozet.pop("klasorler", None)
            return {"sistem": sistem_bilgisi(), "kesif": ozet, "yz": y.beyin.durum(),
                    "ses": y.konusmaci.yerel_ses.durum() if hasattr(y.konusmaci, "yerel_ses") else None,
                    "kisayol": y.ayar.get("hizli_kisayol")}
        if a == "kesif" and yontem == "POST":
            def calis():
                from .kesif import calistir
                try:
                    calistir(v, y.ayar, sure_sn=240, yaz=lambda m: None)
                    ayarlari_kaydet(y.ayar)
                except Exception:
                    log.exception("Keşif başarısız")
            threading.Thread(target=calis, daemon=True, name="kesif").start()
            return {"basladi": True}
        if a == "rehber":
            from .dil import ingilizce
            yolr = KOK / "docs" / ("USER_GUIDE.md" if ingilizce() else "KULLANIM_REHBERI.md")
            return {"metin": yolr.read_text(encoding="utf-8") if yolr.exists() else "Rehber bulunamadı."}
        return None

    # ---------------- Yardımcılar ----------------
    def _yonetici_ajandasi_ozet(self):
        v = self.y.v
        alinma = v.meta("ajanda_son_alinma")
        n = v.sorgu("SELECT COUNT(*) n FROM ajanda WHERE tarih>=?", (dt.date.today().isoformat(),))[0]["n"]
        if not alinma:
            return {"bagli": False, "mesaj": "Harici Ajanda salt okunur bağlanır: Ajanda'da 'JSON dışa aktar' yap, "
                                             "sonra Toplantı Hazırlığı sayfasından 'son yedeği al'. ARYA uzak veritabanına "
                                             "bağlanmaz, hiçbir kaydı değiştirmez."}
        return {"bagli": True, "mesaj": f"Harici Ajanda yedeğinden {n} yaklaşan görüşme (son alınma: {alinma})."}

    def _bilinen_yol(self, yol):
        """ARYA'nın zaten bildiği bir dosya mı? (dizin, kütüphane, kilit, proje dosyası, ARYA'nın kendi raporları)"""
        y = self.y
        s = str(Path(yol))
        if y.dizin.dosya(s):
            return True
        for sql in ("SELECT 1 FROM kutuphane WHERE yol=? AND silindi=0", "SELECT 1 FROM kilitler WHERE yol=?",
                    "SELECT 1 FROM proje_dosyalari WHERE yol=?", "SELECT 1 FROM evrak WHERE yol=? AND silindi=0",
                    "SELECT 1 FROM kreatif WHERE yol=?", "SELECT 1 FROM gelistirme WHERE yol=?",
                    "SELECT 1 FROM proje_baglantilari WHERE yol=?"):
            if y.v.sorgu(sql, (s,)):
                return True
        try:
            return Path(s).resolve().is_relative_to((KOK / "raporlar").resolve())
        except Exception:
            return False

    def _dosya_ac(self, yol, klasorde=False):
        """Güvenli açma: yalnızca ARYA'nın bildiği yollar ve izin listesindeki belge/medya türleri açılır.
        Diğerleri (program, betik, kısayol, makrolu belge) yalnızca klasörde gösterilebilir."""
        p = Path(yol)
        if not p.exists():
            raise FileNotFoundError("Dosya yerinde değil")
        if not self._bilinen_yol(p):
            raise PermissionError("Bu dosyayı ARYA'nın dizininde, kütüphanesinde ya da projelerinde bulamadım; açmıyorum.")
        if not klasorde and (p.is_dir() or p.suffix.lower() not in ACILABILIR):
            raise PermissionError("Güvenlik için bu tür dosyaları panelden açmıyorum; klasörde gösterebilirim.")
        if os.name != "nt":
            return {"tamam": False}
        if klasorde:
            subprocess.Popen(["explorer.exe", "/select,", str(p)])
        else:
            os.startfile(str(p))
            self.y.isler.baglam["dosya"] = str(p)
            self.y._dosya_olayi(str(p))
        return {"tamam": True}

    @staticmethod
    def _log_temizle(yontem, onay):
        """Günlük dosyalarını kullanıcı onayıyla temizler. Açık günlük dosyası önce bırakılır, sonra yeniden açılır."""
        from .gizlilik import log_temizle
        from .yollar import KAYITLAR
        if yontem not in ("maskele", "sil"):
            raise ValueError("yöntem 'maskele' ya da 'sil' olmalı")
        if onay is not True:
            raise PermissionError("Günlük temizleme için onay gerekli")
        kok = logging.getLogger()
        dosya_isleyiciler = [h for h in kok.handlers if isinstance(h, logging.FileHandler)]
        for h in dosya_isleyiciler:
            h.acquire()
            h.close()
        try:
            return log_temizle(KAYITLAR, yontem, onay=True)
        finally:
            for h in dosya_isleyiciler:
                h.stream = h._open()
                h.release()

    @staticmethod
    def _sec(tur):
        """Windows'un kendi klasör/dosya seçme penceresi."""
        if os.name != "nt":
            return None
        if tur == "dosya":
            komut = ("Add-Type -AssemblyName System.Windows.Forms; $f=New-Object System.Windows.Forms.OpenFileDialog; "
                     "$f.Filter='Belgeler|*.pdf;*.docx;*.xlsx;*.xlsm;*.pptx;*.txt;*.md;*.csv|Tüm dosyalar|*.*'; "
                     "$w=New-Object System.Windows.Forms.Form -Property @{TopMost=$true}; "
                     "if($f.ShowDialog($w) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8; $f.FileName}")
        else:
            komut = ("Add-Type -AssemblyName System.Windows.Forms; $f=New-Object System.Windows.Forms.FolderBrowserDialog; "
                     "$w=New-Object System.Windows.Forms.Form -Property @{TopMost=$true}; "
                     "if($f.ShowDialog($w) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8; $f.SelectedPath}")
        c = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", komut], capture_output=True, timeout=300,
                           creationflags=PENCERESIZ)
        yol = c.stdout.decode("utf-8-sig", "ignore").strip()
        return yol or None
