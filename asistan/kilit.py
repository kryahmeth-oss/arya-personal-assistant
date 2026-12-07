"""Onaylanmış sürüm kilidi: kilitlenen dosyanın kopyası, SHA-256 özeti ve (varsa) metni/hücreleri saklanır.
Dosya sonradan değişirse ARYA haber verir ve neyin değiştiğini gösterir.
ARYA hiçbir zaman dosyayı kendiliğinden eski haline döndürmez, silmez ya da taşımaz."""

import datetime as dt
import difflib
import hashlib
import json
import logging
import os
import shutil
from pathlib import Path

from . import icerik
from .veri import VERI_KLASORU, simdi

log = logging.getLogger("arya.kilit")
KOPYA_KLASORU = VERI_KLASORU / "kilitli_surumler"
AZAMI_KOPYA = 300_000_000


def sha256(yol):
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


def _metin(yol):
    try:
        return "\n".join(m for _, m in icerik.cikar(yol))
    except Exception:
        return None


def _hucreler(yol):
    if Path(yol).suffix.lower() not in (".xlsx", ".xlsm"):
        return None
    try:
        return icerik.xlsx_hucreler(yol)
    except Exception:
        return None


def metin_farki(eski, yeni, azami=40):
    """Satır bazında fark: [(tür, satır)] tür: '+' eklendi, '-' çıkarıldı."""
    eski_s = [s.strip() for s in (eski or "").splitlines() if s.strip()]
    yeni_s = [s.strip() for s in (yeni or "").splitlines() if s.strip()]
    sonuc = []
    for satir in difflib.unified_diff(eski_s, yeni_s, lineterm="", n=0):
        if satir.startswith(("+++", "---", "@@")):
            continue
        if satir[:1] in "+-":
            sonuc.append((satir[0], satir[1:]))
        if len(sonuc) >= azami:
            break
    return sonuc


def hucre_farki(eski, yeni, azami=60):
    eski, yeni = eski or {}, yeni or {}
    degisen = []
    for k in sorted(set(eski) | set(yeni), key=lambda x: (x.split("!")[0], len(x), x)):
        a, b = eski.get(k), yeni.get(k)
        if a != b:
            degisen.append({"hucre": k, "eski": a, "yeni": b})
        if len(degisen) >= azami:
            break
    return degisen


def karsilastir(eski_yol, yeni_yol, eski_metin=None, eski_hucre=None):
    """İki dosyayı karşılaştırır. Dönüş: {'ayni': bool, 'ozet': str, 'satirlar': [...], 'hucreler': [...]}"""
    ayni = os.path.getsize(eski_yol) == os.path.getsize(yeni_yol) and sha256(eski_yol) == sha256(yeni_yol) \
        if eski_yol and Path(eski_yol).exists() else False
    if ayni:
        return {"ayni": True, "ozet": "İki dosya birebir aynı.", "satirlar": [], "hucreler": []}
    hucreler = []
    eh = eski_hucre if eski_hucre is not None else (_hucreler(eski_yol) if eski_yol else None)
    yh = _hucreler(yeni_yol)
    if eh is not None and yh is not None:
        hucreler = hucre_farki(eh, yh)
    em = eski_metin if eski_metin is not None else (_metin(eski_yol) if eski_yol else None)
    ym = _metin(yeni_yol)
    satirlar = metin_farki(em, ym) if (em is not None and ym is not None and not hucreler) else []
    if hucreler:
        ozet = f"{len(hucreler)} hücre farklı."
    elif satirlar:
        ek = sum(1 for t, _ in satirlar if t == "+")
        cik = sum(1 for t, _ in satirlar if t == "-")
        ozet = f"{ek} satır eklenmiş ya da değişmiş, {cik} satır çıkarılmış ya da değişmiş."
    elif em is not None and ym is not None and em == ym:
        ozet = "Metin içeriği aynı; değişiklik biçim, görsel ya da yerleşimde olabilir."
    else:
        ozet = "Dosyanın içeriği değişmiş; bu dosya türünün içini okuyamadığım için ayrıntıyı gösteremiyorum."
    return {"ayni": False, "ozet": ozet, "satirlar": satirlar, "hucreler": hucreler}


class Kilitler:
    def __init__(self, veri):
        self.v = veri

    def liste(self, aktif=True):
        return self.v.listele("kilitler", "aktif=?" if aktif else "1=1", (1,) if aktif else (), sinir=500)

    def bul(self, yol):
        r = self.v.sorgu("SELECT * FROM kilitler WHERE yol=? AND aktif=1 ORDER BY id DESC LIMIT 1", (str(yol),))
        return r[0] if r else None

    def kilitle(self, yol, proje_id=None, notlar=None):
        yol = str(Path(yol))
        if not Path(yol).is_file():
            raise FileNotFoundError(yol)
        st = os.stat(yol)
        ozet = sha256(yol)
        onceki = self.bul(yol)
        if onceki and onceki["sha256"] == ozet:
            return onceki, False
        kopya = None
        if st.st_size <= AZAMI_KOPYA:
            KOPYA_KLASORU.mkdir(parents=True, exist_ok=True)
            damga = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            kopya = KOPYA_KLASORU / f"{damga}_{Path(yol).name}"
            shutil.copy2(yol, kopya)
        metin = _metin(yol)
        hucre = _hucreler(yol)
        if onceki:  # yeni onaylı sürüm: eski kilit pasif olur ama kaydı ve kopyası durur
            self.v.calistir("UPDATE kilitler SET aktif=0 WHERE id=?", (onceki["id"],))
        kid = self.v.ekle("kilitler", yol=yol, ad=Path(yol).name, sha256=ozet, boyut=st.st_size, mtime=st.st_mtime,
                          metin=(metin or "")[:2_000_000] if metin is not None else None,
                          hucreler=json.dumps(hucre, ensure_ascii=False) if hucre is not None else None,
                          proje_id=proje_id or (onceki or {}).get("proje_id"), notlar=notlar,
                          onay_tarihi=simdi(), kopya_yolu=str(kopya) if kopya else None,
                          son_kontrol=simdi(), son_durum="ayni", son_bildirilen_sha=ozet, aktif=1)
        self.v.olay("kilit", f"Onaylı sürüm kilitlendi: {Path(yol).name}", proje_id, dosya=yol, kaynak="kullanici")
        return self.v.getir("kilitler", kid), True

    def kontrol(self, k):
        """Kilitli dosyanın şimdiki hâlini onaylı sürümle karşılaştırır."""
        yol = k["yol"]
        if not Path(yol).exists():
            return {"durum": "yok", "ozet": "Kilitli dosya yerinde bulunamadı. Taşınmış ya da silinmiş olabilir."}
        st = os.stat(yol)
        if st.st_size == k["boyut"] and st.st_mtime == k["mtime"]:
            return {"durum": "ayni", "ozet": "Onaylı sürümden bu yana değişmemiş."}
        ozet = sha256(yol)
        if ozet == k["sha256"]:
            return {"durum": "ayni", "ozet": "Onaylı sürümden bu yana değişmemiş (yalnızca tarihi güncellenmiş)."}
        eski_hucre = json.loads(k["hucreler"]) if k.get("hucreler") else None
        fark = karsilastir(k.get("kopya_yolu") if k.get("kopya_yolu") and Path(k["kopya_yolu"]).exists() else None,
                           yol, eski_metin=k.get("metin"), eski_hucre=eski_hucre)
        fark.update(durum="degisti", sha=ozet,
                    degisme_zamani=dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"))
        return fark

    def izle(self):
        """Değişen kilitli dosyalar için bir kez bildirim metni üretir."""
        bildirimler = []
        for k in self.liste():
            try:
                f = self.kontrol(k)
            except Exception:
                log.exception("Kilit kontrolü başarısız (kilit #%s)", k["id"])
                continue
            yeni_sha = f.get("sha") or ("yok" if f["durum"] == "yok" else k["sha256"])
            self.v.calistir("UPDATE kilitler SET son_kontrol=?, son_durum=? WHERE id=?", (simdi(), f["durum"], k["id"]))
            if f["durum"] != "ayni" and yeni_sha != k.get("son_bildirilen_sha"):
                self.v.calistir("UPDATE kilitler SET son_bildirilen_sha=? WHERE id=?", (yeni_sha, k["id"]))
                if f["durum"] == "yok":
                    bildirimler.append(f"Kilitlediğin {k['ad']} dosyası yerinde görünmüyor. Taşınmış olabilir.")
                else:
                    bildirimler.append(f"Kilitlediğin {k['ad']} dosyası onaylı sürümden sonra değişmiş. "
                                       f"{f['ozet']} Ayrıntı için 'bu dosyada ne değişmiş' diyebilirsin; "
                                       "dosyaya ben dokunmadım ve geri almam.")
                self.v.olay("kilit", f"Kilitli dosya değişti: {k['ad']}", k.get("proje_id"), dosya=k["yol"])
        return bildirimler

    def kaldir(self, kid):
        self.v.calistir("UPDATE kilitler SET aktif=0 WHERE id=?", (kid,))

    def sesli_fark(self, k):
        f = self.kontrol(k)
        if f["durum"] != "degisti":
            return f"{k['ad']}: {f['ozet']}"
        parca = [f"{k['ad']} onaylı sürümden sonra değişmiş ({f['degisme_zamani']}). {f['ozet']}"]
        if f.get("hucreler"):
            orn = f["hucreler"][:3]
            parca.append("Örneğin " + "; ".join(
                f"{h['hucre'].split('!')[-1]} hücresi {h['eski'] or 'boş'} iken {h['yeni'] or 'boş'} olmuş" for h in orn) + ".")
        elif f.get("satirlar"):
            ek = [s for t, s in f["satirlar"] if t == "+"][:2]
            if ek:
                parca.append("Yeni metinden örnek: " + "; ".join(s[:90] for s in ek) + ".")
        parca.append("Tam karşılaştırma panelde. Dosyaya dokunmadım.")
        return " ".join(parca)
