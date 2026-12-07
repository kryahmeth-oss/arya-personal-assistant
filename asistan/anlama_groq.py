"""ARYA 6.2 — Groq anlama katmanı.

Kullanıcı 30.11.2026'da izin verdi: söylenen/yazılan cümleler, kişi adları, telefon, e-posta, tutar, dosya yolu ve özel adlar
gizlenerek Groq'a gönderilir; Groq cümleyi ANLAR, ARYA'nın kesin bildiği kalıp komutlara çevirir. İşi yine ARYA'nın kendi
(test edilmiş) komut motoru yapar; Groq hiçbir şeyi doğrudan çalıştırmaz, metni işletim sisteminde komut olarak kullanılmaz.

Neden: 23–30 Kasım yazışma geçmişinde sesli komutların %38'i "bilinmiyor" düştü; kalıp dışı her cümle (konuşma tanıma
hataları, iki işi birden isteme, doğal söyleyiş) ya yanlış işe ya da "anlayamadım"a gidiyordu.

Akış: cümle → (onay bekleyen kısa cevap ya da kesin kısa komut ise doğrudan kurallar) → maskele → Groq (≤ 7 sn) →
  komut   : kalıp komut(lar) sırayla ARYA'nın komut motorunda çalıştırılır
  takip   : ARYA'nın son sorusuna cevap → özgün cümle kurallara (diyalog katmanı) gider
  sohbet  : kısa, doğal cevap (genel bilgi dahil; canlı veri asla uydurulmaz)
  ortam   : ARYA'ya söylenmemiş konuşma / bozuk tanıma → sessiz kalınır (yalnız sesli kanal)
  belirsiz: tek kısa soru sorulur
Groq yoksa, kotası dolduysa, internet yoksa ya da cevap geçersizse: eski kural katmanı aynen çalışır."""

import datetime as dt
import json
import logging
import re
import threading
import time

log = logging.getLogger("arya.anlama_groq")

ZAMAN_ASIMI = 6.0          # bütün anlama için üst sınır (sn); aşılırsa kurallarla devam edilir
ISTEK_ZAMAN_ASIMI = 5.0    # tek bir motor isteği için
YEDEGI_BASLAT_SN = 2.0     # birincil motor bu süre içinde cevap vermezse yedek motor da paralel başlatılır
# Anlama motorları (sırayla). 30.11.2026 ölçümü: qwen3.8-27b 43/45 (iki ayrı çalıştırma), gpt-oss-120b 39/45, gpt-oss-20b
# 28–37/45 (gün adı uydurdu → kullanılmıyor). 01.12 ölçümü sonrası yedekler bu listede güncellenir; ayar "anlama_motorlari"
# ile değiştirilebilir. Hepsi ücretsiz; ücretli uç nokta yok.
# 01.12 gerçek ölçüm (260 cümle, ARYA'nın karar ve komut koduna oynatılarak): qwen3.8-27b en doğru (ortak 105 cümlede %89),
# gpt-oss-120b (çelişki denetiminden sonra gerçek cümlelerde %88), gpt-oss-20b (%80). Gemini 3.5 Flash-Lite (%78) kullanıcı
# onayıyla (01.12 11.26) DÖRDÜNCÜ yedek: yalnız üç Groq modeli de kullanılamadığında/yanıt vermediğinde istek alır; ücretsiz
# katman (faturasız proje onayı, günlük ARYA sınırı 100, 402'de sağlayıcı kapanır); kota dolunca kurallar. NVIDIA ve yerel
# model sırada yok (boş cevap/zaman aşımı; yerel ortanca 7,7 sn ve kurallardan kötü).
ANLAMA_MOTORLARI = [("groq", "qwen/qwen3.8-27b"), ("groq", "openai/gpt-oss-120b"), ("groq", "openai/gpt-oss-20b"),
                    ("gemini", "models/gemini-3.5-flash-lite")]
ANLAMA_MODELI = ANLAMA_MOTORLARI[0][1]
YEDEK_MODELLER = tuple(m for _, m in ANLAMA_MOTORLARI[1:])
TURLER = {"komut", "takip", "sohbet", "ortam", "belirsiz"}
MODEL_TURLERI = {"islem", "soru", "duzeltme", "cevap", "sohbet", "belirsiz"}

KALIPLAR = """saat kaç | bugün günlerden ne | 9 Mayıs 2027 hangi güne denk geliyor | yılbaşına kaç gün kaldı
yarın saat 11'de kargo geleceğini hatırlat | 10 dakika sonra çayı hatırlat | 1 dakika sonra şunu hatırlat: <cümle aynen>
yarın sabah 7.45'e alarm kur | 5 dakikalık zamanlayıcı kur | yarın için hatırlatmam var mı | son hatırlatmayı sil
Tarkan'ın Şımarık şarkısını aç | müzik aç | en çok dinlediğim şarkıyı aç | favori şarkılarımı çal
en çok dinlediğim şarkı hangisi | son dinlediğim şarkı hangisi | müziği durdur | videoyu durdur | sonraki şarkı | sesi kıs
Word'ü aç | Not Defteri'ni aç | Chrome'u kapat | tarayıcıyı kapat | masaüstündeki proje klasörünü aç | ürün föyünü bul
en son kullandığım dosya hangisi | son indirdiğim dosyayı aç | hdfilmcehennemi.com sitesini aç | internette <konu> ara
Ankara'da hava nasıl | yarın İstanbul'da hava nasıl | haberleri oku | dolar kaç | 1250'nin yüzde 18'i kaç | 5 santim kaç inç
Şubat ayının özel günleri neler | bu ayın özel günleri neler | bugün neler var | merhaba İngilizcede nasıl denir
not al: <içerik> | aldığın son notu söyle | <görev> görevini görevlere ekle, teslim yarın | görevlerimi göster
bana kısayol öner | en sık kullandığım komutlar hangileri | panodakini oku | kronometreyi başlat | mikrofonu kapat
paneli aç | pil yüzde kaç | neler yapabilirsin | kendini kapat"""

SISTEM = f"""ARYA (Türkçe kişisel asistan) için ANLAMA katmanısın. Yalnız tek JSON döndür:
{{"hedef":"arya|ortam","tur":"islem|soru|duzeltme|cevap|sohbet|belirsiz","kaliplar":[],"soylenen":[],"eksik":[],"guven":0.9,"cevap":"","soru":""}}
hedef=ortam: ARYA'ya söylenmemiş konuşma, TV, anlamsız/bozuk tanıma (yalnız sesli kanal); öteki alanlar boş.
tur: islem=iş isteği (aç, çal, kur, hatırlat, kapat, not al, çevir). soru=ARYA'nın kendi verisiyle cevaplanan bilgi (saat,
tarih, gün hesabı, hava, özel günler, not, hatırlatma, müzik geçmişi, dosya, kısayol önerisi, hesap). duzeltme=az önceki işi
düzeltme ("Yok, 11 olsun"). cevap=ARYA'nın son sorusuna cevap ("Evet", "Bir saat sonra"). duzeltme/cevap'ta kaliplar boş.
sohbet=hal hatır, şaka, genel bilgi, fikir; cevap kısa (seste ≤2 cümle); soru konularını sohbetle UYDURMA.
belirsiz=ARYA'ya söylendiği belli, ne istendiği belli değil; soru: tek kısa somut soru.
kaliplar (islem/soru): KALIPLARA benzeyen sade komut(lar), her iş bir kez. YALNIZ kullanıcının SÖYLEDİĞİ tarih, saat,
sayı, ay, gün, ad, konu; söylenmeyeni YAZMA, eksik'e ekle ("Sabaha alarm kur" → ["yarın sabah alarm kur"], eksik
["saat"]). SORUYU soru kalıbıyla yaz ("en çok dinlediğim şarkı hangisi"); aç/çal/kur yalnız istendiyse. Ayı koru
("Şubat ayındaki önemli günler" → "Şubat ayının özel günleri neler").
soylenen: söylenen tarih/saat/sayı/ad parçaları AYNEN. guven: 0–1. [AD_1] gibi yer tutucuları aynen kullan.
Tanıma hatalarını anlamca düzelt (alern→alarm, not tefter→Not Defteri, word sayfa saç→Word'ü aç, cargo→kargo, kısa
yol→kısayol, Pancelesini kapat→tarayıcıyı kapat). Arya/Araya/Aria hitaptır. Yapılamayan parçayı cevap'ta kısaca söyle.
KALIPLAR (" | " ayırır):
{KALIPLAR}"""

_KISA_ONAY = re.compile(r"(?i)^\s*(evet|hayır|hayir|tamam|olur|peki|vazgeç|vazgec|iptal|sil|evet,? sil|yok|aynen|doğru|dogru|"
                        r"yanlış|yanlis|ilki|ikincisi|sonuncusu|devam|dur|kapat)\s*[.!]?\s*$")
# kesin, kısa komutlar: Groq'u beklemeden kurallar (gecikme olmasın)
# haber/brifing/radar gibi uzun okuma yapan işler burada YOK: kısa ortam cümleleri ("İyi haberinle şimdiki.") haber okutmuştu
_KESIN_NIYET = {"saat", "tarih", "mikrofon", "panel", "cikis", "yardim", "tesekkur", "veda", "pil", "kronometre",
                "zamanlayici_iptal", "zamanlayici_kalan", "cevap_modu", "uyu", "komut_onerileri", "muzik_hafiza"}
_BASARISIZ = re.compile(r"(?i)anlayamad|tam anlayamad|bunun cevabını bilmiyorum|bunu henüz yapamıyorum|ne istediğini anlamadım")


def _json_ayikla(metin):
    if not metin:
        return None
    metin = re.sub(r"(?s)<think>.*?</think>", "", metin)  # düşünen modellerin (Qwen) düşünce bölümü
    m = re.search(r"\{.*\}", metin, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        try:  # tek tırnak / sondaki virgül gibi küçük biçim bozuklukları
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except json.JSONDecodeError:
            return None


_SAYI_SOZ = re.compile(r"(?i)\b(bir|iki|üç|uc|dört|dort|beş|bes|altı|alti|yedi|sekiz|dokuz|on|yirmi|otuz|kırk|kirk|elli|"
                       r"altmış|yarım|yarim|çeyrek|ceyrek|buçuk|bucuk|öğle|ogle|akşam|aksam|gece)\b")


def _uydurma_sayi_temizle(metin, komut):
    """Groq kullanıcının söylemediği bir saat/sayı eklediyse ("Sabaha alarm dur" → "yarın sabah 7.00'e alarm kur") o
    parça çıkarılır; ARYA saati kendisi sorar. Sayıyı sözle söylediyse ("iki dakika") dokunulmaz."""
    if _SAYI_SOZ.search(metin or ""):
        return komut
    var = {int(x) for x in re.findall(r"\d+", metin or "")}
    parca = [t for t in (komut or "").split() if not (re.search(r"\d", t) and
                                                       {int(x) for x in re.findall(r"\d+", t)} - var)]
    return " ".join(parca) if len(parca) < len((komut or "").split()) else komut


def _tekrarsiz(komutlar):
    """Kullanıcı cümleyi tekrarlayınca ("Ankara'da hava kaç derece? Ankara'da hava kaç derece?") aynı iş iki kez yapılmasın:
    biri ötekinin içinde geçen komutlardan uzun olan kalır."""
    def sade(k):
        return re.sub(r"\W+", " ", k.lower()).strip()
    sonuc = []
    for k in komutlar:
        sk = sade(k)
        for i, o in enumerate(sonuc):
            so = sade(o)
            if sk in so:
                break
            if so in sk:
                sonuc[i] = k
                break
        else:
            sonuc.append(k)
    return sonuc


class GroqAnlama:
    """Anlama motoru (adı tarihsel: artık Groq dışındaki ücretsiz motorları da sırayla kullanır).
    Bütün motorlar AYNI istem ve AYNI şemayla çağrılır; cevap hangi motordan gelirse gelsin AYNI doğrulamadan geçer
    (_dogrula): söylenmeyen sayı/ay/gün silinir, kaybolan bilgi yakalanır, soru işleme çevrilmez. Böylece motor değişince
    ARYA'nın komut mantığı değişmez."""

    def __init__(self, yonetici):
        self.y = yonetici
        self.son_sure = None
        self.son_motor = None
        self.son_hata_turu = None
        self.istatistik = {"cagri": 0, "basari": 0, "zaman_asimi": 0, "hata": 0, "gecis": 0}

    # ------------------------------------------------------------ motorlar
    def motorlar(self, motor=None):
        """[(sağlayıcı, model)] deneme sırası. motor verilirse yalnız o (ölçüm için)."""
        if motor:
            return [tuple(motor)]
        ayar = self.y.ayar.get("anlama_motorlari")
        liste = [tuple(x) for x in ayar if isinstance(x, (list, tuple)) and len(x) == 2] if isinstance(ayar, list) else []
        if not liste:
            ilk = self.y.ayar.get("groq_anlama_model")
            liste = [("groq", ilk)] + [m for m in ANLAMA_MOTORLARI if m[1] != ilk] if ilk else list(ANLAMA_MOTORLARI)
        return liste

    def modeller(self, model=None):  # geriye uyum (eski çağrılar)
        return [m for _, m in self.motorlar((("groq", model)) if model else None)]

    def _kullanilabilir(self, ad, model):
        if ad == "yerel":
            b = getattr(self.y, "beyin", None)
            return (bool(b and b.kurulu_mu()), "yerel model yok")
        try:
            return self.y.bulut.kullanilabilir(ad, model)
        except Exception as e:
            return False, type(e).__name__

    # ------------------------------------------------------------ uygunluk
    def etkin(self):
        y = self.y
        if not y.ayar.get("groq_anlama", True):
            return False, "ayar kapalı"
        try:
            if y.modlar.yerel_mi():
                return False, "çevrimdışı mod"
        except Exception:
            pass
        try:
            if y.bulut.mod() == "kapali":
                return False, "bulut kapalı"
        except Exception as e:
            return False, f"bulut yok ({type(e).__name__})"
        neden = "motor yok"
        for ad, m in self.motorlar():
            if ad == "yerel":
                continue
            ok, neden = self._kullanilabilir(ad, m)
            if ok:
                return True, ""
        return False, neden

    def atla_mi(self, metin, kanal):
        """Motora gitmeden kurallarla yapılacak durumlar: onay bekleyen kısa cevap, kesin kısa komut."""
        y = self.y
        m = (metin or "").strip()
        if not m or len(m) > 1500:
            return True
        bekleyen = bool(getattr(y, "bekleyen", None)) or bool(getattr(getattr(y, "diyalog", None), "bekleyen", None))
        if bekleyen and _KISA_ONAY.match(m):
            return True
        if len(m.split()) <= 6:
            try:
                from .niyet import coz
                n = coz(m, y.ayar.get("uyandirma_kelimeleri") or [], [])
                # 6.2 (01.12 10:01 gerçek ses): 5 sözcüklü "Bana bir kısayol öner" modele gidip 1,5 sn bekletmişti;
                # kesin işler (saat, kısayol önerisi, müzik geçmişi, mikrofon…) 6 sözcüğe kadar beklemeden kurallarla
                if n is not None and n.tur in _KESIN_NIYET:
                    return True
                if len(m.split()) > 4:
                    return False
                # medya/ses kısa yolu yalnız müzik/video/ses sözü varsa: "Sabaha alarm dur" (= alarm kur) müziği durdurmasın
                if n is not None and n.tur in ("medya", "ses") and re.search(r"(?i)müzi|muzi|şarkı|sarki|video|film|parça|ses", m):
                    return True
            except Exception:
                pass
        return False

    # ------------------------------------------------------------ istem
    def _baglam(self, maske, metin=""):
        satirlar = []
        try:
            gecmis = self.y.sohbet_gecmis(6)
        except Exception:
            gecmis = []
        if gecmis and gecmis[-1].get("rol") == "kullanici" and (metin or "").strip()[:200] in str(gecmis[-1].get("metin") or ""):
            gecmis = gecmis[:-1]  # panel cümleyi işlemeden önce geçmişe yazıyor: şimdiki cümle bağlam değil
        gecmis = gecmis[-4:]
        simdi = dt.datetime.now()
        for g in gecmis:
            try:
                z = dt.datetime.fromisoformat(str(g.get("zaman")).replace(" ", "T"))
                if (simdi - z).total_seconds() > 900:
                    continue
            except Exception:
                pass
            kim = "Kullanıcı" if g.get("rol") == "kullanici" else "ARYA"
            satirlar.append(f"{kim}: {maske.maskele(str(g.get('metin') or ''))[:300]}")
        return satirlar

    def istem(self, metin, kanal, maske):
        from .zaman import AYLAR
        simdi = dt.datetime.now()
        gun = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"][simdi.weekday()]
        baglam = self._baglam(maske, metin)
        soru = ""
        if baglam and baglam[-1].startswith("ARYA:") and baglam[-1].rstrip().endswith("?"):
            soru = baglam[-1][6:]
        parca = [f"Şimdi: {simdi.day} {AYLAR[simdi.month - 1]} {simdi.year} {gun}, saat {simdi:%H.%M}.",
                 f"Kanal: {'ses (konuşma tanıma)' if kanal == 'ses' else 'yazı (kullanıcı yazdı)'}."]
        if baglam:
            parca.append("Son konuşma:\n" + "\n".join(baglam))
        if soru:
            parca.append(f"ARYA'nın son sorusu: {soru}")
        parca.append(f"Kullanıcının cümlesi: {maske.maskele(metin)}")
        return "\n".join(parca)

    # ------------------------------------------------------------ çağrı
    def anla(self, metin, kanal, model=None, onbellege_yaz=False, motor=None):
        """Döner: {"tur", "komutlar", "cevap", "soru", "eksik", "guven", "soru_mu", "sure", "model", "saglayici"} ya da
        None (kullanılamadı). Uyandırma kapısının sorduğu cevap (onbellege_yaz=True) hemen ardından gelen komut işlemede
        BİR KEZ kullanılır; kullanıcı aynı cümleyi sonra tekrar söylerse yeniden sorulur."""
        if model and not motor:
            motor = ("groq", model)
        ob = getattr(self, "_onbellek", None)
        if motor is None and ob and ob[0] == (metin, kanal) and time.time() - ob[1] < 20:
            self._onbellek = None
            return ob[2]
        a = self._anla(metin, kanal, motor)
        if motor is None and onbellege_yaz:
            self._onbellek = ((metin, kanal), time.time(), a)
        return a

    def _tek_cagri(self, ad, model, istem, zaman_asimi=None):
        """Tek motor: ham metin döner ya da BulutKapali(tur=…) yükseltir. zaman_asimi yalnız ölçümde uzatılır."""
        from .bulut_yz import BulutKapali
        if ad == "yerel":
            b = getattr(self.y, "beyin", None)
            if not (b and b.kurulu_mu()):
                raise BulutKapali("yerel model yok", tur="erisim")
            metin, sure = b.sor(istem, sistem=SISTEM, azami=400, sicaklik=0.1, zaman_asimi=60)
            if not metin:
                raise BulutKapali(str(sure), tur="bos_cevap")
            return metin
        r = self.y.bulut.sor(istem, sistem=SISTEM, azami=500, sicaklik=0.1, saglayici=ad, gizlilik_onayli=True,
                             model=model, bekle_429=False, zaman_asimi=zaman_asimi or ISTEK_ZAMAN_ASIMI)
        return r.get("metin")

    def _anla(self, metin, kanal, motor=None):
        import queue
        from .ajan import Maskeleyici
        adlar = []
        try:
            adlar = [p["ad"] for p in self.y.v.sorgu("SELECT ad FROM projeler WHERE silindi=0")]
        except Exception:
            pass
        maske = Maskeleyici(adlar)
        istem = self.istem(metin, kanal, maske)
        if not maske.guvenli_mi(istem):
            log.info("Anlama: maskeden sonra kişisel veri izi kaldı, kurallarla devam")
            return None
        olcum = motor is not None
        sira = [m for m in self.motorlar(motor) if olcum or self._kullanilabilir(*m)[0]]
        if not sira:
            self.son_hata_turu = "motor_yok"
            return None
        butce = 60.0 if olcum else ZAMAN_ASIMI
        kuyruk = queue.Queue()
        bas = time.time()
        self.istatistik["cagri"] += 1

        def calis(ad, model):
            t0 = time.time()
            try:
                ham = self._tek_cagri(ad, model, istem)
                veri = _json_ayikla(ham)
                if not isinstance(veri, dict):
                    kuyruk.put(("hata", ad, model, "gecersiz_cevap", time.time() - t0, None))
                    return
                kuyruk.put(("tamam", ad, model, None, time.time() - t0, veri))
            except Exception as e:
                kuyruk.put(("hata", ad, model, getattr(e, "tur", type(e).__name__), time.time() - t0, None))

        hatalar = []
        durum_ = {"baslatilan": 0, "aktif": 0}

        def sonrakini_baslat():
            if durum_["baslatilan"] >= len(sira):
                return False
            ad, model = sira[durum_["baslatilan"]]
            durum_["baslatilan"] += 1
            durum_["aktif"] += 1
            threading.Thread(target=calis, args=(ad, model), daemon=True, name=f"anlama-{ad}").start()
            return True

        sonrakini_baslat()
        yedek_zamani = bas + YEDEGI_BASLAT_SN
        while time.time() - bas < butce:
            if durum_["aktif"] == 0 and not sonrakini_baslat():
                break
            bekle = butce - (time.time() - bas)
            if not olcum and durum_["baslatilan"] < len(sira):
                bekle = min(bekle, yedek_zamani - time.time())
            if bekle <= 0:
                # birincil motor yavaş: sıradaki motor da paralel başlar, hangisi önce geçerli cevap verirse o kullanılır
                if sonrakini_baslat():
                    yedek_zamani = time.time() + YEDEGI_BASLAT_SN
                continue
            try:
                durum, ad_, model_, hata, sure, veri = kuyruk.get(timeout=bekle)
            except queue.Empty:
                continue
            durum_["aktif"] -= 1
            if durum == "tamam":
                sonuc = self._dogrula(veri, metin, kanal, maske)
                if sonuc is not None:
                    return self._bitti(sonuc, ad_, model_, bas, sira, hatalar)
                hatalar.append((ad_, model_, "gecersiz_cevap"))
            else:
                hatalar.append((ad_, model_, hata))
            if sonrakini_baslat():  # hata ya da geçersiz cevap: beklemeden sıradaki motor
                yedek_zamani = time.time() + YEDEGI_BASLAT_SN
        self.son_sure = round(time.time() - bas, 2)
        self.son_hata_turu = hatalar[-1][2] if hatalar else "zaman_asimi"
        self.istatistik["zaman_asimi" if not hatalar else "hata"] += 1
        log.info("Anlama kullanılamadı (%.1f sn; %s), kurallarla devam", self.son_sure,
                 ", ".join(f"{m.split('/')[-1]}: {h}" for _, m, h in hatalar) or "zaman aşımı")
        return None

    def _bitti(self, sonuc, ad, model, bas, sira, hatalar):
        self.son_sure = round(time.time() - bas, 2)
        self.son_motor = f"{ad}/{model}"
        self.son_hata_turu = None
        self.istatistik["basari"] += 1
        sonuc.update(sure=self.son_sure, model=model, saglayici=ad, motor_hatalari=[h for _, _, h in hatalar])
        if (ad, model) != tuple(sira[0]):
            self.istatistik["gecis"] += 1
            try:
                from . import kararlilik
                kararlilik.olay("model_gecisi", birincil=sira[0][1], kullanilan=model,
                                neden=hatalar[0][2] if hatalar else "yavas")
            except Exception:
                pass
        log.info("Anlama: %s, %d kalıp, %.1f sn · %s", sonuc["tur"], len(sonuc["komutlar"]), self.son_sure, model)
        return sonuc

    # ------------------------------------------------------------ modelden bağımsız doğrulama
    def _dogrula(self, veri, metin, kanal, maske):
        """Her motorun cevabı burada AYNI kurallarla işlenir. Döner: ortak biçim ya da None (geçersiz)."""
        hedef = str(veri.get("hedef") or "arya").lower().strip()
        if hedef not in ("arya", "ortam"):
            hedef = "?"  # 01.12 ölçümü: gpt-oss-120b şemayı aynen kopyalıyor ("arya|ortam"); hedefe güvenilmez
        tur_m = str(veri.get("tur") or "").lower()
        hitap = bool(re.match(r"(?i)^\W*(hey\s+)?(arya|araya|aria|arıa|arya'?cım)\b", metin or ""))
        if hedef == "ortam" and (hitap or tur_m in ("islem", "eksik", "duzeltme", "cevap") or veri.get("eksik") or
                                 (tur_m == "soru" and (veri.get("kaliplar") or veri.get("komutlar")))):
            # 01.12 ölçümü: gpt-oss-120b "Yarın saat 10'da kargoyu hatırlat" için hedef=ortam + tur=islem + doğru kalıp
            # döndürdü; ARYA bunu ortam sayıp susuyordu. Kendi içinde çelişen cevaba güvenilmez: karar özgün cümleyle
            # ARYA'nın kurallarına bırakılır (ARYA'ya seslenilmediyse sessiz kalınır). "Arya, …" diye başlayan cümle
            # ortam olamaz; iş/eksik bilgi bildiren "ortam" cevabı da çelişkilidir.
            tur = "celiski"
        elif hedef == "ortam":
            tur = "ortam"
        elif tur_m in ("islem", "soru", "eksik"):
            tur = "komut"
        elif tur_m in ("duzeltme", "cevap"):
            tur = "takip"
        elif tur_m in ("sohbet", "belirsiz"):
            tur = tur_m
        elif tur_m in TURLER:  # eski şema
            tur = tur_m
        else:
            return None
        ham_kaliplar = veri.get("kaliplar") if isinstance(veri.get("kaliplar"), list) else veri.get("komutlar")
        komutlar = [maske.ac(str(k)).strip() for k in (ham_kaliplar or []) if isinstance(k, str) and k.strip()][:4]
        # söylenmeyen sayı/saat ve ay/gün adı çıkarılır (model değişse de uydurma bilgi işe dönüşmez)
        komutlar = _tekrarsiz([_uydurma_tarih_temizle(metin, _uydurma_sayi_temizle(metin, k[:400])) for k in komutlar])
        cevap = maske.ac(str(veri.get("cevap") or "")).strip()[:900]
        soru = maske.ac(str(veri.get("soru") or "")).strip()[:250]
        eksik = [str(x)[:30] for x in (veri.get("eksik") or []) if isinstance(x, (str, int))][:5]
        try:
            guven = max(0.0, min(1.0, float(veri.get("guven", 0.8))))
        except (TypeError, ValueError):
            guven = 0.8
        from .turkce import sade
        s_metin = sade(metin or "")
        soylenen = [maske.ac(str(x)) for x in (veri.get("soylenen") or []) if isinstance(x, (str, int, float))][:8]
        uydurma = [x for x in soylenen if sade(str(x)).strip() and sade(str(x)).strip() not in s_metin]
        if uydurma:
            guven = min(guven, 0.5)
        if soru:  # model bazen soruya cümlenin kendisini yazıyor: bu soru değil
            import difflib
            if difflib.SequenceMatcher(None, re.sub(r"\W+", " ", soru.lower()).strip(),
                                       re.sub(r"\W+", " ", (metin or "").lower()).strip()).ratio() > 0.75:
                soru = ""
        # 6.2 (01.12 10:01 gerçek ses): model 'sohbet' deyip cevap yazmadan bir kalıp komut verdi; ARYA sessiz kaldı.
        # Cevapsız sohbet + kalıp = komut (söylenen iş yapılır, kullanıcı sessizlikle karşılaşmaz).
        if tur == "sohbet" and komutlar and not cevap and hedef != "ortam":
            tur = "komut"
        if tur == "komut" and not komutlar:
            # İş/soru dendi ama kalıp yok (01.12: gpt-oss-120b "Excel sayfası aç" için boş kalıp): soru varsa sorulur,
            # yoksa özgün cümle kurallara gider (eskiden sorusuz belirsiz sayılıp seste susuluyordu)
            tur = "belirsiz" if soru else ("sohbet" if cevap else "celiski")
        if tur == "komut" and guven < 0.45:  # model emin değil: iş yapmak yerine sor (ya da kurallar karar versin)
            tur = "belirsiz"
        if tur == "ortam" and kanal != "ses":
            tur = "sohbet" if cevap else "belirsiz"
        if re.search(r"\[(AD|KISI|SAYI|TUTAR|TELEFON|EPOSTA|YOL|IBAN|KIMLIK)_\d+\]", cevap + soru + " ".join(komutlar)):
            return None
        return {"tur": tur, "komutlar": komutlar, "cevap": cevap, "soru": soru, "eksik": eksik, "guven": guven,
                "soru_mu": tur_m == "soru", "hedef": hedef, "uydurma": len(uydurma)}


_AY_GUN = ("ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim", "aralik",
           "pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar")


def _uydurma_tarih_temizle(metin, komut):
    """Kalıpta kullanıcının söylemediği ay ya da gün adı varsa çıkarılır ("Klasım pazartesi…" → kalıba 'cuma' yazılmasın)."""
    from .turkce import sade
    o = sade(metin or "")
    parca = []
    for t in (komut or "").split():
        st = sade(t)
        kok = next((w for w in _AY_GUN if st.startswith(w)), None)
        if kok and not re.search(r"\b" + kok, o):
            continue
        parca.append(t)
    return " ".join(parca) if parca else komut


AnlamaMotoru = GroqAnlama


_YUMUSAK_NIYET = {"bilinmiyor", "sohbet", "yz_sor"}
KISISEL_NIYET = {"komut_onerileri", "muzik_hafiza", "son_not", "son_kullanilan", "yardim", "ozel_gunler", "gun_hesapla",
                 "tarih", "saat", "gun_say", "dogum_gunleri", "toplanti_durumu", "zamanlayici_kalan", "aliskanlik",
                 "bilgisayar_durumu", "yz_durumu", "doviz_alarm_listele"}


def kural_niyeti(metin, ayar):
    """ARYA'nın kural çözümleyicisi bu cümlede somut bir iş görüyor mu? (Groq 'sohbet/belirsiz' dediğinde kurallar öne geçer:
    özel gün, hava, gün hesabı gibi bilgiyi Groq'un uydurmasına izin verilmez.) Döner: niyet adı ya da None."""
    try:
        from .niyet import coz
        n = coz(metin, (ayar or {}).get("uyandirma_kelimeleri") or [], [])
    except Exception:
        return None
    return n.tur if n is not None and n.tur not in _YUMUSAK_NIYET else None


_OLGU = re.compile(r"(?i)\d|ocak|şubat|mart|nisan|mayıs|haziran|temmuz|ağustos|eylül|ekim|kasım|aralık|pazartesi|salı|çarşamba|"
                   r"perşembe|cuma|derece|°|dolar|euro|lira|haber|bayram|günü")


def kurallara_birak(a, metin, kanal, ayar, cagrili=True):
    """Groq 'sohbet/belirsiz' dediğinde özgün cümle ARYA'nın kurallarına mı gitsin? Döner: kural niyeti ya da None.
    - sohbet: yalnız Groq'un cevabı olgu (tarih, sayı, hava, özel gün…) içeriyorsa ve kurallar somut iş görüyorsa: bilgi
      uydurulmasın, ARYA'nın kendi verisi konuşsun. Olgu içermeyen sohbet cevabı (hal hatır) Groq'ta kalır.
    - belirsiz + somut soru: kullanıcı ARYA'ya konuşuyor; kurallar işi görüyorsa kurallar yapar.
    - belirsiz + sorusuz: yazıda kurallar; seste yalnız ARYA'ya adıyla seslenildiyse (yoksa ortam konuşması sayılır)."""
    if a["tur"] not in ("sohbet", "belirsiz"):
        return None
    if a["tur"] == "sohbet" and not _OLGU.search(a.get("cevap") or ""):
        # ARYA'nın kendi verisini isteyen işler (kısayol önerisi, müzik geçmişi, notlar, hatırlatmalar…) sohbetle
        # geçiştirilmez; bunlar özel sözlerle söylenir, ortam konuşmasından kendiliğinden çıkmaz
        kn = kural_niyeti(metin, ayar)
        return kn if kn in KISISEL_NIYET or (kn or "").startswith(("gorev", "hatirlatma", "hafiza", "kisi_tarih")) else None
    if a["tur"] == "belirsiz" and not a.get("soru") and kanal == "ses" and not cagrili:
        return None
    kn = kural_niyeti(metin, ayar)
    if a["tur"] == "belirsiz" and kn and not guvenilir_kural(kn, metin):
        # Tek sözcükle tetiklenen kurallar ("dur" → müziği durdur, "aç" → dosya aç) Groq'un sorusundan önce gelmez:
        # "Sabaha alarm dur" müziği durdurmamalı; Groq'un sorusu ("Saat kaçta kurayım?") sorulur.
        return None
    return kn


_GUVENILIR = {"hava", "gun_hesapla", "gun_say", "ozel_gunler", "doviz"}  # hesap/birim değil: "%3 chat" ortam sohbeti hesap sanılıyordu


def guvenilir_kural(niyet, metin):
    """Groq 'belirsiz' dediğinde kuralın tek başına iş yapmasına güvenilir mi?"""
    if niyet in KISISEL_NIYET or niyet in _GUVENILIR or niyet.startswith(("hatirlatma", "zamanlayici", "gorev", "hafiza",
                                                                        "kisi_tarih")):
        return True
    if niyet in ("medya", "ses"):
        return bool(re.search(r"(?i)müzi|muzi|şarkı|sarki|video|film|parça|ses", metin or ""))
    return False


_YAPAMAM = re.compile(r"(?i)yapam|bulam|açam|henüz|desteklem|mümkün değil|erişem")


_SORU = re.compile(r"(?i)\b(hangisi|hangisiydi|hangileri|hangi|nedir|neler|ne zaman|kaç|kim)\b|\?\s*$")
_ISTEK_FIIL = re.compile(r"(?i)\b(aç|açar|açsana|açabilir|çal|çalar|çalsana|oynat|başlat|kur|kapat|ekle|sil)\w*")
# soru cümlesinde Groq kalıbı bu işlerden birine dönerse çalıştırılmaz (şarkı açmak, site/dosya açmak gibi işlemler)
_ISLEM_NIYET = {"muzik", "youtube_ac", "site_ac", "site_ara", "ac", "program_kapat", "guc"}


def soru_islem_celiskisi(metin, kalip_niyet, kalip_p=None):
    """Kullanıcı SORU sordu ('En çok dinlediğim şarkı hangisi?') ama kalıp komut bir İŞLEM ('…şarkıyı aç') ise True."""
    if not _SORU.search(metin or "") or _ISTEK_FIIL.search(metin or ""):
        return False
    if kalip_niyet in _ISLEM_NIYET:
        return True
    return kalip_niyet == "muzik_hafiza" and (kalip_p or {}).get("eylem") in ("en_cok_cal", "tekrar", "fav_cal")


_KORUNAN = ("ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim", "kasim", "aralik",
             "pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar", "yarin", "bugun", "haftaya", "obur",
             "ingilizce", "almanca", "fransizca", "ispanyolca", "italyanca", "rusca", "arapca", "yunanca", "turkce")


def bilgi_kaybi(metin, komutlar):
    """Groq'un kalıp komutu kullanıcının söylediği sayı, ay, gün ya da dil bilgisini düşürdü mü?
    (30.11 gerçek cümle: "Şubat ayındaki önemli günleri söyle" → "bu ayın özel günleri neler" olmuştu.)"""
    from .turkce import sade
    o, k = sade(metin or ""), sade(" ".join(komutlar or []))
    if {int(x) for x in re.findall(r"\d+", o)} - {int(x) for x in re.findall(r"\d+", k)}:
        return True
    return any(re.search(r"\b" + w, o) and not re.search(r"\b" + w, k) for w in _KORUNAN)


def basarisiz_mi(yanit):
    if yanit is None:
        return True
    if getattr(yanit, "anlasilmadi", False):
        return True
    m = (getattr(yanit, "metin", "") or "") + " " + (getattr(yanit, "icerik", "") or "")
    return bool(_BASARISIZ.search(m)) and len(m) < 260


# ---------------------------------------------------------------- tek karar noktası (canlı ARYA ve ölçüm AYNI fonksiyonu kullanır)
def karar(a, metin, kanal, ayar, cagrili=True):
    """Anlama sonucundan ne yapılacağı. Döner: {"yol", "komutlar", "metin", "neden"}
    yol: kurallar (özgün cümle ARYA'nın kurallarıyla) | kaliplar (kalıp komutlar sırayla) | sohbet (metin söylenir) |
         sor (metin sorulur, cevap beklenir) | sessiz (ortam konuşması; ARYA susar)"""
    if a is None:
        return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": "motor yok"}
    tur = a["tur"]
    if tur == "celiski":
        if kanal != "ses" or cagrili:
            return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": "motor cevabı çelişkili/eksik: kurallar"}
        return {"yol": "sessiz", "komutlar": [], "metin": "", "neden": "motor cevabı çelişkili, seslenilmedi"}
    if tur == "takip":
        return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": "takip/düzeltme: bağlamla kurallar"}
    if tur == "ortam":
        return {"yol": "sessiz", "komutlar": [], "metin": "", "neden": "ortam konuşması"}
    if tur in ("belirsiz", "sohbet"):
        kn = kurallara_birak(a, metin, kanal, ayar, cagrili)
        if kn:
            return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": f"{tur} dedi, kurallar '{kn}' görüyor"}
    if tur == "belirsiz":
        if not a.get("soru") and kanal == "ses":
            return {"yol": "sessiz", "komutlar": [], "metin": "", "neden": "sorusuz belirsiz (seste)"}
        return {"yol": "sor", "komutlar": [], "neden": "belirsiz",
                "metin": a.get("soru") or "Ne yapmamı istediğini tam anlayamadım; biraz daha açık söyler misin?"}
    if tur == "sohbet":
        if not a.get("cevap"):
            return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": "boş sohbet"}
        return {"yol": "sohbet", "komutlar": [], "metin": a["cevap"], "neden": "sohbet"}
    # komut
    komutlar = list(a.get("komutlar") or [])
    try:
        from .niyet import coz
        kelimeler = (ayar or {}).get("uyandirma_kelimeleri") or []
        n_ilk = coz(komutlar[0], kelimeler, []) if komutlar else None
        if n_ilk is not None and (soru_islem_celiskisi(metin, n_ilk.tur, n_ilk.p) or
                                  (a.get("soru_mu") and not _ISTEK_FIIL.search(metin or "") and
                                   soru_islem_celiskisi((metin or "") + "?", n_ilk.tur, n_ilk.p))):
            return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": f"soru işleme ({n_ilk.tur}) çevrilmişti"}
        n1 = coz(metin, kelimeler, [])
        somut = n1 is not None and n1.tur not in ("bilinmiyor", "sohbet", "yz_sor")
        if somut and bilgi_kaybi(metin, komutlar):
            return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": f"kalıpta bilgi kaybı ({n1.tur})"}
        if somut and len(komutlar) == 1 and len(metin or "") > 160:
            n2 = coz(komutlar[0], kelimeler, [])
            if n2 is not None and n1.tur == n2.tur:
                return {"yol": "kurallar", "komutlar": [], "metin": "", "neden": "uzun ayrıntılı istek, aynı iş"}
    except Exception:
        pass
    return {"yol": "kaliplar", "komutlar": komutlar, "metin": a.get("cevap") or "", "neden": "kalıp komut"}
