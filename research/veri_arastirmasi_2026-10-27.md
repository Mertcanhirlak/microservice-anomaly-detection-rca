# ML veri araştırması, erişim doğrulaması ve veri stratejisi

**Tarih:** 27 Ekim 2026  
**Bağlı plan:** [plan1.0.md](../plan1.0.md)  
**Durum:** Kaynak taraması, örnek indirme ve veri yapısı incelemesi tamamlandı. Model eğitimi ve uygulama kurulumu yapılmadı.

## 1. Karar

İki kaynaklı bir veri stratejisi uygulanacak:

1. **Hazır araştırma verisi:** İlk geliştirme ve karşılaştırmalar için **RCAEval RE2-Online Boutique (RE2-OB)** seçildi. Ardından RE2-Train Ticket (RE2-TT) ile farklı bir sistemde ayrı değerlendirme yapılacak. Bu iki bölümün her birinde 90 vaka bulunuyor; indekslerine göre metrik ve işlem izi mevcut.
2. **Hedef uygulama verisi:** BankBackend mikroservislere dönüştürüldükten sonra kendi sağlıklı çalışma ve kontrollü arıza kayıtlarımız üretilecek. Uygulamada kullanılacak normal davranış modeli bu ortama ait verilerle eğitilecek. Trafik değişimi ve veri kaybı deneylerinin ana kontrollü kaynağı bu veri olacak.
3. **Ek kontroller:** RE1 ile metrik temelli yöntemler; RE2-SS ile iz bulunmayan koşullar; uygunluk kontrolünden sonra RE3 ile kod kaynaklı arızalar incelenebilir. Nezha alternatif veri kaynağıdır. Bunlar ilk RE2-OB çalışmasını bekletmeyecek.
4. **Daha zor dış değerlendirme adayı:** Hata yayılımına odaklanan FSE 2026 benchmark'ı erişilebilir. Ham arşivi 13,44 GB olduğu için bu araştırmada yalnızca indirme ucu doğrulandı; şema uyarlaması tamamlanmış bir kaynak sayılmıyor.

Bu seçim araştırma kapsamını daraltmaz. Hazır veriler yöntemi geliştirmeyi hızlandırır; kendi verimiz hedef sistemin davranışını, trafik koşullarını ve arıza yayılımını kontrol etmemizi sağlar. Bir e-ticaret sisteminde eğitilmiş modeli servis adlarını değiştirerek bankacılık uygulamasına taşımayacağız. Sistemler arasında yöntemin başarısı karşılaştırılacak; doğrudan model aktarımı ayrı bir deney yapılmadıkça iddia edilmeyecek.

## 2. Bizim ML için gereken veri

Projenin öğrenme hedefi servislerin çalışma davranışıdır. Banka işlem tutarı, müşteri kimliği veya finansal dolandırıcılık etiketi bu hedef için gerekli değildir.

| Veri grubu | Gereken içerik | Kullanım |
|---|---|---|
| Servis metrikleri | Zaman, servis/instance, istek sayısı, gecikme dağılımı, hata sayısı, CPU, bellek; gerektiğinde ağ/disk | Normal davranışı öğrenmek ve sapma puanı üretmek |
| Dağıtık işlem izleri | Trace/span/parent kimlikleri, servis, operasyon, başlangıç, süre, protokol ve mevcutsa hata durumu | Çağrı ilişkilerini, beklemeyi ve belirtilerin yayılımını incelemek |
| Arıza etiketleri | Hedef servis/instance, arıza türü, enjeksiyon başlangıç/bitişi, gözlenen etki | Yöntemi değerlendirmek; gerekiyorsa yalnızca doğrulama verisiyle sıralama ayarı yapmak |
| Deney bağlamı | Trafik profili, istek karışımı, kaynak sınırları, sürümler, rastgelelik tohumu | Aynı koşulları tekrar üretmek ve yük değişimini açıklamak |
| Veri kalitesi | Ölçümün varlığı, örnekleme oranı, gecikmesi, eksik zaman aralıkları | Eksik ölçümü sağlıklı davranıştan ayırmak |

**İki etiket birbirinden ayrılacak:**

- Anomali tespiti, sağlıklı bir döneme göre davranış değişimini araştırır. İlk model normal verilerle eğitilebilir; eğitim için bütün arıza türlerinin etiketli örnekleri şart değildir.
- Kaynak servis sıralaması için gerçek arıza kaynağını bilmemiz gerekir. Bu etiket değerlendirmeye aittir. Diğer servislerde de yayılan belirtiler oluşabileceği için yalnızca kaynak servisi “anormal”, bütün diğerlerini “normal” saymak yanlıştır.

Enjeksiyon zamanı ile kullanıcıya yansıyan bozulmanın başlangıcı da aynı şey değildir. Kendi verimizde arızanın uygulandığını ve gerçekten hangi hizmet etkisini oluşturduğunu ayrı kaydedeceğiz. Hazır kümedeki enjeksiyon etiketini doğrulanmış nedensellik kanıtı gibi sunmayacağız.

## 3. Araştırılan kaynaklar ve erişim düzeyi

Boyutlar aksi belirtilmedikçe sıkıştırılmış dosya/indirme boyutudur. “Kısmi erişim”, dosyanın tamamının doğrulandığı anlamına gelmez.

| Kaynak | Veri ve uygunluk | Bu araştırmada doğrulanan erişim | Karar |
|---|---|---|---|
| [RCAEval](https://github.com/phamquiluan/RCAEval) / [Hugging Face](https://huggingface.co/datasets/phamquiluan/RCAEval) | Üç sistem, dokuz alt küme, 735 etiketli vaka; bölüme göre metrik/log/iz | 735 satırlık indeks ve altı vakanın metrik/iz dosyaları indirildi ve açıldı; Parquet dosyaları yayıncı SHA-256 değerleriyle eşleşti | Ana hazır veri kaynağı |
| [Nezha](https://github.com/IntelligentDDS/Nezha) | Pod metrikleri, ham span kayıtları, bağımlılık CSV'si ve arıza listeleri | Metrik, iz, bağımlılık ve etiket dosyaları doğrudan indirildi; başlıklar ve etiketler okundu | Güçlü yedek; ayrı şema uyarlaması gerekiyor |
| [Eadro](https://zenodo.org/records/7615394) | Train Ticket ve Social Network için çok kaynaklı kayıtlar | 48.923.113 baytlık TT arşivi tamamen indirildi; yayıncı MD5'i eşleşti; CSV ve arıza JSON'u okundu | Teknik olarak erişilebilir alternatif; kullanım koşulu kaydı tamamlanmalı |
| [GAIA](https://github.com/CloudWise-OpenSource/GAIA-DataSet) | Süreklilik gösteren metrik/iz/log ve enjeksiyon kayıtları | 823.135 baytlık `run.zip` indirildi; iki aylık enjeksiyon kayıtları açıldı. Büyük metrik/iz arşivlerinin tamamı indirilmedi | Ana başlangıç için ek uyarlama ve çok parçalı arşiv yükü var |
| [AD-microservice-app](https://github.com/Mohamed164/AD-microservice-app) | Yük ve FIS anomali etiketleriyle çok değişkenli metrikler | Enjeksiyon CSV'si tamamen, 47 MB'lık metrik dosyasının ilk 128 KiB'ı HTTP 206 ile alındı; 471 sütunlu başlık görüldü | Trafik/anomali tespiti için yardımcı; dağıtık iz ve tam RCA karşılaştırması sağlamıyor |
| [OpenRCA](https://github.com/microsoft/OpenRCA) | Bank/Market/Telecom olayları ve çok kaynaklı telemetri; LLM tabanlı teşhis benchmark'ı | Resmî repo ve Drive bağlantısı doğrulandı; Drive'daki büyük telemetri dosyalarının anonim tam indirmesi doğrulanmadı | “Bank” adı nedeniyle hedef uygulamaya uyumlu kabul edilmeyecek; ana veri seçilmedi |
| [LO2v2, güncel v2](https://zenodo.org/records/18937117) | OAuth2 sisteminde doğru/hatalı API senaryoları, konteyner/host metrikleri; iz kapsamı sınırlı | API dosya listesi ve 1,317 GB'lık metrik arşivinin ilk 1 KiB'ı HTTP 206 ile doğrulandı; tamamı açılmadı | Anomali araştırmasına aday; yanlış API isteği etiketi kaynak servis arızasıyla eş tutulamaz |
| [Hata yayılımı odaklı FSE benchmark'ı](https://operationspai.github.io/revisiting-rca-evaluation/) / [veri](https://zenodo.org/records/17105974) | Yayılım, değişken iş yükü ve kullanıcı etkisi dikkate alınan daha zor vakalar | 13.444.974.981 baytlık ham arşivin ilk 1 KiB'ı HTTP 206 ile alındı; gzip başlığı doğrulandı | İleri dış değerlendirme adayı; tüm veri okunmuş değil |

### Kullanım koşullarının kaydı

- RCAEval'in [Zenodo veri kaydı](https://zenodo.org/records/14590730) CC BY 4.0, Hugging Face kartı MIT gösteriyor. Kaynak veri atfında Zenodo DOI'si ve veri lisansı saklanacak; kartlar arasındaki fark kayıttan çıkarılmayacak. Kod lisansı ile veri lisansı otomatik olarak aynı kabul edilmeyecek.
- Nezha deposunda MIT, AD-microservice-app deposunda Apache 2.0 lisansı bulunuyor. İncelenen örneklerin geldiği repo sürümleri kanıt dosyalarında kayıtlı.
- Eadro'nun Zenodo kaydı açık erişimli ve makaleye atıf istiyor; API'de lisans alanı boş. Açık indirmeyi sınırsız yeniden dağıtım izni gibi yorumlamayacağız.
- GAIA README'si Apache 2.0 derken `LICENSE` ve GitHub lisans tanımı GPL-2.0 gösteriyor. Bu tutarsızlık nedeniyle ana kaynak olarak seçilmedi.
- LO2v2 açıklaması veriyi CC BY 4.0, kodu Apache 2.0 olarak ayırıyor. FSE ham veri kaydının API'si CC BY 4.0 gösteriyor.

## 4. RCAEval üzerinde gerçekten ne kontrol edildi?

Hugging Face veri sürümü: `afeacb11bcc94dadfd1c8f483ee4377b2b8b614e`.

İndeksin tamamı açıldı. Örneklerin toplamı **54.569.492 bayt**, yaklaşık **54,57 MB**. Dört iz dosyasında toplam **2.150.395 span satırı** var. Bu sayı bağımsız deney sayısı değildir; indirilen bağımsız vaka sayısı altıdır. 735 vakanın bütün telemetrisi indirilmedi. Örneklerin hiçbirinde log dosyası indirilmedi; log mevcudiyeti sayıları indeksten geliyor.

| İndirilen vaka | Metrik satırı / metrik sütunu | Span satırı |
|---|---:|---:|
| `re1ob_adservice_cpu_1` | 4.201 / 49 | Yok |
| `re2ob_checkoutservice_cpu_1` | 1.441 / 72 | 391.997 |
| `re2ob_checkoutservice_delay_1` | 1.441 / 75 | 405.229 |
| `re2tt_ts-order-service_socket_1` | 1.441 / 372 | 1.204.370 |
| `re2ss_carts_cpu_1` | 1.441 / 75 | Yok |
| `re3ob_cartservice_f1_1` | 1.441 / 69 | 148.799 |

İndeksten hesaplanan kapsam:

| Alt küme | Vaka | Log bulunan vaka | İz bulunan vaka |
|---|---:|---:|---:|
| RE1-OB / RE1-SS / RE1-TT | Her biri 125 | 0 | 0 |
| RE2-OB | 90 | 90 | 90 |
| RE2-SS | 90 | 90 | 0 |
| RE2-TT | 90 | 89 | 90 |
| RE3-OB | 30 | 30 | 30 |
| RE3-SS | 30 | 30 | 0 |
| RE3-TT | 30 | 30 | 30 |

### Veri hazırlamayı doğrudan etkileyen bulgular

1. **Sock Shop iz içermiyor.** RE2/RE3 etiketinin bulunması bütün sistemlerde üç veri türünün de bulunduğu anlamına gelmiyor. Eksik izleri yapay olarak üretip gerçek gözlem gibi kullanmayacağız.
2. **Vaka kimlikleri bağımsızlığı garanti etmiyor.** İndekse göre `re2ss_orders_disk_1` ve `re2ss_orders_disk_2` metrik aralıklarında 312 saniyelik ortak zaman var. Bu vakalar aynı bölme grubunda tutulmalı; gerçek ham kayıt tekrarları ve sağlıklı ön bölümün önceki arızadan etkilenip etkilenmediği ayrıca incelenmeli. Bu bulgu içerik eşitliği ispatı değil, zaman çakışması tespitidir.
3. **Bir vakada normal ön bölüm yok.** `re1ob_currencyservice_loss_1` indeksinde normal satır sayısı sıfır. Bu vaka sağlıklı model eğitimi kaynağı olamaz; değerlendirmede kullanılabilirliği ayrı ele alınmalı.
4. **Zaman sütunları farklı anlam taşıyor.** Metrik `time` alanı Unix saniyesi; izdeki `time` ise incelenen dosyalarda yalnızca `21:24` gibi metin. Hizalama için `startTime` veya `startTimeMillis` kullanılmalı. İndirilen bütün spanlarda `startTimeMillis == startTime // 1000` ilişkisi doğrulandı. Kaynak başına süre birimi sözleşmesi ayrıca korunmalı.
5. **Hata kodu mevcudiyeti değişiyor.** İncelenen RE2-TT iz dosyasının 1.204.370 satırında da `statusCode` boş. Online Boutique örneklerinde 0, bazı RE3 kayıtlarında 9/13/14 ve 400 gibi değerler görüldü. Bütün kaynaklara tek bir HTTP hata eşiği uygulanmayacak; boş durum sağlıklı sayılmayacak.
6. **Servis adları eşlenmeli.** RE2-OB izlerinde `frontendservice` adı var; metrik tarafında aynı yazımla servis öneki yok. Veri kaynağına özgü, belgelenmiş ad eşlemeleri gerekiyor.
7. **Kaynak servis izlerde görünmeyebilir.** İndirilen RE3 `cartservice` vakasında bu servis adı span servis listesinde bulunmuyor. Bir servisin izde görünmemesi arızasız olduğu anlamına gelmiyor; tam topoloji varsayımı yapılmayacak.
8. **Eksikler ve sabit metrikler mevcut.** Örneklerde eksik değerler ve sabit sütunlar görüldü. Hangi sütunların kullanılacağı eğitim bölümünde belirlenmeli; test sonucuna bakarak özellik seçilmemeli. İndirilen altı metrik tablosunda yinelenen zaman damgası görülmedi; bütün küme için aynı sonuç varsayılmamalı.
9. **Trafik deney tasarımı ayrıca gerekli.** İndekste kontrollü düşük/orta/yüksek yük seviyesini açıklayan bir alan yok. Trace sayısı da örnekleme bilinmeden gerçek istek/saniye değildir. Hazır veriden kendi trafik dayanıklılığı deneyimiz yapılmış sayılmaz.

Bu bulguların makine tarafından okunabilir kaydı: [data_quality_audit.json](evidence/data_quality_audit.json). Ham indeks ve örnek dosya erişimleri [evidence](evidence/) altında bulunuyor.

## 5. ML ve teşhis için uygulanacak yol

### 5.1. Normal davranış modeli

İlk tercih **servis başına Isolation Forest** ve ayrı bir normal puan kalibrasyonu. Aynı normalleştirme yaklaşımı uygulanabilir; farklı servislerin ham anomali puanları doğrudan karşılaştırılmayacak. Modelin nasıl çalıştığı ile hangi servisin arızanın kaynağı olduğu ayrı değerlendirilir. Normal veriden öğrenme yaklaşımı için [scikit-learn açıklaması](https://scikit-learn.org/stable/modules/outlier_detection.html) esas alınabilir.

- Sağlıklı eğitim oturumlarından CPU, bellek, gecikme, hata ve mevcutsa istek yoğunluğu özellikleri çıkarılacak.
- İlk özellik penceresi adayı **10 saniye**, geçmiş bağlamı **60 saniye**. Bunlar pilot için mühendislik başlangıç değerleridir; düşük istekli servislerde yeterli gözlem bulunup bulunmadığı doğrulanacak.
- Kaynakta olmayan metrik, tahmini veri uydurularak tamamlanmayacak. Metrik-only ve metrik+iz sürümleri aynı olaylar üzerinde karşılaştırılacak.
- Sağlıklı kayıtları trafik yoğunluğuna göre inceleyeceğiz. Gerekirse sağlıklı veride öğrenilmiş trafik grupları veya beklenen gecikmeden sapma kullanılacak. “Gecikmeyi RPS'ye bölmek” tek başına yük düzeltmesi sayılmayacak.
- Eksik değer doldurma değerleri, ölçekler, sabit sütun seçimi ve eşikler yalnızca eğitim/doğrulamada öğrenilecek. Test verisinin geleceğinden geriye doldurma yapılmayacak.
- Eksik veri işaretleri ilk sürümde veri kalitesi ve karar yeterliliği için kullanılacak. Sağlıklı veride hiç görülmemiş eksiklik bayraklarını doğrudan arıza sinyali hâline getiren bir modelden kaçınılacak; gerekiyorsa eğitim kayıtlarına kontrollü maskeleme uygulanacak.

### 5.2. Kaynak servis sıralaması

Anomali puanı; servis bağımlılıkları, çağrı sürelerindeki değişim, hata/bekleme belirtileri ve kanıtın mevcut olmasıyla birlikte değerlendirilecek. Sıralama puanı arıza olasılığı olarak sunulmayacak. İlk sürümde ikinci bir büyük denetimli model zorunlu değildir; hafif bir sıralama yöntemi geliştirilecek.

Başlangıç karşılaştırmaları:

1. Sabit eşik/temel istatistik kuralı.
2. Yalnızca kalibre edilmiş servis anomali puanı.
3. Aynı puanlara bağımlılık, zaman ve veri kalitesi ekleyen önerilen yöntem.

İlişki grafı Bank ortamında beklenen mimariden ve sağlıklı izlerden oluşturulacak. Dış veride yalnızca gerçekten gözlenebilen ilişkiler kullanılacak. Testin tam izlerinden oluşturulmuş bir grafı, izleri eksiltilmiş yönteme gizlice vermeyeceğiz; sabit bilinen topoloji ve yalnızca eldeki veriden çıkarılan topoloji ayrı deney koşulları olacak.

Çağrı sürelerinde paralel alt çağrıların süreleri doğrudan toplanıp ana süreden çıkarılmayacak. Servisin kendi işlem süresi gibi özellikler, span yapısının bunu güvenilir biçimde hesaplamaya uygun olduğu durumlarda kullanılacak. Span kapsamı, [OpenTelemetry iz modeli](https://opentelemetry.io/docs/concepts/signals/traces/) ile birlikte ele alınmalı.

### 5.3. Eğitim, doğrulama ve test

- Önce olay/oturum grupları belirlenecek, sonra pencereler üretilecek. Aynı olayın komşu pencereleri rastgele eğitim ve teste dağıtılmayacak.
- Zamanı çakışan veya aynı kaydın kopyası olan oturumlar tek grupta tutulacak. Tekrar numarası bunu tek başına garanti etmez.
- RE2-OB'de servis–arıza çifti başına üç tekrar var. İlk geliştirmede bir tekrar eğitim, biri doğrulama, biri test için kullanılabilir; son değerlendirmede bu roller üç grup halinde döndürülerek sonuçların kararlılığı incelenecek. Ayarlar her turda yalnızca eğitim/doğrulama bölümünden seçilecek.
- Isolation Forest yalnızca eğitim grubundaki sağlıklı kısımlarla eğitilecek. Test vakasının sağlıklı ön bölümünde yeniden eğitim yapmak ayrı bir uyarlama deneyi olarak adlandırılmadıkça uygulanmayacak.
- Etiket dosyası, kök neden adı, vaka klasörü adı, enjeksiyon zamanı ve arıza bayrakları özellik matrisine girmeyecek. Oturum kimlikleri yalnızca bölme/izlenebilirlik için tutulacak.
- Gerçek zamanlı akışta enjeksiyon zamanını sistemin bildiği varsayılmayacak. Bilinen olay zamanı ile yapılan çevrimdışı RCA deneyi, alarmdan başlayan uçtan uca deneyden ayrı raporlanacak.
- MRR/Top-k yanında yanlış alarm/saat, olay yakalama, tespit gecikmesi, karar verilmeyen olay oranı ve analiz maliyeti ölçülecek. Güven aralığı/dağılım hesabında milyonlarca span bağımsız deney tekrarı sayılmayacak.

## 6. Oluşturulacak ortak veri sözleşmesi

Kaynak dosyalar değiştirilmeden saklanacak; aşağıdaki biçime dönüştürülen kopyalar ayrıca üretilecek. Parquet, tekrar okuma ve boyut açısından ana aday; küçük örnekler CSV/JSON olarak dışa aktarılabilir.

| Dosya | Asgari alanlar |
|---|---|
| `metrics.parquet` | `run_id`, `timestamp_utc`, `service`, `instance`, `metric`, `value`, `unit`, `observed` |
| `spans.parquet` | `run_id`, `trace_id`, `span_id`, `parent_span_id`, `service`, `operation`, `span_kind` (varsa), `start_utc`, `duration_ms`, `status_raw`, `status_protocol`, `sampling_probability` (biliniyorsa) |
| `incidents.jsonl` | `run_id`, `incident_id`, `root_service`, `target_instance`, `fault_type`, `inject_start`, `inject_end` (biliniyorsa), `impact_start/end` (gözlenmişse), `label_source` |
| `sessions.jsonl` | Trafik profili/istek karışımı, kaynak sınırları, sürümler, tohum, ısınma aralığı, dosya yolları ve sağlama toplamları |
| `topology.parquet` | Kaynak/hedef servis, gözlem aralığı, grafın beklenen mi gözlenen mi olduğu, kanıt kaynağı |
| `features.parquet` | Servis-zaman penceresi, yalnızca o ana kadar bilinen özellikler ve kalite alanları; etiketler ayrı birleştirilecek |

Kurallar: Bütün zamanlar UTC'ye çevrilecek; birimler açık tutulacak; kimlikler metin olarak korunacak. Pod adı ile mantıksal servis adı ayrı tutulacak. Counter'dan oran üretilirken sıfırlanma ve boşluklar ele alınacak. Çok az istekten p95 hesaplandığında örnek sayısı kaydedilecek; sıfır istek ile eksik telemetri ayrılacak. Yüzdeliklerin ortalaması alınarak sistem p95'i üretildiği iddia edilmeyecek. Ham kod, protokol ve eksik değer korunacak.

## 7. Kendi Bank verimizi nasıl toplayacağız?

### Pilot

1. Mikroservis ayrımı ve iz aktarımı doğrulandıktan sonra sistem kapasitesi ölçülecek. Düşük/orta/yüksek sağlıklı yükler bu ölçüme göre tanımlanacak.
2. Her yükte farklı tohumlarla ayrı sağlıklı oturumlar kaydedilecek. Isınma, kararlı dönem ve toparlanma bölümleri işaretlenecek.
3. Önce iki hedef serviste gecikme/hata senaryolarıyla uçtan uca kayıt ve etiketler doğrulanacak. Ardından kaynak baskısı ve bağımlılık erişim senaryoları eklenecek.
4. Enjeksiyonun hedef serviste etkisi ve çağrı zincirine yayılımı kontrol edilecek. Etkisiz enjeksiyonların sayısı da kayıtlı kalacak. Kullanıcı etkili olayları seçme ölçütü test sonuçları görülmeden yazılacak.

### Tam deney bütçesi

Başlangıç hesap örneği: 5 hedef × 4 arıza ailesi × 3 trafik seviyesi × 5 tekrar = **300 oturum**. Her oturum 15 dakika olursa yalnızca kayıt süresi **75 saat** eder; sağlıklı kontroller, kurulum ve toparlanma bunun dışındadır. Bu hesap bir takvim taahhüdü değildir. Geçerli servis–arıza eşleşmeleri, oturum uzunluğu ve tekrar ihtiyacı pilotla kesinleşecek. Pilot küçük başlayacak; nihai ana kapsam korunacak.

Gerçek müşteri veya finansal veriye ihtiyaç yok. Örnek hesaplar ve tekrar kurulabilen deneme verileri kullanılabilir. Yeniden denenmiş transferlerin veri bütünlüğünü bozmaması ve test verisinin yeniden kurulabilmesi deney güvenilirliğinin parçasıdır.

Farklı trafik seviyelerini hem eğitimde görülen koşullarda hem ayrı bir genelletme deneyinde değerlendireceğiz. “Görülmemiş yoğun ama sağlıklı trafik” ile gerçek kapasite aşımı aynı etiketi almayacak. Okuma/transfer ağırlıklı istek karışımının değişmesi de ayrıca kaydedilecek.

## 8. Eksik telemetri deneyleri

İlk duyarlılık taraması için %0, %10, %30 ve %50 kayıp oranları adaydır; bunlar başarı hedefi veya nihai zorunlu oranlar değildir. Aşağıdaki kayıp biçimleri birbirine karıştırılmayacak:

- Tekil metrik gözlemlerinin kaybı.
- Bir servisin metriklerinin bloklar hâlinde kesilmesi.
- Bütün trace'lerin örneklenerek azaltılması.
- Trace içindeki spanların veya bir servise ait spanların kaybı.

Kayıp türüne uygun oran tanımlanacak. Veri kümesinde zaten var olan boşluklar ayrı raporlanacak; bunlara uygulanan ek maskelerin tohumları saklanacak. Yöntemler aynı oturumu ve maskeyi görecek. Önce doğrulamada kalibre edilen eksik veri davranışı testte sabit kalacak. Karar vermeyen yöntem için yalnızca cevap verdiği olaylardaki doğruluk gösterilmeyecek; kapsama oranı da verilecek.

Önce tam kayıt üzerinde kontrollü çevrimdışı maskeleme yapılacak. Seçilen koşullar daha sonra gerçek Collector/örnekleme ayarlarıyla sınanabilir. Çevrimdışı maskelemenin başarısı gerçek toplama maliyetinin azaldığını tek başına kanıtlamaz.

## 9. Hazır verinin sınırları ve araştırmaya etkisi

Yeni [FSE çalışması](https://operationspai.github.io/revisiting-rca-evaluation/), mevcut benchmark'larda bazı arızaların belirtilerinin çok yerel veya zayıf kalabildiğini ve basit yöntemlerin güçlü sonuçlar verebildiğini bildiriyor. Bu nedenle sonuçların basit karşılaştırmalarla birlikte yorumlanması ve kendi ortamımızda gerçek yayılımın doğrulanması önemli.

Bizim ana araştırma katkımız hazır veriyi kullanmak değil; veri kaybı ve trafik değişiminde hafif teşhisin davranışını ölçmek, kanıt yetersizliğini işlemek ve sonuçları yeniden üretilebilir biçimde sunmak olacak. Bu konunun literatürde hiç ele alınmadığı iddia edilmiyor. Özgünlük için yöntem ve deney farkı sonraki literatür tablosunda ayrıntılandırılmalı.

## 10. Bundan sonraki somut adımlar

- [x] Veri gereksinimini anomali tespiti ve kaynak sıralaması için ayır.
- [x] Birincil akademik kaynakları ve alternatifleri araştır.
- [x] RCAEval'in indeksini, altı örneğini ve dosya bütünlüğünü doğrula.
- [x] Alternatiflerde erişim seviyesini ve kullanım koşullarındaki belirsizlikleri kaydet.
- [x] Eğitim/test ayrımı, veri sızıntısı ve şema sorunlarını belirle.
- [ ] Ortak veri okuyucusunu bu altı vaka üzerinden tasarla; zaman ve servis eşlemeleri için veri sözleşmesini kesinleştir.
- [ ] Veri kalite raporunu tam RE2-OB seçkisine genişlet; dosya mevcudiyetini indirmeden önce indeksten kontrol et.
- [ ] RE2-OB için dengeli vaka listesi ve sabit eğitim/doğrulama/test manifestini oluştur; test bölümünü yöntem ayarlamada kullanma.
- [ ] Bank ortamını planın ilk teknik doğrulama adımlarına göre çalıştır; ardından kendi telemetri pilotunu üret.
- [ ] Pilot sonucuyla saklama alanı, deney süresi, trafik seviyeleri ve örnek sayısını kesinleştir.

RE2-OB için [tek-vaka indirilebilen kaynak](https://huggingface.co/datasets/phamquiluan/RCAEval/tree/main) tercih edilecek. Tüm arşivin gerektiği durumda [Zenodo RE2-OB](https://zenodo.org/records/14590730/files/RE2-OB.zip?download=1) yaklaşık 1,191 GB; bu uçta kısmi indirme doğrulandı. Yerel incelemede kullanılan örnekler `research/samples/rcaeval/` altında hazır.

## 11. Devir ve yeniden kontrol

- [Araştırma araçları ve çalıştırma notu](README.md)
- [735 vaka indeksi, JSON](evidence/rcaeval_cases.json)
- [Kalite incelemesi](evidence/data_quality_audit.json)
- [İndirilen RCAEval örneklerinin erişim ve SHA-256 kayıtları](evidence/rcaeval_sample_verification.json)
- [Alternatif örneklerin erişim kayıtları](evidence/alternative_sample_verification.json)
- [Büyük arşivlerin kısmi erişim kanıtları](evidence/archive_access_probes.json)

Depo ve veri metadata'sı, sürüm kimlikleri, dosya boyutları ve kontrol tarihleri `research/evidence/` altında saklandı. Teknik kontroller yeniden üretilebilir. Bu dosyada seçilen yöntem henüz eğitilmiş, başarılı veya Bank ortamına uyarlanmış kabul edilmemeli. Erişim kontrolü 27 Ekim 2026 tarihindeki durumu doğrular.
