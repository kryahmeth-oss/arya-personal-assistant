"""Hafıza, projeler, görevler, Fikir Kasası ve konuşma bağlamı.
ARYA burada yalnızca kayıtlı bilgiyi kullanır; bulamadığını uydurmaz, tahminlerini 'tahmin' diye işaretler."""

import datetime as dt
import json
import logging
import random
import re

from .hafiza import _kok_eslesir, anahtar_kelimeler, ne_zaman_once
from .turkce import AYLAR, GUNLER, buyuk_bas, sade
from .veri import bugun, simdi

log = logging.getLogger("arya.isler")

KARAR_IFADELERI = ("kesinlesti", "kesinlestirdik", "kesinlesmistir", "onaylandi", "onayladik", "dogrudur",
                   "bu surumu koru", "karar verdik", "karar aldik", "degismeyecek", "son hali bu", "final oldu",
                   "kesin karar", "bu fiyat dogru", "bu tasarim kesin")
ONCELIK_YUKSEK = ("acil", "onemli", "kritik", "hemen", "oncelikli")
ONCELIK_DUSUK = ("onemsiz", "bir ara", "zamani gelince", "musait olunca", "acelesi yok")
DURUM_ADI = {"belirsiz": "durumu belirsiz", "aktif": "devam ediyor", "beklemede": "beklemede",
             "tamamlandi": "tamamlandı", "arsiv": "arşivde"}


def _tarih_metni(t):
    if not t:
        return ""
    try:
        d = dt.date.fromisoformat(t[:10])
    except ValueError:
        return t
    fark = (d - dt.date.today()).days
    if fark == 0:
        return "bugün"
    if fark == 1:
        return "yarın"
    if fark == -1:
        return "dün"
    if 1 < fark < 7:
        return GUNLER[d.weekday()].lower()
    if fark < 0:
        return f"{-fark} gün önce"
    return f"{d.day} {AYLAR[d.month - 1]}"


def _gorunur(metin):
    """Sesli okunacak listede gizli kısım '(gizli)' diye söylenir."""
    return (metin or "").replace("••••", "(gizli)")


def zaman_araligi(S, bugun_=None):
    """'dün', 'geçen hafta', 'bu ay', 'geçen sene'... -> (başlangıç, bitiş, ad) ya da None. S sade metindir."""
    b = bugun_ or dt.date.today()
    pazartesi = b - dt.timedelta(days=b.weekday())
    if "gecen hafta" in S or "gecen haftaki" in S:
        return pazartesi - dt.timedelta(days=7), pazartesi - dt.timedelta(days=1), "geçen hafta"
    if "bu hafta" in S:
        return pazartesi, b, "bu hafta"
    if "gecen ay" in S:
        ilk = b.replace(day=1)
        onceki_son = ilk - dt.timedelta(days=1)
        return onceki_son.replace(day=1), onceki_son, "geçen ay"
    if "bu ay" in S:
        return b.replace(day=1), b, "bu ay"
    if "gecen sene" in S or "gecen yil" in S:
        return dt.date(b.year - 1, 1, 1), dt.date(b.year - 1, 12, 31), "geçen yıl"
    if "bu sene" in S or "bu yil" in S:
        return dt.date(b.year, 1, 1), b, "bu yıl"
    if re.search(r"\bdun\b", S) or "dunku" in S:
        return b - dt.timedelta(days=1), b - dt.timedelta(days=1), "dün"
    if re.search(r"\bbugun\b", S) or "bugunku" in S:
        return b, b, "bugün"
    return None


class Isler:
    def __init__(self, veri):
        self.v = veri
        self.alan_saglayici = None  # yonetici bağlar: etkin iş/kişisel modu
        self.son_maskelendi = False
        self.baglam = {"proje_id": None, "dosya": None, "kayit": None, "gorev": None, "kaynak": None}
        self.son_islem = None  # geri alınabilir son işlem
        self.dosya_saglayici = None  # dizin modülü bağlanınca: son değişen dosyalar

    def varsayilan_alan(self):
        try:
            return (self.alan_saglayici() if self.alan_saglayici else None) or "is"
        except Exception:
            return "is"

    # ================= Proje eşleştirme =================
    def projeler(self, dahil_arsiv=True):
        kosul = "1=1" if dahil_arsiv else "durum != 'arsiv'"
        return self.v.listele("projeler", kosul, sira="COALESCE(son_calisma, '') DESC, id", sinir=500)

    def proje_eslestir(self, metin, esik=3):
        s = " " + sade(metin) + " "
        adaylar = []
        for p in self.projeler():
            try:
                kw = json.loads(p.get("anahtar_kelimeler") or "{}")
            except Exception:
                kw = {}
            if isinstance(kw, list):
                kw = {"ana": kw, "yardimci": []}
            puan, ana_var = 0, False
            ad = sade(p["ad"])
            if f" {ad} " in s:
                puan += 6
                ana_var = True
            for a in kw.get("ana", []):
                if re.search(r"(?<![a-z0-9])" + re.escape(a), s):
                    puan += 3
                    ana_var = True
            for y in kw.get("yardimci", []):
                if re.search(r"(?<![a-z0-9])" + re.escape(y), s):
                    puan += 1
            if ana_var and puan >= esik:
                adaylar.append((puan, p.get("son_calisma") or "", p))
        if not adaylar:
            return None, []
        adaylar.sort(key=lambda a: (a[0], a[1]), reverse=True)
        en_iyi = adaylar[0]
        esitler = [a[2] for a in adaylar if a[0] == en_iyi[0]]
        return en_iyi[2], esitler

    def proje_adiyla(self, metin):
        """Kullanıcı bir projeyi adıyla çağırdığında (daha sıkı eşleşme)."""
        p, esitler = self.proje_eslestir(metin, esik=3)
        return p, esitler

    # ================= Hafıza kayıtları =================
    def _canli_kosul(self):
        return "(gecici_bitis IS NULL OR gecici_bitis > ?)", (simdi(),)

    def kaydet(self, metin, kategori=None, gecici=False, kaynak="Sesli komut", oncelik=None, alan=None):
        """Bir notu doğru yere kaydeder. Dönüş: (tür, kimlik, proje).
        Finansal giriş bilgisi → HassasVeriReddedildi; şifrelenemeyen hassas değer → SifrelemeHatasi (kayıt yok)."""
        from .guvenlik import HassasVeriReddedildi, finansal_kimlik_mi
        metin = (metin or "").strip().rstrip(".")
        if finansal_kimlik_mi(metin):
            raise HassasVeriReddedildi()
        s = sade(metin)
        proje, esitler = self.proje_eslestir(metin)
        if proje and len(esitler) > 1:
            proje = None  # emin değilse projeye bağlamaz
        pid = proje["id"] if proje else None
        alan = alan or (proje or {}).get("alan") or self.varsayilan_alan()
        if kategori is None:
            if any(k in s for k in KARAR_IFADELERI):
                kategori = "karar"
            elif s.startswith("fikir") or " fikir " in f" {s} ":
                return self.fikir_kaydet(metin, kaynak=kaynak)
            else:
                kategori = "not"
        if oncelik is None:
            oncelik = 1 if kategori == "karar" else 2
        gecici_bitis = f"{bugun()} 23:59:59" if gecici else None
        from .guvenlik import maskele, sifrele
        gorunen, hassas = maskele(metin)
        gizli = sifrele(metin) if hassas else None  # başarısızsa SifrelemeHatasi: hiçbir şey yazılmaz
        kid = self.v.ekle("kayitlar", kategori=kategori, icerik=gorunen, proje_id=pid, proje_tahmin=1 if pid else 0,
                          alan=alan, kaynak=f"{kaynak} ({dt.date.today().strftime('%d.%m.%Y')})",
                          dogrulama="kullanici", oncelik=oncelik, gecici_bitis=gecici_bitis,
                          gizli=gizli)
        self.baglam["kayit"] = ("kayitlar", kid)
        if pid:
            self.baglam["proje_id"] = pid
        self.v.olay("not", f"{'Karar' if kategori == 'karar' else 'Not'}: {gorunen[:80]}", pid, kaynak="kullanici")
        self.son_islem = ("ekle", "kayitlar", kid)
        return kategori, kid, proje

    def kaydet_cevabi(self, kategori, proje, gecici=False):
        p = f" {proje['ad']} projesine bağladım." if proje else ""
        r = self.v.getir(*self.baglam["kayit"]) if self.baglam.get("kayit") else None
        if r and r.get("gizli"):
            p += " Hassas kısmı düz metin olarak değil, bu bilgisayara özel şifreleyerek sakladım."
        if gecici:
            return "Tamam, bunu sadece bugün aklımda tutacağım." + p
        if kategori == "karar":
            return "Önemli karar olarak kaydettim; bunu kendiliğimden değiştirmem." + p
        if kategori == "alisveris":
            return "Alışveriş listene ekledim."
        if kategori == "fikir":
            return "Fikir Kasası'na ekledim." + p
        return random.choice(["Tamam, aklımda.", "Not ettim.", "Kaydettim."]) + p

    def kayitlar(self, kategori=None, proje_id=None, aralik=None, metin=None, sinir=50, alan=None):
        kosul, par = self._canli_kosul()
        kosul_l, par_l = [kosul], list(par)
        if kategori:
            kosul_l.append("kategori=?")
            par_l.append(kategori)
        if proje_id:
            kosul_l.append("proje_id=?")
            par_l.append(proje_id)
        if alan:
            kosul_l.append("alan=?")
            par_l.append(alan)
        if aralik:
            kosul_l.append("substr(olusturma,1,10) BETWEEN ? AND ?")
            par_l += [aralik[0].isoformat(), aralik[1].isoformat()]
        k = " AND ".join(kosul_l)
        if metin:
            return self.v.ara("kayitlar", metin, k, par_l, sinir=sinir)
        return self.v.listele("kayitlar", k, par_l, sinir=sinir)

    def hafizada_ara(self, soru, esik=0.5, tablolar=("kayitlar", "fikirler")):
        """Soruya en uygun kaydı bulur: (puan, tablo, kayıt) ya da None."""
        q = anahtar_kelimeler(soru, soru=True)
        if not q:
            return None
        en_iyi = None
        for tablo in tablolar:
            if tablo == "kayitlar":
                satirlar = self.kayitlar(sinir=2000)
            else:
                satirlar = self.v.listele(tablo, sinir=2000)
            for r in satirlar:
                govde = " ".join(str(r.get(a) or "") for a in ("baslik", "icerik", "aciklama"))
                nk = anahtar_kelimeler(govde)
                eslesen = [t for t in q if any(_kok_eslesir(t, k) for k in nk)]
                if not eslesen or not any(len(t) >= 4 for t in eslesen):
                    continue
                puan = len(eslesen) / len(q)
                if r.get("kategori") in ("profil", "tercih", "mesleki", "teknik") and tablo == "kayitlar":
                    puan -= 0.05  # kişisel notlar öne çıksın
                if puan >= esik and (en_iyi is None or (puan, r.get("olusturma") or "") >
                                     (en_iyi[0], en_iyi[2].get("olusturma") or "")):
                    en_iyi = (puan, tablo, r)
        return en_iyi

    def hafizadan_cevap(self, soru, esik=0.5):
        b = self.hafizada_ara(soru, esik)
        if not b:
            return None
        _, tablo, r = b
        self.baglam["kayit"] = (tablo, r["id"])
        zaman = ne_zaman_once(dt.datetime.fromisoformat(r["olusturma"]).timestamp()) if r.get("olusturma") else ""
        metin = r.get("icerik") or r.get("aciklama") or r.get("baslik")
        if r.get("gizli"):
            try:
                from .guvenlik import coz
                metin = coz(r["gizli"])
            except Exception:
                log.exception("Şifreli not çözülemedi")
                metin = metin.replace("••••", "(şifreli kısmı bu bilgisayarda çözemedim)")
        if tablo == "fikirler":
            return f"{zaman} şu fikri kaydetmiştin: {metin}."
        if r.get("kategori") in ("profil", "tercih", "mesleki", "teknik"):
            return f"Kayıtlarımda şu var: {metin}"
        return f"{zaman} şunu söylemiştin: {metin}."

    def son_not(self):
        r = self.kayitlar(kategori="not", sinir=1)
        if not r:
            return "Henüz bir not yok."
        self.baglam["kayit"] = ("kayitlar", r[0]["id"])
        return f"Son notun: {_gorunur(r[0]['icerik'])}."

    def notlari_oku(self, adet=5, aralik=None, proje_id=None, kategori=None):
        r = self.kayitlar(kategori=kategori, aralik=aralik[:2] if aralik else None, proje_id=proje_id, sinir=200)
        if not kategori:
            r = [x for x in r if x["kategori"] not in ("profil", "tercih", "mesleki", "teknik", "alisveris")
                 and not (x.get("kaynak") or "").startswith("Kullanıcı talimatı")]
        if not r:
            return "Bu aralıkta kayıtlı bir not yok." if aralik else "Henüz aklımda tuttuğum bir not yok."
        parca = [_gorunur(x["icerik"]).rstrip(".") for x in r[:adet]]
        bas = f"{aralik[2].capitalize()} {len(r)} kayıt var. " if aralik else (f"{len(r)} kayıttan son {len(parca)} tanesi. " if len(r) > adet else "")
        return bas + " ".join(f"{i + 1}) {p}." for i, p in enumerate(parca))

    def kararlar(self, adet=5):
        r = self.kayitlar(kategori="karar", sinir=adet)
        if not r:
            return "Kayıtlı bir karar yok. 'Bu tasarım kesinleşti' gibi söylediklerini karar olarak saklarım."
        return "Son kararlar: " + " ".join(
            f"{i + 1}) {x['icerik']}" + (f" ({self._proje_adi(x['proje_id'])})" if x.get("proje_id") else "") + "."
            for i, x in enumerate(r))

    def silme_adayi(self, sorgu):
        """'Bunu hafızandan çıkar' -> silinecek kaydı bulur (silmez)."""
        s = sade(sorgu)
        if self.baglam.get("kayit") and (s.startswith(("bunu", "sunu", "onu")) or len(anahtar_kelimeler(sorgu, True)) <= 1):
            tablo, kid = self.baglam["kayit"]
            r = self.v.getir(tablo, kid)
            if r and not r.get("silindi"):
                return tablo, r
        b = self.hafizada_ara(sorgu, esik=0.5)
        return (b[1], b[2]) if b else None

    def sil_onayli(self, tablo, kid):
        self.v.sil(tablo, kid)
        self.son_islem = ("sil", tablo, kid)
        self.v.olay("hafiza", f"Hafızadan çıkarıldı (#{kid})", kaynak="kullanici")

    def geri_al(self):
        if not self.son_islem:
            return "Geri alınacak bir işlem yok."
        tur, tablo, kid = self.son_islem[:3]
        eski = self.son_islem[3] if len(self.son_islem) > 3 else None
        self.son_islem = None
        if tur == "sil":
            self.v.geri_al(tablo, kid)
            return "Geri aldım, kayıt yerinde."
        if tur == "ekle":
            self.v.sil(tablo, kid)
            return "Son eklediğimi geri aldım."
        if tur == "tamamla":
            self.v.guncelle("gorevler", kid, durum="acik", tamamlanma=None)
            return "Tamam, görev yeniden açık."
        if tur == "proje_durum":
            self.v.guncelle("projeler", kid, durum=eski or "belirsiz")
            return "Projenin durumunu eski haline getirdim."
        return "Geri alındı."

    # ================= Alışveriş =================
    def alisverise_ekle(self, urunler):
        from .guvenlik import koru_metin
        urunler, _ = koru_metin(urunler)
        eklenen = []
        for u in re.split(r",| ve ", urunler):
            u = u.strip(" .")
            if u:
                self.v.ekle("kayitlar", kategori="alisveris", icerik=u, alan="kisisel", kaynak="Sesli komut")
                eklenen.append(u)
        return ("Alışveriş listene ekledim: " + ", ".join(eklenen) + ".") if eklenen else "Neyi ekleyeyim?"

    def alisveris_listesi(self):
        r = self.kayitlar(kategori="alisveris", sinir=50)
        if not r:
            return "Alışveriş listen boş."
        return "Alışveriş listende: " + ", ".join(x["icerik"] for x in reversed(r)) + "."

    # ================= Fikir Kasası =================
    def fikir_kaydet(self, metin, kaynak="Sesli komut"):
        from .guvenlik import koru_metin
        metin, self.son_maskelendi = koru_metin(metin)  # hassas değer fikirde saklanmaz
        metin = re.sub(r"^(aklima bir fikir geldi|bir fikir|fikir)[:,]?\s*", "", metin.strip(), flags=re.I).strip()
        proje, esitler = self.proje_eslestir(metin)
        if proje and len(esitler) > 1:
            proje = None
        pid = proje["id"] if proje else None
        baslik = metin if len(metin) <= 80 else metin[:77].rsplit(" ", 1)[0] + "…"
        fid = self.v.ekle("fikirler", baslik=baslik, aciklama=metin, proje_id=pid, proje_tahmin=1 if pid else 0,
                          alan=(proje or {}).get("alan") or self.varsayilan_alan(),
                          kaynak=f"{kaynak} ({dt.date.today().strftime('%d.%m.%Y')})")
        self.baglam["kayit"] = ("fikirler", fid)
        self.v.olay("fikir", f"Fikir: {baslik}", pid, kaynak="kullanici")
        self.son_islem = ("ekle", "fikirler", fid)
        return "fikir", fid, proje

    def fikirler(self, metin=None, aralik=None, proje_id=None, durum=None, sinir=50):
        kosul, par = ["1=1"], []
        if aralik:
            kosul.append("substr(olusturma,1,10) BETWEEN ? AND ?")
            par += [aralik[0].isoformat(), aralik[1].isoformat()]
        if proje_id:
            kosul.append("proje_id=?")
            par.append(proje_id)
        if durum:
            kosul.append("durum=?")
            par.append(durum)
        k = " AND ".join(kosul)
        return self.v.ara("fikirler", metin, k, par, sinir=sinir) if metin else self.v.listele("fikirler", k, par, sinir=sinir)

    def fikirleri_soyle(self, metin=None, aralik=None):
        proje, _ = self.proje_eslestir(metin or "") if metin else (None, [])
        r = self.fikirler(metin=None if proje else metin, aralik=aralik[:2] if aralik else None,
                          proje_id=proje["id"] if proje else None)
        if not r and metin and not proje:
            r = self.fikirler(aralik=aralik[:2] if aralik else None)
            r = [x for x in r if any(_kok_eslesir(t, k) for t in anahtar_kelimeler(metin, True)
                                     for k in anahtar_kelimeler(x["aciklama"] or ""))]
        if not r:
            return "Bu konuda kayıtlı bir fikir bulamadım."
        bas = f"{len(r)} fikir buldum. " if len(r) > 1 else ""
        return bas + " ".join(f"{i + 1}) {x['baslik']}." for i, x in enumerate(r[:3])) + \
            (" Hepsini panelde görebilirsin." if len(r) > 3 else "")

    def fikri_goreve_donustur(self, fid):
        f = self.v.getir("fikirler", fid)
        if not f:
            return None
        gid = self.v.ekle("gorevler", baslik=f["baslik"], aciklama=f.get("aciklama"), proje_id=f.get("proje_id"),
                          alan=f.get("alan") or "is", kaynak=f"Fikir Kasası #{fid}")
        self.v.guncelle("fikirler", fid, durum="goreve_donustu")
        return gid

    # ================= Görevler =================
    def gorev_ekle(self, baslik, son_tarih=None, oncelik=None, kaynak="Sesli komut", bugun_=False):
        from .guvenlik import koru_metin
        baslik, maskelendi = koru_metin(baslik)  # hassas değer görevde saklanmaz
        s = sade(baslik)
        if oncelik is None:
            oncelik = 1 if any(k in s for k in ONCELIK_YUKSEK) else (3 if any(k in s for k in ONCELIK_DUSUK) else 2)
        proje, esitler = self.proje_eslestir(baslik)
        if proje and len(esitler) > 1:
            proje = None
        baslik = re.sub(r"\b(acil|onemli|önemli|kritik)\b[,]?\s*", "", baslik, flags=re.I).strip(" ,.") or baslik
        gid = self.v.ekle("gorevler", baslik=buyuk_bas(baslik), proje_id=proje["id"] if proje else None,
                          proje_tahmin=1 if proje else 0, oncelik=oncelik, son_tarih=son_tarih,
                          alan=(proje or {}).get("alan") or self.varsayilan_alan(), bugun=1 if bugun_ else 0,
                          kaynak=f"{kaynak} ({dt.date.today().strftime('%d.%m.%Y')})")
        self.baglam["gorev"] = gid
        if proje:
            self.baglam["proje_id"] = proje["id"]
        self.v.olay("gorev", f"Görev eklendi: {baslik}", proje["id"] if proje else None, kaynak="kullanici")
        self.son_islem = ("ekle", "gorevler", gid)
        parca = ["Görevlere ekledim"]
        if son_tarih:
            parca.append(f", teslim {_tarih_metni(son_tarih)}")
        if oncelik == 1:
            parca.append(", önemli olarak işaretledim")
        if proje:
            parca.append(f". {proje['ad']} projesine bağladım")
        if maskelendi:
            parca.append(". İçindeki şifre gibi hassas kısmı kaydetmedim")
        return "".join(parca) + "."

    def acik_gorevler(self, proje_id=None, alan=None):
        kosul, par = ["durum IN ('acik','devam')"], []
        if proje_id:
            kosul.append("proje_id=?")
            par.append(proje_id)
        if alan:
            kosul.append("alan=?")
            par.append(alan)
        return self.v.listele("gorevler", " AND ".join(kosul), par, sinir=500)

    @staticmethod
    def puan(g, bugun_=None):
        b = bugun_ or dt.date.today()
        p = 0.0
        if g.get("son_tarih"):
            try:
                fark = (dt.date.fromisoformat(g["son_tarih"][:10]) - b).days
                p += 100 if fark < 0 else 80 if fark == 0 else 50 if fark <= 2 else 20 if fark <= 7 else 5
            except ValueError:
                pass
        p += {1: 30, 2: 0, 3: -10}.get(g.get("oncelik") or 2, 0)
        if g.get("bugun"):
            p += 40
        if g.get("bekleyen"):
            p += 10
        try:
            yas = (b - dt.date.fromisoformat((g.get("olusturma") or "")[:10])).days
            p += min(10, yas * 0.5)
        except ValueError:
            pass
        if g.get("durum") == "devam":
            p += 15
        return p

    def sirali_gorevler(self, alan=None):
        gorevler = self.acik_gorevler(alan=alan)
        acik_idler = {g["id"] for g in gorevler}
        for g in gorevler:
            g["_puan"] = self.puan(g) - (50 if g.get("bagimli_gorev") in acik_idler else 0)
        return sorted(gorevler, key=lambda g: g["_puan"], reverse=True)

    def gorev_satiri(self, g):
        ek = []
        if g.get("son_tarih"):
            fark = (dt.date.fromisoformat(g["son_tarih"][:10]) - dt.date.today()).days
            ek.append("süresi geçti" if fark < 0 else f"teslim {_tarih_metni(g['son_tarih'])}")
        if g.get("proje_id"):
            ek.append(self._proje_adi(g["proje_id"]))
        return g["baslik"] + (f" ({', '.join(ek)})" if ek else "")

    def oncelikler(self, adet=3, alan=None, giris=None):
        sirali = self.sirali_gorevler(alan=alan)
        if not sirali:
            return ("Kayıtlı açık bir görevin yok. 'Görev ekle' diyerek ekleyebilirsin.")
        ilk = sirali[:adet]
        bas = giris or random.choice(["Önce şunlara odaklanmanı öneririm:", "Bugünün önceliği bence şunlar:",
                                      "Sırayla şunları öneririm:"])
        metin = bas + " " + " ".join(f"{i + 1}) {self.gorev_satiri(g)}." for i, g in enumerate(ilk))
        kalan = len(sirali) - len(ilk)
        if kalan > 0:
            metin += f" {kalan} iş daha bekliyor, onları sonraya bırakabiliriz."
        return metin

    def gorev_bul(self, sorgu, durumlar=("acik", "devam")):
        q = anahtar_kelimeler(sorgu, soru=True)
        en, en_puan = None, 0.0
        for g in self.v.listele("gorevler", f"durum IN ({','.join('?' * len(durumlar))})", durumlar, sinir=500):
            nk = anahtar_kelimeler(g["baslik"] + " " + (g.get("aciklama") or ""))
            eslesen = [t for t in q if any(_kok_eslesir(t, k) for k in nk)]
            if not eslesen:
                continue
            puan = len(eslesen) / max(1, len(q))
            if puan > en_puan:
                en, en_puan = g, puan
        return en if en_puan >= 0.5 else None

    def gorev_tamamla(self, sorgu):
        g = self.gorev_bul(sorgu)
        if not g and self.baglam.get("gorev") and sade(sorgu).startswith(("bunu", "onu", "sunu")):
            g = self.v.getir("gorevler", self.baglam["gorev"])
        if not g:
            return "Hangi görevi tamamladığını bulamadım. Görevin adından bir iki kelime söyler misin?"
        self.v.guncelle("gorevler", g["id"], durum="tamamlandi", tamamlanma=simdi())
        self.son_islem = ("tamamla", "gorevler", g["id"])
        self.v.olay("gorev", f"Görev tamamlandı: {g['baslik']}", g.get("proje_id"), kaynak="kullanici")
        return f"'{g['baslik']}' tamamlandı olarak işaretlendi. Yanlışsa 'geri al' de."

    # ================= Proje masası =================
    def _proje_adi(self, pid):
        p = self.v.getir("projeler", pid) if pid else None
        return p["ad"] if p else ""

    def proje_dosyalari(self, pid, sinir=5):
        bagli = self.v.sorgu("SELECT yol, kaynak FROM proje_dosyalari WHERE proje_id=? ORDER BY eklenme DESC", (pid,))
        son = self.v.sorgu("SELECT DISTINCT dosya AS yol FROM olaylar WHERE proje_id=? AND dosya IS NOT NULL "
                           "ORDER BY zaman DESC LIMIT ?", (pid, sinir))
        gorulen, liste = set(), []
        for r in son + bagli:
            if r["yol"] and r["yol"] not in gorulen:
                gorulen.add(r["yol"])
                liste.append(r["yol"])
        return liste[:sinir]

    def proje_ozeti(self, pid, kisa=True):
        p = self.v.getir("projeler", pid)
        if not p:
            return "Bu projeyi bulamadım."
        self.baglam["proje_id"] = pid
        gorevler = sorted(self.acik_gorevler(proje_id=pid), key=self.puan, reverse=True)
        kararlar = self.kayitlar(kategori="karar", proje_id=pid, sinir=3)
        notlar = self.kayitlar(kategori="not", proje_id=pid, sinir=3)
        fikir = self.fikirler(proje_id=pid, sinir=3)
        dosyalar = self.proje_dosyalari(pid)
        parca = [f"{p['ad']}: {DURUM_ADI.get(p.get('durum'), p.get('durum') or '')}."]
        if p.get("son_calisma"):
            parca.append(f"Son çalışma {_tarih_metni(p['son_calisma'])}.")
        if p.get("son_ozet"):
            parca.append(f"Son durum notu: {p['son_ozet']}.")
        if gorevler:
            parca.append(f"{len(gorevler)} açık iş var; sıradaki: {self.gorev_satiri(gorevler[0])}.")
        if not kisa:
            if kararlar:
                parca.append("Son kararlar: " + "; ".join(k["icerik"] for k in kararlar) + ".")
            if notlar:
                parca.append("Son notlar: " + "; ".join(n["icerik"] for n in notlar) + ".")
            if fikir:
                parca.append(f"Fikir Kasası'nda bu projeye ait {len(fikir)} fikir var.")
            if dosyalar:
                parca.append("Son dosyalar: " + ", ".join(d.replace("\\", "/").split("/")[-1] for d in dosyalar[:3]) + ".")
        if not (gorevler or kararlar or notlar or fikir or dosyalar or p.get("son_ozet")):
            parca.append("Bu proje için henüz kayıt yok. Not, görev ya da dosya ekledikçe burada biriktireceğim.")
        return " ".join(parca)

    def proje_veri(self, pid):
        """Panel için proje masası verisi."""
        p = self.v.getir("projeler", pid)
        if not p:
            return None
        return {
            "proje": p,
            "gorevler": sorted(self.acik_gorevler(proje_id=pid), key=self.puan, reverse=True),
            "tamamlanan": self.v.listele("gorevler", "proje_id=? AND durum='tamamlandi'", (pid,), sira="tamamlanma DESC", sinir=20),
            "kararlar": self.kayitlar(kategori="karar", proje_id=pid, sinir=50),
            "notlar": [k for k in self.kayitlar(proje_id=pid, sinir=100) if k["kategori"] != "karar"],
            "fikirler": self.fikirler(proje_id=pid),
            "dosyalar": self.proje_dosyalari(pid, sinir=20),
            "olaylar": self.v.sorgu("SELECT * FROM olaylar WHERE proje_id=? ORDER BY zaman DESC LIMIT 30", (pid,)),
            "ozet": self.proje_ozeti(pid, kisa=False),
        }

    def son_proje(self):
        r = self.v.sorgu("SELECT proje_id FROM olaylar WHERE proje_id IS NOT NULL ORDER BY zaman DESC LIMIT 1")
        if r:
            return self.v.getir("projeler", r[0]["proje_id"])
        r = self.v.sorgu("SELECT * FROM projeler WHERE silindi=0 AND son_calisma IS NOT NULL "
                         "ORDER BY son_calisma DESC LIMIT 1")
        return r[0] if r else None

    def nerede_kalmistik(self):
        p = self.son_proje()
        parca = []
        if p:
            parca.append(f"En son {p['ad']} üzerindeydin ({_tarih_metni(p.get('son_calisma'))}).")
            gorevler = sorted(self.acik_gorevler(proje_id=p["id"]), key=self.puan, reverse=True)
            if gorevler:
                parca.append(f"Orada sıradaki iş: {gorevler[0]['baslik']}.")
            self.baglam["proje_id"] = p["id"]
        son_olaylar = self.v.sorgu("SELECT * FROM olaylar WHERE tur IN ('not','gorev','fikir','dosya_acildi') "
                                   "ORDER BY zaman DESC LIMIT 3")
        if son_olaylar and not p:
            parca.append("Son kayıtların: " + "; ".join(o["aciklama"] for o in son_olaylar) + ".")
        if self.dosya_saglayici:
            try:
                dosyalar = self.dosya_saglayici(3)
                if dosyalar:
                    parca.append("Bilgisayarında en son değişen dosyalar: " +
                                 ", ".join(d["ad"] for d in dosyalar) + ".")
                    self.baglam["dosya"] = dosyalar[0]["yol"]
            except Exception:
                log.exception("Son dosyalar alınamadı")
        if not parca:
            return ("Henüz bir çalışma kaydım yok. Bir projeyle ilgili not, görev ya da dosya kaydettikçe "
                    "nerede kaldığını söyleyebileceğim.")
        if p:
            parca.append("İstersen proje masasını açayım.")
        return " ".join(parca)

    def proje_durum(self, pid, durum):
        p = self.v.getir("projeler", pid)
        self.v.guncelle("projeler", pid, durum=durum)
        self.son_islem = ("proje_durum", "projeler", pid, (p or {}).get("durum") or "belirsiz")
        self.v.olay("proje", f"Durum: {DURUM_ADI.get(durum, durum)}", pid, kaynak="kullanici")

    # ================= Zaman özetleri =================
    def calisilan_projeler(self, bas, bit):
        return self.v.sorgu(
            "SELECT p.id, p.ad, count(*) AS adet FROM olaylar o JOIN projeler p ON p.id=o.proje_id "
            "WHERE substr(o.zaman,1,10) BETWEEN ? AND ? GROUP BY p.id ORDER BY adet DESC",
            (bas.isoformat(), bit.isoformat()))

    def ne_ustunde_calistim(self, aralik):
        bas, bit, ad = aralik
        pr = self.calisilan_projeler(bas, bit)
        if not pr:
            return f"{ad.capitalize()} için kayıtlı bir proje etkinliği yok."
        return f"{ad.capitalize()} en çok şu projelerle ilgili kayıt var: " + \
            ", ".join(f"{x['ad']} ({x['adet']} kayıt)" for x in pr[:4]) + "."

    def ne_konustuk(self, aralik):
        bas, bit, ad = aralik
        kayit = self.kayitlar(aralik=(bas, bit), sinir=200)
        kayit = [k for k in kayit if k["kategori"] not in ("profil", "tercih", "mesleki", "teknik", "alisveris")
                 and not (k.get("kaynak") or "").startswith("Kullanıcı talimatı")]
        fikir = self.fikirler(aralik=(bas, bit))
        gorev = self.v.listele("gorevler", "substr(olusturma,1,10) BETWEEN ? AND ?", (bas.isoformat(), bit.isoformat()))
        if not (kayit or fikir or gorev):
            return f"{ad.capitalize()} için kayıtlı bir not, fikir ya da görev yok."
        parca = [f"{ad.capitalize()}: {len(kayit)} not, {len(fikir)} fikir, {len(gorev)} görev kaydı var."]
        ornek = [k["icerik"] for k in kayit[:2]] + [f["baslik"] for f in fikir[:1]]
        if ornek:
            parca.append("Örneğin: " + "; ".join(ornek) + ".")
        return " ".join(parca)
