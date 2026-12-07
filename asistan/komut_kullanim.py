"""ARYA 6.2 — komut kullanım sayacı ve kişiye göre kısayol önerileri.

Kayıt: durum.json → "komut_kullanim": {grup: {"n": sayı, "son": iso}} + "komut_kullanim_ilk". YALNIZ iş adı ve sayı
tutulur; kullanıcının cümlesi tutulmaz. Sohbet geçmişi temizlense de sayaç kalır. İlk kullanımda geçmiş sayılar ARYA'nın
yerel günlüğündeki "Niyet: …" satırlarından (yalnız iş adları) bir kez alınır."""
import datetime as dt
import os
import re
import threading

from .yollar import KAYITLAR, durum_oku, durum_yaz

_kilit = threading.Lock()

# niyet → grup (kullanıcının gözünde aynı iş)
GRUP = {"hatirlatma_saatli": "hatirlatma", "zamanlayici_kur": "hatirlatma", "zamanlayici_saatli": "hatirlatma",
        "hatirlatma": "hatirlatma", "zamanlayici_iptal": "hatirlatma", "zamanlayici_kalan": "hatirlatma",
        "gun_hesapla": "tarih", "gun_say": "tarih", "tarih": "tarih", "muzik": "muzik", "medya": "muzik", "ses": "muzik",
        "youtube_ac": "muzik", "muzik_hafiza": "muzik", "hafiza_kaydet": "not", "son_not": "not", "hafiza_sor": "not",
        "dikte": "not", "ac": "ac", "son_kullanilan": "ac", "dosya_ara": "dosya_ara", "program_kapat": "kapat"}
SAYILMAZ = {"bilinmiyor", "yz_sor", "sohbet", "tesekkur", "veda", "komut_onerileri", "diyalog", "yardim", "uyu", "cikis",
            "panel", "mikrofon", "cevap_modu"}

AD = {"hatirlatma": "hatırlatma ve alarm", "tarih": "tarih ve gün hesabı", "saat": "saat", "hava": "hava durumu",
      "ac": "program, dosya ve klasör açma", "ozel_gunler": "özel günler", "ceviri": "çeviri", "muzik": "müzik",
      "dosya_ara": "dosya arama", "kapat": "program kapatma", "denetle": "belge denetimi", "not": "not alma",
      "haber": "haberler", "brifing": "günün özeti", "hesap": "hesaplama", "kronometre": "kronometre", "doviz": "döviz",
      "haftalik": "haftalık değerlendirme", "proje_dedektif": "proje radarı", "pano": "pano", "gorev_ekle": "görev ekleme"}

# grup → bu işi daha hızlı/iyi yapmanın kısayolu (örnek cümleler ARYA'nın komut motorunda sınanmıştır)
KISAYOL = {
    "hatirlatma": "Hatırlatmayı kısa söyleyebilirsin: “10 dakika sonra çayı hatırlat”. Saati yanlış kurduysam “Yok, 11 olsun” "
                  "demen yeter; “yarın için hatırlatmam var mı” diye de sorabilirsin.",
    "tarih": "Tarih için “9 Mayıs 2027 hangi güne denk geliyor” ya da “yılbaşına kaç gün kaldı” diye sorabilirsin.",
    "hava": "Havada gün ve yer ekleyebilirsin: “yarın İstanbul'da hava nasıl”.",
    "ac": "Açarken yeri de söyleyebilirsin: “masaüstündeki proje klasörünü aç”; “en son kullandığım dosya hangisi” de olur.",
    "muzik": "Müzikte “Tarkan'ın Şımarık şarkısını aç”, “sonraki şarkı”, “sesi yüzde 50 yap”; beğendiğin şarkı çalarken "
             "“bunu favorilere ekle”, sonra “favori şarkılarımı çal”.",
    "dosya_ara": "Dosya ararken adın bir parçası yeter: “ürün föyünü bul”.",
    "not": "“Not al: …” ile not alırım, “aldığın son notu söyle” ile okurum.",
    "ozel_gunler": "İleriye de bakabilirsin: “2027 Şubat ayının özel günleri neler”.",
    "saat": "Süre tutmam için “5 dakikalık zamanlayıcı kur” diyebilirsin.",
    "kapat": "Programı adıyla kapatabilirsin: “Chrome'u kapat”.",
    "ceviri": "Çeviride “merhaba İngilizcede nasıl denir” gibi kısa sor.",
    "haber": "Sabah tek seferde “bugün neler var” dersen günün özetini veririm.",
}
# henüz kullanılmamışsa önerilecek işler (sırayla)
KESFET = [("brifing", "“Bugün neler var” ile günün özetini tek seferde söylerim."),
          ("hatirlatma", "“Yarın saat 10'da kargoyu hatırlat” gibi saatli hatırlatma kurabilirim."),
          ("gorev_ekle", "“Teklif dosyasını hazırlama görevini görevlere ekle, teslim yarın” dersen görev listene eklerim."),
          ("ozel_gunler", "“Bu ayın özel günleri neler” diye sorabilirsin."),
          ("muzik", "“Tarkan'ın Şımarık şarkısını aç” gibi şarkıyı adıyla açarım."),
          ("not", "“Not al: …” ile not alırım.")]


def grup(niyet):
    return GRUP.get(niyet, niyet)


def say(niyet):
    """Bir iş yapıldı: grubun sayacını artır (metin yok)."""
    if not niyet or niyet in SAYILMAZ or os.environ.get("ARYA_DENEME"):
        return  # deneme/kabul süreçleri (kopya veritabanı) gerçek kullanımı saymaz
    g = grup(niyet)
    with _kilit:
        d = durum_oku()
        k = dict(d.get("komut_kullanim") or {})
        x = dict(k.get(g) or {})
        x["n"] = int(x.get("n") or 0) + 1
        x["son"] = dt.datetime.now().isoformat(timespec="seconds")
        k[g] = x
        ek = {"komut_kullanim": k}
        if not d.get("komut_kullanim_ilk"):
            ek["komut_kullanim_ilk"] = x["son"][:10]
        durum_yaz(**ek)


def gunlukten_ice_aktar():
    """Bir kez: yerel günlükteki 'Niyet: X' ve 'Niyet: diyalog (hatirlatma_kaydedildi)' satırlarından geçmiş sayılar."""
    with _kilit:
        d = durum_oku()
        if d.get("komut_kullanim_ice_aktarildi"):
            return 0
        k = dict(d.get("komut_kullanim") or {})
        ilk, toplam = None, 0
        for yol in sorted(KAYITLAR.glob("arya.log*"), reverse=True):
            try:
                satirlar = yol.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for i, st in enumerate(satirlar):
                m = re.match(r"(\d{4}-\d{2}-\d{2}) [\d:,]+ INFO arya\.yonetici: Niyet: (\w+)(?: \((\w+))?", st)
                if not m:
                    continue
                # yalnız gerçek sesli komutlar: hemen önünde "Komut alındı" olmalı (deneme süreçleri ve canlı sınamalar
                # aynı günlüğe yazar ama "Komut alındı" yazmaz)
                if not any("INFO arya: Komut alındı" in x for x in satirlar[max(0, i - 4):i]):
                    continue
                niyet = m.group(2)
                if niyet == "diyalog":
                    niyet = "hatirlatma" if (m.group(3) or "").startswith("hatirlatma_kaydedildi") else None
                if not niyet or niyet in SAYILMAZ:
                    continue
                g = grup(niyet)
                x = dict(k.get(g) or {})
                x["n"] = int(x.get("n") or 0) + 1
                x["son"] = max(str(x.get("son") or ""), m.group(1))
                k[g] = x
                ilk = min(ilk or m.group(1), m.group(1))
                toplam += 1
        durum_yaz(komut_kullanim=k, komut_kullanim_ice_aktarildi=True,
                  komut_kullanim_ilk=min(filter(None, [d.get("komut_kullanim_ilk"), ilk])) if (ilk or d.get("komut_kullanim_ilk")) else None)
        return toplam


def sirali():
    """[(grup, sayı)] çoktan aza."""
    k = durum_oku().get("komut_kullanim") or {}
    return sorted(((g, int(x.get("n") or 0)) for g, x in k.items() if int(x.get("n") or 0) > 0), key=lambda t: -t[1])


def _tarih_tr(iso):
    from .turkce import AYLAR
    try:
        t = dt.date.fromisoformat(iso[:10])
        return f"{t.day} {AYLAR[t.month - 1]}"
    except Exception:
        return None


def istatistik_metni():
    s = sirali()
    if not s:
        return "Henüz sayabileceğim bir komut kullanımın yok."
    ilk = _tarih_tr(durum_oku().get("komut_kullanim_ilk") or "")
    parca = [f"{AD.get(g, g.replace('_', ' '))} ({n})" for g, n in s[:5]]
    return (f"{ilk} tarihinden bu yana sesli komutlarda " if ilk else "") + "en sık kullandıkların: " + ", ".join(parca) + "."


def oneriler(sabah_sik=()):
    """Kişiye göre 2–3 kısayol önerisi: en çok kullandığı işlerin kısa yolu + henüz denemediği yararlı bir iş."""
    s = sirali()
    kullanilan = {g for g, _ in s}
    secilen = []
    for g, n in s:
        if g in KISAYOL and len(secilen) < 2:
            secilen.append(KISAYOL[g])
    for g, cumle in KESFET:
        if g not in kullanilan:
            secilen.append("Henüz denemediğin: " + cumle)
            break
    if sabah_sik:
        secilen.append("Sabahları sık açtıkların (" + ", ".join(sabah_sik) + ") için “Mesaiye başla” rutini kurabiliriz; "
                       "kendiliğinden kurmam, sen onaylarsın.")
    for g in ("hatirlatma", "muzik", "tarih"):  # veri azsa genel ama işe yarar kısayollarla tamamla
        if len(secilen) >= 3:
            break
        if KISAYOL[g] not in secilen:
            secilen.insert(len(secilen) - (1 if any(x.startswith("Henüz") for x in secilen) else 0), KISAYOL[g])
    bas = "Kullanımına göre önerilerim: " if s else "Birkaç kısayol: "
    return bas + " ".join(secilen[:3])
