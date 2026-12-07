"""ARYA 5 — üçüncü anlama katmanı: kurallar ve diyalog katmanı niyeti çıkaramadığında.

1) Açıklama sorusu: cümle hatırlatma ailesine benziyorsa ("takvime yaz", "unutmayayım diye…") ARYA "Yeni bir
   hatırlatma mı oluşturacağız?" diye sorar. Kullanıcı ONAYLARSA cümlenin kalıbı (kişisel içerikten arındırılmış)
   öğrenilir ve bir dahaki sefere doğrudan anlaşılır.
2) Yerel model önerisi: model zaten açıksa (açılmasını beklemeyiz) küçük modelden YAPILANDIRILMIŞ bir işlem önerisi
   istenir: {"islem": ..., ...}. Öneri bilinen işlem türleri, geçerli parametreler ve tarih doğrulamasıyla denetlenir;
   ARYA kullanıcıya sorar, onaysız hiçbir şey çalıştırmaz. Modelin metni hiçbir zaman komut olarak çalıştırılmaz.
"""
import json
import logging
import re

from .anlama import hatirlatma_coz, temizle
from .zaman_ifade import cozumle, norm, sozcukler

log = logging.getLogger("arya.anlama_yz")

IZINLI = {"hatirlatma", "gorev_ekle", "not_al", "dosya_ara", "yok"}
ISTEM = (
    "Kullanıcının Türkçe cümlesinden yapılacak işi çıkar. YALNIZCA tek satır JSON yaz, açıklama yazma.\n"
    "İzinli işlemler:\n"
    '  {"islem":"hatirlatma","konu":"...","zaman":"kullanıcının söylediği zaman ifadesi aynen"}\n'
    '  {"islem":"gorev_ekle","baslik":"..."}\n'
    '  {"islem":"not_al","icerik":"..."}\n'
    '  {"islem":"dosya_ara","sorgu":"..."}\n'
    '  {"islem":"yok"}  (bunlardan biri değilse ya da emin değilsen)\n'
    "Zamanı ASLA kendin hesaplama ya da uydurma; kullanıcının sözcüklerini aynen yaz. Cümle: ")


def _benziyor(T):
    S = " ".join(T)
    if re.search(r"\b(hatirliyor|hatirladin|hatirlar misin)\b", S):
        return False  # "hatırlıyor musun" bir hafıza sorusudur
    return bool(re.search(r"\b(hatirl\w*|unut\w*|takvim\w*|ajandam\w*|aklim\w*|aklin\w*|alarm\w*)\b", S)) or \
        ("not" in T and re.search(r"(acag|eceg|alim|elim)\w*", S) is not None)


def aciklama_sorusu(y, metin):
    T = [norm(s) for s in sozcukler(temizle(metin)) if norm(s) not in (",", ".")]
    if not T or not _benziyor(T):
        return None
    d = getattr(y, "diyalog", None)
    if d is None:
        return None

    def evet():
        d.ogren(metin, "hatirlatma")
        r = hatirlatma_coz(metin, mesai_bitis=d._mesai(), kesin_aile=True)
        if r is None:
            d.bekleyen = None
            return "Tamam. Neyi hatırlatayım?"
        return d._olustur_ya_da_sor(r, getattr(y, "_kanal", "ses"))
    return y._sor_onay("Hatırlatmayla ilgili bir şey söyledin. Yeni bir hatırlatma mı oluşturacağız?", evet,
                       hayir_metin="Peki, hatırlatma kurmadım. Ne yapmamı istersin?", eylem="kabul", kategori="genel")


def _json_bul(metin):
    m = re.search(r"\{.*\}", metin or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def oneriyi_dogrula(o, metin):
    """Model önerisini denetler. Geçersizse None. Hatırlatmada zaman modelden DEĞİL kullanıcının cümlesinden çözülür."""
    if not isinstance(o, dict) or o.get("islem") not in IZINLI or o.get("islem") == "yok":
        return None
    islem = o["islem"]
    if islem == "hatirlatma":
        konu = str(o.get("konu") or "").strip()[:120]
        zs = cozumle(metin)
        if not konu or not _kullanicidan_mi(konu, metin):
            return None
        return {"islem": "hatirlatma", "konu": konu, "zaman": zs}
    alan = {"gorev_ekle": "baslik", "not_al": "icerik", "dosya_ara": "sorgu"}[islem]
    deger = str(o.get(alan) or "").strip()[:200]
    if len(deger) < 2:
        return None
    if not _kullanicidan_mi(deger, metin):
        return None
    return {"islem": islem, alan: deger}


def _kullanicidan_mi(deger, metin):
    """Önerilen metin kullanıcının cümlesinde geçen sözcüklerden oluşmalı (uydurma içerik kaydedilmesin).
    Türkçe ekler değişebildiği için sözcük köküne (ilk 4 harf) bakılır."""
    kullanici = {norm(s)[:4] for s in sozcukler(metin)}
    oneri = [norm(s)[:4] for s in sozcukler(deger) if norm(s) not in (",", ".")]
    return bool(oneri) and sum(1 for s in oneri if s in kullanici) / len(oneri) >= 0.6


def yz_onerisi(y, metin):
    beyin = getattr(y, "beyin", None)
    if not metin or len(metin.split()) < 3 or "?" in metin:
        return None
    if not (beyin and (y.ayar or {}).get("yerel_yz", True) and beyin.kurulu_mu() and beyin.calisiyor_mu()):
        return None  # model kapalıysa açılmasını beklemeyiz (konuşma ve hatırlatma bekletilmez)
    try:
        cevap, _ = beyin.sor(ISTEM + metin, azami=80, sicaklik=0.0)
    except Exception:
        return None
    o = oneriyi_dogrula(_json_bul(cevap), metin)
    if not o:
        return None
    d = getattr(y, "diyalog", None)
    from .niyet import Niyet
    islem = o["islem"]
    if islem == "hatirlatma":
        aciklama = f"“{o['konu']}” için bir hatırlatma kurmamı mı istiyorsun?"

        def evet():
            r = {"islem": "olustur", "konu": o["konu"], "zaman": o["zaman"], "uyar": False, "metin": metin}
            return d._olustur_ya_da_sor(r, getattr(y, "_kanal", "ses")) if d else "Tamam."
    else:
        tur, p = {"gorev_ekle": ("gorev_ekle", {"baslik": o.get("baslik"), "tarih": None}),
                  "not_al": ("hafiza_kaydet", {"icerik": o.get("icerik")}),
                  "dosya_ara": ("dosya_ara", {"sorgu": o.get("sorgu")})}[islem]
        aciklama = {"gorev_ekle": f"“{o.get('baslik')}” görevini eklememi mi istiyorsun?",
                    "not_al": f"“{o.get('icerik')}” notunu almamı mı istiyorsun?",
                    "dosya_ara": f"“{o.get('sorgu')}” için dosya aramamı mı istiyorsun?"}[islem]

        def evet():
            r = y.calistir(Niyet(tur, p, metin))
            return r.metin if hasattr(r, "metin") else str(r)
    log.info("Yerel model niyet önerisi: %s (onay bekleniyor)", islem)
    return y._sor_onay(f"Tam emin değilim: {aciklama}", evet, hayir_metin="Peki, bir şey yapmadım.", eylem="kabul",
                       kategori="genel")
