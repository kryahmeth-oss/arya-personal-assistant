"""ARYA 6 niyetleri: Görev Yönetmeni, Ekran Arkadaşım, Yayın Kontrol Kulesi, Proje Beyni.
Kurallar DAR tutulur: müzik ("devam et", "durdur"), yapılacaklar listesi ("görevlerim neler"), pencere ("ekranı küçült")
ve mevcut ARYA 3–5 komutları kapılmaz. Bu katman yalnız ARYA 6'nın yeni işlerini tanır."""
import re

EYLEM_FIIL = r"(hazirla|hazirlayalim|hazirlar mi|olustur|cikar|incele|belirle|basla|baslayalim|baslat|yap|kontrol et|denetle|topla)"


def _gorev_talimati_mi(S, T):
    from .gorev_yonetmeni import sablon_sec
    if len(T) < 4 or not re.search(EYLEM_FIIL, S):
        return None
    s = sablon_sec(S)
    if s in (None, "claude_prompt", "belge_kontrol"):
        return None  # Claude talimatı ve tek dosya denetimi mevcut komutlarla yapılır
    if s == "proje_raporu" and not re.search(r"\b(rapor\w*|ilerleme)\b.*\b(hazirla|olustur|cikar)|\bkapsamli\b|\bayrintili\b|"
                                             r"\bincele ve\b", S):
        return None  # "X ne durumda" gibi kısa sorular Proje Beyni'ne gider
    if s == "toplanti_kararlari" and not re.search(r"\b(belge|word|dosya|tutanak)\w*\b", S):
        return None
    return s


# 6.2 (B20): "bu hafta / iki gün / şu an için rapor" dosya başvurusu değildir
_ZAMAN_SOZ = r"(?!\s+(hafta|ay|yil|sene|gun|sabah|aksam|gece|an|donem|ceyrek|saat|dakika|sefer|kez)\w*\b)"
_DOSYA_REF = (r"\b(bu|su|acik|ekrandaki|bunlar\w*|iki|bu iki|su iki)\b" + _ZAMAN_SOZ +
              r".{0,30}\b(excel|tablo|dosya|belge|sunum|pdf|word|veri|liste|not|tutanak|surum|csv|calisma kitab)\w*|"
              r"\b(bu|su)\s+(iki\s+)?rapor\w*|\.(xlsx|xlsm|csv|docx|pdf|pptx)\b")
_CIKTI = (r"\b(rapor|tablo|grafik|word|excel|pdf|liste|metin|ozet|belge|sunum metni|anlatim|karsilastirma)\w*\b.{0,40}"
          r"\b(olustur|hazirla|yap|cikar|donustur|aktar|ciz|yaz|uret)\w*|\b(excele|worde|pdfe|tabloya|listeye|metnine|metne) "
          r"(aktar|donustur|cevir|yaz|dok)\w*|\bgrafik\w* (olustur|ciz|hazirla|cikar|yap)\w*")


def ajan_mi(S):
    """Serbest belge/veri işi mi? (dosyaya başvuran + belge/tablo/grafik üretmesi istenen, çok adımlı istek)
    Dar komutlar (bu belgeyi özetle, tablodaki eksikleri kontrol et, kararları çıkar, iki sürümü karşılaştır) mevcut yollarında kalır."""
    if not re.search(_DOSYA_REF, S) or not re.search(_CIKTI, S):
        return False
    if re.search(r"\b(anlatim|konusma|konusmaci|sunum) notlar\w* (hazirla|cikar|yaz|olustur)$", S.strip()):
        return False
    return True


def coz6(kelimeler, T, TS, S, metin, N):
    bas = lambda *on: any(t.startswith(on) for t in T)  # noqa: E731

    # ---- Yapay zekâ durumu (yerel / ücretsiz bulut) ----
    if re.search(r"\b(yapay zeka|bulut|yz)\w* (durumu|ne durumda|kotasi|kota)\b|\bbulut (yapay zeka|model)\w* (acik mi|kullaniyor mu)|"
                 r"\bhangi (yapay zeka )?model\w* kullaniyorsun\b", S):
        return N("yz_durumu")

    # ---- Görev Yönetmeni: kart durumu / durdur / devam ----
    kart = re.search(r"\bgorev (kart|yonetmen)\w*|\barka ?planda\w* (is|gorev|rapor)\w*|\bhazirladigin (rapor|is|dosya)\w*|"
                     r"\b(rapor|kontrol dosyasi|takvim|hazirlik dosyasi)\w* hazir mi\b", S)
    if re.search(r"\b(gorevi|isi|raporu|hazirligi|kontrolu|arka plandaki isi) (durdur|beklet|duraklat)\w*", S) or \
            (kart and bas("durdur", "beklet", "duraklat")):
        return N("gorev_kart", eylem="durdur")
    if re.search(r"\b(gorev|is|rapor|hazirlig|kontrol)\w* (devam et|surdur|kaldigin yerden)\w*|\bkaldigin yerden devam\w*", S) or \
            (kart and re.search(r"\bdevam\b|\bsurdur", S)):
        return N("gorev_kart", eylem="devam")
    if re.search(r"\b(gorevi|isi|raporu) iptal\b", S) and kart:
        return N("gorev_kart", eylem="iptal")
    if kart or re.search(r"\b(rapor|is|gorev)\w* ne durumda\b.*\b(hazirla|arka)|\bhangi isler (suruyor|calisiyor)\b", S):
        return N("gorev_kart", eylem="durum")

    # ---- ARYA 6.1: görsel içeriğini yapay zekâyla yorumlama (isteğe bağlı; her görsel için açık izin) ----
    if re.search(r"\b(bu|su|acik|ekrandaki)\s+(gorsel|resim|fotograf|foto|ekran goruntusu|afis|tasarim|gorunt)\w*\b.*"
                 r"\b(ne var|neler var|ne goruyorsun|anlat|yorumla|acikla|tarif et|betimle|icerig|neyi gosteriyor|ne yaziyor)\w*", S) and \
            not re.search(r"\b(dpi|ppi|cozunurluk|olcu|baski|bleed|tasma|piksel)\w*", S):
        return N("gorsel_yorum", sorgu=metin)

    # ---- ARYA 6.1: serbest görev (yapay zekâ planlı ajan) ----
    if ajan_mi(S):
        return N("ajan_baslat", talimat=metin)

    # ---- Ekran Arkadaşım (yalnız istendiğinde; sürekli izleme yok) ----
    if re.search(r"\b(su |bu )?ekran(a|im|imdaki)? (bir )?(bak|goz at)\w*|\bekranda ne (var|acik)\b|\bekranimda ne var\b|"
                 r"\bacik (belge|dosya)\w* (neler|ne|goster|listele|bak)\w*|\bacik (belge|dosya)lara bak", S):
        return N("ekran_arkadasi", eylem="bak")
    if re.search(r"\b(su|bu|acik|ekrandaki)\s+(tablo|excel|liste)\w*\b.*\b(eksik|hata|kontrol|tutarsiz|sorun|bos)\w*", S) and \
            not re.search(r"\bsutun", S):  # sütun soruları ARYA 4 'açık dosyayı incele'de kalır
        return N("ekran_arkadasi", eylem="excel")
    if re.search(r"\bsunum\w*\b.*\b(veri|rakam|sayi)\w*\b.*\b(tutarli|tutarsiz|uyumlu|celis)\w*|"
                 r"\bsunum\w*\b.*\b(tutarli mi|tutarsizlik)", S):
        return N("ekran_arkadasi", eylem="sunum_tutarlilik")
    if re.search(r"\b(anlatim|konusma|konusmaci|sunum) notlar\w* (hazirla|cikar|yaz|olustur)", S):
        return N("ekran_arkadasi", eylem="sunum_notlari")
    if re.search(r"\b(bu|su|acik|ekrandaki) (belge|dosya|rapor|pdf|word|metin|dokuman|sunum)\w* (bana )?(ozetle|ozetini cikar)", S):
        return N("ekran_arkadasi", eylem="ozet")
    if re.search(r"\b(bu|su|acik|ekrandaki)? ?(belge|dosya|toplanti notu|tutanak|metin)\w*\b.*\bkararlar\w* (cikar|listele|bul|ayikla)|"
                 r"\bkararlari (ve gorevleri )?(cikar|listele|ayikla)\b|\bkimin ne yapacag\w*", S):
        return N("ekran_arkadasi", eylem="kararlar")
    if re.search(r"\b(iki|eski|onceki) surum\w*\b.*\bkarsilastir|\bsurumleri karsilastir|\bonceki (hal|surum)\w* (ile )?karsilastir|"
                 r"\b(bu|su) (belge|dosya)\w* (eski|onceki) surum\w* (ile )?karsilastir", S):
        return N("ekran_arkadasi", eylem="karsilastir")

    # ---- Yayın Kontrol Kulesi ----
    if re.search(r"\bkontrol kulesi\b|\b(baski|panel|gorsel|afis|banner)\w*\b.*\b(olcu|cozunurluk|ppi|dpi|tasma|bleed)\w*\b.*"
                 r"\b(kontrol|denetle|bak|uygun)\w*|\b(cozunurlug|baski olcu|olculer|ppi)\w* (kontrol et|denetle)|"
                 r"\bbaskiya (uygun mu|hazir mi)\b|\bteslim(den)? once\w* kontrol\w*", S):
        return N("kule", sorgu=metin)
    m = re.search(r"\b(bu|su) (gorsel|resim|fotograf|video|afis|panel|pdf)\w* (yayina|baskiya|sosyal medyaya|instagrama|linkedine) "
                  r"(uygun mu|hazir mi)", S)
    if m:
        return N("kule", sorgu=metin)

    # ---- Görev Yönetmeni: kapsamlı iş başlat ----
    s = _gorev_talimati_mi(S, T)
    if s:
        return N("gorev_baslat", sablon=s, talimat=metin)
    return None
