"""İlk açılışta veritabanına eklenen başlangıç bilgileri.

COMMUNITY AKTARIM NOTU: Kişisel ARYA'da burada kullanıcının kendi projeleri, kurum bilgileri ve kişisel kayıtları
vardı. Aktarım paketinde bütün başlangıç verileri BOŞALTILDI. Community sürümünde ilk açılış tamamen boş
başlamalıdır; isterseniz yalnızca genel, kişisel olmayan örnekler ekleyin."""

KAYNAK = "Başlangıç verisi"

# (ad, kategori, alan, kurum, ana anahtar kelimeler, yardımcı anahtar kelimeler)
PROJELER = []

ACIKLAMALAR = {}

# (kategori, başlık, içerik, öncelik, proje adı)
KAYITLAR = []


def tohumla(v):
    """Veritabanı boşsa başlangıç verilerini ekler (bir kez)."""
    if v.meta("tohum_eklendi"):
        return False
    from .veri import simdi
    adlar = {}
    for ad, kategori, alan, kurum, ana, yardimci in PROJELER:
        pid = v.ekle("projeler", ad=ad, kategori=kategori, alan=alan, kurum=kurum, durum="belirsiz",
                     aciklama=ACIKLAMALAR.get(ad), anahtar_kelimeler={"ana": ana, "yardimci": yardimci},
                     kaynak=KAYNAK, baslangic=None)
        adlar[ad] = pid
    for kategori, baslik, icerik, oncelik, proje in KAYITLAR:
        v.ekle("kayitlar", kategori=kategori, baslik=baslik, icerik=icerik, oncelik=oncelik,
               proje_id=adlar.get(proje), alan="kisisel" if kategori == "kisisel" else "is",
               kaynak=KAYNAK, dogrulama="kullanici")
    v.meta_yaz("tohum_eklendi", simdi())
    return True
