"""Akıllı Evrak Masası: panele sürüklenen ya da seçilen belgeyi ARYA'nın kendi klasörüne KOPYALAR,
içeriğini (destekleniyorsa) okur ve işlem seçenekleri sunar. Asıl dosyaya hiçbir zaman yazılmaz.

Desteklenen: PDF (metin katmanı olan), Word (.docx), Excel (.xlsx/.xlsm), PowerPoint (.pptx), metin/CSV/JSON/MD.
Taranmış PDF ve görseller için yerel OCR aracı yoksa "okunamadı" denir; okunmuş gibi davranılmaz."""

import base64
import datetime as dt
import hashlib
import json
import logging
import re
from pathlib import Path

from .veri import VERI_KLASORU, simdi

log = logging.getLogger("arya.evrak")
EVRAK_KLASORU = VERI_KLASORU / "evrak"
AZAMI = 40 * 1024 * 1024
GUVENLI_AD = re.compile(r"[^\w\s.\-()ğüşıöçĞÜŞİÖÇ]")


class Evrak:
    def __init__(self, veri):
        self.v = veri

    def liste(self, sinir=50):
        return self.v.sorgu("SELECT id, ad, tur, boyut, okundu, ozet, proje_id, eklenme FROM evrak WHERE silindi=0 "
                            "ORDER BY id DESC LIMIT ?", (sinir,))

    def ekle_bayt(self, ad, veri, kaynak_yol=None):
        if len(veri) > AZAMI:
            raise ValueError("Dosya 40 MB'tan büyük; Evrak Masası'na alınmadı.")
        ad = GUVENLI_AD.sub("_", Path(ad).name)[:120] or "belge"
        sha = hashlib.sha256(veri).hexdigest()
        var = self.v.sorgu("SELECT id FROM evrak WHERE sha256=? AND silindi=0", (sha,))
        if var:
            return var[0]["id"], False
        EVRAK_KLASORU.mkdir(parents=True, exist_ok=True)
        hedef = EVRAK_KLASORU / f"{dt.datetime.now():%Y%m%d-%H%M%S}_{ad}"
        hedef.write_bytes(veri)
        from .icerik import cikar
        sayfalar, okundu = [], 0
        try:
            sayfalar = cikar(hedef)
            okundu = 1 if any((m or "").strip() for _, m in sayfalar) else 0
        except Exception as e:
            log.info("Evrak okunamadı (%s)", type(e).__name__)
        metin = json.dumps(sayfalar, ensure_ascii=False) if okundu else None
        eid = self.v.ekle("evrak", ad=ad, yol=str(hedef), kaynak_yol=kaynak_yol, sha256=sha, boyut=len(veri),
                          tur=hedef.suffix.lower().lstrip("."), metin=metin, okundu=okundu, eklenme=simdi())
        self.v.olay("evrak", f"Evrak Masası'na eklendi: {ad}", kaynak="kullanici")
        return eid, True

    def ekle_b64(self, ad, b64, kaynak_yol=None):
        return self.ekle_bayt(ad, base64.b64decode(b64), kaynak_yol)

    def getir(self, eid):
        r = self.v.getir("evrak", eid)
        if not r or r.get("silindi"):
            raise KeyError("Evrak bulunamadı")
        r = dict(r)
        r["sayfalar"] = json.loads(r["metin"]) if r.get("metin") else []
        return r

    def tam_metin(self, eid, sinir=None):
        r = self.getir(eid)
        m = "\n".join(t for _, t in r["sayfalar"])
        return m[:sinir] if sinir else m

    def ara(self, eid, sorgu):
        from .turkce import sade
        r = self.getir(eid)
        kel = [k for k in sade(sorgu).split() if len(k) > 1]
        sonuc = []
        for no, m in r["sayfalar"]:
            for satir in m.splitlines():
                s = sade(satir)
                if kel and all(k in s for k in kel):
                    sonuc.append({"sayfa": no, "satir": satir.strip()[:240]})
        return sonuc[:40]

    def ozetle(self, eid, beyin=None, yonetici=None):
        """Yerel yapay zekâ varsa ona özetletir; yoksa çıkarımsal özet (ilk başlıklar ve sayısal satırlar)."""
        r = self.getir(eid)
        if not r["okundu"]:
            return {"ozet": "Bu belgenin içeriğini okuyamadım (taranmış PDF, görsel ya da desteklenmeyen tür). "
                            "Okumuş gibi davranmıyorum.", "motor": "yok"}
        metin = "\n".join(t for _, t in r["sayfalar"])
        if beyin and beyin.kurulu_mu():
            cevap, sure = beyin.sor("Bu belgeyi Türkçe olarak en fazla 6 maddede özetle. Teknik değerleri "
                                    "aynen aktar, yorum katma.", baglam=f"Belge '{r['ad']}':\n{metin[:3500]}",
                                    azami=380, sicaklik=0.2)
            if cevap:
                self.v.guncelle("evrak", eid, ozet=cevap[:2000])
                return {"ozet": cevap, "motor": f"Yerel YZ ({beyin.model_adi()}, {sure} sn)"}
        satirlar = [s.strip() for s in metin.splitlines() if 15 < len(s.strip()) < 160]
        basliklar = [s for s in satirlar if s[:1].isupper() and not s.endswith(".")][:5]
        sayisal = [s for s in satirlar if re.search(r"\d", s)][:5]
        ozet = ("Başlıklar: " + " | ".join(basliklar) if basliklar else "") + \
               ("\nSayısal satırlar: " + " | ".join(sayisal) if sayisal else "")
        ozet = ozet.strip() or "Belge okundu ama özetlenecek belirgin başlık bulamadım."
        return {"ozet": ozet, "motor": "Çıkarımsal özet (yapay zekâ kullanılmadı)"}

    def projeye_bagla(self, eid, proje_id):
        r = self.getir(eid)
        self.v.guncelle("evrak", eid, proje_id=proje_id)
        self.v.calistir("INSERT OR IGNORE INTO proje_dosyalari (proje_id, yol, kaynak, eklenme) VALUES (?,?,?,?)",
                        (proje_id, r["yol"], "evrak", simdi()))
        self.v.olay("evrak", f"Evrak projeye bağlandı: {r['ad']}", proje_id, kaynak="kullanici")

    def karsilastir(self, eid, eski_eid):
        from .kilit import metin_farki
        a, b = self.getir(eski_eid), self.getir(eid)
        if not (a["okundu"] and b["okundu"]):
            return {"ozet": "İki belgeden en az birinin içeriğini okuyamadım; karşılaştıramıyorum.", "satirlar": []}
        fark = metin_farki("\n".join(t for _, t in a["sayfalar"]), "\n".join(t for _, t in b["sayfalar"]), azami=60)
        ek = sum(1 for t, _ in fark if t == "+")
        cik = sum(1 for t, _ in fark if t == "-")
        return {"ozet": f"'{a['ad']}' ile '{b['ad']}': {ek} satır eklenmiş/değişmiş, {cik} satır çıkarılmış/değişmiş."
                if fark else "İki belgenin metin içeriği aynı.", "satirlar": fark}

    def onceki_surum(self, eid):
        """Aynı adlı (sürüm eki hariç) daha eski evrak."""
        r = self.getir(eid)
        kok = re.sub(r"[_\-\s]*(v|rev|r|sürüm|surum)?\s*\d+([._]\d+)*$", "", Path(r["ad"]).stem, flags=re.I).lower()
        for x in self.v.sorgu("SELECT id, ad FROM evrak WHERE silindi=0 AND id<? ORDER BY id DESC", (eid,)):
            k2 = re.sub(r"[_\-\s]*(v|rev|r|sürüm|surum)?\s*\d+([._]\d+)*$", "", Path(x["ad"]).stem, flags=re.I).lower()
            if k2 == kok:
                return x["id"]
        return None

    def kaldir(self, eid):
        self.v.guncelle("evrak", eid, silindi=1)  # kopya ARYA klasöründe kalır; asıl dosyaya dokunulmaz
