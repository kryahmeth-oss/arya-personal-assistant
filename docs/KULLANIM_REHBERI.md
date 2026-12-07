# ARYA Community Edition — Kullanım Rehberi

ARYA, Windows için ücretsiz ve açık kaynak kişisel asistandır. “Hey Arya” dediğinde dinler, kadın sesiyle cevap verir ve kendi bilgisayarında çalışır. Notların, görevlerin, hatırlatmaların ve ayarların ARYA klasöründeki `veri` klasöründe kalır.

## Kurulum

- Gereksinimler: Windows 10 ya da 11 (64 bit), mikrofon (isteğe bağlı — yazarak da kullanılır), ilk kurulum için internet.
- ARYA klasörünü istediğin yere çıkar, örneğin Belgeler klasörüne.
- **KURULUM.bat** dosyasına çift tıkla. Gerekirse Python 3.12'yi kurar, ARYA'nın kendi Python ortamını (`.venv`) oluşturur, paketleri PyPI'dan kurar ve ses modellerini indirir (İngilizce ve Türkçe uyandırma modelleri, her biri ~40 MB; Hugging Face'ten Whisper “small” konuşma tanıma modeli, ~500 MB).
- Sonunda ARYA'nın Windows ile başlayıp başlamayacağı ve mikrofon testi sorulur.
- İlk açılışta panel kısa bir kurulum sihirbazıyla açılır: dil, hitap, hava durumu için şehir, sesli/yazılı cevap, isteğe bağlı yapay zekâ sağlayıcısı ve isteğe bağlı Smart Project Vault bağlantısı. Türkçe için ilk adımda “Türkçe”yi seç.

## Başlatma, kapatma, kaldırma

- **BASLAT.bat** ARYA'yı başlatır (ya da masaüstündeki “ARYA Community” kısayolu). Tekrar başlatınca çalışan ARYA öne gelir.
- **KAPAT.bat** yalnız bu klasörden çalışan ARYA'yı (ve onun kendi yardımcı süreçlerini) kapatır.
- **KALDIR.bat** kısayolları kaldırır, verilerine dokunmaz. ARYA'yı tamamen kaldırmak için klasörü kendin silebilirsin (gerekiyorsa önce `veri` klasörünü yedekle).
- `araclar` klasöründe ek araçlar var: yazma penceresi, güvenli yeniden başlatma, mikrofon ayarı, konsoldan yazı modu, Windows doğrulama, isteğe bağlı yerel yapay zekâ ve isteğe bağlı çevrimdışı Türkçe ses.

## ARYA ile konuşmak

- “Hey Arya” (ya da yalnız “Arya”) de, ardından isteğini söyle; ya da ekranın köşesindeki küreye tıkla.
- Konuşmak yerine yazmak için Ctrl+Alt+A'ya bas ya da küre menüsünden “Yazarak konuş”u seç.
- Küreye sağ tıklayınca menü açılır: şimdi dinle, günün özeti, sessiz mod, paneli aç, yeniden başlat, kapat.

## Örnek Türkçe komutlar

- Saat ve tarih: “Saat kaç?”, “Bugün günlerden ne?”
- Hatırlatma: “10 dakika sonra annemi aramayı hatırlat”, “Yarın saat 9'da toplantıyı hatırlat”, “Hatırlatmalarımı göster”, “Son hatırlatmayı sil”.
- Zamanlayıcı: “5 dakikalık zamanlayıcı kur”.
- Not ve görev: “Not al: ekmek al”, “Görev ekle: raporu bitir”, “Görevlerimi göster”.
- Fikir: “Aklıma bir fikir geldi: …”
- Günün özeti: “Günaydın”, “Bugün neler var?”
- Hava: “Hava nasıl?”, “Yarın İzmir'de hava nasıl?”
- Program ve dosya: “Not defterini aç”, “Bütçe dosyasını bul” (Ayarlar'da seçtiğin klasörlerde arar).
- Müzik: “Caz çal”, “Durdur”, “Sonraki şarkı”, “Sesi aç”, “Sesi yüzde 50 yap”.
- Hesap: “12 çarpı 7 kaç?”, “200'ün yüzde 15'i kaç?”
- Gün sayacı: “Yılbaşına kaç gün kaldı?”
- Mikrofon: “Mikrofonu kapat”. Panel: “Paneli aç”.

## İngilizce kullanım

- Panelin üstündeki 🌐 EN/TR düğmesiyle dil değişir; ses dili ARYA yeniden başlayınca değişir.
- İngilizcede temel komutlar çalışır; listesi için “help” yaz ya da söyle. Komut motoru Türkçe için geliştirildiğinden farklı İngilizce cümleler için yapay zekâ sağlayıcısı gerekebilir ve bazı seyrek cevaplar Türkçe kalabilir.

## Ses

- Yalnız kadın sesi: Emel (Türkçe) ve Jenny (İngilizce), internet gerektiren Microsoft Edge çevrimiçi sesleridir. ARYA kendiliğinden erkek sesine geçmez.
- Çevrimdışı: Türkçe için isteğe bağlı yerel kadın sesi (`araclar\YEREL_TURKCE_SES_KURULUM.bat`); İngilizce için Windows'ta İngilizce kadın sesi varsa o kullanılır. Yoksa cevap yazılı gösterilir.
- Gizlilik: varsayılan olarak yalnız genel içerik (saat, hava, müzik, sohbet) çevrimiçi sesle okunur; hatırlatmalar, notlar, görevler ve diğer türler sen Ayarlar → Gizlilik ve seslendirme bölümünden izin verene kadar yerel sesle okunur (ya da yazılı gösterilir). Şifre, IBAN gibi hassas içerik yerel sesle okunur (varsayılan olarak açık).
- Varsayılan olarak ham ses kaydedilmez.

## Panel

- Küre menüsünden, “Paneli aç” diyerek ya da yazı modunun yazdığı adresten açılır. Yalnız bu bilgisayarda (127.0.0.1) çalışır ve ARYA'nın kendi anahtarını ister.
- Sayfalar: Ana Sayfa, ARYA ile yazış, Görevler, Ajanda, Toplantı Hazırlığı, Projelerim, Notlarım, Fikir Kasası, Dosya Arama, Evrak Masası, Bilgi Kütüphanesi, Karar Defteri, ARYA Hafızası, Günlük Raporlar, Yapay Zekâ, Ayarlar ve diğerleri.

## Yapay zekâ sağlayıcıları (isteğe bağlı)

- ARYA hiçbir yapay zekâ hizmeti olmadan da çalışır. Yapay Zekâ sayfasından ücretsiz bir sağlayıcı için kendi anahtarını ekleyebilirsin (Groq, Google Gemini ücretsiz kota, OpenRouter ücretsiz modeller, NVIDIA deneme, Cloudflare Workers AI ücretsiz plan).
- Anahtarlar bu bilgisayarda şifreli saklanır (Windows DPAPI) ve günlüklere yazılmaz.
- ARYA ücretli uç nokta çağırmaz, kendiliğinden ücretli modele geçmez, kredi satın almaz. Her sağlayıcının koşullarını oku; bazı ücretsiz katmanlar istekleri eğitimde kullanabilir (Yapay Zekâ sayfasında gösterilir).
- Özel belgeler, parolalar ve hafızan yapay zekâ hizmetlerine kendiliğinden gönderilmez.

## Smart Project Vault (isteğe bağlı)

- Smart Project Vault Community Edition kullanıyorsan (https://github.com/kryahmeth-oss/smart-project-vault) klasörünü Ayarlar'a ya da kurulum sihirbazına yaz. ARYA proje ve yedek sorularını (“<proje> nerede kalmıştık”, “projelerim”, “bulut kapasitem”) SPV'nin yerel köprüsüyle cevaplar. SPV cevapları SPV'nin kendi dil ayarıyla gelir.
- ARYA, SPV olmadan da tam çalışır. Yalnız Community Edition desteklenir.

## Verilerin

- Her şey `veri` (SQLite veritabanı), `kayitlar` (ham konuşma içermeyen günlükler) ve `yedekler` (otomatik yedekler) klasörlerinde; ayarlar `ayarlar.json` dosyasındadır.
- Çevrimiçi bir özellik (ses, hava, Vikipedi, YouTube, yapay zekâ) kullanmadıkça hiçbir şey dışarı gönderilmez.
- Ayarlar → “Veri konumları ve yedekler” klasörleri gösterir; buradan yedek alabilir ya da dışa aktarabilirsin.

## Sorun giderme

- ARYA seni duymuyor: `araclar\MIKROFON_AYARI.bat` ile mikrofonunu seç.
- Açılışta bir şey olmuyor: mesajları görmek için `araclar\KONSOL.bat` çalıştır ya da `kayitlar\arya.log` dosyasına bak.
- Ses modelleri eksik: KURULUM.bat'ı yeniden çalıştır (kurulu olanları atlar).
