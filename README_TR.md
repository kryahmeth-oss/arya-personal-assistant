# ARYA Community Edition

**Senin bilgisayarın. Senin asistanın. Senin kontrolün.**

Windows için ücretsiz, açık kaynak kişisel asistan — sesli ve yazılı, İngilizce ve Türkçe, kendi bilgisayarında çalışır.

[v1.0.0 indir](https://github.com/kryahmeth-oss/arya-personal-assistant/releases/latest) · [English README](README.md) · [Kullanım rehberi](docs/KULLANIM_REHBERI.md) · [Değişiklikler](CHANGELOG.md) · [Güvenlik](SECURITY.md)

ARYA “Hey Arya” dediğinde dinler, kadın sesiyle cevap verir; hatırlatmalarını, notlarını, görevlerini ve projelerini yerel bir veritabanında tutar, dosyalarını arar ve geri kalan her şey için yerel bir web paneli sunar. Hesap, abonelik ya da ücretli hizmet gerekmez.

## Özellikler

- **Sesli ve yazılı asistan** — uyandırma sözcüğü (“Hey Arya”), tıklanınca dinleyen küre, yazma penceresi (Ctrl+Alt+A) ve yazı (konsol) modu.
- **Yalnız kadın sesi** — Emel (Türkçe) / Jenny (İngilizce), Microsoft Edge çevrimiçi sesleri; çevrimdışıyken isteğe bağlı yerel Türkçe kadın sesi ya da Windows'un İngilizce kadın sesi. Erkek sesi otomatik seçilmez.
- **Türkçe ve İngilizce** — varsayılan arayüz dili İngilizce; Türkçe tek tıkla seçilir. Türkçede tüm komut seti çalışır; İngilizcede rehberde listelenen temel komutlar.
- **Hatırlatmalar, zamanlayıcılar, ajanda ve görevler** — doğal dille hatırlatma (“yarın saat 9'da toplantıyı hatırlat”), görev öncelikleri, günün özeti.
- **Projeler, notlar, fikirler, kararlar** — modern panelli yerel bir “ikinci beyin”.
- **Dosya arama ve yönetimi** — yalnız senin seçtiğin klasörleri dizinler; dosya açar, bulur, korur.
- **Yerel bilgisayar araçları** — program açma, ses ve medya tuşları, pil, mikrofon aç/kapat, hesap makinesi, gün sayacı.
- **İsteğe bağlı yapay zekâ sağlayıcıları** — ücretsiz katmanlar için kendi anahtarını eklersin (Groq, Google Gemini ücretsiz kota, OpenRouter ücretsiz modeller, NVIDIA deneme, Cloudflare Workers AI ücretsiz plan). Ücretsiz katmanlar her sağlayıcının değişebilen kullanım sınırlarına, kotalarına ve koşullarına tabidir. ARYA ücretli uç noktaları çağırmaz; yapay zekâ olmadan da tam çalışır.
- **İsteğe bağlı [Smart Project Vault Community Edition](https://github.com/kryahmeth-oss/smart-project-vault) bağlantısı** — projelerini ve yedeklerini sesle sor.
- **Yerel ve gizli** — veriler ARYA klasöründe kalır; panel yalnız 127.0.0.1'de çalışır; günlüklerde ham konuşma yoktur; varsayılan olarak ham ses kaydedilmez.

## Gereksinimler

- Windows 10/11, 64 bit
- Yaklaşık 2 GB boş disk alanı (Python ortamı ve ses modelleri)
- Mikrofon (isteğe bağlı — yazarak da kullanılır)
- İlk kurulum için internet; sonrasında çoğu özellik çevrimdışı çalışır (çevrimiçi ses, hava durumu, Vikipedi, YouTube ve yapay zekâ sağlayıcıları internet ister)

## Kurulum

1. `arya-personal-assistant-v1.0.0.zip` dosyasını [son sürümden](https://github.com/kryahmeth-oss/arya-personal-assistant/releases/latest) indir ve sana ait bir klasöre çıkar (ör. `Belgeler\ARYA`).
2. **KURULUM.bat** dosyasını çalıştır. Gerekirse Python 3.12'yi kurar, `.venv` ortamını oluşturur, paketleri PyPI'dan kurar ve ses modellerini resmî kaynaklarından indirir.
3. ARYA başlar ve panel kısa bir kurulum sihirbazı açar (dil, hitap, şehir, cevap biçimi, isteğe bağlı yapay zekâ, isteğe bağlı SPV). Türkçe için ilk adımda “Türkçe”yi seç.

Sonrasında **BASLAT.bat**, **KAPAT.bat** ya da masaüstündeki “ARYA Community” kısayolunu kullan. **KALDIR.bat** verilerine dokunmadan kısayolları kaldırır. Ek araçlar `araclar\` klasöründe. Ayrıntılar [kullanım rehberinde](docs/KULLANIM_REHBERI.md).

## Dene

“Hey Arya” de, “Efendim?” cevabını bekle, sonra örneğin:

- “Saat kaç?” · “10 dakika sonra annemi aramayı hatırlat” · “5 dakikalık zamanlayıcı kur”
- “Görev ekle: raporu bitir” · “Görevlerimi göster” · “Not al: ekmek al” · “Günaydın”
- “Yarın İzmir'de hava nasıl?” · “Caz çal” · “12 çarpı 7 kaç?”

## Yayın testleri (v1.0.0)

- Proje sahibi tarafından gerçek bir Windows bilgisayarda kabul edildi: KURULUM.bat ile temiz kurulum, İngilizce arayüz, İngilizce yazılı ve sesli komutlar, Türkçe arayüz, Türkçe yazılı ve sesli komutlar.
- Yayın öncesi otomatik kontroller: yeni sanal ortama temiz kurulum, yazı modunda başlangıç, temel İngilizce/Türkçe komutlar, panelde dil değişimi ve kurulum sihirbazı, kurgusal örnek veriyle Smart Project Vault CE köprüsü, kişisel veri ve gizli bilgi taraması.

## Bilinen sınırlar

- ARYA'nın komut motoru Türkçe için geliştirildi. İngilizcede temel komutlar güvenilir çalışır; farklı cümleler için yapay zekâ sağlayıcısı gerekebilir ve bazı seyrek cevaplar Türkçe kalabilir.
- Windows için geliştirildi. Yazı modu geliştirme amacıyla Linux'ta çalışır; ses, medya tuşları ve Windows sesi yalnız Windows'ta çalışır.
- Edge çevrimiçi sesleri, Microsoft'un sesli okuma hizmetinin topluluk paketi `edge-tts` üzerinden kullanılmasıdır; resmî bir API değildir, erişim değişebilir.
- İsteğe bağlı yerel yapay zekâ ve çevrimdışı Türkçe ses büyük indirmelerdir; zayıf donanımda yavaş çalışır.

## Gizlilik ve güvenlik

- Çevrimiçi bir özellik kullanmadıkça verilerin bilgisayarından çıkmaz. Hassas içerik yalnız yerel sesle okunur.
- API anahtarları şifreli saklanır (Windows DPAPI); günlüklere ve koda yazılmaz.
- Dosya silme, onaylı dosyanın üzerine yazma, mesaj gönderme ve geri alınamayan işlemlerden önce açık onay ister; yapay zekânın ürettiği metni sistem komutu olarak çalıştırmaz.
- Ayrıntılar: [SECURITY.md](SECURITY.md).

## Lisans

MIT — [LICENSE](LICENSE). Üçüncü taraf paketler ve modeller resmî kaynaklarından kurulur ya da indirilir ve kendi lisanslarını korur: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
