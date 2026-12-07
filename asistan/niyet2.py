"""ARYA 2 komutları: hafıza, projeler, görevler, Fikir Kasası, raporlar, modlar, dosya kilidi,
bilgi kütüphanesi ve panel. niyet.coz() bunu temel komutlardan önce dener."""

import re

URUNLER = ()  # COMMUNITY: kişisel ARYA'daki kurum ürün adları kaldırıldı; kullanıcı ayarından gelmeli
TEKNIK = ("sicaklik", "yogunluk", "iletkenlik", "lambda", "yangin", "olcu", "olculer", "kalinlik",
          "kod", "kodu", "standart", "standardi", "teknik", "ozellik", "ozellikleri", "dayanim", "genlesme",
          "ses yutma", "basma", "cekme", "renk", "ebat", "fark", "farki", "farklari", "tanit", "anlat", "nedir",
          "nelerdir", "kac", "hangi", "uygulama", "kullanim")


NOT_DOLGU = {"ac", "oku", "goster", "getir", "soyle", "benim", "son", "tum", "butun", "hepsini", "bana", "lutfen",
             "misin", "gecen", "haftaki", "hafta", "bu", "ayki", "ay", "dunku", "dun", "bugunku", "bugun", "yil",
             "sene", "kayitli", "kaydettigim", "aldigim", "aldigin", "kaydettigin", "tuttugun", "yazdigin", "en",
             "sondaki", "musun", "mi", "misin", "bir", "arya", "araya", "onu", "benim", "icin"}


# Dosya arama için belge adları (Türkçe ekleri sade biçimde başlangıçtan eşleşir: "foyunu", "brosurdeki"…)
DOSYA_KOKLERI = ("dosya", "katalog", "sunum", "excel", "pdf", "belge", "kartela", "gorsel", "video", "sozlesme",
                 "teklif", "rapor", "fotograf", "klasor", "foy", "tds", "brosur", "dokuman", "slayt", "afis",
                 "logo", "tablo", "fatura", "sertifika", "cizim", "word", "png", "jpg", "jpeg", "mp4", "zip")

def _sonrasi(metin, kalip):
    """Orijinal metinde kalıptan sonraki kısmı döndürür (Türkçe harf duyarsız)."""
    m = re.search(kalip, metin or "", flags=re.I)
    return metin[m.end():].strip(" :,.-") if m else ""


def _oncesi(metin, kalip):
    m = re.search(kalip, metin or "", flags=re.I)
    return metin[:m.start()].strip(" :,.-") if m else ""


def _temiz_baslangic(metin):
    return re.sub(r"^\s*(hey\s+)?(arya|aria|ariya)[\s,.:!]*", "", metin or "", flags=re.I).strip()


def coz2(kelimeler, T, TS, S, metin, N, zaman_bul=None):
    metin = _temiz_baslangic(metin)
    s = f" {S} "
    klasor_var = any(t.startswith("klasor") for t in T)

    def var(*kumeler):
        return any(t in k for k in kumeler for t in TS)

    def icinde(*ifadeler):
        return any(f" {i} " in s for i in ifadeler)

    # "unutma / not al / aklında tut" eski not komutuna kalsın (geçici hatırlama hariç)
    gecici_kalip = (r"(sadece bug[üu]n (hat[ıi]rla|akl[ıi]nda tut)|bug[üu]nl[üu]k (hat[ıi]rla|akl[ıi]nda tut)|"
                    r"bug[üu]n i[çc]in akl[ıi]nda tut)")
    if not re.search(gecici_kalip, metin, re.I) and (
            "unutma" in TS or icinde("not al", "not et", "aklinda tut", "bunu hatirla", "sunu hatirla",
                                     "hafizana al", "hafizana kaydet")):
        return None

    from .niyet import olumsuz_mu, soru_mu
    soru = soru_mu(T, metin)
    olumsuz = olumsuz_mu(T)

    # ---- Hatırlatmayı göster / düzelt (silmeden) ----
    hat_k = any(t.startswith("hatirlatma") for t in T)
    onceki_k = bool(TS & {"son", "sonuncu", "onceki", "sonki"}) or "biraz once" in S or "az once" in S
    if hat_k and onceki_k:
        if any(t.startswith(("duzelt", "degistir", "guncelle")) for t in T) or \
                any(t.startswith(("saatini", "saati", "tarihini", "gununu", "konusunu", "mesajini")) for t in T) or \
                var({"yap", "olsun", "al", "cek", "tasi", "ertele"}):
            return N("hatirlatma_duzelt", sorgu=metin)
        if var({"goster", "oku", "soyle", "ne", "neydi", "nedir", "hangisi", "neymis"}) or soru:
            return N("hatirlatma_goster")
    # "Yarın değil, pazartesi günü olsun" — az önceki hatırlatmanın düzeltmesi
    if "degil" in TS and zaman_bul and zaman_bul(S) and (var({"olsun", "olacak", "olmali", "olmasi"}) or
                                                         S.index("degil") < len(S) - 6) and not hat_k:
        return N("hatirlatma_duzelt", sorgu=metin, duzeltme=True)

    # ---- Toplantı modu ----
    if not soru and not olumsuz and icinde("toplanti moduna gec", "toplanti moduna", "toplantiya giriyorum",
                                            "toplantiya giriyoruz", "toplantiyi baslat", "toplanti baslat"):
        return N("toplanti", eylem="basla")
    if not soru and not olumsuz and icinde("toplantiyi bitir", "toplanti bitti", "toplantidan ciktim",
                                            "toplanti modunu kapat", "toplantiyi kapat"):
        return N("toplanti", eylem="bitir")

    # ---- "Gelecek hafta bunu hatırlat" ----
    if any(t.startswith("hatirlat") for t in T) and icinde("gelecek hafta", "haftaya", "onumuzdeki hafta") \
            and not any(t.startswith(g) for t in T for g in ("pazartesi", "sali", "carsamba", "persembe", "cuma",
                                                             "cumartesi", "pazar")):
        import datetime as _dt
        bugun = _dt.date.today()
        fark = 7 - bugun.weekday()
        sa = 9
        if zaman_bul:
            z = zaman_bul(S)
            if z and not z[3]:
                sa = z[0]
        return N("hatirlatma_saatli", saat=sa, dakika=0, nitelik="sabah" if sa < 12 else None,
                 tarih={"gun": fark}, mesaj=None)

    # ---- Kısa yanıtlar ----
    if S in {"geri al", "geri al lutfen", "son islemi geri al", "yanlis oldu geri al", "islemi geri al"}:
        return N("geri_al")
    if any(k in S for k in ("demedim", "seninle konusmuyorum", "seni cagirmadim", "sana demedim")):
        return N("uyu")

    # ---- Panel ----
    if any(t.startswith("tanila") for t in T) and any(t.startswith(("baslat", "durdur", "bitir", "kapat")) for t in T):
        # ARYA 5.1: kullanıcı kendisi başlatır (15 dk, maskeli, yalnız bellekte)
        return N("tanilama", eylem="baslat" if any(t.startswith("baslat") for t in T) else "durdur")
    if any(t.startswith("tanila") for t in T) and (var({"ac", "goster", "getir", "acsana", "ekrani", "ekranini", "sayfasi",
                                                         "sayfasini"}) or len(T) <= 3):
        return N("panel", sayfa="tanilama")  # ARYA 5: Komut Tanılama sayfası (başlatmak panelde, kullanıcının düğmesiyle)
    if (var({"panel", "paneli", "panelini", "panelimi", "panelim"}) and var({"ac", "goster", "getir", "acsana", "acar", "acabilir",
                                                                 "acin", "acarmisin", "gosterir", "getirir"})) \
            or S in {"panel", "panel ac"}:
        return N("panel", sayfa="ana")
    if "fikir kasasi" in S and var({"ac", "goster", "getir"}):
        return N("panel", sayfa="fikirler")
    if any(t.startswith("hafiza") for t in T) and var({"goster", "ac", "ekranini", "ekrani"}):
        return N("panel", sayfa="hafiza")

    # ---- Konuşma modu ----
    if S in {"kisa konus", "kisa cevap ver", "kisa kes", "daha kisa konus", "kisa anlat"}:
        return N("konusma_modu", mod="kisa")
    if S in {"ayrintili anlat", "detayli anlat", "ayrintili konus", "detayli konus", "uzun anlat", "ayrintili soyle"}:
        return N("konusma_modu", mod="ayrintili")
    if S in {"normal konus", "normal anlat"}:
        return N("konusma_modu", mod="normal")

    # ---- Modlar ----
    if icinde("is moduna gec", "is modu", "is moduna") and not icinde("baslat"):
        return N("mod_alan", alan="is")
    if icinde("kisisel moda gec", "kisisel mod", "kisisel moda"):
        return N("mod_alan", alan="kisisel")
    if icinde("cevrimdisi moda gec", "yerel moda gec", "internetsiz moda gec", "cevrimdisi mod", "yerel mod"):
        return N("mod_ag", mod="yerel")
    if icinde("hibrit moda gec", "cevrimici moda gec", "hibrit mod", "internetli moda gec"):
        return N("mod_ag", mod="hibrit")
    if icinde("sessiz moda gec", "sessiz mod") and not var({"cik", "kapat", "bitir"}):
        return N("bildirim_esigi", esik="kritik", sure="gun")
    if icinde("sessiz moddan cik", "normal moda gec", "sessiz modu kapat"):
        return N("bildirim_esigi", esik="bilgi", sure="kalici")
    if ("onemli" in S or "kritik" in S) and any(t.startswith("uyar") for t in T):
        return N("bildirim_esigi", esik="kritik" if "sadece kritik" in S or "yalnizca kritik" in S else "onemli",
                 sure="gun")
    if (icinde("odak moduna gec", "calisma moduna gec", "odak modu", "calisma modu") or
            any(t.startswith("odaklan") for t in T)) and not var({"bitir", "bitti", "kapat", "cik"}):
        dk = 60
        m = re.search(r"(\d+)\s*(dakika|saat)", re.sub(r"\bbir saat\b", "1 saat", re.sub(r"\byarim saat\b", "30 dakika", S)))
        if m:
            dk = int(m.group(1)) * (60 if m.group(2) == "saat" else 1)
        elif "bir saat" in S:
            dk = 60
        return N("odak", dakika=dk)
    if (any(t.startswith("odak") for t in T) or icinde("calisma modunu")) and var({"bitir", "bitti", "kapat", "cik"}):
        return N("odak_bitir")

    # ---- Gün sonu / haftalık / yarın ----
    if icinde("bugunluk bu kadar", "gunu kapat", "gun sonu raporu", "gunu bitir", "gun sonu", "bugunluk yeter"):
        return N("gun_sonu")
    if (icinde("bu haftayi ozetle", "haftayi ozetle", "haftalik ozet", "haftalik rapor", "bu haftanin ozeti")):
        return N("haftalik")
    if "yarin" in TS and (var({"programim", "programimiz", "yapacagiz", "yapacagim", "neler", "planim", "plan"})
                          and not any(t.startswith(("hatirlat", "hava", "yagmur", "sicak", "derece")) for t in T)):
        return N("yarin_plani")
    if (var({"ayrintili", "detayli", "tam"}) and var({"brifing", "brifingi", "ozet", "ozeti"})):
        return N("brifing", ayrintili=True)

    # ---- Öncelikler / görevler ----
    if icinde("kafam cok dolu", "kafam dolu", "cok isim var", "isler birikti", "bunaldim"):
        return N("oncelik", giris="O zaman işleri biraz toparlayalım. Önce şu üçüne odaklan:")
    if icinde("once ne yapmaliyim", "hangi isleri once", "hangi isi once", "onemli islerimi", "yapilacak islerimi",
              "yapilacaklarim neler", "gorevlerim neler", "islerim neler", "yapilacaklari sirala", "islerimi sirala",
              "oncelikli islerim", "bugun ne yapmaliyim", "gorevlerimi soyle", "gorevlerimi oku", "yapilacaklarimi oku",
              "bekleyen islerim", "gorevlerimi goster", "gorevleri goster", "gorevlerimi listele",
              "gorevleri listele", "acik gorevler", "acik gorevlerim", "yapilacaklarimi goster"):
        return N("oncelik")
    # ARYA 5: "Yarın görevlerime katalog düzeltmesini ekle" — görev sözcüğü ile 'ekle' arasında içerik olabilir
    gk = re.search(r"\b(g[öo]revler(?:ime|imize|e)|yap[ıi]lacaklar(?:ıma|ima|a| listeme| listesine)|i[şs] listeme)\b", metin,
                   flags=re.I)
    ek_fiil = re.search(r"\b(ekle|ekler misin|ekleyiver|ekleyelim|koy|kaydet)\b", metin, flags=re.I)
    if gk and ek_fiil and gk.end() < ek_fiil.start() and metin[gk.end():ek_fiil.start()].strip(" ,"):
        icerik = (metin[:gk.start()] + " " + metin[gk.end():ek_fiil.start()]).strip(" ,.")
        icerik = re.sub(r"\s+", " ", icerik)
        return N("gorev_ekle", baslik=icerik, tarih=(zaman_bul(S) if zaman_bul else None))
    for kalip in (r"g[öo]rev(lerime)? ekle", r"yap[ıi]lacaklar(a| listeme| listesine) ekle", r"i[şs] listeme ekle",
                  r"g[öo]revlere ekle"):
        if re.search(kalip, metin, flags=re.I):
            icerik = _sonrasi(metin, kalip) or _oncesi(metin, kalip)
            icerik = re.sub(r"['’](y?[ıiuü]|n[ıiuü])$", "", icerik)
            return N("gorev_ekle", baslik=icerik, tarih=(zaman_bul(S) if zaman_bul else None))
    # Görev tamamlama yalnızca açık, birinci tekil/çoğul bildirimle ya da açık komutla ("Maç bitti" görev değildir)
    gorev_bitti = var({"bitirdim", "tamamladim", "hallettim", "bitirdik", "tamamladik", "hallettik"}) or \
        icinde("tamamlandi olarak isaretle", "tamamlandi isaretle") or \
        (var({"bitti", "tamamlandi"}) and any(t.startswith(("gorev", "isi", "isim")) for t in T))
    if gorev_bitti and not soru and not olumsuz and not any(t.startswith("proje") for t in T) \
            and not var({"mesai", "toplanti", "yemek", "mola"}):
        sorgu = re.sub(r"\b(bitirdim|bitirdik|tamamladım|tamamladim|tamamladık|tamamladik|hallettim|hallettik|bitti|"
                       r"tamamlandı olarak işaretle|görevi|gorevi|görev|gorev)\b", "", metin, flags=re.I).strip(" .,")
        return N("gorev_tamamla", sorgu=sorgu or metin)

    # Görev silme (onaylı; çöp kutusuna gider, geri alınabilir)
    if var({"sil", "kaldir", "cikar", "silsene"}) and any(t.startswith("gorev") for t in T) and not soru \
            and not olumsuz:
        sorgu = re.sub(r"\b(görevlerimden|gorevlerimden|görevlerden|gorevlerden|görevini|gorevini|görevi|gorevi|"
                       r"görev|gorev|silsene|sil|kaldır|kaldir|çıkar|cikar)\b", " ", metin, flags=re.I)
        return N("gorev_sil", sorgu=re.sub(r"\s+", " ", sorgu).strip(" .,"))

    # ---- Fikir Kasası ----
    if re.search(r"(akl[ıi]ma bir fikir geldi|bir fikir kaydet|fikir kaydet|fikrimi kaydet|fikir ekle)", metin, re.I) \
            or S.startswith("fikir "):
        icerik = _sonrasi(metin, r"(akl[ıi]ma bir fikir geldi|bir fikir kaydet|fikir kaydet|fikrimi kaydet|fikir ekle|^fikir)")
        return N("fikir_kaydet", icerik=icerik)
    if any(t.startswith("fikir") for t in T) and var({"goster", "oku", "soyle", "neler", "listele", "getir"}):
        konu = re.sub(r"\b(ile ilgili|hakkında|söylediğim|soyledigim|fikirleri|fikirlerimi|fikirlerim|göster|"
                      r"oku|söyle|neler|listele|getir|geçen hafta|bu hafta|geçen ay|bu ay|dün|bugün)\b", " ",
                      metin, flags=re.I)
        konu = re.sub(r"\s+", " ", konu).strip(" .,")
        return N("fikir_listele", konu=konu or None)

    # ---- Hafıza ----
    if re.search(r"(sadece bug[üu]n (hat[ıi]rla|akl[ıi]nda tut)|bug[üu]nl[üu]k (hat[ıi]rla|akl[ıi]nda tut)|"
                 r"bug[üu]n i[çc]in akl[ıi]nda tut)", metin, re.I):
        kalip = r"(sadece bug[üu]n (hat[ıi]rla|akl[ıi]nda tut)|bug[üu]nl[üu]k (hat[ıi]rla|akl[ıi]nda tut)|bug[üu]n i[çc]in akl[ıi]nda tut)"
        icerik = _sonrasi(metin, kalip) or _oncesi(metin, kalip)
        return N("hafiza_kaydet", icerik=icerik, gecici=True)
    if (icinde("hafizandan cikar", "hafizandan sil", "hafizadan cikar", "hafizadan sil") or T[-1:] == ["unut"]
            or S in {"bunu unut", "onu unut", "sunu unut"}) and not soru:
        return N("hafiza_sil", sorgu=metin)
    if icinde("son notumu oku", "son notum", "son notu oku", "son not neydi", "son notumu soyle"):
        return N("son_not")
    if (any(t.startswith("karar") for t in T) and var({"goster", "oku", "soyle", "neler", "listele", "son"})):
        return N("kararlar")
    if any(t.startswith("alisveris") or t.startswith("alinacak") for t in T):
        if var({"ekle", "ekler", "ekle", "yaz", "koy"}):
            icerik = _sonrasi(metin, r"(al[ıi][şs]veri[şs]\w*|al[ıi]nacak\w*)( listeme| listesine| listem)?")
            icerik = re.sub(r"\b(ekle|ekler misin|yaz|koy)\b.*$", "", icerik, flags=re.I).strip(" ,.")
            if not icerik:
                icerik = re.sub(r"\b(al[ıi][şs]veri[şs]\w*|al[ıi]nacak\w*|listeme|listesine|ekle|yaz|koy)\b", "",
                                metin, flags=re.I).strip(" ,.")
            return N("alisveris_ekle", icerik=icerik)
        return N("alisveris_listesi")
    if var({"yedekle", "yedekler"}) and any(t.startswith("hafiza") or t.startswith("veri") for t in T) \
            or S in {"yedek al", "hafizayi yedekle", "verileri yedekle"}:
        return N("yedekle")

    # ---- Projeler ----
    if icinde("nerede kalmistik", "nerede kaldik", "nerde kalmistik", "kaldigimiz yer", "son projeme don",
              "son projeye don", "en son calistigim", "kaldigim yerden", "dun yaptigimiz isi", "dun nerede kaldik",
              "biraz onceki konuya don", "onceki konuya don"):
        return N("nerede_kaldik")
    if icinde("bu projede ne eksik", "bu projede neler kaldi", "projede ne eksik", "projede ne kaldi",
              "bu projede ne var", "bu projenin durumu"):
        return N("proje_eksik")
    if klasor_var:
        pass
    elif any(t.startswith("proje") for t in T) and (icinde("tamamlandi olarak isaretle", "tamamlandi")
                                                   or var({"arsivle", "arsive", "arsivlensin"})) \
            and not soru and not olumsuz:
        return N("proje_kapat", sorgu=metin)
    elif (any(t.startswith("projeler") for t in T) or False  # COMMUNITY: kişisel kurum filtresi kaldırıldı
) and \
            var({"goster", "listele", "neler", "oku", "soyle", "ac"}):
        return N("proje_listesi", sorgu=metin)
    elif any(t.startswith("proje") for t in T) and (var({"don", "ac", "goster", "getir", "acsana", "masasi",
                                                         "masasini", "gec"}) or "projesine don" in S):
        return N("proje_ac", sorgu=metin)

    # ---- Proje / konu notları: "bahçe notlarımı aç", "arabayla ilgili son bakım notumu aç" ----
    if any(t.startswith(("notlar", "notum", "notu")) for t in T) and var({"ac", "oku", "goster", "getir", "soyle"}) \
            and not S.startswith(("son notum", "son notu")):
        konu = [t for t in T if not t.startswith(("notlar", "notum", "notu")) and t not in NOT_DOLGU]
        if not konu:  # "notlarımı oku", "geçen haftaki notlarımı göster": genel liste
            if any(t in {"notu", "notunu", "notumu"} for t in T):  # ARYA 5.2: "aldığın notu söyle" → son not
                return N("son_not")
            return N("hafiza_listele")
        return N("not_ara", sorgu=metin, son="son" in TS)

    # ---- Bağlam ----
    if S in {"onu ac", "o dosyayi ac", "son dosyayi ac", "son dosyayi getir", "en son dosyayi ac", "bunu ac",
             "dosyayi ac", "son dosyamı ac"} or icinde("son dosyayi ac", "son dosyayi getir"):
        return N("baglam_dosya_ac")

    # ---- Dosya kilidi ve karşılaştırma ----
    if (any(t.startswith("kilitle") for t in T) or icinde("surumu kilitle", "onayli surum", "koruma altina al")) \
            and not olumsuz and not soru:
        return N("kilitle", sorgu=metin)
    # Sürüm farkı: yalnızca dosya/sürüm/belge söz konusuysa ("Bu sabah ne değişti?" sürüm sorusu değildir)
    if any(t.startswith(("degismis", "degisti", "degisiklik")) for t in T) and \
            any(t.startswith(("dosya", "surum", "versiyon", "kilit", "belge", "excel", "katalog", "sunum", "tablo"))
                for t in T):
        return N("kilit_fark", sorgu=metin)
    if icinde("iki surumu karsilastir", "surumleri karsilastir", "dosyalari karsilastir", "karsilastir"):
        return N("panel", sayfa="karsilastir")
    if icinde("ekran goruntusu al", "ekran goruntusu", "ekrani kaydet", "ekran resmi al"):
        return N("ekran_goruntusu")

    # ---- Dosya arama (aç değil, bul/göster) ----
    belge_adi = any(t.startswith(DOSYA_KOKLERI) for t in T) or "dosyalarimi" in S
    if var({"bul", "bulur", "bulsana", "ara", "arat"}) and not var({"internette", "googleda", "google"}) and belge_adi:
        return N("dosya_ara", sorgu=metin)
    if var({"nerede", "nerde", "neredeydi", "nereye"}) and belge_adi and \
            not var({"kalmistik", "kaldik", "kalmistim", "kaldim"}):
        return N("dosya_ara", sorgu=metin)  # "Ürün föyü nerede?" bir dosya sorusudur, ansiklopedi değil

    # ---- Teknik bilgi (yalnızca kütüphaneden) ----
    if icinde("hangi dosyadan aldin", "hangi katalogdan aldin", "kaynagi ne", "kaynak ne", "nereden buldun",
              "hangi belgeden"):
        return N("son_kaynak")
    if any(u in S for u in URUNLER) and (any(t.startswith(k) for k in TEKNIK for t in T)
                                         or metin.strip().endswith("?")) and not var({"ac", "acsana", "aciver"}):
        return N("teknik_soru", soru=metin)
    if icinde("urun kodunu ara", "urun kodu", "stok kodu"):
        return N("teknik_soru", soru=metin)

    # ---- Zaman aralıklı hafıza soruları ----
    if (icinde("ne konusmustuk", "ne konustuk", "neler konustuk", "ne kaydetmistik", "neler kaydettik")):
        return N("ne_konustuk")
    if icinde("ne uzerinde calismistim", "ne uzerinde calistim", "neler yaptim", "ne yapmistim", "neler yapmistik"):
        return N("ne_calistim")
    return None
