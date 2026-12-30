# Jarvis uçuş ve otel modülleri

Bu kopyayı mevcut Jarvis klasörünün yanında çalıştır. Başlangıç noktası ana klasördeki **main.py**. Uçuş ve otel için tek bir komut satırı kullanılır. Her modül ilk ihtiyaçta kendi Playwright oturumunu açar.

## Windows’ta ilk çalıştırma

1. ZIP’i ayrı bir klasöre çıkar. PowerShell’i bu dosyayla birlikte main.py dosyasının bulunduğu klasörde aç.
2. Çalışan Jarvis projenin .env dosyasını bu klasöre yerel olarak kopyala. Anahtarlarını paylaşma. Mevcut PostgreSQL veritabanının çalıştığından emin ol. Özellikle şehir ve havalimanı çözümlemesi onu kullanır. Bu paket veritabanı oluşturmaz ve verilerini taşımaz.
3. Python 3.12, Node.js, npx ve önceki Jarvis kurulumunda kullandığın tarayıcı bu bilgisayarda kullanılabilir olmalı. Aşağıdaki komutlar yeni klasöre ayrı bir Python ortamı kurar.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -q tests.test_modular
.\.venv\Scripts\python.exe main.py
~~~

Test komutu API anahtarı, veritabanı ve canlı site kullanmaz. Son satır uygulamayı açar. Uygulamanın gerçek aramaları yapılandırdığın modelin API’sini kullanır. Kapatmak için **exit** yaz.

## İlk canlı kontrol

Komutları teker teker gir. Site seçenekleri ve fiyatlar değişebilir. Her aşamada yalnızca arama sonuçlarını kontrol et.

1. **Pegasus üzerinden İstanbul-Frankfurt arası uçak bileti bak. Gidiş 15 Ocak 2027, dönüş 25 Ocak 2027, 2 yetişkin.** Havalimanı sorularına sırayla **SAW** ve **FRA** yanıtlarını ver. Konsolda her defasında [Router] flight görünmeli. Seçilen tarih, yolcu sayısı ve uçuş kartlarını kontrol et.
2. **Booking üzerinden Viyana için 15 Ocak 2027 giriş, 17 Ocak 2027 çıkış, 2 yetişkin ve 1 oda olacak şekilde otelleri listele ve bekle.** Konsolda [Router] accommodation görünmeli. Yeni tarayıcı oturumunda Booking sonuçları açılmalı. İlk adımdaki uçuş sekmesi açık kalmalı.
3. **Şu anda açık olan arama sonuçlarından iki gecelik toplam fiyatı 5.000 TL ile 7.000 TL arasında olan iki farklı oteli ayrı sekmelerde aç ve talimatımı bekle.** Vergiler dâhil fiyatları ve açılan tesisleri kontrol et. Uygun tesis sayısı azsa yalnızca doğrulanabilen oteller sayılmalı.
4. Yeni bir Pegasus uçuş araması başlat. [Router] flight görünmeli. Otel sekmeleri ve fiyat aralığı bu aramaya taşınmamalı.

Kullanıcı doğrulaması istenirse işlemi ilgili tarayıcıda elle tamamla. **devam** son kullanılan modüle gider. Modüller arasında geçerken istekte **Booking**, **otel**, **Pegasus** veya **uçak bileti** gibi açık bir ifade kullan. Uçuş ve oteli ayrı komutlarda iste.

## Görev sürerken

Jarvis çalışırken ne yaptığını kısa cümlelerle yazar ve seni dinler. Yazma satırının üstünde sıranın kimde olduğu görünür:

- Yeşil **SIRA SENDE**: Jarvis'in işi bitti, senden istek veya cevap bekliyor.
- Sarı **JARVIS ÇALIŞIYOR**: Geçen süre ve yapılan iş görünür. Yazdığın mesaj süren göreve gider.
- Mavi **DURAKLATILDI**, kırmızı **ONAYIN GEREKİYOR**: Jarvis senden **devam** veya **evet / hayır** bekler.

- **iptal** veya **dur** görevi ve sıradaki işleri durdurur. Başlamış bir adım geri alınmaz.
- **bekle** duraklatır, **devam** sürdürür, **ne durumdasın** son durumu gösterir.
- **Enuygun'a da bak** veya **Enuygun'a bakma** site listesini değiştirir.
- **3 yetişkin olsun** gibi bir değişiklik aramayı yeni bilgiyle baştan başlatır.
- İlgisiz yeni bir istek sıraya alınır.

Teknik satırlar logs klasörüne yazılır. Ekranda görmek için: `.\.venv\Scripts\python.exe main.py --debug`

## Bilgisayar kontrolü

Jarvis bunları ekran görüntüsü almadan, doğrudan Windows üzerinden yapar.

- **Ses ve medya:** "Sesi 40 yap", "Spotify'ı %30 yap", "mikrofonu kapat", "şarkıyı geç", "ne çalıyor?"
- **Bilgi:** "Bellek ne durumda?", "En çok ne kaynak kullanıyor?", "Diskte ne kadar yer var?"
- **Pencere ve ayarlar:** "Chrome ile Not Defteri'ni yan yana diz", "koyu temaya geç", "ekranı kilitle", "ses ayarlarını aç", "panodaki metni oku"
- **Çizim:** "Paint'i aç ve siyah kalemle basit bir ev çiz", "çizimi sil". Çizerken fareye dokunma. Durdurmak için fareyi sol üst köşeye götür.
- **Dosyalar:** "Fatura dosyasını bul", "Masaüstünde Okul klasörü oluştur", "bunu Belgeler'e taşı"
- **PowerShell:** Hazır aracı olmayan işler için kullanılır.

- **Kod işleri:** "Online bir editör aç ve basit bir yılan oyunu yap" gibi küçük işleri Jarvis kendisi yazar. Çok dosyalı veya mevcut bir projedeki işleri onayınla ChatGPT'ye ya da Claude'a verir. "Bunu ChatGPT'ye yaptır" veya "kendin yap" dersen ona uyar. Kod arka planda yazılır, o sırada Jarvis'e başka işler verebilirsin. Bitince Jarvis haber verir. **kod ne durumda** durumu gösterir, **kod görevini iptal et** durdurur; yalnızca **iptal** yazmak kod görevine dokunmaz. Aynı anda tek bir kod görevi çalışır ve Jarvis'ten çıkınca o da durur. Yeni projeler Belgeler\Jarvis Projeleri klasörüne yazılır. ChatGPT için VS Code'daki ChatGPT eklentisi, Claude için ayrıca kurulmuş Claude Code gerekir. İçinde .env, şifre veya anahtar dosyası olan klasörler ve Jarvis'in kendi klasörü devredilmez.

Dosya taşıma, adlandırma, silme, bilgisayarı kapatma ve her PowerShell komutu önce onay ister. Program çalıştırabilecek bir dosyayı açmak da onay ister. Silinen dosya Geri Dönüşüm Kutusu'na gider. Dosya araçları .env, şifre ve anahtar dosyalarına dokunmaz. Pano yalnızca istekte pano veya kopyalama geçerse okunur. Wi-Fi ve parlaklık desteklenmez.

## Kodun yerleşimi

| Parça | Görevi |
| --- | --- |
| main.py, core/router.py | Komutu doğru oturuma iletir. İkinci modül açılırken ilk oturumu korur. |
| core/flight/agent.py, browser.py, policy.py | Kullanıcının çalışan uçuş referansı olarak belirttiği d356374 sürümünden alındı. 26 Aralık 2026’da agent.py ve policy.py dosyalarına Windows UI Automation araçları eklendi. Aynı gün üç dosyada da çökme, onay ve takılma hataları düzeltildi. Uçuş arama mantığı aynıdır. |
| core/computer/ | Ses, medya, bilgisayar bilgisi, pencere, dosya, güç ve PowerShell araçları. Uçuş ve otel aramalarında gizlidir. |
| core/live/ | Canlı bilgi mesajları, iptal, duraklatma, sıra ve görev değiştirme. |
| core/tools/uia_control.py, uia_tools.py | Windows uygulamalarındaki öğeleri ekran görüntüsü kullanmadan adıyla bulur ve basar. |
| core/research/comparison_state.py, research_manager.py | Uçuş ajanının beklediği iki ortak dosyanın aynı referans sürümü. |
| core/accommodation/agent.py, planning.py, state.py | Otel akışı, arama ölçütleri, kaynak ve doğrulama durumu. |
| core/accommodation/booking.py, browser.py | Booking sayfası doğrulama, vergili fiyatlar ve otel tarayıcısına özgü davranışlar. |
| core/accommodation/tabs.py, prompts.py | İstenen sayı, bütçe, yinelenen tesisler, yeni sekme kontrolü ve modele iletilen otel talimatları. |
| core/agent.py, core/tools/browser.py, core/security/policy.py | Eski Python içe aktarma yollarını çalışır tutar. Doğrudan JarvisAgent kullanan eski kod tek ajanı çağırır. Modül seçimi main.py üzerinden yapılır. |
| flight_checkpoint.json, tests/test_modular.py | Kaynak dosyaların kimlikleri, değişiklik kontrolü ve modül testleri. |

Uçuş referansı [d356374](https://github.com/eraygenc-eng/Jarvis/commit/d3563742734b29af3cb82b3687ba38e9420cdcc9). Otel kuralları 23 Aralık 2026’da paylaşılan agent.py, browser.py ve comparison_state.py kopyalarından ayrıldı. Otel ölçütlerinin çıkarılması için [85a038c](https://github.com/eraygenc-eng/Jarvis/commit/85a038c18e3852916b094901f79ad9d374b0bb69) sürümündeki research_manager.py kullanıldı. Bu kopyalar dışında bilgisayarda duran, paylaşılmamış değişiklikler pakete dâhil olmayabilir.

İki modül aynı model sağlayıcısını, güvenlik politikasını ve tarayıcı altyapısını kullanır. Oturumlar, konuşma geçmişi, tarayıcı gözlemleri ve araştırma durumu ayrıdır. Otel tarayıcısı mevcut tarayıcı sınıfını genişletir. Çok siteli otel karşılaştırmaları genel Jarvis akışının otele ait ayrı bir örneğinde yürür. Yeni Booking kurallarını core/accommodation içinde tut. Uçuşa etki edebilecek ortak bir değişiklikten sonra testleri tekrar çalıştır.

## Doğrulama ve sınırlar

- Beş referans dosya özgün Git dosyalarıyla bayt düzeyinde karşılaştırıldı. .gitattributes Windows’ta bu dosyaların satır sonlarını korur.
- 16 yeni test çevrimdışı geçti. Bunlar arasında yarım kalan Booking doğrulamasından Pegasus’a geçiş, havalimanı seçimlerinin korunması, dört uçuş sitesinin örnek sonuçları, yanlış şehir ve tarihin reddi, bütçe ve sekme sayımı var.
- Eski projeden seçilen 191 çevrimdışı testin 178’i her iki kopyada geçti. İkisinde aynı 13 test başarısız oldu. Bunların 2’si kaynak seçimi için eksik test kurulumu, 1’i boşlukla ayrılan rota, 6’sı eksik tıklama hedefi, 3’ü eksik sayfa adresi ve 1’i eksik tarayıcı oturumuyla ilgili. İsimler docs/test-karsilastirmasi.md dosyasında.
- Windows, canlı Pegasus, Booking, gerçek model ve PostgreSQL bağlantısı bu pakette uçtan uca denenmedi. Önceki Pegasus kaydında ilk sayfa görüntüsü boş gelmiş ve 35 model adımına ulaşılmıştı. Önceki deneysel tekrar deneme yaması bu pakete eklenmedi. Modül ayrımı bu site sorununu tek başına çözmeyi garanti etmez.
- Mevcut Jarvis klasörüne dönmek için bu kopyada exit yazıp önceki projenin main.py dosyasını çalıştır. Eski klasöre ve GitHub’a bu paket tarafından değişiklik gönderilmez.
