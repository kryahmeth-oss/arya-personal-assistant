"""Hassas verilerin korunması.

Politika:
- Banka/kart şifresi, kart numarası, CVV, PIN, tek kullanımlık doğrulama kodu gibi FİNANSAL KİMLİK DOĞRULAMA
  bilgileri ARYA'nın hiçbir yerine kaydedilmez (bunlar için ayrı şifre kasası kullanılır).
- Diğer hassas değerler (Wi-Fi şifresi, IBAN, kimlik no...) hafıza notlarında maskelenir; asıl metin Windows
  DPAPI ile (bu Windows kullanıcısına ve ARYA'ya bağlı) şifrelenerek saklanır. Görev, fikir ve proje notlarında
  hassas kısım hiç saklanmaz, yalnızca maskeli metin kalır.
- Şifreleme yapılamıyorsa düz metne düşülmez: kayıt yapılmaz (SifrelemeHatasi).
- Windows dışında DPAPI yoktur. 'test:' kodlaması yalnızca ARYA_TEST_SIFRELEME=1 ortam değişkeniyle, otomatik
  testler için açılır; base64'tür, şifreleme DEĞİLDİR ve gizlilik sağladığı iddia edilmez.
- Taşınabilir dışa aktarma için parola tabanlı şifreleme: scrypt (n=2^15, r=8, p=1) ile anahtar türetme,
  HMAC-SHA256 tabanlı sayaç modu (PRF-CTR) ile şifreleme ve HMAC-SHA256 ile bütünlük (encrypt-then-MAC).
  Yalnızca Python standart kütüphanesi (hashlib, hmac, secrets) kullanılır."""

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets

from .turkce import sade

log = logging.getLogger("arya.guvenlik")

MASKE = "••••"
ENTROPI = b"ARYA-2 hassas veri"


class SifrelemeHatasi(Exception):
    """Şifreleme yapılamadı; içerik kaydedilmemeli."""


class HassasVeriReddedildi(Exception):
    """Finansal kimlik doğrulama bilgisi: ARYA saklamaz."""

    def __init__(self, mesaj=None):
        super().__init__(mesaj or ("Banka ya da kart şifresi, kart numarası, CVV, PIN ve doğrulama kodları gibi "
                                   "finansal giriş bilgilerini ARYA'ya kaydetmiyorum. Bunlar için şifre kasanı kullan."))


# ---------------------------------------------------------------- Tespit
HASSAS_KALIP = re.compile(
    r"\b(şifre(?:si|sı|m|n)?|sifre(?:si|m|n)?|parola(?:sı|si|m|n)?|password|pin(?: kodu| kodum)?|iban|"
    r"hesap numaras[ıi]|kart numaras[ıi]|cvv|cvc|tc kimlik(?: numaras[ıi])?|kimlik numaras[ıi]|"
    r"doğrulama kodu|dogrulama kodu|tek kullanımlık (?:şifre|kod))\b\s*[:=]?\s*", re.I)
# Anahtar sözcükten sonra gelen ilk sözcük fiil/soru gibiyse ortada gizlenecek bir değer yoktur
_FIIL_EK = re.compile(r"(d[ıiuü]m|t[ıiuü]m|d[ıiuü]k|t[ıiuü]k|d[ıiuü]|t[ıiuü]|m[ıi]ş|m[uü]ş|yor\w*|acak|ecek|mel[ıi]|mal[ıi]|"
                      r"[ıiuü]yor\w*|ebil\w*|abil\w*)$")
_DEGERSIZ = {"ne", "nedir", "neydi", "nerede", "kac", "kaçtı", "hangisi", "lazim", "lazım", "gerekli", "yok", "var",
             "degistir", "değiştir", "unuttum", "kaydet", "sifirla", "sıfırla", "yenile", "olustur", "oluştur", "mi",
             "mı", "mu", "mü", "ile", "icin", "için", "ve", "de", "da"}
_FINANS_SOZ = re.compile(
    r"(banka\w*|kart\w*|kredi kart\w*|bankamatik|atm|internet bankac\w*|mobil (?:şube|sube|bankac\w*)|"
    r"hesap)\s+(şifre\w*|sifre\w*|parola\w*|pin\w*)|"
    r"\b(cvv|cvc|güvenlik kodu|guvenlik kodu)\b|"
    r"\b(tek kullanımlık|tek kullanimlik|sms|otp)\s*(şifre\w*|sifre\w*|kod\w*)|"
    r"\b(doğrulama|dogrulama|onay) kodu\b\s*[:=]?\s*\d", re.I)


def _luhn(rakamlar):
    t, cift = 0, False
    for c in reversed(rakamlar):
        d = int(c)
        if cift:
            d = d * 2 - 9 if d > 4 else d * 2
        t += d
        cift = not cift
    return t % 10 == 0


def kart_numarasi_var(metin):
    for m in re.finditer(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", metin or ""):
        r = re.sub(r"\D", "", m.group(0))
        if 13 <= len(r) <= 19 and _luhn(r):
            return True
    return False


def finansal_kimlik_mi(metin):
    """Banka/kart giriş bilgisi, kart numarası, CVV, OTP/doğrulama kodu içeriyor mu?"""
    m = metin or ""
    return bool(_FINANS_SOZ.search(m)) or kart_numarasi_var(m)


# IBAN (boşluklu ya da bitişik), örnek biçim: TR00 0000 0000 0000 0000 0000 00
IBAN_KALIP = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,4})?\b")


def maskele(metin):
    """('misafir Wi-Fi şifresi ••••', True) ya da (metin, False). Değer yoksa ('şifremi değiştirdim') maskelemez.
    IBAN nerede geçerse geçsin tamamı gizlenir; anahtar sözcükten sonraki sayısal değer bütünüyle gizlenir."""
    metin = metin or ""
    iban_var = bool(IBAN_KALIP.search(metin))
    if iban_var:
        metin = IBAN_KALIP.sub(MASKE, metin)
    sonuc, gizlendi = _anahtar_maskele(metin)
    return sonuc, gizlendi or iban_var


def _anahtar_maskele(metin):
    m = HASSAS_KALIP.search(metin or "")
    if not m:
        return metin, False
    once = metin[:m.end()].rstrip()
    sonra = metin[m.end():].strip()
    if not sonra:
        return metin, False
    ilk = sonra.split()[0].strip(".,;!?")
    ilk_s = sade(ilk)
    acik_atama = bool(re.search(r"[:=]\s*$", metin[:m.end()]))
    if not acik_atama and (ilk_s in _DEGERSIZ or (ilk.isalpha() and ilk.islower() and _FIIL_EK.search(ilk_s))):
        return metin, False
    if ilk == MASKE or ilk.startswith(MASKE):
        return metin, True  # değer (ör. IBAN) zaten gizlendi
    parcalar = sonra.split()
    i = 1
    if re.fullmatch(r"[\d\-./]+", ilk):  # "pin 12 34", "kod 123 456": ardışık sayı grupları da değerin parçası
        while i < len(parcalar) and re.fullmatch(r"[\d\-./]+[.,;]?", parcalar[i]):
            i += 1
    kalan = " ".join(parcalar[i:])
    return f"{once} {MASKE}" + (f" {kalan}" if kalan else ""), True  # yalnızca değer gizlenir, cümlenin geri kalanı kalır


def hassas_metin_mi(metin):
    return maskele(metin)[1] or finansal_kimlik_mi(metin)


def koru_metin(metin):
    """Görev, fikir, proje notu gibi alanlar için: finansal bilgi → reddet; diğer hassas değer → maskele
    (asıl değer saklanmaz). Dönüş: (saklanacak_metin, maskelendi_mi)."""
    if finansal_kimlik_mi(metin):
        raise HassasVeriReddedildi()
    return maskele(metin)


# ---------------------------------------------------------------- DPAPI (Windows)
def dpapi_var():
    return os.name == "nt"


def _dpapi(veri, coz=False, entropi=ENTROPI):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PBLOB = ctypes.POINTER(BLOB)
    imza = [PBLOB, wintypes.LPCWSTR, PBLOB, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, PBLOB]
    crypt32.CryptProtectData.argtypes = imza
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [PBLOB, ctypes.POINTER(wintypes.LPWSTR)] + imza[2:]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    def blob(b):
        tampon = (ctypes.c_ubyte * max(1, len(b))).from_buffer_copy(b or b"\0")
        return BLOB(len(b), ctypes.cast(tampon, ctypes.POINTER(ctypes.c_ubyte))), tampon

    giris, _t1 = blob(veri)
    ek, _t2 = blob(entropi) if entropi else (None, None)
    cikis = BLOB()
    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if coz:
        ok = crypt32.CryptUnprotectData(ctypes.byref(giris), None, ctypes.byref(ek) if ek else None, None, None,
                                        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(cikis))
    else:
        ok = crypt32.CryptProtectData(ctypes.byref(giris), "ARYA", ctypes.byref(ek) if ek else None, None, None,
                                      CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(cikis))
    if not ok:
        raise SifrelemeHatasi(f"Windows DPAPI {'çözme' if coz else 'şifreleme'} başarısız (hata {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(cikis.pbData, cikis.cbData)
    finally:
        if cikis.pbData:
            kernel32.LocalFree(ctypes.cast(cikis.pbData, ctypes.c_void_p))


def _test_izinli():
    return os.environ.get("ARYA_TEST_SIFRELEME") == "1"


def sifrele(metin):
    """Metni şifreler. Şifreleyemezse SifrelemeHatasi fırlatır (asla düz metin döndürmez)."""
    veri = (metin or "").encode("utf-8")
    if dpapi_var():
        try:
            return "dpapi2:" + base64.b64encode(_dpapi(veri)).decode("ascii")
        except SifrelemeHatasi:
            raise
        except Exception as e:
            raise SifrelemeHatasi(f"DPAPI kullanılamadı: {type(e).__name__}") from e
    if _test_izinli():
        return "test:" + base64.b64encode(veri).decode("ascii")  # şifreleme DEĞİL — yalnızca test
    raise SifrelemeHatasi("Bu sistemde güvenli şifreleme (DPAPI) yok")


def coz(paket):
    if not paket:
        return None
    tur, _, govde = paket.partition(":")
    ham = base64.b64decode(govde)
    if tur == "dpapi2":
        return _dpapi(ham, coz=True).decode("utf-8")
    if tur == "dpapi":  # ilk ARYA 2 sürümü (entropisiz)
        return _dpapi(ham, coz=True, entropi=None).decode("utf-8")
    if tur == "test":
        if not _test_izinli():
            raise SifrelemeHatasi("Test kodlaması üretimde kabul edilmez")
        return ham.decode("utf-8")
    raise SifrelemeHatasi("Bilinmeyen şifreleme biçimi")


def sifreleme_durumu():
    if dpapi_var():
        return {"yontem": "Windows DPAPI (kullanıcıya özel)", "gercek_sifreleme": True}
    if _test_izinli():
        return {"yontem": "test kodlaması (base64) — şifreleme değil", "gercek_sifreleme": False}
    return {"yontem": "yok — hassas kayıtlar reddedilir", "gercek_sifreleme": False}


def dpapi_paketle(veri: bytes) -> bytes:
    """Yedek gibi büyük verileri DPAPI ile şifreler (bu Windows hesabında açılabilir)."""
    if dpapi_var():
        return b"ARYADP1\n" + _dpapi(veri)
    if _test_izinli():
        return b"ARYATS1\n" + base64.b64encode(veri)
    raise SifrelemeHatasi("Bu sistemde DPAPI yok")


def dpapi_ac(paket: bytes) -> bytes:
    if paket.startswith(b"ARYADP1\n"):
        return _dpapi(paket[8:], coz=True)
    if paket.startswith(b"ARYATS1\n") and _test_izinli():
        return base64.b64decode(paket[8:])
    raise SifrelemeHatasi("Bu bir ARYA şifreli yedeği değil ya da bu sistemde açılamaz")


# ---------------------------------------------------------------- Parolalı taşınabilir şifreleme
_BASLIK = b"ARYAPW1\n"
_N, _R, _P = 2 ** 15, 8, 1


def _anahtarlar(parola, tuz, n=_N, r=_R, p=_P):
    k = hashlib.scrypt(parola.encode("utf-8"), salt=tuz, n=n, r=r, p=p, maxmem=128 * 1024 * 1024, dklen=64)
    return k[:32], k[32:]


def _akis(anahtar, nonce, uzunluk):
    blok = []
    for i in range((uzunluk + 31) // 32):
        blok.append(hmac.digest(anahtar, nonce + i.to_bytes(8, "big"), "sha256"))
    return b"".join(blok)[:uzunluk]


def _xor(a, b):
    if not a:
        return b""
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def parola_ile_sifrele(veri: bytes, parola: str) -> bytes:
    if not parola or len(parola) < 8:
        raise ValueError("Parola en az 8 karakter olmalı")
    tuz, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    k_sif, k_mac = _anahtarlar(parola, tuz)
    sifreli = _xor(veri, _akis(k_sif, nonce, len(veri)))
    ust = _BASLIK + tuz + nonce + _N.to_bytes(4, "big") + bytes([_R, _P])
    etiket = hmac.digest(k_mac, ust + sifreli, "sha256")
    return ust + sifreli + etiket


def parola_ile_coz(paket: bytes, parola: str) -> bytes:
    if not paket.startswith(_BASLIK) or len(paket) < len(_BASLIK) + 16 + 16 + 6 + 32:
        raise ValueError("Bu bir ARYA taşınabilir dışa aktarma dosyası değil")
    i = len(_BASLIK)
    tuz, nonce = paket[i:i + 16], paket[i + 16:i + 32]
    n = int.from_bytes(paket[i + 32:i + 36], "big")
    r, p = paket[i + 36], paket[i + 37]
    ust, govde, etiket = paket[:i + 38], paket[i + 38:-32], paket[-32:]
    k_sif, k_mac = _anahtarlar(parola, tuz, n, r, p)
    if not hmac.compare_digest(etiket, hmac.digest(k_mac, ust + govde, "sha256")):
        raise ValueError("Parola yanlış ya da dosya bozulmuş")
    return _xor(govde, _akis(k_sif, nonce, len(govde)))


def oz_dogrulama():
    """Windows doğrulama modu için: DPAPI ve parolalı şifreleme gidiş-dönüş testi (veri saklamaz)."""
    sonuc = {"durum": sifreleme_durumu()}
    ornek = "ARYA doğrulama " + secrets.token_hex(8)
    try:
        p = sifrele(ornek)
        sonuc["dpapi_sifrele"] = p.split(":")[0]
        sonuc["dpapi_gidis_donus"] = coz(p) == ornek
        sonuc["duz_metin_yok"] = ornek not in p
        buyuk = os.urandom(300_000)
        sonuc["buyuk_veri"] = dpapi_ac(dpapi_paketle(buyuk)) == buyuk
    except Exception as e:
        sonuc["dpapi_hata"] = f"{type(e).__name__}: {e}"
    try:
        paket = parola_ile_sifrele(b"deneme verisi" * 100, "dogrulama-parolasi")
        sonuc["parola_gidis_donus"] = parola_ile_coz(paket, "dogrulama-parolasi") == b"deneme verisi" * 100
        try:
            parola_ile_coz(paket, "yanlis-parola-123")
            sonuc["yanlis_parola_reddedildi"] = False
        except ValueError:
            sonuc["yanlis_parola_reddedildi"] = True
    except Exception as e:
        sonuc["parola_hata"] = f"{type(e).__name__}: {e}"
    return sonuc
