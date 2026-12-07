"""ARYA 6 — ücretsiz bulut yapay zekâ katmanı (isteğe bağlı) ve SIFIR ÜCRET + GİZLİLİK güvenceleri.

Mimari: yerel model (Qwen, yz\\) her zaman önceliklidir; internet yokken, özel belge/hafıza/proje bilgisi gerekirken ve
gizlilik izni olmayan her istekte YALNIZ yerel model çalışır. Bulut yalnız şunlar birlikte sağlanınca kullanılır:
  1) Kullanıcı bir sağlayıcıyı panelden açmış ve anahtarını girmiş (anahtar Windows DPAPI ile şifreli saklanır),
  2) bulut modu "sor" (her seferinde sorulur) ya da "otomatik_genel" (yalnız anonim genel sorular),
  3) istek GENEL bir istek (fikir, plan, yorum) ve hiçbir bağlam (hafıza, belge, proje, müşteri) eklenmemiş,
  4) metin gizlilik süzgecinden geçmiş (şifre/IBAN/kart, e-posta/telefon, şirket/marka/ürün/proje adı yok),
  5) sağlayıcının ARYA'daki günlük sınırı ve sağlayıcının kendi kotası dolmamış.

Sıfır ücret güvencesi (kodla zorlanır, ayarla gevşetilemez):
  * Yalnız aşağıdaki sabit https adresleri; kullanıcı adres değiştiremez.
  * OpenRouter'da yalnız ':free' ile biten ya da 'openrouter/free' model; başka model isteği GÖNDERİLMEZ.
  * Gemini ve Cloudflare, kullanıcı "bu hesapta faturalandırma yok / ücretsiz plan" onayını vermeden KİLİTLİ kalır.
  * 402 (ödeme gerekli) ya da kredi/ödeme hatası gelen sağlayıcı kalıcı olarak kapatılır; 429'da o gün durur.
  * Ücretli modele, kredi satın almaya ya da başka uç noktaya otomatik geçiş YOK; kota dolunca yerel modele dönülür.
Günlüğe asla istek metni, cevap metni ya da anahtar yazılmaz; yalnız sağlayıcı, model, süre, durum kodu, token sayısı."""

import datetime as dt
import json
import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .yollar import KOK

log = logging.getLogger("arya.bulut_yz")
ANAHTAR_DOSYASI = KOK / "veri" / "bulut_anahtarlar.aryasifre"
DURUM_DOSYASI = KOK / "veri" / "bulut_yz_durum.json"

SAGLAYICILAR = {
    "groq": {
        "ad": "Groq", "taban": "https://api.groq.com/openai/v1", "varsayilan_model": "openai/gpt-oss-120b",
        "onerilen_modeller": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
        "arya_gunluk_sinir": 900, "egitim": "Hayır (hizmet sözleşmesi eğitimi yasaklıyor)",
        "kosul": "Ücretsiz plan, kart gerekmez; ödeme bilgisi yoksa ücret çıkmaz. Kota dolunca 429 döner. Kötüye kullanım "
                 "incelemesi için kayıtlar en çok 30 gün tutulabilir; Data Controls'ta Sıfır Veri Saklama açılabilir.",
        "anahtar_adresi": "https://console.groq.com/keys", "fatura_onayi": False, "sira": 1},
    "nvidia": {
        "ad": "NVIDIA NIM (API Catalog, deneme)", "taban": "https://integrate.api.nvidia.com/v1",
        "varsayilan_model": "meta/llama-3.3-70b-instruct",
        "onerilen_modeller": ["openai/gpt-oss-120b", "nvidia/nemotron-3-super-120b-a12b", "google/gemma-4-31b-it",
                              "openai/gpt-oss-20b", "meta/llama-3.3-70b-instruct"],
        "arya_gunluk_sinir": 150, "egitim": "Olabilir (deneme koşulları: istek ve çıktılar ürün geliştirmede kullanılabilir)",
        "kosul": "Ücretsiz deneme; model başına hız sınırı (yaklaşık dakikada 40 istek). Deneme ve değerlendirme amaçlı; "
                 "üretim kullanımı için değil. Yalnız anonim genel sorular gönderilir.",
        "anahtar_adresi": "https://build.nvidia.com", "fatura_onayi": False, "sira": 2},
    "openrouter": {
        "ad": "OpenRouter (yalnız ücretsiz modeller)", "taban": "https://openrouter.ai/api/v1",
        "varsayilan_model": "openrouter/free", "onerilen_modeller": ["openrouter/free"],
        "arya_gunluk_sinir": 40, "egitim": "Modele göre değişir (bazı ücretsiz sağlayıcılar eğitimde kullanabilir)",
        "kosul": "':free' modeller ücretsiz: dakikada 20, günde 50 istek. Hesaba kredi YÜKLEME; ARYA ücretli model çağırmaz.",
        "anahtar_adresi": "https://openrouter.ai/keys", "fatura_onayi": False, "sira": 4},
    "gemini": {
        "ad": "Google Gemini (ücretsiz kota)", "taban": "https://generativelanguage.googleapis.com/v1beta/openai",
        "varsayilan_model": "gemini-2.5-flash", "onerilen_modeller": ["gemini-2.5-flash"],
        "arya_gunluk_sinir": 100, "egitim": "Evet (ücretsiz kullanımda içerik ürün geliştirmede kullanılır, insan okuyabilir)",
        "kosul": "Projeye faturalandırma hesabı bağlanırsa kullanım ÜCRETLİ hizmete döner. ARYA bunu doğrulayamaz; "
                 "faturalandırmasız proje onayın olmadan açılmaz.",
        "anahtar_adresi": "https://aistudio.google.com/apikey", "fatura_onayi": True, "sira": 3},
    "cloudflare": {
        "ad": "Cloudflare Workers AI (ücretsiz plan)", "taban": "https://api.cloudflare.com/client/v4/accounts/{hesap}/ai/v1",
        "varsayilan_model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "onerilen_modeller": ["@cf/meta/llama-3.3-70b-instruct-fp8-fast"],
        "arya_gunluk_sinir": 60, "egitim": "Sağlayıcı koşullarına bakılmalı",
        "kosul": "Günde 10.000 Neuron ücretsiz. Workers PAID planındaysan aşan kullanım faturalanır; yalnız ÜCRETSİZ planla aç.",
        "anahtar_adresi": "https://dash.cloudflare.com/profile/api-tokens", "fatura_onayi": True, "sira": 5},
}
IZINLI_KOKLER = ("https://api.groq.com/", "https://integrate.api.nvidia.com/", "https://openrouter.ai/api/",
                 "https://generativelanguage.googleapis.com/", "https://api.cloudflare.com/client/v4/accounts/")
MODLAR = ("kapali", "sor", "otomatik_genel")

GENEL_SISTEM = ("Türkçe, sade ve kısa cevap ver. Somut öneriler sun. Bilmediğin güncel bilgileri uydurma; emin "
                "olmadığın yerde bunu söyle. Teknik ölçü ya da değer uydurma. Markdown işareti kullanma.")


class BulutKapali(Exception):
    """tur (6.2 kararlılık): dakika_siniri | gunluk_kota | mesgul | zaman_asimi | bos_cevap | erisim | baglanti |
    gecersiz_istek | odeme | kapali | gizlilik | diger"""

    def __init__(self, mesaj="", tur="diger", bekle=None):
        super().__init__(mesaj)
        self.tur = tur
        self.bekle = bekle


def hata_turu_429(govde):
    """429 gövdesinden sınırın türü: 'gunluk_kota' (TPD/RPD/günlük) ya da 'dakika_siniri' (TPM/RPM/kayan pencere)."""
    g = (govde or "").lower()
    if re.search(r"per[ _-]?day|perday|\(rpd\)|\(tpd\)|daily (limit|quota)|günlük", g) and \
            not re.search(r"per[ _-]?minute|perminute|\(rpm\)|\(tpm\)", g):
        return "gunluk_kota"
    return "dakika_siniri"


# ---------------------------------------------------------------- Gizlilik süzgeci
# COMMUNITY AKTARIM NOTU: kişisel ARYA'da burada kurum, ürün, müşteri ve kişi adları vardı; kaldırıldı. Kullanıcıya
# özel gizli adlar ayarlardan eklenmeli (ör. ayar "gizli_adlar"). Aşağıda yalnız genel hassas sözcükler kaldı.
_KURUMSAL = ("müşteri", "musteri", "bayi", "teklif",
             "fiyat listesi", "sözleşme", "sozlesme", "maaş", "maas", "ciro", "satış rakam", "gizli", "şirket içi")


def gizlilik_denetimi(metin, ek_adlar=()):
    """(uygun_mu, neden) — metin dış yapay zekâya kendiliğinden gönderilebilir mi?"""
    m = metin or ""
    k = m.lower()
    try:
        from .ozellik53 import hassas_gibi
        if hassas_gibi(m):
            return False, "şifre, IBAN ya da kart bilgisi gibi duruyor"
    except Exception:
        pass
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", m):
        return False, "e-posta adresi içeriyor"
    if re.search(r"(?:\+?90|0)?\s?5\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}", m):
        return False, "telefon numarası içeriyor"
    if re.search(r"\b\d{11}\b", m):
        return False, "kimlik numarası gibi bir sayı içeriyor"
    for s in _KURUMSAL:
        if re.search(r"(?<![a-zçğıöşü])" + re.escape(s), k):
            return False, f"şirket, marka ya da kişisel bilgi içeriyor ('{s}')"
    for a in ek_adlar:
        a = (a or "").strip().lower()
        if len(a) >= 4 and a in k:
            return False, "kayıtlı bir proje ya da kişi adı içeriyor"
    if len(m) > 2500:
        return False, "çok uzun; belge içeriği olabilir"
    return True, ""


# ---------------------------------------------------------------- Anahtar saklama (DPAPI)
def _anahtarlari_oku():
    if not ANAHTAR_DOSYASI.exists():
        return {}
    from .guvenlik import dpapi_ac
    try:
        return json.loads(dpapi_ac(ANAHTAR_DOSYASI.read_bytes()).decode("utf-8"))
    except Exception:
        log.warning("Bulut anahtar dosyası açılamadı (başka bir Windows hesabında şifrelenmiş olabilir)")
        return {}


def _anahtarlari_yaz(d):
    from .guvenlik import dpapi_paketle
    ANAHTAR_DOSYASI.parent.mkdir(parents=True, exist_ok=True)
    gecici = ANAHTAR_DOSYASI.with_suffix(".yaziliyor")
    gecici.write_bytes(dpapi_paketle(json.dumps(d).encode("utf-8")))
    gecici.replace(ANAHTAR_DOSYASI)


class BulutYZ:
    def __init__(self, ayar):
        self.ayar = ayar
        self._kilit = threading.RLock()
        self._model_bekle = {}  # 6.2: (sağlayıcı, model) → bu zamana kadar kullanma (yalnız modeli açıkça seçen çağrılar)
        self.durum = self._durum_oku()
        self._surum61_gecis()

    def _surum61_gecis(self):
        """ARYA 6.1 (kullanıcı talimatı): Cloudflare pasif; sıra Groq > NVIDIA > Gemini > OpenRouter. Bir kez uygulanır."""
        a = self.ayar.get("bulut_yz")
        if not isinstance(a, dict) or a.get("gecis61"):
            return
        cf = a.setdefault("saglayicilar", {}).setdefault("cloudflare", {})
        cf["acik"] = False
        for ad in SAGLAYICILAR:
            a["saglayicilar"].setdefault(ad, {}).pop("sira", None)
        a["gecis61"] = True
        self._ayar_kaydet()
        log.info("Bulut YZ 6.1 geçişi: Cloudflare pasif, sıra Groq > NVIDIA > Gemini > OpenRouter")

    def secim_onerisini_uygula(self):
        """`arya.py --arya61 bulut` ölçüm sonucu (veri\\bulut_secim61.json) açılışta uygulanır: ücretsiz model seçimleri
        (sohbet / görsel). Ölçüm ayrı süreçte yapıldığı için ayar dosyası çakışmasın diye bu yol kullanılır."""
        yol = DURUM_DOSYASI.parent / "bulut_secim61.json"
        if not yol.exists():
            return None
        try:
            oneri = json.loads(yol.read_text(encoding="utf-8"))
        except Exception:
            return None
        uygulanan = {}
        for ad, d in (oneri.get("saglayicilar") or {}).items():
            if ad not in SAGLAYICILAR or not isinstance(d, dict):
                continue
            for alan in ("model", "gorsel_model"):
                m = (d.get(alan) or "").strip()
                if m and self.ucretsiz_model_mi(ad, m) and len(m) < 120:
                    self.saglayici_ayar(ad)[alan] = m
                    uygulanan[f"{ad}.{alan}"] = m
        if uygulanan:
            self._ayar_kaydet()
            log.info("Bulut model seçimi uygulandı: %s", ", ".join(f"{k}={v}" for k, v in uygulanan.items()))
        try:
            yol.replace(yol.with_suffix(".uygulandi.json"))
        except OSError:
            pass
        return uygulanan

    # ---- görsel anlama (yalnız açık izinle; kullanıcı görseli kendiliğinden gönderilmez)
    GORSEL_DESTEK = ("groq", "nvidia", "gemini")

    def gorsel_model(self, ad):
        return (self.saglayici_ayar(ad).get("gorsel_model") or "").strip() or None

    def gorsel_sor(self, soru, gorsel_bayt, mime="image/png", saglayici=None, model=None, azami=500, izinli=False):
        """Görseli görsel anlayabilen ücretsiz modele sorar. izinli=True: çağıran kullanıcının açık iznini aldı
        (ya da görsel ARYA'nın kendi anonim test görseli). Döner: sor() ile aynı yapı."""
        import base64
        if not izinli:
            raise BulutKapali("görsel göndermek için açık izin gerekli")
        adaylar = [saglayici] if saglayici else [a for a in self.sirali() if a in self.GORSEL_DESTEK and self.gorsel_model(a)]
        if not adaylar:
            raise BulutKapali("görsel anlayabilen ücretsiz model ayarlı değil")
        son_hata = None
        for ad in adaylar:
            ok, neden = self.kullanilabilir(ad)
            m = model or self.gorsel_model(ad)
            if not ok or not m or not self.ucretsiz_model_mi(ad, m):
                son_hata = neden or "model yok"
                continue
            url = f"data:{mime};base64," + base64.b64encode(gorsel_bayt).decode("ascii")
            govde = {"model": m, "max_tokens": int(azami), "temperature": 0.2, "stream": False,
                     "messages": [{"role": "user", "content": [{"type": "text", "text": soru},
                                                               {"type": "image_url", "image_url": {"url": url}}]}]}
            if ad == "gemini":
                govde["reasoning_effort"] = "low"
                govde["max_tokens"] = max(int(azami) * 2, 900)
            try:
                veri, basliklar, kod, sure = self._post(ad, govde, zaman_asimi=60)
            except _HttpHatasi as e:
                self._http_hatasi(ad, e)
                son_hata = f"{SAGLAYICILAR[ad]['ad']}: HTTP {e.kod} {saglayici_mesaji(e.govde)[:80]}"
                continue
            except Exception as e:
                son_hata = f"{SAGLAYICILAR[ad]['ad']}: {type(e).__name__}"
                continue
            mesaj = ((veri.get("choices") or [{}])[0].get("message") or {})
            metin = re.sub(r"(?s)<think>.*?</think>", "", (mesaj.get("content") or "")).strip()
            k = veri.get("usage") or {}
            if not metin:
                self._hata(ad, "görsel: boş cevap")
                son_hata = f"{SAGLAYICILAR[ad]['ad']}: boş cevap"
                continue
            self._basari(ad, m, sure, int(k.get("prompt_tokens") or 0), int(k.get("completion_tokens") or 0), basliklar)
            return {"metin": metin, "saglayici": ad, "model": m, "sure": round(sure, 2)}
        raise BulutKapali(son_hata or "görsel cevap alınamadı")

    # ---- durum (kota sayaçları, son hata) — metin içermez
    def _durum_oku(self):
        try:
            return json.loads(DURUM_DOSYASI.read_text(encoding="utf-8"))
        except Exception:
            return {"saglayici": {}, "testler": []}

    def _durum_yaz(self):
        try:
            DURUM_DOSYASI.parent.mkdir(parents=True, exist_ok=True)
            DURUM_DOSYASI.write_text(json.dumps(self.durum, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def _s(self, ad):
        bugun = dt.datetime.now(dt.timezone.utc).date().isoformat()  # sağlayıcı kotaları UTC gününe göre
        s = self.durum.setdefault("saglayici", {}).setdefault(ad, {})
        if s.get("gun") != bugun:
            s.update(gun=bugun, istek=0, giris_token=0, cikis_token=0, kota_doldu=False)
        return s

    # ---- ayarlar
    def ayarlar(self):
        return self.ayar.setdefault("bulut_yz", {"mod": "kapali", "saglayicilar": {}})

    def mod(self):
        m = self.ayarlar().get("mod") or "kapali"
        return m if m in MODLAR else "kapali"

    def saglayici_ayar(self, ad):
        return self.ayarlar().setdefault("saglayicilar", {}).setdefault(ad, {})

    def anahtar_kaydet(self, ad, anahtar, hesap=None):
        if ad not in SAGLAYICILAR:
            raise ValueError("bilinmeyen sağlayıcı")
        anahtar = (anahtar or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-.:]{16,300}", anahtar):
            raise ValueError("Anahtar biçimi geçersiz görünüyor")
        with self._kilit:
            d = _anahtarlari_oku()
            d[ad] = {"anahtar": anahtar, "hesap": (hesap or "").strip() or None,
                     "kayit": dt.datetime.now().isoformat(timespec="seconds")}
            _anahtarlari_yaz(d)
        log.info("Bulut YZ anahtarı kaydedildi: %s (DPAPI)", ad)

    def anahtar_sil(self, ad):
        with self._kilit:
            d = _anahtarlari_oku()
            d.pop(ad, None)
            _anahtarlari_yaz(d)

    def _anahtar(self, ad):
        return (_anahtarlari_oku().get(ad) or {})

    # ---- uygunluk
    def kullanilabilir(self, ad, model=None):
        """(evet_mi, neden). model verilirse (anlama katmanı) sağlayıcı geneli dakikalık/günlük kilit yerine o modelin kendi
        kilidi denetlenir: Groq'ta sınırlar model başınadır; bir modelin dolması ötekileri kapatmamalı."""
        bilgi = SAGLAYICILAR.get(ad)
        if not bilgi:
            return False, "bilinmeyen sağlayıcı"
        a = self.saglayici_ayar(ad)
        if not a.get("acik"):
            return False, "kapalı"
        if a.get("odeme_engeli"):
            return False, "sağlayıcı ödeme istedi; güvenlik için kapatıldı"
        if bilgi["fatura_onayi"] and not a.get("faturasiz_onay"):
            return False, "ücretsiz plan / faturalandırma yok onayı verilmedi"
        if not self._anahtar(ad).get("anahtar"):
            return False, "anahtar girilmedi"
        if ad == "cloudflare" and not self._anahtar(ad).get("hesap"):
            return False, "Cloudflare hesap kimliği girilmedi"
        s = self._s(ad)
        if model:
            kalan = (self._model_bekle.get((ad, model)) or 0) - time.time()
            if kalan > 0:
                return False, f"{model}: hız/kota sınırı ({int(kalan) + 1} sn)"
        elif s.get("kota_doldu"):
            return False, "bugünkü ücretsiz kota doldu"
        elif (s.get("bekle_bitis") or 0) > time.time():
            return False, f"dakikalık hız sınırı ({int(s['bekle_bitis'] - time.time()) + 1} sn)"
        sinir = min(int(a.get("gunluk_sinir") or bilgi["arya_gunluk_sinir"]), bilgi["arya_gunluk_sinir"])
        if s.get("istek", 0) >= sinir:
            return False, f"ARYA'nın günlük sınırı ({sinir}) doldu"
        return True, ""

    def sirali(self):
        return [ad for ad in sorted(SAGLAYICILAR, key=lambda k: self.saglayici_ayar(k).get("sira") or SAGLAYICILAR[k]["sira"])
                if self.kullanilabilir(ad)[0]]

    def hazir_mi(self):
        return self.mod() != "kapali" and bool(self.sirali())

    def model(self, ad):
        m = (self.saglayici_ayar(ad).get("model") or SAGLAYICILAR[ad]["varsayilan_model"]).strip()
        return m

    @staticmethod
    def ucretsiz_model_mi(ad, model):
        """Sıfır ücret kuralı: OpenRouter'da yalnız ücretsiz model kimlikleri."""
        if ad == "openrouter":
            return model.endswith(":free") or model == "openrouter/free"
        return bool(model) and len(model) < 120

    # ---- istek
    def _adres(self, ad, yol):
        taban = SAGLAYICILAR[ad]["taban"]
        if "{hesap}" in taban:
            hesap = self._anahtar(ad).get("hesap") or ""
            if not re.fullmatch(r"[0-9a-f]{32}", hesap):
                raise BulutKapali("Cloudflare hesap kimliği geçersiz")
            taban = taban.replace("{hesap}", hesap)
        adres = taban + yol
        if not adres.startswith(IZINLI_KOKLER):
            raise BulutKapali("izin verilmeyen adres")
        return adres

    def _post(self, ad, govde, zaman_asimi=60):  # noqa: C901
        from . import ag
        ag.kontrol("bulut yapay zekâ")
        anahtar = self._anahtar(ad).get("anahtar")
        if not anahtar:
            raise BulutKapali("anahtar yok")
        istek = urllib.request.Request(self._adres(ad, "/chat/completions"), data=json.dumps(govde).encode("utf-8"),
                                       headers={"Authorization": f"Bearer {anahtar}", "Content-Type": "application/json",
                                                "User-Agent": "ARYA/6"}, method="POST")
        bas = time.time()
        try:
            with urllib.request.urlopen(istek, timeout=zaman_asimi) as c:
                # Toplam süre sınırı: yavaş akan cevap ARYA'yı (ve testleri) dakikalarca bekletmesin
                parcalar = []
                while True:
                    p_ = c.read(65536)
                    if not p_:
                        break
                    parcalar.append(p_)
                    if time.time() - bas > zaman_asimi * 1.5:
                        raise TimeoutError("toplam süre aşıldı")
                veri = json.loads(b"".join(parcalar).decode("utf-8") or "{}")
                basliklar = dict(c.headers.items())
                kod = c.status
        except urllib.error.HTTPError as e:
            kod = e.code
            basliklar = dict(e.headers.items()) if e.headers else {}
            try:
                govde_ = e.read().decode("utf-8", "ignore")[:600]
            except Exception:
                govde_ = ""
            raise _HttpHatasi(kod, govde_, basliklar, time.time() - bas)
        return veri, basliklar, kod, time.time() - bas

    def _get(self, ad, yol, zaman_asimi=20):
        from . import ag
        ag.kontrol("bulut yapay zekâ")
        anahtar = self._anahtar(ad).get("anahtar")
        if not anahtar:
            raise BulutKapali("anahtar yok")
        istek = urllib.request.Request(self._adres(ad, yol), headers={"Authorization": f"Bearer {anahtar}",
                                                                     "User-Agent": "ARYA/6"}, method="GET")
        try:
            with urllib.request.urlopen(istek, timeout=zaman_asimi) as c:
                return json.loads(c.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                g = e.read().decode("utf-8", "ignore")[:600]
            except Exception:
                g = ""
            raise _HttpHatasi(e.code, g, {}, 0)

    def model_listesi(self, ad):
        """Sağlayıcının bu anahtarla listelediği model kimlikleri (yalnız ad; metin gönderilmez)."""
        v = self._get(ad, "/models")
        return sorted({m.get("id") for m in (v.get("data") or []) if isinstance(m, dict) and m.get("id")})

    def tanila(self, ad):
        r = self._tanila(ad)
        if r.get("durum") != "tamam":
            self._hata(ad, r["mesaj"])
        return r

    def _tanila(self, ad):
        """Bağlantı sorununu ayırt eder: anahtar mı, model mi, hesap izni mi? Yalnız anonim 'Merhaba' gönderilir.
        Çalışan ücretsiz bir model bulunursa sağlayıcının modeli ona ayarlanır. Döner: {"durum", "mesaj", "model"}."""
        try:
            liste = self.model_listesi(ad)
        except _HttpHatasi as e:
            if e.kod in (401, 403):
                return {"durum": "anahtar", "mesaj": "Anahtar reddedildi (HTTP %d). Sağlayıcı sitesinden yeni anahtar oluşturup "
                                                     "panele yapıştır." % e.kod}
            return {"durum": "bilinmiyor", "mesaj": f"Model listesi alınamadı (HTTP {e.kod}). {saglayici_mesaji(e.govde)}".strip()}
        except BulutKapali:
            raise
        except Exception as e:
            return {"durum": "baglanti", "mesaj": f"Sağlayıcıya bağlanılamadı ({type(e).__name__})."}
        mevcut = self.model(ad)
        adaylar = [mevcut] + [m for m in SAGLAYICILAR[ad]["onerilen_modeller"] if m != mevcut]
        adaylar = [m for m in adaylar if not liste or m in liste]
        if liste:  # önerilenler bu hesapta yoksa hesabın kendi listesinden sohbet modelleri
            adaylar += [m for m in sohbet_adaylari(liste) if m not in adaylar]
        adaylar = adaylar[:4]
        if not adaylar:
            return {"durum": "model", "mesaj": f"Anahtar geçerli ({len(liste)} model listelendi) ama listede sohbet modeli "
                                                "tanıyamadım; panelden listedeki bir modeli seç.", "liste": liste[:40]}
        kodlar = {}
        for m in adaylar:
            if not self.ucretsiz_model_mi(ad, m):
                continue
            try:
                self._post(ad, {"model": m, "messages": [{"role": "user", "content": "Merhaba de."}], "max_tokens": 8,
                                "temperature": 0, "stream": False}, zaman_asimi=40)
            except _HttpHatasi as e:
                kodlar[m] = e.kod
                if e.kod in (402, 429):
                    self._http_hatasi(ad, e)
                    break
                continue
            except Exception as e:
                kodlar[m] = type(e).__name__
                continue
            if m != mevcut:
                self.saglayici_ayar(ad)["model"] = m
                self._ayar_kaydet()
            with self._kilit:
                self._s(ad).pop("son_hata", None)
                self._durum_yaz()
            return {"durum": "tamam", "model": m,
                    "mesaj": (f"Sorun modeldeydi: {mevcut} bu hesapta artık çalışmıyor; çalışan model {m} seçildi." if m != mevcut
                              else f"{m} çalışıyor.")}
        if kodlar and all(k == 410 for k in kodlar.values()):
            return {"durum": "hesap_izni", "mesaj": f"Anahtar geçerli (model listesi alındı: {len(liste)} model) ama denediğim "
                    f"{len(kodlar)} modelin hepsi HTTP 410 verdi. Sorun anahtarda ya da ARYA'da değil: NVIDIA hesabında sohbet "
                    "erişimi ('Public API Endpoints' izni) kapalı görünüyor. build.nvidia.com'da hesap/telefon doğrulamasını "
                    "kontrol et; olmazsa help@build.nvidia.com'a yaz. O zamana kadar Groq kullanılır.", "kodlar": kodlar}
        return {"durum": "model", "mesaj": "Denenen modeller çalışmadı: " + ", ".join(f"{m} ({k})" for m, k in kodlar.items()),
                "kodlar": kodlar}

    def sor(self, soru, sistem=None, azami=500, sicaklik=0.6, araclar=None, saglayici=None, gizlilik_onayli=False, model=None,
            bekle_429=True, zaman_asimi=60):
        """Bulut cevabı. Döner: {"metin", "saglayici", "model", "sure", "token": (giris, cikis), "arac_cagrilari"}.
        Uygun sağlayıcı yoksa ya da gizlilik süzgeci geçmezse BulutKapali (çağıran yerel modele döner)."""
        if not gizlilik_onayli:
            uygun, neden = gizlilik_denetimi(soru)
            if not uygun:
                raise BulutKapali(f"gizlilik: {neden}")
        adaylar = [saglayici] if saglayici else self.sirali()
        if not adaylar:
            raise BulutKapali("kullanılabilir ücretsiz bulut sağlayıcısı yok")
        son_hata = None
        acik_model = model if (model and saglayici) else None  # 6.2: anlama katmanı için model seçilebilir (yine ücretsiz denetimi)
        for ad in adaylar:
            ok, neden = self.kullanilabilir(ad, acik_model)
            if not ok:
                son_hata = neden
                continue
            model_ = acik_model
            model = model_ or self.model(ad)
            if not self.ucretsiz_model_mi(ad, model):
                self._hata(ad, "ücretsiz olmayan model seçili; istek gönderilmedi")
                son_hata = "ücretsiz olmayan model"
                continue
            govde = {"model": model, "messages": [{"role": "system", "content": sistem or GENEL_SISTEM},
                                                  {"role": "user", "content": soru}],
                     "max_tokens": int(azami), "temperature": sicaklik, "stream": False}
            if araclar:
                govde["tools"] = araclar
            if ad == "openrouter":
                govde["provider"] = {"data_collection": "deny"}  # veri toplayan ücretsiz uç noktaları kullanma
            # Düşünen modeller (Gemini 3, OpenRouter'ın ücretsiz modelleri) token bütçesini düşünmeye harcayıp BOŞ cevap
            # dönebiliyor: düşünmeyi kıs ve görünür cevaba pay bırak. Sağlayıcı bu alanı tanımazsa (400) alansız yeniden dene.
            ek = {}
            if ad == "gemini":
                ek = {"reasoning_effort": "low"}
            elif ad == "groq" and "gpt-oss" in model:  # 6.1 gerçek test: 60 tokenlik bütçe tamamen düşünmeye gidip cevap boş kaldı
                ek = {"reasoning_effort": "low", "include_reasoning": False}
            elif ad == "groq" and "qwen" in model:  # 6.2: Qwen düşünen model; düşünmeyi kapat (tanımazsa 400 → alansız tekrar)
                ek = {"reasoning_effort": "none", "reasoning_format": "hidden"}
            elif ad == "openrouter":
                ek = {"reasoning": {"effort": "low", "exclude": True}}
            if ek:
                govde.update(ek)
                # Groq dakikalık token sınırına istenen max_tokens da sayılabiliyor: Groq'ta bütçe katlanmaz
                govde["max_tokens"] = max(int(azami), 400) if ad == "groq" else max(int(azami) * 2, 900)
            try:
                try:
                    veri, basliklar, kod, sure = self._post(ad, govde, zaman_asimi=zaman_asimi)
                except _HttpHatasi as e:
                    if not (ek and e.kod == 400):
                        raise
                    for k_ in ek:
                        govde.pop(k_, None)
                    veri, basliklar, kod, sure = self._post(ad, govde, zaman_asimi=zaman_asimi)
            except _HttpHatasi as e:
                bekle = self.hiz_siniri_bekleme(e) if e.kod == 429 else None
                if acik_model:
                    # 6.2 kararlılık: modeli açıkça seçen çağrı (anlama katmanı) hatanın TÜRÜNE göre yalnız o modeli kilitler,
                    # beklemez; çağıran hemen sıradaki motora geçer. Sağlayıcının öteki modelleri ve öteki işler etkilenmez.
                    tur, sure_ = self._acik_model_hatasi(ad, model, e, bekle)
                    son_hata = BulutKapali(f"{SAGLAYICILAR[ad]['ad']} · {model}: {tur}", tur=tur, bekle=sure_)
                    continue
                if bekle is not None and bekle <= 15 and bekle_429:  # dakikalık sınır birkaç saniyede açılıyor: bir kez bekleyip aynı sağlayıcıyla dene
                    time.sleep(bekle + 0.5)
                    try:
                        veri, basliklar, kod, sure = self._post(ad, govde)
                        e = None
                    except _HttpHatasi as e2:
                        e = e2
                    except Exception:
                        e = _HttpHatasi(0, "", {}, 0)
                if e is not None:
                    self._http_hatasi(ad, e)
                    son_hata = f"{SAGLAYICILAR[ad]['ad']}: HTTP {e.kod}"
                    continue
            except BulutKapali:
                raise
            except Exception as e:
                zaman = isinstance(e, (TimeoutError, socket.timeout)) or "timed out" in str(e).lower() or \
                    isinstance(getattr(e, "reason", None), (TimeoutError, socket.timeout))
                self._hata(ad, f"{'zaman aşımı' if zaman else 'bağlantı hatası'}: {type(e).__name__}")
                if acik_model:
                    if zaman:  # yavaşlayan model kısa süre denenmez; kullanıcı beklemesin
                        with self._kilit:
                            self._model_bekle[(ad, model)] = time.time() + 20
                    son_hata = BulutKapali(f"{SAGLAYICILAR[ad]['ad']} · {model}: {'zaman_asimi' if zaman else 'baglanti'}",
                                           tur="zaman_asimi" if zaman else "baglanti")
                    self._kararlilik_olayi(ad, model, "zaman_asimi" if zaman else "baglanti", 20 if zaman else 0)
                    if zaman:
                        continue
                else:
                    son_hata = f"{SAGLAYICILAR[ad]['ad']}: bağlantı kurulamadı"
                try:
                    from . import ag
                    ag.sonuc(False)
                except Exception:
                    pass
                continue
            secim = ((veri.get("choices") if isinstance(veri, dict) else None) or [{}])[0]  # 6.2 (S08): dizi gelen yanıt
            mesaj = secim.get("message") or {} if isinstance(secim, dict) else {}
            icerik = mesaj.get("content") if isinstance(mesaj, dict) else None
            if isinstance(icerik, list):  # 6.2 (B23): bazı sağlayıcılar content'i parça listesi döndürür
                icerik = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in icerik)
            metin = (icerik or "").strip() if isinstance(icerik, str) else ""
            metin = re.sub(r"(?s)<think>.*?</think>", "", metin).strip()
            kullanim = (veri.get("usage") if isinstance(veri, dict) else None) or {}
            gt, ct = int(kullanim.get("prompt_tokens") or 0), int(kullanim.get("completion_tokens") or 0)
            if not metin and not mesaj.get("tool_calls"):  # boş cevap başarı sayılmaz; sıradaki sağlayıcıya / yerel modele geç
                self._hata(ad, f"boş cevap (model {ct} token harcadı ama görünür metin yok; büyük olasılıkla düşünmeye harcadı)")
                if acik_model:
                    with self._kilit:
                        self._model_bekle[(ad, model)] = time.time() + 30
                    son_hata = BulutKapali(f"{SAGLAYICILAR[ad]['ad']} · {model}: bos_cevap", tur="bos_cevap")
                    self._kararlilik_olayi(ad, model, "bos_cevap", 30)
                else:
                    son_hata = f"{SAGLAYICILAR[ad]['ad']}: boş cevap"
                continue
            self._basari(ad, model, sure, gt, ct, basliklar)
            return {"metin": metin, "saglayici": ad, "saglayici_adi": SAGLAYICILAR[ad]["ad"], "model": model,
                    "sure": round(sure, 2), "token": (gt, ct), "arac_cagrilari": mesaj.get("tool_calls") or []}
        if isinstance(son_hata, BulutKapali):
            raise son_hata
        if acik_model and son_hata and ("sınır" in str(son_hata) or "kota" in str(son_hata)):
            raise BulutKapali(str(son_hata), tur="dakika_siniri")
        raise BulutKapali(son_hata or "bulut cevap vermedi", tur="kapali" if son_hata else "diger")

    def _acik_model_hatasi(self, ad, model, e, bekle):
        """Modeli açıkça seçen çağrıda HTTP hatası: (tür, kilit saniyesi). Yalnız bu model kilitlenir.
        - 429 dakikalık/kayan pencere: API'nin bildirdiği süre (en çok 5 dk); süre yoksa 20 sn
        - 429 günlük kota: bildirilen süre (Groq TPD/RPD 'try again in 7m' der) ya da yoksa 1 saat — bütün gün DEĞİL
        - 500/502/503/504, 'overloaded/capacity': meşgul, 20 sn
        - 401/403: erişim yok, 6 saat; 404/410: model yok, 6 saat; 400: geçersiz istek, 1 saat; 402/ödeme: sağlayıcı kapanır"""
        g = (e.govde or "").lower()
        if e.kod == 429:
            tur = hata_turu_429(e.govde)
            sn = self._bildirilen_bekleme(e)
            if tur == "dakika_siniri":
                sure = min(sn if sn is not None else 20.0, 300.0)
            else:
                sure = min(sn, 24 * 3600) if sn is not None else 3600.0
        elif e.kod == 402 or re.search(r"insufficient (credits|balance|funds)|payment required|add credits", g):
            self._http_hatasi(ad, e)  # sağlayıcı ARYA'da kapatılır (ücret riski)
            return "odeme", None
        elif e.kod in (500, 502, 503, 504) or re.search(r"overload|capacity|unavailable|try again later", g):
            tur, sure = "mesgul", 20.0
        elif e.kod in (401, 403):
            tur, sure = "erisim", 6 * 3600.0
        elif e.kod in (404, 410):
            tur, sure = "erisim", 6 * 3600.0
        elif e.kod == 400:
            tur, sure = "gecersiz_istek", 3600.0
        else:
            tur, sure = "diger", 30.0
        with self._kilit:
            self._model_bekle[(ad, model)] = time.time() + sure
        self._hata(ad, f"HTTP {e.kod}: {model} — {tur} ({sure:.0f} sn bu model denenmeyecek)")
        self._kararlilik_olayi(ad, model, tur, sure)
        return tur, sure

    @staticmethod
    def _kararlilik_olayi(ad, model, tur, sure):
        try:
            from . import kararlilik
            kararlilik.olay("model_hatasi", saglayici=ad, model=model, tur=tur, sure=round(sure or 0))
        except Exception:
            pass

    @staticmethod
    def _bildirilen_bekleme(e):
        """API'nin bildirdiği bekleme (sn): Retry-After başlığı, 'try again in 1m2.5s', Gemini retryDelay. Yoksa None."""
        g = (e.govde or "").lower()
        ra = {k.lower(): v for k, v in (e.basliklar or {}).items()}.get("retry-after")
        try:
            if ra is not None:
                return max(0.5, float(ra))
        except ValueError:
            pass
        m = re.search(r"(?:try again|retry) in (?:(\d+)h)?(?:(\d+)m(?!s))?(\d+(?:\.\d+)?)(ms|s)\b", g)
        if m:
            return max(0.5, int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 +
                       float(m.group(3)) / (1000 if m.group(4) == "ms" else 1))
        m = re.search(r'"retrydelay"\s*:\s*"(\d+(?:\.\d+)?)s"', g)
        return max(0.5, float(m.group(1))) if m else None

    def model_kilidi(self, ad, model):
        """Bu model kaç saniye daha denenmeyecek (0 = kullanılabilir)."""
        return max(0.0, (self._model_bekle.get((ad, model)) or 0) - time.time())

    # ---- kayıt (metin YOK)
    def _basari(self, ad, model, sure, gt, ct, basliklar):
        with self._kilit:
            s = self._s(ad)
            s["istek"] = s.get("istek", 0) + 1
            s["giris_token"] = s.get("giris_token", 0) + gt
            s["cikis_token"] = s.get("cikis_token", 0) + ct
            s["son_basari"] = dt.datetime.now().isoformat(timespec="seconds")
            s["son_model"] = model
            s["son_sure"] = round(sure, 2)
            kalan = {k: v for k, v in basliklar.items() if k.lower().startswith("x-ratelimit-")}
            if kalan:
                s["saglayici_sinir"] = {k.lower(): v for k, v in list(kalan.items())[:8]}
            self._durum_yaz()
        log.info("Bulut YZ: %s · %s · %.1f sn · %d/%d token", ad, model, sure, gt, ct)

    def _hata(self, ad, aciklama):
        with self._kilit:
            s = self._s(ad)
            s["son_hata"] = aciklama[:420]
            s["son_hata_zamani"] = dt.datetime.now().isoformat(timespec="seconds")
            self._durum_yaz()
        log.warning("Bulut YZ hatası: %s · %s", ad, aciklama[:120])

    @staticmethod
    def hiz_siniri_bekleme(e):
        """429 cevabı geçici (dakikalık / kayan pencere) sınırsa beklenecek saniye; gerçekten günlük kota ise None.
        6.1: Groq'un dakikalık sınır mesajı 'billing' içerdiği için ödeme sanılmıştı.
        6.2 denetimi (B17): Gemini 'PerMinute'/'retry in 41.2s', NVIDIA'nın yalın 429'u ve Groq 'try again in 450ms' / '6m28.8s'
        gün boyu kapatma sayılıyordu. Kural: gövdede ya da Retry-After'da BEKLEME SÜRESİ varsa o kadar beklenir (15 dk'ya
        kadar); süre yoksa ve açıkça günlük denmiyorsa dakikalık kabul edilir."""
        g = (e.govde or "").lower()
        sn = None
        ra = {k.lower(): v for k, v in (e.basliklar or {}).items()}.get("retry-after")
        try:
            sn = float(ra) if ra is not None else None
        except ValueError:
            sn = None
        m = re.search(r"(?:try again|retry) in (?:(\d+)h)?(?:(\d+)m(?!s))?(\d+(?:\.\d+)?)(ms|s)\b", g)
        if sn is None and m:
            deger = float(m.group(3)) / (1000 if m.group(4) == "ms" else 1)
            sn = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + deger
        if sn is None:
            m = re.search(r'"retrydelay"\s*:\s*"(\d+(?:\.\d+)?)s"', g)  # Gemini RetryInfo
            if m:
                sn = float(m.group(1))
        dakika = re.search(r"per[ _-]?minute|perminute|\(rpm\)|\(tpm\)|requests per min", g)
        gunluk = re.search(r"per[ _-]?day|perday|\(rpd\)|\(tpd\)|daily (limit|quota)|günlük", g)
        if sn is not None:
            return max(0.5, sn) if sn <= 900 else None  # 15 dakikadan uzun bekleme: bugünlük kapalı say
        if gunluk and not dakika:
            return None
        return 20.0  # süre yok, günlük de denmiyor (NVIDIA yalın 429): dakikalık kabul

    def _http_hatasi(self, ad, e):
        g = (e.govde or "").lower()
        if e.kod == 429:  # hız/kota sınırı: ödeme talebi DEĞİL (gövdedeki 'upgrade / billing' reklamı ücret sayılmaz)
            sn = self.hiz_siniri_bekleme(e)
            with self._kilit:
                if sn is None:
                    self._s(ad)["kota_doldu"] = True
                else:
                    self._s(ad)["bekle_bitis"] = time.time() + min(sn, 900)
            self._hata(ad, "HTTP 429: günlük ücretsiz kota doldu — bugün sıradaki sağlayıcıya geçiliyor" if sn is None else
                       f"HTTP 429: dakikalık hız sınırı — {sn:.0f} sn sonra yeniden kullanılır")
            return
        if e.kod == 402 or re.search(r"insufficient (credits|balance|funds)|payment required|add credits|"
                                     r"purchase credits|negative balance|credit balance is too low", g):
            self.saglayici_ayar(ad)["odeme_engeli"] = True
            self._ayar_kaydet()
            self._hata(ad, f"HTTP {e.kod}: sağlayıcı ödeme/kredi istedi — sağlayıcı ARYA'da kapatıldı (ücret riski)")
            return
        if e.kod in (401, 403):
            self._hata(ad, f"HTTP {e.kod}: anahtar geçersiz ya da yetkisiz")
            return
        ayrinti = saglayici_mesaji(e.govde)
        if e.kod == 404:
            self._hata(ad, "HTTP 404: model bulunamadı ya da hesaba açık değil" + (f" — {ayrinti}" if ayrinti else ""))
            return
        if e.kod == 410:
            self._hata(ad, "HTTP 410: sağlayıcı bu modeli ya da hesabın sohbet erişimini kapatmış" + (f" — {ayrinti}" if ayrinti else ""))
            return
        self._hata(ad, f"HTTP {e.kod}: sağlayıcı hatası" + (f" — {ayrinti}" if ayrinti else ""))

    def _ayar_kaydet(self):
        try:
            from .yollar import ayarlari_kaydet
            ayarlari_kaydet(self.ayar)
        except Exception:
            pass

    # ---- panel özeti (anahtar ve metin içermez)
    def ozet(self):
        d = _anahtarlari_oku()
        liste = []
        for ad, b in sorted(SAGLAYICILAR.items(), key=lambda x: x[1]["sira"]):
            a = self.saglayici_ayar(ad)
            s = self._s(ad)
            ok, neden = self.kullanilabilir(ad)
            liste.append({"ad": ad, "baslik": b["ad"], "acik": bool(a.get("acik")), "anahtar_var": bool((d.get(ad) or {}).get("anahtar")),
                          "hesap_var": bool((d.get(ad) or {}).get("hesap")), "model": self.model(ad),
                          "onerilen": b["onerilen_modeller"], "kullanilabilir": ok, "neden": neden, "kosul": b["kosul"],
                          "egitim": b["egitim"], "fatura_onayi_gerekli": b["fatura_onayi"],
                          "faturasiz_onay": bool(a.get("faturasiz_onay")), "odeme_engeli": bool(a.get("odeme_engeli")),
                          "gunluk_sinir": min(int(a.get("gunluk_sinir") or b["arya_gunluk_sinir"]), b["arya_gunluk_sinir"]),
                          "bugun": {k: s.get(k) for k in ("istek", "giris_token", "cikis_token", "kota_doldu")},
                          "saglayici_sinir": s.get("saglayici_sinir"), "son_hata": s.get("son_hata"),
                          "son_hata_zamani": s.get("son_hata_zamani"), "son_basari": s.get("son_basari"),
                          "anahtar_adresi": b["anahtar_adresi"]})
        return {"mod": self.mod(), "saglayicilar": liste, "testler": self.durum.get("testler", [])[-3:]}


_SOHBET_DISI = re.compile(r"(?i)embed|rerank|retriev|guard|safety|reward|vision|[-/]vl\b|-vl-|ocr|parse|clip|asr|tts|whisper|audio|"
                         r"speech|image|diffusion|flux|sdxl|stable|ingest|pii|detect|classif|segment|cosmos|bge|e5-|nv-embed|imagen|veo|"
                         r"native-audio|live-|computer-use|robotics|aqa|"
                         r"paligemma|kosmos|fuyu|neva|vila|deplot|cuopt|molmo|grounding|topic|content-safety")
_SOHBET_TERCIH = [r"gpt-oss-120b", r"nemotron.*super", r"nemotron.*ultra", r"qwen3.*(instruct|a\d+b|\d{2,3}b)", r"llama-?4|llama-3\.[3-9].*(70b|405b)",
                  r"gemini-?\d+(\.\d+)?-(flash|pro)(?!-(image|tts|live|lite))", r"glm-\d", r"kimi", r"deepseek", r"mistral-(large|medium)|mixtral", r"gemma-?[34]", r"gpt-oss-20b",
                  r"instruct|chat|-it\b"]


def sohbet_adaylari(liste, azami=6):
    """Sağlayıcının model listesinden sohbet için uygun görünenleri tercih sırasına dizer (ad tahmini; ölçüm değil)."""
    uygun = [m for m in liste if not _SOHBET_DISI.search(m)]
    sirali = []
    for desen in _SOHBET_TERCIH:
        for m in uygun:
            if m not in sirali and re.search(desen, m, re.I) and not re.search(r"(?i)coder|math|flash-lite", m):
                sirali.append(m)
    return sirali[:azami]


def saglayici_mesaji(govde):
    """Sağlayıcının hata gövdesinden kısa, anahtar içermeyen açıklama."""
    if not govde:
        return ""
    try:
        v = json.loads(govde)
        m = v.get("detail") or v.get("message") or (v.get("error") or {}).get("message") if isinstance(v, dict) else ""
        if isinstance(v, dict) and isinstance(v.get("error"), str):
            m = v["error"]
        m = m if isinstance(m, str) else json.dumps(m, ensure_ascii=False)
    except Exception:
        m = re.sub(r"<[^>]+>", " ", govde)
    m = re.sub(r"(?i)(nvapi-|gsk_|sk-or-|sk-|bearer\s+)[\w\-.]+", "[gizlendi]", m or "")
    return " ".join(m.split())[:160]


class _HttpHatasi(Exception):
    def __init__(self, kod, govde, basliklar, sure):
        super().__init__(f"HTTP {kod}")
        self.kod, self.govde, self.basliklar, self.sure = kod, govde, basliklar, sure


# ---------------------------------------------------------------- Karşılaştırmalı test (anonim Türkçe örnekler)
TEST_ORNEKLERI = [
    {"ad": "Fikir", "soru": "Küçük bir mahalle kafesi için hafta sonu daha çok ziyaretçi çekecek 3 kısa kampanya fikri yaz.",
     "olcut": lambda m: len(re.findall(r"(?m)^\s*(?:\d+[.)]|[-•*])", m)) >= 3},
    {"ad": "Akıl yürütme", "soru": "Bir işin 3 kişiyle 12 günde bittiğini varsay. Aynı hızda 4 kişi kaç günde bitirir? "
                                   "Yalnız sayıyı ve tek cümle açıklama yaz.", "olcut": lambda m: bool(re.search(r"\b9\b", m))},
    {"ad": "Dil", "soru": "Şu cümleyi resmî ve kibar bir e-posta cümlesine çevir: 'Dosyayı yarına kadar atarsan iyi olur.'",
     "olcut": lambda m: bool(re.search(r"(?i)rica|iletebilir|gönderebilir|mümkünse", m))},
    {"ad": "Özet", "soru": "Şu metni tek cümleyle özetle: 'Belediye, yaz aylarında parklarda akşam konserleri düzenleyecek. "
                           "Etkinlikler ücretsiz olacak ve her cumartesi saat 20.00'de başlayacak. Program sitede duyurulacak.'",
     "olcut": lambda m: bool(re.search(r"(?i)konser", m)) and len(m) < 400},
    {"ad": "Plan", "soru": "Yeni bir web sitesi yayına almadan önce kontrol edilmesi gereken 5 maddelik kısa bir liste yaz.",
     "olcut": lambda m: len(re.findall(r"(?m)^\s*(?:\d+[.)]|[-•*])", m)) >= 5},
]
TEST_ARACI = [{"type": "function", "function": {
    "name": "hava_durumu", "description": "Bir şehrin hava durumunu getirir.",
    "parameters": {"type": "object", "properties": {"sehir": {"type": "string"}}, "required": ["sehir"]}}}]


def turkce_oran(m):
    harf = re.findall(r"[a-zçğıöşü]", (m or "").lower())
    return round(sum(1 for h in harf if h in "çğıöşü") / max(1, len(harf)), 3)


def karsilastirmali_test(bulut, yerel_sor=None, saglayicilar=None):
    """Her açık sağlayıcıda (ve istenirse yerel modelde) aynı anonim Türkçe örnekleri çalıştırır.
    Döner: {"zaman", "sonuclar": [{"motor", "ornek", "basarili", "olcut", "sure", "token", "turkce", "hata"}], "ozet"}.
    Örnekler kişisel/şirket bilgisi içermez; gizlilik süzgecinden yine de geçirilir."""
    sonuclar = []
    adlar = saglayicilar or [ad for ad in SAGLAYICILAR if bulut.kullanilabilir(ad)[0]]
    kayit = {"zaman": dt.datetime.now().isoformat(timespec="seconds"), "sonuclar": sonuclar, "ozet": {}, "suruyor": True}
    bulut.durum.setdefault("testler", []).append(kayit)
    bulut.durum["testler"] = bulut.durum["testler"][-5:]

    def ara_kaydet():  # her sağlayıcıdan sonra: test yarıda kalsa da sonuçlar kaybolmasın
        kayit["ozet"] = _test_ozeti(sonuclar)
        with bulut._kilit:
            bulut._durum_yaz()

    for ad in adlar:
        model_degisti = False
        for o in TEST_ORNEKLERI:
            kay = {"motor": ad, "ornek": o["ad"]}
            try:
                r = bulut.sor(o["soru"], azami=350, sicaklik=0.3, saglayici=ad)
                kay.update(basarili=True, olcut=bool(o["olcut"](r["metin"])), sure=r["sure"], token=r["token"][1],
                           turkce=turkce_oran(r["metin"]), model=r["model"], uzunluk=len(r["metin"]))
            except Exception as e:
                kay.update(basarili=False, hata=str(e)[:160])
                if not model_degisti and re.search(r"HTTP (404|410)", str(e)):  # model kaldırılmış: hesabın listesinden çalışanı bul
                    model_degisti = True
                    try:
                        t = bulut.tanila(ad)
                        kay["tani"] = t.get("mesaj", "")[:200]
                        if t.get("durum") == "tamam":
                            r = bulut.sor(o["soru"], azami=350, sicaklik=0.3, saglayici=ad)
                            kay.update(basarili=True, hata=None, olcut=bool(o["olcut"](r["metin"])), sure=r["sure"], token=r["token"][1],
                                       turkce=turkce_oran(r["metin"]), model=r["model"], uzunluk=len(r["metin"]))
                    except Exception as e2:
                        kay["tani"] = str(e2)[:120]
            sonuclar.append(kay)
            if not kay.get("basarili") and re.search(r"kota|HTTP (401|403|404|410)|anahtar", str(kay.get("hata", ""))):
                break  # aynı hatayı 5 kez tekrarlama
        kay = {"motor": ad, "ornek": "Araç çağırma"}
        try:
            r = bulut.sor("Ankara'da hava nasıl? Gerekirse aracı kullan.", azami=200, sicaklik=0, saglayici=ad, araclar=TEST_ARACI)
            ac = r["arac_cagrilari"]
            dogru = bool(ac) and ac[0].get("function", {}).get("name") == "hava_durumu" and \
                "ankara" in (ac[0].get("function", {}).get("arguments") or "").replace("İ", "i").replace("\\u0130", "i").lower()
            kay.update(basarili=True, olcut=dogru, sure=r["sure"], token=r["token"][1], model=r["model"])
        except Exception as e:
            kay.update(basarili=False, hata=str(e)[:160])
        sonuclar.append(kay)
        ara_kaydet()
    if yerel_sor:
        for o in TEST_ORNEKLERI:
            kay = {"motor": "yerel", "ornek": o["ad"]}
            try:
                bas = time.time()
                metin, _ = yerel_sor(o["soru"])
                kay.update(basarili=bool(metin), olcut=bool(metin) and bool(o["olcut"](metin)), sure=round(time.time() - bas, 1),
                           turkce=turkce_oran(metin or ""), model="yerel", uzunluk=len(metin or ""))
            except Exception as e:
                kay.update(basarili=False, hata=str(e)[:160])
            sonuclar.append(kay)
            if not kay.get("basarili"):
                break  # yerel model cevap vermiyorsa diğer örneklerde de bekletme
    kayit["ozet"] = _test_ozeti(sonuclar)
    kayit.pop("suruyor", None)
    with bulut._kilit:
        bulut._durum_yaz()
    return kayit


def _test_ozeti(sonuclar):
    ozet = {}
    for k in sonuclar:
        o = ozet.setdefault(k["motor"], {"basarili": 0, "olcut": 0, "toplam": 0, "sure": []})
        o["toplam"] += 1
        o["basarili"] += 1 if k.get("basarili") else 0
        o["olcut"] += 1 if k.get("olcut") else 0
        if k.get("sure") is not None:
            o["sure"].append(k["sure"])
    for o in ozet.values():
        o["ort_sure"] = round(sum(o["sure"]) / len(o["sure"]), 2) if o["sure"] else None
        del o["sure"]
    return ozet
