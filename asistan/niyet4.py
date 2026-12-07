"""ARYA 4 komutları. niyet.coz() bunu ARYA 3 kurallarından ÖNCE dener.

Düzeltilen yanlış yönlendirmeler (gerçek cümlelerle bulundu):
- "Şu anda neye odaklanmalıyım?" 60 dakikalık odak modunu açıyordu → odak önerisi
- "Örnek ürün için yeni bir tanıtım filmi fikri geliştir" son kaydedilen fikri geliştirmeye çalışıyordu → yaratıcı YZ
- "Bu teknik föyü yayın açısından denetle", "Bunu kesinleştirdik", "Şu dosyayı incele", "Ürün TDS çalışma masamı aç",
  "Ajanda projesinde en son ne yapmıştık", "Claude'a … prompt hazırla", "… filmindeki eksik sahneler" anlaşılmıyordu.
"""
import re


def coz4(kelimeler, T, TS, S, metin, N, zaman_bul=None):
    from .niyet import olumsuz_mu, soru_mu
    soru = soru_mu(T, metin)
    olumsuz = olumsuz_mu(T)

    # ---- Odak önerisi (odak MODU değil) ----
    if re.search(r"\b(simdi|su an|su anda|bugun|once)\b.*\b(neye|neyle|ne ile|hangi ise|hangi isle)\b.*\b(odaklan|ugras|basla|calis)", S) \
            or re.search(r"\bneye odaklanmaliyim\b|\bneyle baslamaliyim\b|\bonce ne yapmaliyim\b|\bsimdi ne yapmaliyim\b", S):
        return N("odak_onerisi")

    # ---- Onaylı İş Koruma: sürümü kesinleştir ----
    if re.search(r"\b(bu|su|son) (surum|versiyon|dosya|tasarim|calisma|hal)\w* (kesinlesti|onaylandi|tamamlandi|final)\b", S) \
            or re.search(r"\b(bu|su) (surumu|versiyonu|dosyayi|tasarimi) (kesinlestir|onayla|kilitle|koru)", S):
        return N("kilitle", sorgu=metin)

    # ---- Karar Defteri ----
    m = re.search(r"\b(kesinlestirdik|kesinlestirdim|karar verdik|karar verdim|kararlastirdik|karara baglandi|"
                  r"karar defterine (ekle|yaz|kaydet)|bunu karar olarak kaydet)\b", S)
    if m and not olumsuz:
        icerik = re.split(r"[:–—-]", metin, maxsplit=1)
        icerik = icerik[1].strip() if len(icerik) > 1 else ""
        return N("karar_kaydet", icerik=icerik)

    # ---- Proje Dedektifi ----
    if re.search(r"\bproje\w* (ne|neler) eksik\b|\bprojede (ne|neler) eksik\b|\beksik (ne|neler) var\b.*proje|"
                 r"\bproje\w* eksikleri\b|\bprojede eksik", S):
        return N("proje_dedektif", sorgu=metin)

    # ---- Açık dosyayı incele (ön plandaki pencere) ----
    if re.search(r"\b(su|bu|acik|actigim|ekrandaki|ondeki)\s+(dosya|belge|excel|tablo|sunum|word|pdf|powerpoint)\w*\b.*"
                 r"\b(incele|ozetle|oku|kontrol et|analiz et|hangi|eksik|ne var|neler var|baslik|sutun)", S) or \
            re.search(r"\b(bu|su) (excel|tablo)\w* (hangi )?sutun", S) or \
            S in {"su dosyayi incele", "bu dosyayi incele", "acik dosyayi incele", "ekrandaki dosyayi incele"}:
        return N("acik_dosya", soru=metin)

    # ---- Tek komutla çalışma masası ----
    m = re.search(r"^(.+?)\s+calisma masa\w*\s*(ac|getir|goster|hazirla)?", S)
    if m and not olumsuz:
        return N("calisma_masasi", sorgu=re.sub(r"['’]?(n[ıiuü]n|[ıiuü]n)$", "", m.group(1)))

    # ---- Geliştirme Defteri: son çalışma, son sürüm, Claude/Codex talimatı ----
    if re.search(r"\b(claude|codex|chatgpt|gpt)\w*\b.*\b(prompt|talimat|istem)\w*\b.*\b(hazirla|yaz|olustur)|"
                 r"\b(prompt|talimat)\w* (hazirla|yaz)\b.*\b(claude|codex|hata)", S):
        return N("gelistirme_prompt", soru=metin)
    m = re.search(r"^(.+?)\s+(program|uygulama|yazilim)\w*\s+son (surum|versiyon)\w*\s*(bul|nerede|goster|ne)?", S)
    if m:
        return N("gelistirme_bul", sorgu=m.group(1))
    if re.search(r"\ben son ne (yaptik|yapmistik|yapmistim|yaptim)\b|\bson ne (yapmistik|yaptik)\b", S) and \
            not re.search(r"\bdun|gecen (hafta|cuma|pazartesi)\b", S):
        return N("gelistirme", sorgu=metin)

    # ---- Kreatif Stüdyo: film sahneleri ve Gemini video istemi ----
    m = re.search(r"^(.+?)\s+film\w*\s+(eksik|onaylanan|onayli|kalan|uretilecek|tamamlanan)\s+sahne", S)
    if m:
        kapsam = "eksik" if m.group(2) in ("eksik", "kalan", "uretilecek") else "onayli"
        return N("film_sahne", sorgu=m.group(1), kapsam=kapsam)
    if re.search(r"\bgemini\b.*\b(prompt|istem)|\bvideo (promptu|istemi)\b.*\b(hazirla|yaz)", S):
        return N("gemini_prompt", soru=metin)

    # ---- Teknik Yayın Denetçisi ("yayın açısından denetle") ----
    if re.search(r"\b(foy|tds|katalog|belge|dosya|brosur)\w*\b.*\b(yayin acisindan|yayina uygun mu|denetle)", S):
        return N("denetle", sorgu=metin)

    # ---- Fikir Ortağı ----
    if re.search(r"\b(bu|son|o|su) fikr\w* (degerlendir|analiz et|avantaj|risk|artilari)", S) or \
            re.search(r"\bfikr\w* (avantajlari|riskleri|eksikleri)", S):
        return N("fikir_ortagi")
    # "X için yeni bir tanıtım filmi fikri geliştir": kayıtlı fikir değil, yeni yaratıcı istek
    if re.search(r"\bfikr?i? (gelistir|uret|bul)\b", S) and not re.search(r"\b(bu|son|o|su) fikr", S):
        return N("yz_sor", soru=metin, soru_turu="yaratici")

    # ---- Haftalık değerlendirme ----
    if re.search(r"\bhaftalik (degerlendirme|ozet|rapor|yonetici ozeti)\b|\bhaftayi (degerlendir|ozetle)\b", S):
        return N("haftalik")

    # ---- Akıllı komut önerileri ----
    # 6.2 (30.11 gerçek ses): Whisper "kısa yol" diye ayırıyor; "birkaç kısayol", "kullanabileceğim komutlar" da öneri ister.
    S2 = re.sub(r"\bkisa yol", "kisayol", S)
    if re.search(r"\b(en (sik|cok)|siklikla) (kullandigim|kullandiklarim|verdigim|soyledigim|kullanilan)\w* (komut|kisayol|ozellik)", S2) \
            or re.search(r"\b(komut|kisayol)\w* (istatistig|kullanim)", S2):
        return N("komut_onerileri", tur_="istatistik")
    if re.search(r"\b(komut|kisayol|ozellik)\w* (onerisi|onerileri|oner|onerir|onerebilir|tavsiye)", S2) or \
            re.search(r"\b(oner|tavsiye et)\w*\b", S2) and re.search(r"\b(kisayol|komut|kullanabilecegim|neler yapabil)", S2):
        return N("komut_onerileri")
    return None


# ---------------------------------------------------------------- Soru türü (bilgi / yaratıcı)
TEKNIK = r"\b(yogunluk|sicaklik|iletkenlik|lambda|yangin sinifi|olcu|kalinlik|genislik|urun kodu|standart|" \
         r"basma dayanimi|su emme|buhar|direnc|dayanim|desibel|ses yutma|euroclass|en \d+|ts en|astm)\w*"
YARATICI = r"\b(fikir|fikr|oner|dusun|tasarla|senaryo|slogan|kampanya|kapanis|acilis|prompt|gelistir|yaratici|" \
           r"alternatif|nasil duyur|baslik|metin yaz|paylasim|hikaye|konsept|sahne)\w*"


def soru_turu(soru):
    """'teknik' (yalnız doğrulanmış kaynak), 'yaratici' (serbest öneri), 'bilgi' (kayıtlara dayalı)."""
    from .turkce import sade
    s = sade(soru or "")
    if re.search(YARATICI, s):
        return "yaratici"
    if re.search(TEKNIK, s):
        return "teknik"
    return "bilgi"
