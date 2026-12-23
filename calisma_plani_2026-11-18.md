# Proje geliştirme planı

**18 Kasım 2026**

Plan, yerel çalıştırma sırasında bulunan hataları ve kod incelemesindeki eksikleri kapsıyor. İlk adım hesap ve işlem verilerinin yetkilendirilmesi.

| Sıra | İş | Kabul ölçütü |
| --- | --- | --- |
| 1 · Tamamlandı | Hesap, geçmiş ve bağlı işlemlerde yetkilendirme | Her iki çalışma modunda müşteri kendi kayıtlarını okuyabilir, kendi hesabında ATM işlemi yapabilir ve başka bir hesaba transfer gönderebilir. Yönetici işlevleri mevcut rolü doğrulanmış kullanıcıya açılır. Yetkisiz istek, hesap bakiyesine ve geçmişe erişmeden reddedilir. |
| 2 · Tamamlandı | Çelişkili telemetride kaynak kararı | Aynı izde çelişkili span görüldüğünde bu iz doğrulanmış desteğe girmez. Yeterli güvenilir kanıt varsa kaynak gösterilir, aksi durumda gerekçesiyle kararsız kalınır. Tam ve eksik iz örnekleri tekrar oynatılarak doğrulanır. |
| 3 · Tamamlandı | Hesap numarası çakışması | Yinelenen numara HTTP 409 ve kullanıcıya uygun mesaj verir. Beklenmeyen veritabanı hatasının ayrıntısı sunucu günlüğünde kalır. |
| 4 · Tamamlandı | Müşteri geçmişi ve grafik yükleme sırası | Hesap veya geçmiş isteği önce dönse de aynı hareketler aynı yön ve tutarla görüntülenir. Yükleme ve hata halleri görünür. |
| 5 · Tamamlandı | İstemci hatası ile servis arızası sinyalleri | 4xx ve 5xx panelde farklı sinyaller olarak görünür. Mevcut alarm ve model eşiğine etkisi kayıtlı örneklerle ölçülür. |
| 6 · Tamamlandı | Docker derleme bağlamı | Yerel veri seçkisi ve iz çıktıları imaj derlemesine dahil edilmez. Yeni bağlam boyutu ölçülür ve beş servis başarıyla başlatılır. |

## 1. Hesap ve işlem yetkilendirmesi

Beş servisli modda `AccountAccessFilter` zaten hesap ve geçmiş uçlarını koruyordu. İlk incelemede bu filtre gözden kaçmıştı. Somut açık, tek uygulama modundaki hesap/geçmiş istekleri ve bunlara bağlı erişim yollarındaydı. Filtre iki modda da etkin. Beş servisli mod kullanıcı durumunu Customer servisinden, tek uygulama modu kendi veritabanından okuyor. Hesap sahibi, yönetici ve yeni hesap oluşturma kuralları eylem bazında tanımlandı. [Servis sınırı](BankBackend-API/BankBackend/Infrastructure/AccountServiceBoundary.cs) · [Uygulama kayıtları](BankBackend-API/BankBackend/Program.cs)

- Müşteri kendi hesabını, vadesiz hesaplarını, geçmişini ve finansal danışmanlığını açabiliyor. Yeni müşteri hesabı kendi adına ve sıfır bakiye ile açılıyor. Tek uygulama modunda hesap yanıtı parola alanını atlıyor ve kimlik numarasını boş döndürüyor.
- Tüm hesapların listesi, genel işlem hacmi ve hesap yönetimi yöneticiye ayrıldı. Tek uygulama modundaki müşteri/rol yönetimi ve risk görünümü de mevcut yönetici rolünü doğruluyor. Hesap sahibinin ve bakiyenin doğrudan hesap güncellemesinden değiştirilmesi iki modda da reddediliyor.
- Tek uygulama modunda transfer kimliği doğrulanmış aktörle mevcut atomik işlemi çağırıyor. Gönderen hesap sahipliği işlem içinde denetleniyor. Müşteri, transfer alıcısı olarak başka bir hesabın kimliğini girebiliyor.
- Release derlemesi 0 hata ve 0 uyarıyla geçti. Beş servisli modda **67/67** kabul kontrolü, tek uygulama modunda **37 HTTP ve ortam kontrolü** ile **33 .NET/PostgreSQL testi** geçti. İki modda da geçici hesaplar temizlendi. [Mikroservis kabul çıktısı](tmp/account-access-microservices-20261118/acceptance.json) · [Tek uygulama kabul çıktısı](tmp/account-access-baseline-20261118/http-checks.json) · [.NET test çıktısı](tmp/account-access-baseline-20261118/baseline-tests.trx)

## 2. Çelişkili telemetride kaynak kararı

Canlı kaynak kuralı `transfer-response-stage-v2` sürümüne geçti. İzleyici aynı span kimliğinde çelişki tespit ettiğinde bütün izi HTTP kaynak hesabı dışında bırakıyor. Panel gözlenen Gateway 5xx sayısını, güvenilir destek sayısını ve dışarıda bırakma gerekçesini gösteriyor. Kalan izlerin en az beşi aynı adayı destekleyebiliyorsa kaynak gösteriliyor. Sonradan gelen çelişkiler kapanmış pencerenin kararını yeniden yazmıyor. Canlı kayıtların tekrar oynatılması, kayıttaki kural sürümünü kullanıyor. [Kural kodu](BankBackend-API/ml_live/http_source.py) · [Canlı izleme rehberi](BankBackend-API/LIVE_MONITOR.md)

17 Kasım sağlıklı ve Risk 503 kayıtlarındaki 25 pencerenin tamamı arşivden yeniden üretildi. Risk alarm penceresinde tam iz 46/46 destekle Risk’i gösterdi. Transfer sunucu kaydı çıkarılınca sonuç kararsız kaldı. Bir çelişkili iz eklenince 45 güvenilir iz Risk’i destekledi. Dört güvenilir iz kalacak şekilde 42 çelişki eklendiğinde sonuç kararsız kaldı. İki Python test paketindeki 77 test geçti. Panelin çelişki gerekçesi ayrıca JavaScript ile doğrulandı. [Arşiv tekrar sonuçları](tmp/http-trace-conflict-replay-20261118.json)

## 3. Hesap numarası çakışması

Hesap numarası benzersizliği PostgreSQL’de uygulanıyor. Hesap oluşturma sırasında ve tek uygulamadaki hesap numarası güncellemesinde bu kısıt ihlal edilirse API `account_number_conflict` koduyla HTTP 409 dönüyor. Müşteri paneli çakışmayı Türkçe ve İngilizce açıklıyor. Beklenmeyen hatalar ayrıntısıyla sunucuda kaydediliyor ve HTTP yanıtı genel mesajı veriyor. [Hesap uçları](BankBackend-API/BankBackend/Controllers/HesaplarsController.cs) · [Genel hata yönetimi](BankBackend-API/BankBackend/Middleware/ExceptionHandlingMiddleware.cs)

Mikroservislerde aynı hesap numarası için dört eşzamanlı isteğin biri 201, üçü 409 döndü ve veritabanında tek satır oluştu. **70/70** mikroservis kontrolü geçti. Tek uygulamada yinelenen oluşturma ve güncelleme 409 döndü. **39 HTTP ve ortam kontrolü**, **33 .NET/PostgreSQL testi** ve müşteri panelinde **5 JavaScript senaryosu** geçti. Her iki çalışma modunda beklenmeyen PostgreSQL hatası için genel 500 yanıtı ve ayrıntılı sunucu günlüğü doğrulandı. [Mikroservis kabulü](tmp/account-number-microservices-20261118/acceptance.json) · [Tek uygulama kabulü](tmp/account-number-baseline-20261118/http-checks.json) · [Hata yanıtı doğrulaması](tmp/account-number-errors-20261118.json)

## 4. Müşteri geçmişi ve grafik yükleme sırası

Panel açılırken hesap ve geçmiş istekleri paralel başlıyor. Tablo ve finansal özet, iki yanıt hazır olduğunda aynı işlem sınıflandırmasını kullanıyor. ATM yatırma ve çekme işlemleri ilgili giriş veya çıkışa ekleniyor. Müşterinin kendi hesapları arasındaki transfer tabloda nötr görünüyor ve gelir-gider toplamının dışında kalıyor. [Müşteri paneli](BankBackend-API/BankBackend/wwwroot/dashboard.html)

Hesap açma ve ATM işlemi tamamlandığında iki liste birlikte yenileniyor. Yeni bir yenileme başladığında önceki istekler iptal ediliyor ve geç dönen yanıtlar yok sayılıyor. Dil değişiminde mevcut veri yeniden gösteriliyor. Hesaplar erişilebilirken geçmiş isteği başarısız olursa hesap kartları ve transfer seçenekleri kullanılabiliyor. Hesaplar yüklenemezse panel işlem yönü göstermeden hata mesajı veriyor. Grafik kitaplığının yüklenemediği durumda işlem tablosu erişilebilir kalıyor. [Panel çevirileri](BankBackend-API/BankBackend/wwwroot/js/lang_utils.js)

İki yanıt sırası, geciken eski yanıt, yükleme hataları, dil değişimi ve işlem sonrası yenileme dahil **12 JavaScript senaryosu** geçti. Panelin güncel HTML ve çeviri dosyaları iki yerel modda HTTP üzerinden doğrulandı. Demo müşteriyle iki modda da tarayıcıdan Türkçe ve İngilizce hesap, geçmiş ve finansal özet görünümü kontrol edildi. Tek uygulama modunda **39 HTTP ve ortam kontrolü** ile **33 .NET/PostgreSQL testi** geçti. Mikroservis paketinin ilk koşusu Jaeger zaman aşımı izini 8 span ile okudu. Eksik üst bağlantı sonradan geldi ve iz 11 spana ulaştı. İkinci koşuda **70/70** kontrol geçti. Test hesapları her iki modda temizlendi. [JavaScript senaryoları](tmp/customer-dashboard-js-20261118.json) · [İlk mikroservis koşusu](tmp/customer-dashboard-microservices-20261118/acceptance.json) · [İkinci mikroservis koşusu](tmp/customer-dashboard-microservices-retry-20261118/acceptance.json) · [Tek uygulama sonuçları](tmp/customer-dashboard-baseline-20261118/http-checks.json) · [.NET test sonuçları](tmp/customer-dashboard-baseline-20261118/baseline-tests.trx)

## 5. HTTP 4xx ve 5xx telemetrisi

Canlı panel ve kayıtlı demolar servis başına HTTP 4xx ve 5xx sayılarını ve oranlarını ayrı gösteriyor. Payda aynı 10 saniyelik pencerede tamamlanan, durum kodu bilinen sunucu çağrıları. Kod kapsamı ayrıca gösteriliyor. Kod gözlenmemesi veya çelişkili veri nedeniyle pencerenin geçersiz olması durumunda oran boş görünüyor. Geç gelen kayıtlar kapanmış pencereyi yeniden yazmıyor. Canlı analiz zarfının `http_status_counts` alanı bu sayımları taşıyor. [Panel](BankBackend-API/assets/ml-api/index.html) · [Canlı izleme rehberi](BankBackend-API/LIVE_MONITOR.md)

14, 15 ve 17 Kasım’dan üç tamamlanmış pakette **14 oturum ve 294 pencere** kendi kayıtlarından yeniden üretildi. Toplam **8.968 sunucu span’ı 5xx** döndü ve 4xx görülmedi. 16 servis-penceresinde karşılaştırma için tam durum kodu kapsamı yoktu. Diğerlerinde birleşik hata oranı yalnızca 5xx oranıyla değiştirildiğinde hiçbir uygulama veya r2 kararı değişmedi. 189 sağlıklı pencerede uygulama 0, r2 ise her iki hesapta 44 alarm verdi. İki hesapta da müdahale içindeki 49 pencerenin tamamında uygulama ve r2 alarm verdi. [Arşiv sonuçları](tmp/http-status-split-20261118.json) · [Tekrar komutu](BankBackend-API/scripts/evaluate_http_status_split.py)

4xx etkisi ayrıca 81 Gateway çağrısı bulunan sağlıklı bir pencere üzerinden kontrollü olarak ölçüldü. Bir çağrı 4xx kabul edildiğinde mevcut %0 hata eşiği uygulama alarmı üretti. 17 çağrı 4xx kabul edildiğinde r2 puanı 2,664’ten 20,988’e çıkarak 7,925 eşiğini aştı. Aynı senaryolarda yalnızca 5xx oranıyla iki alarm da kapalı kaldı. Bu karşılaştırma diğer girdileri sabit tuttu. Canlı uygulama politikası ve donmuş r2 modeli mevcut birleşik oranla çalışıyor. [Duyarlılık hesabı](tmp/http-status-split-20261118.json)

Yerel canlı kontrolde 13 başarılı okuma ve oturum gerektiren uçtan 13 beklenen 401 alındı. Örnek Gateway penceresinde 4xx **1/2**, 5xx **0/2** ve kod kapsamı **2/2** çıktı. Birleşik eşik uygulama alarmı verirken HTTP kaynak kuralı Gateway 5xx izi gözlemlemedi. Tarayıcıda kayıtlı Risk penceresinde Gateway **0/99 4xx** ve **77/99 5xx** gösterdi. Eksik çağrı izi örneğinde kaynak kararsız kaldı ve oranlar özgün pencereden geldi. **54 canlı izleyici testi ve 25 ML API testi** geçti. [Canlı kontrol çıktısı](tmp/http-status-split-live-20261118.json)

## 6. Docker derleme bağlamı

Gateway, Transfer, Müşteri ve Risk için paylaşılan bağlam artık dört servis projesini, `global.json` dosyasını ve bağlantı verilen altı ortak C# dosyasını içeriyor. Yerel veri seçkileri, modeller, deney ve telemetri çıktıları bu derlemenin dışında. Collector ve deney kontrolleri dosyalarına Compose bağları üzerinden erişiyor. Hesap servisi kendi `BankBackend/` bağlamını kullanıyor. Yeni bir ortak kaynak bağlandığında bağlam kuralına eklenmesi gerektiği yerel çalıştırma rehberine yazıldı. [Bağlam kuralları](BankBackend-API/.dockerignore) · [Mikroservis rehberi](BankBackend-API/MICROSERVICES.md)

| Paylaşılan bağlam | Dosya | Dosya içeriği boyutu |
| --- | ---: | ---: |
| Önceki kurallar | 815 | 361.985.965 bayt · 345,2 MiB |
| Yeni kurallar | 19 | 49.790 bayt · 48,6 KiB |

Dosya içeriği boyutu **%99,986** azaldı. Önceki değer o sıradaki disk dosyalarının boyutları eski hariç tutma kurallarına göre toplanarak hesaplandı. Yeni değer, BuildKit’in `COPY .` ile dışa aktardığı dosyalar sayılarak doğrulandı. Ölçüm dosya içeriklerini kapsıyor. Docker'ın önbelleğe göre değişen ağ aktarımı ayrı bir ölçü. [Bağlam ölçümü ve dosya listesi](tmp/docker-context-size-20261118.json) · [Docker bağlamı belgeleri](https://docs.docker.com/build/concepts/context/#dockerignore-files)

Dört ortak bağlam derlemesinde `dotnet publish` başarıyla çalıştı. Hesap derlemesi mevcut önbelleği kullandı. Beş uygulama konteyneri güncel yerel imajlarla yeniden oluşturuldu ve ağ içindeki beş `/health` ucu 200 döndü. Gateway, tek uygulama modu, Prometheus ve Jaeger yerel adresleri de yanıt verdi. **70/70 mikroservis kabul kontrolü** geçti ve geçici kayıtların temizliği doğrulandı. Yeniden başlatılan canlı izleyici yeni Gateway sürecinden bir pencere aldı. [İmaj ve sağlık doğrulaması](tmp/docker-context-services-20261118.json) · [Mikroservis kabul çıktısı](tmp/docker-context-microservices-20261118/acceptance.json) · [Canlı pencere](tmp/docker-context-live-20261118.json)

Altı maddelik geliştirme planı tamamlandı.

## Takip çalışması · Jaeger kabul testi

Kabul betiği aynı Jaeger izini en fazla 30 saniye boyunca sorguluyor. Beş servisin span'ları, Account sunucu span'ı ve Account → Transfer → Gateway üst çağrı zinciri aynı kayıtta doğrulanınca test ilerliyor. Gecikme senaryosu ayrıca beklenen Account süresini doğruluyor. Süre dolarsa eldeki son iz ile başarısız kontrolün ayrıntısı, sorgu sayısı da `acceptance.json` içinde saklanıyor. [Bekleme ve değerlendirme kodu](BankBackend-API/scripts/jaeger_acceptance.py) · [Kabul betiği](BankBackend-API/scripts/verify_microservices.py)

Daha önce takılan izin ilk 8 span'lık ve son 11 span'lık görüntüleri sırasıyla oynatıldı. İlk görüntüde beş servis görünüyordu ve Account'un üst çağrısı eksikti. İkinci görüntü tam zincirle geçti. **5 regresyon testi** ve **70/70 yerel mikroservis kabul kontrolü** geçti. Yeni kabul koşusunda zaman aşımı izi dördüncü sorguda tamamlandı. Geçici test kayıtlarının temizliği doğrulandı. [Eski izin tekrar sonucu](tmp/jaeger-acceptance-replay-20261118.json) · [Yeni kabul çıktısı](tmp/jaeger-acceptance-microservices-20261118/acceptance.json)

## Takip çalışması · ATM işlem anahtarları

Panel ATM onay düğmesini istek sürerken devre dışı bırakıyor. İşlem anahtarı, türü ve tutarı hesap bazında tarayıcıda saklanıyor. Bağlantı kesilirse veya sunucu sonucu kesinleştiremezse aynı hesap açıldığında bu bilgiler geri yükleniyor. İki çalışma modunda da API aynı kullanıcı, anahtar ve içerik için ilk kaydedilen bakiyeyi döndürüyor. Aynı anahtarla farklı tutar veya işlem türü 409, başka kullanıcı 403 alıyor. Mevcut anahtarsız istemciler her çağrıyı ayrı bir işlem olarak gönderebiliyor. [Panel](BankBackend-API/BankBackend/wwwroot/dashboard.html) · [ATM uçları](BankBackend-API/BankBackend/Controllers/HesaplarsController.cs)

ATM servisi hesabı PostgreSQL satır kilidi altında okuyor. Bakiye, hareket ve makbuz tek veritabanı işleminde kaydediliyor. Yetersiz bakiye nedeniyle kesinleşen ret aynı anahtarla yeniden oynatılıyor. Tutar iki ondalıkla ve veritabanının bakiye sınırıyla doğrulanıyor. Tek uygulama eksik makbuz tablosunu başlangıçta ortak SQL dosyasından ekliyor. Aynı dosyanın boş mikroservis veritabanında çalıştığı ayrı geçici hacimde doğrulandı. [ATM servisi](BankBackend-API/BankBackend/Services/AtmService.cs) · [Makbuz SQL'i](BankBackend-API/BankBackend/Sql/operation_receipts.sql) · [Boş hacim doğrulaması](tmp/atm-receipt-bootstrap-20261118.json)

Her modda aynı yatırma anahtarıyla altı, aynı çekme anahtarıyla altı eşzamanlı HTTP isteği gönderildi. Her grup tek hareket oluşturdu. Daha sonra yatırma anahtarıyla yapılan tekrar, çekme sonrasındaki bakiye yerine ilk kaydedilen bakiyeyi döndürdü. Makbuz yazımının zorla başarısız edildiği PostgreSQL testinde bakiye ve hareket geri alındı. **36 .NET/PostgreSQL testi**, **39 tek uygulama HTTP ve ortam kontrolü**, **70 mikroservis kontrolü** ve **5 panel senaryosu** geçti. Geçici kayıtlar temizlendi. [Doğrudan ATM HTTP testi](tmp/atm-http-20261118.json) · [.NET test çıktısı](tmp/atm-baseline-20261118/baseline-tests.trx) · [Tek uygulama kabulü](tmp/atm-baseline-20261118/http-checks.json) · [Mikroservis kabulü](tmp/atm-microservices-20261118/acceptance.json) · [Panel senaryoları](tmp/atm-dashboard-tests-20261118.json)

19 Kasım yerel kontrolünde iki banka modu da HTTP 200 döndürdü ve güncel ATM panelini sundu. Yeniden açılan canlı izleyici Gateway üzerinden yapılan üç çağrıyı ilk penceresine işledi. [Canlı pencere doğrulaması](tmp/atm-live-20261119.json)

## 19 Kasım · Tek uygulama transfer koruması

Tek uygulama transfer ucu panelin gönderdiği `Idempotency-Key` değerini ortak makbuz yordamına iletiyor. Aynı kullanıcı, anahtar ve içerikle tekrar gönderilen transfer ilk bakiyeyi döndürüyor. Aynı anahtar farklı içerikte 409, başka kullanıcıda 403 veriyor. Eski istemcilerin anahtarsız çağrıları ayrı işlem olarak çalışıyor. [Transfer ucu](BankBackend-API/BankBackend/Controllers/TransferController.cs) · [Tek uygulama rehberi](BankBackend-API/BASELINE.md)

Panel, yeni bir transfer göndermeden önce anahtarı tarayıcıya kaydediyor. Bağlantı kaybı, oturum hatası veya geçici sunucu hatasında anahtarı saklıyor. Önceki sürümden kalmış işlemler tek uygulamada makbuz üzerinden sorgulanıyor. Makbuz yoksa istek 412 dönüyor ve kullanıcı geçmişi kontrol ettikten sonra bekleyen kaydı temizleyebiliyor. **37 .NET/PostgreSQL testi, 46 tek uygulama HTTP ve ortam kontrolü, 70 mikroservis kontrolü, 4 transfer ve 5 ATM panel senaryosu** geçti. Her iki yerel modun güncel panel dosyalarını sunduğu doğrulandı. [Tek uygulama kabulü](tmp/transfer-baseline-20261119/http-checks.json) · [.NET sonuçları](tmp/transfer-baseline-20261119/baseline-tests.trx) · [Mikroservis kabulü](tmp/transfer-microservices-20261119/acceptance.json) · [Transfer paneli testleri](tmp/transfer-dashboard-tests-20261119.json)

Tek uygulamada aynı anahtarlı **16 eşzamanlı HTTP çağrısı** tek hareket ve tek makbuz oluşturdu. Sonraki bir transfer bakiyeyi değiştirdikten sonra eski anahtarla sorgu ilk bakiyeyi döndürdü. Geçici hesaplar ve makbuz temizlendi. [Eşzamanlı HTTP doğrulaması](tmp/transfer-concurrent-20261119.json)

## 19 Kasım · Eşit iz kaybı ve 5xx referansı

Yeni çevrimdışı araç, mühürlü oturumdaki ilk tam uygulama alarmı penceresini sabitliyor. Bu pencere içinde tamamlanmış Transfer istemci ve karşı servis sunucu span'larından uygun çiftleri belirliyor. Her tohumda uygun çiftlerin yaklaşık %20'sini iki span'ıyla birlikte görünümden çıkarıyor. Rastgele ve ardışık maskeler, toplam çift sayısını ve hedef servis başına kayıp sayısını eşit tutuyor. Maske seçimi HTTP yanıt kodunu ve arıza etiketini kullanmıyor. Araç seçilen çağrı kimliklerini, etkilenen Gateway 5xx izlerini, blok süresini ve tekrar eden seçimleri kaydediyor. [Maske ve 5xx yordamı](BankBackend-API/scripts/window_trace_loss.py) · [Arşiv tekrar aracı](BankBackend-API/scripts/evaluate_window_trace_loss.py)

5xx referansı her serviste en az beş geçerli HTTP kodu gözlendiğinde en yüksek pozitif 5xx oranını arıyor. Eşit oranlarda kararsız kalıyor. Aynı görünür span kümesine kayıtlı normalize p95, özgün HTTP çağrı zinciri ve tanı amacıyla güncel korumalı zincir de uygulanıyor.

| Yöntem | Maskesiz doğru / yanlış / kararsız | Ardışık | Rastgele |
| --- | ---: | ---: | ---: |
| Normalize p95 | 2 / 1 / 1 | 20 / 10 / 10 | 20 / 10 / 10 |
| 5xx oranı | 0 / 2 / 2 | 0 / 20 / 20 | 0 / 20 / 20 |
| Özgün HTTP zinciri | 4 / 0 / 0 | 0 / 0 / 40 | 0 / 0 / 40 |
| Korumalı HTTP zinciri | 4 / 0 / 0 | 0 / 0 / 40 | 0 / 0 / 40 |

Pilot, dengeli ve yazma ağırlıklı iki arşiv paketindeki dört Account/Risk olayını içeriyor. 40 maske çifti dört olaydan üretildi. Maskesiz Account pencerelerinde 5xx oranı Transfer'i seçti. İki Risk penceresinde Risk ve Transfer oranları eşitti. 108 sağlıklı pencerede 5xx adayı çıkmadı. İkinci çalıştırmada aynı SHA-256 değeri üretildi. Bu sonuçlar arşivdeki teknik pilotun kapsamındadır. [Mühürlü tekrar çıktısı](tmp/window-trace-loss-20261119.json) · [Çıktı mührü](tmp/window-trace-loss-20261119-seal.json)

Her olayda 10 tohum ardışık koşulda 9 farklı blok, rastgele koşulda 10 farklı maske üretti. Korumalı zincirde her iki koşulun 40 maskesinde kararsızlığın nedeni farklı servisleri destekleyen izlerdi. Eşit çift ve servis kotaları altında rastgele maskeler daha fazla ayrı Gateway 5xx izine dokundu. Etkilenen iz sayısı olay ve maskeye göre çıktı dosyasında bulunuyor. [Maske ayrıntıları](tmp/window-trace-loss-20261119.json)

## 19 Kasım · Donmuş dedektörlerin arşiv karşılaştırması

Aynı 8 oturumun 168 kayıtlı isteği üzerinde yönlü r2 ve Isolation Forest aynı karar kapsamıyla karşılaştırıldı. Yönlü r2'nin puanları arşiv yanıtlarıyla eşleşti. İki yöntem de 108 sağlıklı pencerede alarm vermedi. İlk olay alarmı, tam müdahale pencereleri arasından seçildi. Gecikme makbuzdaki ilk isabet ile arşivdeki yanıt teslimi arasından hesaplandı. [Tekrar aracı](BankBackend-API/scripts/evaluate_archive_detectors.py) · [Sonuç ve tanı çıktısı](tmp/archive-detector-diagnostics-20261119.json)

| Yöntem | Yakalanan olay | Müdahale alarmı | Müdahale kapsamı | Ortanca teslim gecikmesi |
| --- | ---: | ---: | ---: | ---: |
| Yönlü r2 | 4/4 | 28/28 | 28/28 | 35,16 sn |
| Isolation Forest | 0/4 | 0/28 | 28/28 | — |

Model envanteri, sağlıklı eğitim verisinde sabit olan hata oranının beş servisin Isolation Forest modellerinde girdi hesabı dışında kaldığını gösterdi. Diğer girdiler sabit tutularak hata oranı sıfırlandığında yönlü r2'nin 28 müdahale alarmı kapandı ve Isolation Forest puanları aynı kaldı. Arşiv pilotu bu dört olay için ayrımı açıklıyor. Bağımsız yeni olayların ölçülmesi ve protokolün dondurulması kalan iş. [Sonuç mührü](tmp/archive-detector-diagnostics-20261119-seal.json) · [Çalıştırma komutları](BankBackend-API/LIVE_VALIDATION.md#arşivden-çevrimdışı-tekrar)

Geçişte iki yöntem de 8 pencerenin tamamında karar üretti. Yönlü r2 sekizinde alarm verdi, Isolation Forest sıfırında alarm verdi. Toparlanmadaki 24 pencerenin tamamında iki yöntem de alarm vermedi. Bu pencereler sağlıklı yanlış alarm ve tam müdahale yakalama paydalarından ayrı tutuldu. İkinci koşuda tanı raporu aynı SHA-256 değerini üretti. [Faz bazında kayıtlar](tmp/archive-detector-diagnostics-20261119.json)

## 19 Kasım · Son yerel doğrulama

Release derlemesi 0 hata ve 0 uyarıyla geçti. Çalıştırıcı testlerinde 18, canlı izleyicide 54, ML API'de 25 ve V2 dedektör paketinde 12 Python testi geçti. Tek uygulamanın 46 HTTP ve ortam kontrolü son kez çalıştırıldı ve geçici veriler temizlendi. Banka, ML API, Prometheus ve Jaeger uçları 200 döndürdü. Canlı izleyici doğrulamada gönderilen Gateway çağrısını yeni bir pencereye aldı. [Son tek uygulama kabulü](tmp/transfer-baseline-final-20261119/http-checks.json) · [Servisler ve canlı pencere](tmp/session-health-20261119.json)

Bağımsız araştırma için bir sonraki kayıt, sürümleri ve ön kontrolü dondurulmuş 12 yeni sağlıklı–503 çiftini kapsar. Dört hücrede Account ve Risk için dengeli ve yazma ağırlıklı profillerin üçer çifti bulunur. 19 Kasım'daki arşiv pilotu teknik geliştirme kanıtı olarak saklanır. [Deney tasarımı](tubitak_2209a_yontem_karari_2026-11-09.md#g-nihai-araştırma-planı)

## 19 Kasım · Bağımsız HTTP 503 veri toplama

12 çift ve 24 ölçüm oturumu ilk trafikten önce `b2641acf7b4510fbe0727511e9adcc1cb472e52d1ddd44dd8b3887c3fbb1960b` SHA-256 değeriyle mühürlendi. Her turda dört hücre birer kez çalışır. Altı çiftte kontrol, altı çiftte müdahale önce gelir. Her çiftin iki oturumu aynı yeni tohum, istek sırası ve yükü paylaşır. Ölçümler `test` rolündedir. Alarm çıkmayan geçerli oturumlar veri setinde kalır. [Protokol](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/protocol.json) · [Protokol mührü](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/protocol-seal.json)

Ön kontrolde üç hesap, bir başlangıç hareketi, üç etkin müşteri ve sıfır makbuz, outbox veya Risk kaydı doğrulandı. Beş uygulamanın güncel imaj kimliği eğitim ortamındakinden farklı. Güncel imajlar bütün yeni oturumlar için sabitlendi ve eğitim imajları da protokolde saklandı. Windows güç planı, Docker'ın 8 CPU ve 7,70 GiB bellekle çalışması, cgroups v2, donmuş model kimlikleri, kaynak özetleri ve saat uyumu doğrulandı. İlk ön kontrolde 1,07 ms duvar saati ile monoton saat farkı ölçüldü. [Ön kontrol](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/preflight-dd6e16b3.json)

Yönlü r2 ve Isolation Forest tam kayıtlarda karşılaştırılacak. p95, 5xx oranı ve HTTP zinciri, müdahalenin ilk tam uygulama alarmı penceresinde değerlendirilecek. Korumalı zincir tanısı, eşit rastgele ve ardışık iz kaybı altında rapora eklenecek. Maskeler olay içinde tekrarlanır. Olay başına doğru, yanlış ve kararsız oran farkları ile dört hücrenin sonuçları ayrı hesaplanır. Yeni plan dahil canlı izleyici paketinde 56 test, çalıştırıcı paketinde 18 test ve yeni olay düzeyi özetinin hedefli testi geçti. [Çalıştırma rehberi](BankBackend-API/LIVE_VALIDATION.md#bağımsız-account-ve-risk-http-503-çalışması)

İlk dengeli Account çifti **2/2 oturumla teknik kabulden geçti**. Kontrol 2.406 HTTP 200 döndürdü. Müdahale 1.960 HTTP 200 ve makbuzla doğrulanan 446 HTTP 503 üretti. Her oturumda 21 HTTP kaynak penceresi çevrimdışı tekrarla eşleşti. En uzun canlı teslim gecikmesi kontrol için 15,70, müdahale için 15,73 saniyeydi. Çalıştırıcı kabul kaydını mühürleyip çift sınırında durakladı. **11 çift kaldı.** Sıradaki eş, yazma ağırlıklı Risk için önce 503 müdahalesini, sonra sağlıklı kontrolü çalıştıracak. İki dedektör ve kaynak yöntemlerinin bağımsız karşılaştırması 24 oturum tamamlanınca yapılacak. [Durum](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/state.json) · [Durum mührü](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/state-seal.json) · [503 müdahale makbuzu](BankBackend-API/experiments/runs/20261119T085908Z-live-02-bank-account-treatment-22c78f2d/labels/fault-receipt.json)

Kapanışta iki ham oturumun mühürleri doğrulandı. Deney kilitlerinin kalktığı, arıza anahtarlarının kapalı olduğu ve veritabanının başlangıç durumuna döndüğü gözlendi. Tek uygulama, Gateway, ML API, Prometheus ve Jaeger sağlık uçları HTTP 200 döndürdü. Olağan canlı izleyici 60 dakikalık yerel çalışma için yeniden başlatıldı. [Canlı izleyici durumu](BankBackend-API/observability/runs/20261119T090652Z-live-38eb1d30/status.json)

### İlk deney turu tamamlandı

Sonraki çalışma oturumunda aynı protokolle üç çift daha alındı ve altı oturumun tamamı teknik kabulden geçti. Toplam **4/12 çift ve 8/24 oturum** kabul edildi. Böylece ilk turdaki dört hücrede birer çift var. Yeni üç çiftin 126 HTTP kaynak penceresi çevrimdışı tekrarla eşleşti ve müdahale yanıtlarının tamamı ilgili servis makbuzuyla doğrulandı. [Kabul kaydı](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/state.json) · [Durum mührü](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/state-seal.json)

| İlk turda bu oturumda alınan çift | Kontrol HTTP 200 | Müdahale HTTP 200 | Makbuzla eşleşen HTTP 503 | En uzun canlı teslim |
| --- | ---: | ---: | ---: | ---: |
| Risk, yazma ağırlıklı | 3.006 | 2.263 | 743 | 15,52 sn |
| Account, yazma ağırlıklı | 3.006 | 2.285 | 721 | 15,53 sn |
| Risk, dengeli | 2.406 | 2.004 | 402 | 15,43 sn |

İlk başlatmada normal izleyici kapanırken `owner.json` dosyası yokluk kontrolü ile okuma arasında silindi ve komut hata verdi. Deney trafiği başlamadan önce izleyicinin durduğu doğrulandı ve çalışma aynı mühürle sürdürüldü. Kapanış betiğinde dosya doğrudan okunuyor. İzleyici dosyayı kaldırmışsa komut başarıyla tamamlanıyor. İzin hatası ve bozuk JSON hata olarak iletilmeye devam ediyor. Üç durum kontrollü testte doğrulandı ve mevcut deney mührü tekrar denetlendi. [Kapanış betiği](BankBackend-API/scripts/Stop-LiveMonitor.ps1)

Çalışma çift sınırında mühürlü olarak durakladı. Veritabanının başlangıç durumuna döndüğü, arıza anahtarlarının kapalı ve deney kilitlerinin boş olduğu doğrulandı. **8 çift kaldı.** İkinci tur, yazma ağırlıklı Risk çiftinde önce sağlıklı kontrol, ardından HTTP 503 müdahalesiyle başlayacak. Yöntem değerlendirmeleri 24 kabul edilmiş oturum tamamlanınca üretilecek. [Devam komutu](BankBackend-API/LIVE_VALIDATION.md#bağımsız-account-ve-risk-http-503-çalışması)

Kapanış sonrasında iki banka modu, ML API, Prometheus ve Jaeger HTTP 200 döndürdü. Yeniden açılan normal izleyici ilk penceresini hatasız kapattı. [İzleyici durumu](BankBackend-API/observability/runs/20261119T101749Z-live-c360954b/status.json)

### İkinci deney turu ve teknik tekrar

İkinci turun ilk yazma ağırlıklı Risk kontrolünde 3.006 çağrının tamamı HTTP 200 döndü. Eşlenen müdahale 710 makbuzla eşleşen HTTP 503 ve 21 tekrarlanabilir pencere verdi. Trafik üreticisi ısınmanın sonunda iki planlı istekte 250 ms gönderim sınırını aştı. 883 ve 884 numaralı istekler 324,32 ve 250,07 ms gecikmeyle düşürüldü. Bu iki kayıp nedeniyle müdahale teknik kabul dışı kaldı. Kayıtlar ilk pakette tutuldu ve sağlıklı eş, yeni örnekleme aktarılmadı. [İlk paketin durumu](BankBackend-API/experiments/studies/20261119T084555Z-independent-http503-301e8923/state.json) · [Geçersiz oturumun istekleri](BankBackend-API/experiments/runs/20261119T103343Z-live-10-bank-risk-treatment-58df7ebe/requests.jsonl)

İlk turun dört tam çifti ham oturum ve hazırlık kayıtlarından tekrar doğrulandı. Devam protokolü bu sekiz kabulü aktardı ve yalnızca tamamlanmamış Risk çiftinin iki koşulu için ortak yeni tohum kaydetti. Hücre sırası, diğer çiftlerin tohumları, model ve kabul eşikleri korundu. Trafik ve model kodu aynı kaldı. Collector arşiv yolu tekrarın önceki ham belgelerini koruyacak biçimde ayrıldı. Paket `d21b5eca9d55b6fda09c397e2b59031cecebf0fa2486e561ed63930816b9da19` SHA-256 özetiyle mühürlendi ve ön kontrol geçti. Canlı hat paketinin 57, çalıştırıcı paketinin 21 testi geçti. [Devam protokolü](BankBackend-API/experiments/studies/retry-010-301e8923/20261119T084555Z-independent-http503-301e8923/protocol.json) · [Devam aracı](BankBackend-API/scripts/continue_independent_http.py)

Devam paketinde ikinci turun dört çifti de kabul edildi. Toplam **8/12 çift ve 16/24 oturum** tamamlandı. Yeni sekiz oturumda 168 HTTP kaynak penceresi çevrimdışı tekrarla eşleşti. Dört müdahalede toplam 2.299 HTTP 503 yanıtı ilgili servis makbuzuyla doğrulandı. [Güncel durum](BankBackend-API/experiments/studies/retry-010-301e8923/20261119T084555Z-independent-http503-301e8923/state.json) · [Durum mührü](BankBackend-API/experiments/studies/retry-010-301e8923/20261119T084555Z-independent-http503-301e8923/state-seal.json)

| İkinci turdaki çift | Kontrol HTTP 200 | Müdahale HTTP 200 | Makbuzla eşleşen HTTP 503 |
| --- | ---: | ---: | ---: |
| Risk, yazma ağırlıklı | 3.006 | 2.283 | 723 |
| Risk, dengeli | 2.406 | 1.997 | 409 |
| Account, dengeli | 2.406 | 1.974 | 432 |
| Account, yazma ağırlıklı | 3.006 | 2.271 | 735 |

Çalışma tam çift sınırında durakladı. **Dört çift kaldı.** Üçüncü tur, yazma ağırlıklı Account çiftinde sağlıklı kontrolle başlayacak. Devam ve değerlendirme komutlarında iç diziniyle birlikte yeni mühürlü paket yolu kullanılır. [Çalıştırma rehberi](BankBackend-API/LIVE_VALIDATION.md#bağımsız-account-ve-risk-http-503-çalışması)

Kapanışta 16 ham oturumun mühürleri, ilk denemenin arşivlerinin yerinde durduğu, veritabanının başlangıç durumuna döndüğü ve deney kilitlerinin boş olduğu doğrulandı. Beş sağlık ucu HTTP 200 döndürdü ve olağan canlı izleyici yeniden açıldı. [Canlı izleyicinin durumu](BankBackend-API/observability/runs/20261119T115913Z-live-8349d8fc/status.json)

### Üçüncü deney turu

İlk yazma ağırlıklı Account kontrolünde 3.006 çağrının tamamı HTTP 200 döndü. Eşlenen müdahalede 719 HTTP 503 makbuzla eşleşti ve 21 pencere tekrarlandı. Trafik üreticisi ısınmada 230 numaralı isteği 318,83 ms gönderim gecikmesi nedeniyle düşürdü. Kayıp 250 ms sınırını aştığı için müdahale teknik kabul dışı kaldı. İki ham oturum korundu ve deneyin önceki iki turundaki 16 kabul kaydını taşıyan yeni devam protokolüne geçildi. [İlk denemenin durumu](BankBackend-API/experiments/studies/retry-010-301e8923/20261119T084555Z-independent-http503-301e8923/state.json) · [İstek kaydı](BankBackend-API/experiments/runs/20261119T121241Z-live-18-bank-account-treatment-6d55ab55/requests.jsonl)

İki önceki turun 16 oturumu ham veriden yeniden doğrulandı. Üçüncü turun devam paketi yalnız yazma ağırlıklı Account çiftinin iki koşuluna yeni ortak tohum verdi. Diğer tüm oturum tanımları ve çalışma kodu aynı kaldı. Devam protokolü `174dd624d8c566a81d87ebe6e6e5a9799ba784dfa6425ab64f79d723bfdc0cef` SHA-256 özetiyle mühürlendi. [Üçüncü tur protokolü](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/protocol.json)

Son dört çiftle veri toplama **12/12 çift ve 24/24 oturumda** tamamlandı. Üçüncü turun 168 HTTP kaynak penceresi çevrimdışı tekrarla eşleşti. Son dört müdahalede toplam 2.311 HTTP 503 yanıtı ilgili servislerin makbuzlarıyla doğrulandı. [Tamamlanan durum](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/state.json) · [Durum mührü](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/state-seal.json)

| Üçüncü turdaki çift | Kontrol HTTP 200 | Müdahale HTTP 200 | Makbuzla eşleşen HTTP 503 |
| --- | ---: | ---: | ---: |
| Account, yazma ağırlıklı | 3.006 | 2.288 | 718 |
| Risk, dengeli | 2.406 | 1.941 | 465 |
| Risk, yazma ağırlıklı | 3.006 | 2.285 | 721 |
| Account, dengeli | 2.406 | 1.999 | 407 |

### Bağımsız veri setinin teknik kapanışı

Kesintiden sonra 24 ölçüm ve 24 hazırlığın teknik incelemesi baştan çalıştırıldı ve mühürlendi. Dört deney hücresinde üçer tam çift var. Kabul edilen oturumlarda 64.944 planlı istek gönderildi. 6.922 HTTP 503 yanıtı hedef servis makbuzlarıyla birebir eşleşti. 504 canlı HTTP kaynak penceresinin tamamı çevrimdışı kayıttan doğrulandı. Pencere kapanışından canlı teslimata en uzun süre 15,98 saniyeydi. Bu süre, dedektör tablosundaki ilk makbuz isabetinden alarma kadar olan gecikmeden ayrı bir ölçümdür. [Teknik inceleme](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/review.json)

Ham istekler ve mühürler ayrı bir denetimde tekrar okundu. 12 çiftin tohum ve istek planı eşleşti. Önceki iki geçersiz müdahale ile eşsiz kalan iki sağlıklı kontrolün mühürleri ve devam zinciri doğrulandı. Kabul edilen kayıtlarda gönderici kaybı görülmedi. [Bağımsız ham kayıt denetimi](tmp/independent-http503-final-audit-20261119.json)

### Donmuş dedektörlerin bağımsız karşılaştırması

Her iki yöntem aynı 504 arşiv penceresinde çalıştırıldı. Tabloda 324 sağlıklı pencerenin ve doğrulanmış müdahaleye bütünüyle düşen 84 pencerenin sonuçları yer alıyor. İki yöntem bu iki gruptaki bütün pencerelerde karar üretti. Aynı oturumda art arda gelen sağlıklı alarmlar bir alarm bölümü sayıldı. Teslim gecikmesi ilk makbuz isabetinden ilk tam müdahale alarmının kaydedilmiş teslimine kadar ölçüldü. [Mühürlü dedektör tekrarı](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/detector-replay.json)

| Yöntem | Yakalanan olay | Sağlıklı pencerede alarm | Sağlıklı alarm bölümü/saat | Müdahale penceresinde alarm | Ortanca teslim gecikmesi |
| --- | ---: | ---: | ---: | ---: | ---: |
| Yönlü r2 | 12/12 | 43/324 (%13,27) | 8,89 | 84/84 | 35,14 sn |
| Isolation Forest | 1/12 | 50/324 (%15,43) | 14,44 | 6/84 | 35,13 sn (1 olay) |

Yönlü r2, dört hücrenin her birinde 3/3 olay yakaladı. Isolation Forest yalnız dengeli Account hücresinde 1/3 olay yakaladı. İki dedektörün sağlıklı alarmlarının tamamı Account çiftlerinin sağlıklı fazlarında görüldü. 24 sınır penceresinde yönlü r2 24, Isolation Forest 2 alarm verdi. 72 toparlanma penceresinde ikisi de 6 alarm verdi. [Hücre ve pencere ayrıntıları](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/detector-replay.json)

Müdahale pencerelerinde yalnız iz hata oranı sıfırlandığında yönlü r2’nin alarmı 84’ten 6’ya, yakaladığı olay sayısı 12’den 2’ye indi. Isolation Forest’ın beş servis modelinde bu özellik kullanılan girdiler arasında yer almıyor. Aynı tanıda puanları, altı pencere alarmı ve tek olay yakalaması değişmedi. Ayrı uygulama sinyali 12 olayı yakaladı ve sağlıklı 324 pencerede 3 alarm verdi. [Girdi tanısı](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/detector-replay.json) · [Uygulama sinyali](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/application-fault-evaluation.json)

### Sağlıklı r2 alarmlarının çevrimdışı tanısı

Donmuş modelin özellik katkıları ham girdilerden yeniden hesaplandı ve arşiv puanlarıyla karşılaştırıldı. Sağlıklı 43 r2 alarmı beş oturuma yayıldı. Bu alarmların 42’si Account kontrollerinde, biri dengeli Account müdahalesinin sağlıklı başlangıcında görüldü. Hiçbiri uygulama alarmıyla çakışmadı. Bir pencere birden çok sinyalle eşleşebiliyor. 25 pencerede geçmiş p50 gecikmesi, 17’sinde anlık p50, 10’unda geçmiş CPU ve 9’unda anlık CPU kendi servis eşiğini aştı. Gateway’in geçmiş p50 eşiği 25 pencerede, Transfer’in en az bir eşiği 32 pencerede aşıldı. [Özellik katkısı tanısı](tmp/independent-http503-healthy-alarm-diagnostics-20261119.json)

Kontrol oturumları müdahale olmadan yürütüldü. Account burada eşlenen müdahalenin deney etiketidir. Deney sonrasında yapılan tek özellikli duyarlılık kontrolünde, anlık p50 katkısı sıfırlandığında sağlıklı r2 alarmı 43’ten 29’a indi. Geçmiş p50 katkısı ayrı olarak sıfırlandığında 32’ye indi. Bu iki tanıda da 12 HTTP 503 olayı yakalandı. Canlı puanlama ve mühürlü değerlendirme eşikleri sabit kaldı. Bir sonraki geliştirme çalışmasında Account kontrollerinin sağlıklı p50 ve CPU dağılımı ayrı geliştirme verisiyle sınanacak. [Çevrimdışı duyarlılık tablosu](tmp/independent-http503-healthy-alarm-diagnostics-20261119.json)

### Ortak alarm penceresinde kaynak belirleme

12 müdahalenin tamamında uygulama alarmının ilk tam penceresi bulundu. Rastgele ve ardışık koşullar, her olayda on tohum için aynı sayıda ve aynı hedef servis kotalarında Transfer çağrı çifti çıkardı. Maske başına 18–51 çift çıkarıldı. Maskeli sütunlar aynı 12 olayda yinelenen 120 koşulu gösterir. Her hücrede sıra doğru, yanlış ve kararsız karardır. [Mühürlü iz kaybı çıktısı](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/window-trace-loss.json)

| Yöntem | Tam kayıt · 12 olay | Ardışık kayıp · 120 tekrar | Rastgele kayıp · 120 tekrar |
| --- | ---: | ---: | ---: |
| Normalize p95 | 4 / 3 / 5 | 41 / 29 / 50 | 42 / 28 / 50 |
| 5xx oranı | 0 / 6 / 6 | 0 / 60 / 60 | 0 / 60 / 60 |
| Özgün HTTP zinciri | 12 / 0 / 0 | 0 / 0 / 120 | 0 / 0 / 120 |
| Korumalı zincir tanısı | 12 / 0 / 0 | 0 / 0 / 120 | 0 / 0 / 120 |

İki kayıp biçimi arasında p95 sonucu yalnız bir olayda değişti. Olaylar eşit ağırlıkla ele alındığında ardışık koşulun doğru karar oranı rastgele koşuldan 0,83 yüzde puan düşüktü. Diğer üç yöntemin olay içi doğru, yanlış ve kararsız oranları iki biçimde eşitti. Zincirler tam izde 12 kaynağı da doğru buldu. Her iki maskeleme biçiminde de görünür izlerin desteklediği kaynaklar çatıştı ve zincirler tüm tekrarlarda kararsız kaldı. Bir maskenin etkilediği Gateway 5xx izi ortalaması ardışıkta 13,31, rastgelede 26,39 oldu. Basit 5xx oranı tam kayıtta Account olaylarında yanlış kaynak gösterdi, Risk olaylarında kararsız kaldı. Sağlıklı 324 pencerede 5xx oranı bir kaynak adayı üretmedi. [Olay çiftleri ve hücre özetleri](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/window-trace-loss.json)

### Yeniden üretim ve yerel işlev denetimi

Uygulama arızası değerlendirmesi, dedektör karşılaştırması ve iz kaybı analizi ham arşivden ayrı çalıştırmalarda tekrar hesaplandı. Üç sonuç da mühürlü alan değerleriyle birebir eşleşti. Deneyler, canlı hat, ML API ve çalıştırıcı paketlerinde sırasıyla 136, 57, 25 ve 21 olmak üzere **239 Python testi** geçti. Yerel veritabanı başlangıç durumundaydı. Deney kilitleri ve müdahaleler kapalıydı. [Çıktı ve ham arşiv mühürleri](tmp/independent-http503-final-audit-20261119.json)

Servisleri yeniden açtıktan sonra tek uygulama ve Gateway’de test müşterisiyle giriş ve hesap okuma HTTP 200 döndü. İki banka paneli ve ML paneli çalışma ağacındaki dosyalarla birebir eşleşti. Canlı ML API örnek pencerenin beş servis sonucunu aynı donmuş modelle yeniden üretti. Prometheus'un iki hedefi `up` durumundaydı. Jaeger, hesap okumasının Gateway → Account → Customer bağlantılarını sekiz span içeren tek izde gösterdi. [Canlı izleyici kaydı](BankBackend-API/observability/runs/20261119T185930Z-live-2f8db4ce/status.json)

19 Kasım Türkiye saatiyle 22:00:24–22:47:24 arasında her dakika beş sağlık ucu örneklendi. 48 örnekteki **240 yanıtın tamamı HTTP 200** oldu. Canlı izleyici aynı süreç ve gözlem dönemi içinde 282 yeni pencere kapattı. Örneklerde en eski kalp atışı 2,17 saniyeydi. Kayıt SHA-256 özeti `e629ed0888807590307b0e417d1859df231b751f11a700ec4da47eee5556629b`. [Dakikalık sağlık kayıtları](tmp/independent-http503-local-health-20261119.jsonl)

### Sonraki geliştirme adımları

- **Sağlıklı alarm yükü.** İlk sıra, Account çiftlerinin kontrol oturumlarında görülen p50 ve CPU eşik aşımlarını ayrı geliştirme verisinde yeniden üretmek. İki trafik profilinde servis bazında sağlıklı alarm bölümü, olay yakalama ve karar kapsamı birlikte ölçülecek.
- **Eksik izde kaynak kapsamı.** Çatışan Gateway izleri altında çağrı kimliği ve hedef servis kanıtının ne kadarının korunabildiği ölçülecek. Bir aday kuralın yanlış kaynak ve kararsız sonuçları, aynı eşlenmiş kayıp yordamıyla ayrı geliştirme örnekleminde sınanacak.
- **Gönderici gecikmesi.** Teknik olarak elenen üç isteğin gecikmesi üretici tarafında ölçüldü. Bir sonraki çalışma, planlanan zaman, kuyruğa giriş ve işçi başlangıcını ayrı kaydederek bu gecikmenin hangi aşamada oluştuğunu ayırabilir.

## 19 Kasım · Sağlıklı alarm ve eksik iz geliştirme çalışması

Sağlıklı geliştirme koşuları dengeli, yazma ağırlıklı, yazma ağırlıklı, dengeli sırasıyla planlandı. Her koşuda yeni tohum ve aynı 102 saniye ısınma ile 210 saniye ölçüm kullanıldı. İlk üç koşu teknik kabulden geçti. Son dengeli koşudaki 2.406 isteğin tümü HTTP 200 döndü ve test kayıtları temizlendi. Ölçümün 41,43–46,22 saniyelerinde 24 transfer izinin Account span’ı eksik olduğu için koşu elendi. Eksik izlerin 24’ünün kimliği de korumaya alınan `traces/bank-account.jsonl` dosyasının bozuk 304. satırında bulundu. Satırın SHA-256 özeti `953fe968e203b07e3f18d5df88a90bd22241e8cdb245cea8e8c25ef5adaad1c3`. [Kalite reddi](BankBackend-API/experiments/runs/20261119T203232Z-r2-healthy-dev-balanced-repeat-f66e6a9e/quality.json) · [Arşiv dizini](BankBackend-API/experiments/archive/_retained/r2-healthy-development-recovery-20261119-001/traces/bank-account.jsonl)

Eski Collector dizini korumaya alınıp temiz bir dizin açıldı. İlk hazırlık, Collector beş servisin metrik dosyalarını yazmadan başlatıldığı için sıfır trafikle kapandı. Beş dosya oluştuktan sonra kayıtlı dengeli profil yeniden başlatıldı. Deney çalıştırıcısının kalite eşiği her iki denemede de uygulandı. [Trafiksiz hazırlık](BankBackend-API/experiments/runs/20261119T204023Z-r2-healthy-dev-balanced-replacement-b0f5b875/manifest.json)

### 21 Kasım · Geliştirme planının sonuçları

Temiz Collector dizininde dengeli tekrar kabul edildi. İki dengeli ve iki yazma ağırlıklı koşunun tamamında **10.824 HTTP 200** ve sıfır gönderici kaybı kaydedildi. 84 sağlıklı pencerenin tamamında ham r2 ve iki aday karar verdi, hiçbiri alarm üretmedi. İki profilin her birinde 42 pencere var. Beş uygulama sürecinin başlangıç kimliği dört koşuda da aynıydı. Özellikler arşiv olay zamanına göre tekrar oynatıldı. Çekirdek CPU doğrulama örnekleri bu kayıtlarda mevcut değildi. Önceki bağımsız serideki sağlıklı alarm yükü bu koşullarda tekrar görülmedi. [Dört sağlıklı koşunun mühürlü tekrarı](tmp/r2-healthy-development-replay-20261121.json)

Yedi geliştirme paketindeki 38 oturumda, 513 sağlıklı pencere ve 19 doğrulanmış olay karşılaştırıldı. Ham r2'nin yakaladığı 15 olay her iki adayda aynı pencerede yakalandı. Yöntemlerin her biri HTTP 503'te 11/11, gecikmede 2/2 ve CPU kotasında 2/6 olay yakaladı. 42 sağlıklı r2 alarmının 37'sinde yalnız geçmiş özellik katkıları eşiği aştı. [Alarm politikası karşılaştırması](tmp/r2-development-comparison-20261121.json)

| Alarm politikası | Sağlıklı alarm | Sağlıklı alarm bölümü | Yakalanan olay | Müdahale penceresinde alarm | Toparlanmada kararsız |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ham r2 | 42/513 | 6 | 15/19 | 107/139 | 24/108 |
| Aynı serviste uygulama doğrulaması | 0/513 | 0 | 15/19 | 105/139 | 29/108 |
| Anlık özellik veya aynı serviste uygulama ya da CPU doğrulaması | 5/513 | 5 | 15/19 | 107/139 | 28/108 |

Eksik iz adayı üç geliştirme paketindeki dokuz HTTP 503 olayında sınandı. Tam izlerde iki kural da 9/9 doğru kaynağı buldu. Altı Account ve Risk olayı eşit %20 çağrı çifti kaybına uygundu. Üç Transfer olayında yeterli maskelenebilir çağrı çifti yoktu. Her kayıp biçiminde korumalı zincir 60/60 kararsız kaldı. Kısmi kanıt adayı 16 doğru Account önerisi ve 44 kararsız sonuç üretti. Yanlış öneri ve 243 sağlıklı pencerede kaynak adayı gözlenmedi. Her eş tohumda iki kayıp biçiminin kararı aynıydı. Yazma ağırlıklı Risk kayıtlarında eksik Transfer aşaması kısmi kararın önünde kalan kanıt sınırlarından biri. Kısmi aday canlı sistemde etkinleştirilmedi. [Eksik iz karşılaştırması](tmp/http-source-development-coverage-20261121.json)

Gönderici kaybı bulunan iki eski denemenin mühürleri ve istek listeleri doğrulandı. 250,07, 318,83 ve 324,32 ms değerleri göndericinin kabul kontrolündeki gecikmelerdir. Üçü de ısınma sırasında işçi kuyruğuna girmeden düştü. Eski kayıtlar, planlama döngüsünün niçin geciktiğini gösterecek ara zaman damgalarını içermiyor. Yeni tanı, planlanan zaman, işçiye teslim ve işçi başlangıcını monoton saatle ayrı kaydeder. Mevcut 250 ms kabul eşiği ve 32 eşzamanlı istek sınırı kullanılır. [Gönderici zamanlama aracı](BankBackend-API/scripts/probe_dispatch_timing.py)

Gateway zamanlama ölçümü iki blokta 8 ve 10 istek/sn hızlarında beşer dakika sürdü. İlk blokta 8 istek/sn bölümünde dört istek kuyruğa girmeden düştü. Aynı bölümde iki istek kabul edildi ve işçi başlangıcı toplamda 270,56 ve 277,51 ms’ye ulaştı. Dört ret, planlanan 106,00–106,50 saniye aralığına denk geldi. Kabul sırasındaki gecikme 320,39–570,36 ms aralığındaydı. 10 istek/sn bölümündeki tüm istekler HTTP 200 döndü. İkinci blokta 5.400 çağrının tamamı HTTP 200 döndü. İki hızda da kuyruk öncesi ret veya 250 ms sonrasında başlayan işçi görülmedi. İkinci blokta işçi başlangıcına toplam gecikmenin p95 değeri iki hız için sırasıyla 1,06 ve 1,00 ms, en yüksek değerler 34,09 ve 83,06 ms oldu. Bu denetim salt okunur Gateway sağlık çağrılarıyla yapıldı. Sıradaki gerçek transfer deneyinde aynı zaman damgalarını istek üreticisinin kendi kaydında almak, geçmiş gecikmelerin nedenini sınamak için gerekli. [İlk ölçüm](tmp/dispatch-timing-20261121.json) · [İkinci ölçüm](tmp/dispatch-timing-steady-20261121.json)

Üç geliştirme analizi mühürlü çıktılarıyla birebir tekrarlandı. Bağımsız 24 oturumun kaynak başvuruları ve üç değerlendirme mührü yeni araçlar eklendikten sonra doğrulandı. Sağlıklı alarm, eksik iz ve gönderici gecikmesi için bu geliştirme planındaki ölçümler tamamlandı. İleriye dönük kararlar arasında yeni süreçlerde sağlıklı alarm tekrarı, CPU ve toparlanma doğrulaması, Risk ve Transfer için kısmi kaynak kanıtı ve transfer trafiğinde gönderici zamanlaması bulunuyor. [Bağımsız teknik kabul](BankBackend-API/experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/review.json)

Kapanışta çalıştırıcı, protokol ve arşiv, canlı hat ve ML API paketlerinde toplam **133 Python testi** geçti. 21 Kasım Türkiye saatiyle 12:02–12:26 arasında beş yerel sağlık ucundan alınan 125 yanıtın tamamı HTTP 200 oldu. Canlı izleyici tek süreçte 4’ten 148 pencereye ilerledi. Test veritabanı başlangıç sayımlarıyla eşleşti ve deney kilidi görülmedi. [Sağlık örnekleri](tmp/development-local-health-20261121.jsonl)

### 21 Kasım · Gerçek transfer deneyinde gönderici zamanlaması

Standart deney çalıştırıcısı, her istek için planlanan saat, kabul denetimi, havuza gönderim, işçi başlangıcı ve HTTP başlangıç ile bitişini aynı monoton saatle kaydediyor. Kabulden önce düşen istekte plan ve kabul saatleriyle ret nedeni yazılıyor. Geliştirme koşuları 250 ms gönderici kabul sınırı, 32 eşzamanlı istek, 102 sn ısınma ve 210 sn ölçümle alındı. İki koşuda da ısınma dahil toplam **5.412 istek HTTP 200** döndü. Gönderici kaybı veya 250 ms’yi aşan işçi başlangıcı görülmedi. İki ham kayıt teknik kabulden geçti. Rapor tekrar hesaplandığında alan değerleri mühürlü çıktıyla eşleşti. [Mühürlü rapor](tmp/real-transfer-dispatch-timing-20261121.json) · [Çalıştırıcı](BankBackend-API/experiments/engine.py) · [Rapor komutu](BankBackend-API/EXPERIMENTS.md#çevrimdışı-kontrol)

| Ölçümde yalnız transfer istekleri | Dengeli, 8 istek/sn | Yazma ağırlıklı, 10 istek/sn |
| --- | ---: | ---: |
| Transfer sayısı | 1.018 | 1.668 |
| Planlanan saatten kabul denetimine p95 / en yüksek | 2,72 / 79,82 ms | 0,87 / 52,13 ms |
| Havuza gönderimden işçi başlangıcına p95 / en yüksek | 0,59 / 38,10 ms | 0,39 / 48,94 ms |
| Planlanan saatten işçi başlangıcına p95 / en yüksek | 3,15 / 80,12 ms | 1,32 / 74,00 ms |
| İstemcinin ölçtüğü HTTP süresi p95 / en yüksek | 176,38 / 1.173,95 ms | 96,96 / 229,40 ms |

Dengeli koşunun en geç başlayan isteğinde 80,12 ms’nin 79,82 ms’si kabul denetiminden önce geçti. Yazma ağırlıklı koşunun en geç başlayan isteğinde 74,00 ms’nin 48,94 ms’si havuza gönderim ile işçi başlangıcı arasındaydı. Tek koşu başına ölçülen bu değerler, önceki 250 ms üstü retlerin kök nedenini belirlemek için yeterli kanıt sağlamıyor. Rapor, her yeni denemede iki aşamayı ayırabilecek bilgiyi sunuyor. Bu mühendislik adımının ardından model geliştirmede sıradaki konu, önceki arşivde **2/6** kalan CPU kotası olayı yakalama oranı. [Dengeli koşunun kalite kaydı](BankBackend-API/experiments/runs/20261121T093439Z-transfer-dispatch-balanced-476f3343/quality.json) · [Yazma ağırlıklı koşunun kalite kaydı](BankBackend-API/experiments/runs/20261121T094027Z-transfer-dispatch-write-heavy-51ffe0e0/quality.json)

Protokol ve arşiv, çalıştırıcı ve canlı hat paketlerinde toplam **110 Python testi** geçti. Test veritabanı başlangıç durumuna döndü ve olağan canlı izleyici yeniden pencere üretti. Bağımsız 24 oturumun kapalı arşivi ve üç değerlendirme mührü arşiv okuyucusuyla doğrulandı. Yeni canlı toplama için zamanlama değişikliğini içeren çalışma zamanı sürümüyle yeni protokol kaydı gerekir. [Canlı izleyici kaydı](BankBackend-API/observability/runs/20261121T094742Z-live-3a7dc251/status.json)

### 21 Kasım · CPU kotası alarm kapsamı

Üç mühürlü CPU geliştirme paketindeki altı eşlenmiş kontrol/müdahale çifti yeniden okundu. Olay yakalama sayımına tamamı doğrulanmış kota aralığına giren 48 pencere alındı. Sağlıklı alarm karşılaştırması CPU çalışmalarından 162 ve dört geliştirme uygulama arşivinden 351 pencereyi kapsadı. Kararlar aynı 10 saniyelik pencerelerde servis yanıtlarından yeniden birleştirildi. Paketler aynı model, uygulama politikası, CPU kalibrasyonu, birleştirme ve dağıtım kimliklerini taşıyor. İki farklı çıkarım uygulaması sürümünün kimliği her paket için ayrı kaydedildi. [Değerlendirme betiği](BankBackend-API/scripts/evaluate_cpu_alarm_coverage.py) · [Mühürlü rapor](tmp/cpu-alarm-coverage-20261121.json) · [SHA-256](tmp/cpu-alarm-coverage-20261121-seal.json)

| Alarm kanalı | CPU olayları | Sağlıklı alarm penceresi | Sağlıklı kararsız pencere | Sağlıklı alarm serisi |
| --- | ---: | ---: | ---: | ---: |
| Yönlü r2 | 2/6 | 42/513 | 0/513 | 6 |
| Uygulama | 5/6 | 1/513 | 0/513 | 1 |
| Kalibre CPU baskısı | 4/6 | 0/513 | 2/513 | 0 |
| Yönlü r2 veya CPU baskısı | 4/6 | 42/513 | 2/513 | 6 |
| Uygulama veya CPU baskısı | 5/6 | 1/513 | 2/513 | 1 |

| Müdahale kaydı | Hedef | Yönlü r2 | Uygulama | CPU baskısı | İstemci p95, kontrol → müdahale |
| --- | --- | ---: | ---: | ---: | ---: |
| 8 Kasım, 22883fae | Account | — | — | — | 64,9 → 81,8 ms |
| 8 Kasım, f3a8b0f9 | Transfer | — | 44,62 sn | 34,87 sn | 65,1 → 150,6 ms |
| 8 Kasım, 29440802 | Account | 34,52 sn | 34,52 sn | 34,52 sn | 112,3 → 1.349,4 ms |
| 8 Kasım, c35c54a8 | Transfer | 34,53 sn | 34,53 sn | 34,53 sn | 109,1 → 1.083,5 ms |
| 17 Kasım, bbd4627c | Account | — | 64,87 sn | — | 65,4 → 82,0 ms |
| 17 Kasım, b26762b5 | Transfer | — | 44,72 sn | 54,70 sn | 65,6 → 103,4 ms |

Süreler kotanın etkin olarak gözlendiği andan ilk alarm yanıtının ulaşmasına kadar ölçüldü. CPU alarmı verdiği dört olayın tamamında doğru servisi kaynak adayı gösterdi. Bir Transfer olayında uygulama alarmından **9,75 saniye önce** ulaştı. Diğer Transfer olayında uygulama alarmı **9,98 saniye önce** ulaştı. Uygulama ve CPU kanalları aynı toplam yakalamayla bu iki olayda ilk gelen sinyali korudu. Yönlü r2 ile CPU’nun birleşimi, yönlü r2’ye iki olay ekledi ve sağlıklı alarm yükü 42 pencere olarak kaldı.

Hiçbir kanalın yakalamadığı Account olayında kota 60.000 µs’den 20.000 µs’ye indi. İki cgroup örneği arasında 866 zamanlama periyodunun 124’ünde kısıtlama sayacı arttı. En yüksek tek pencere baskısı 0,1074 sn/sn, en yüksek iki pencere kalıcı baskı skoru 0,0794 sn/sn, kalibre eşik 0,1598 sn/sn idi. Eşlenmiş p95 64,9 ms’den 81,8 ms’ye çıktı ve karşılaştırma aralığındaki 720 isteğin tamamı HTTP 200 döndü. Aynı nominal Account kota geçişinin daha baskılı bir tekrarı 868 periyotta 562 kısıtlama kaydetti ve p95 1.349,4 ms’ye ulaştı. Bu fark, uygulanan kota ile ortaya çıkan baskının ayrı ölçülmesi gerektiğini gösteriyor.

**Sonraki doğrulama.** Account için yeni, eşlenmiş bir kota deneyi kaydet. Nominal ve düşük kota koşullarını aynı iş yüküyle tekrarla. İlk alarm gecikmesini, sayaç periyotlarına göre kısıtlama sıklığını, iki pencerelik baskıyı, eşlenmiş p95/HTTP etkisini ve sağlıklı alarm yükünü birlikte ölç. Zayıf baskıyı yakalamaya dönük yeni bir eşik veya sinyal denenirse önce sağlıklı geliştirme verisiyle belirle, ardından yeni kontrol/müdahale çiftlerinde değerlendir. Bu oturumdaki ölçümler arşiv geliştirme kanıtıdır. [Olay bazında pencere, sayaç ve eşik değerleri](tmp/cpu-alarm-coverage-20261121.json)

Rapor aynı arşivlerden tekrar üretildi ve özet, ilk alarm pencereleri ile SHA-256 mührü doğrulandı. Değerlendirme betikleri, canlı izleme, ML API ve model paketlerinde **187 Python testi** geçti.

### 21 Kasım · Eşlenmiş Account CPU kotası deneyi

Dengeli 8 istek/sn iş yükünde 60.000 µs nominal kota ve 20.000 µs düşük kota ile iki Account çifti tamamlandı. Her çift aynı istek dizisiyle çalıştı ve ikinci çift düşük kotayla başladı. Başlangıç kontrolü ve dört geçerli ölçüm oturumu teknik kabulden geçti. Ana oturumlarda 84 canlı pencere arşivden tekrar oynatıldı. Kalibre CPU baskısı eşiği 0,1598 sn/sn idi. Eski üç nominal Account kontrolünün ilk dakikadan sonraki 45 penceresinin p95 skoru 0 olduğundan, daha duyarlı adayın eşiği ilk ölçüm oturumu başlamadan önce 0 sn/sn olarak mühürlendi. [Deney ve değerlendirme komutları](BankBackend-API/LIVE_VALIDATION.md#account-cpu-kotası-tekrarı) · [Mühürlü sonuç](BankBackend-API/experiments/studies/account-cpu-retry-8766aa7f9861/20261121T100521Z-live-account-cpu-repeat-6ee93b58/account-pressure-evaluation.json)

| Çift | Aynı zaman diliminde kısıtlanan periyot, nominal → düşük | İstemci p95, nominal → düşük | Karşılaştırma aralığında HTTP 200 dışı, nominal → düşük |
| --- | --- | --- | --- |
| 1 · nominal önce | 2/780 → 521/782 (%66,6) | 112,1 → 5.020,4 ms | 0/720 → 37/720 |
| 2 · düşük kota önce | 2/777 → 488/779 (%62,6) | 113,2 → 812,4 ms | 0/720 → 0/720 |

Kısıtlanan periyotlar, bütünüyle doğrulanmış müdahaleye denk gelen sekiz pencerenin nominal koşuldaki karşılığıyla ölçüldü. İstemci p95 ve HTTP sayıları 90 saniyelik planlı karşılaştırma aralığından hesaplandı. Geçerli düşük kota pencerelerinde kalıcı baskının en küçük değeri 0,1916 sn/sn idi. Sağlıklı 54 pencerede en yüksek değer 0,0020 sn/sn oldu.

| Karar | CPU olayları | Müdahale penceresinde alarm | Sağlıklı pencerede alarm | İlk alarmın teslimi |
| --- | ---: | ---: | ---: | --- |
| Kalibre Account CPU baskısı | 2/2 | 16/16 | 0/54 | 34,70 ve 34,93 sn |
| Sıfır eşikli Account CPU adayı | 2/2 | 16/16 | 1/54 | 34,70 ve 34,93 sn |
| Uygulama alarmı | 2/2 | 15/16 | 0/54 | 34,70 ve 34,93 sn |
| Yönlü r2 | 2/2 | 14/16 | 0/54 | 44,54 ve 45,05 sn |

Mevcut kalibre CPU baskısı iki olayda da Account’ı kaynak adayı gösterdi. Sıfır eşikli aday olay kapsamını veya ilk alarm süresini iyileştirmedi ve ikinci nominal kontrolde bir ek alarm üretti. İki geçerli düşük kota koşusu güçlü baskı yarattı. Daha önce 0,0794 sn/sn seviyesinde gözlenen zayıf baskı bu tekrarların müdahale pencerelerinde yeniden oluşmadı.

İkinci çiftin ilk düşük kota denemesinde 265 HTTP 504 ve 26 istemci zaman aşımı kaydedildi. Zaman aşımlarının tamamında istek doğrulanmış düşük kota aralığında başlatıldı. Bu oturum teknik kabul dışında kaldı. Temiz kapanış, sayaç ve canlı arşiv eşleşmesi yeniden denetlendi. İlk tam çift ve önceden mühürlenen aday eşiği korundu. İkinci çiftin iki koşulu ortak yeni tohumla baştan çalıştırıldı. [İlk denemenin durum kaydı](BankBackend-API/experiments/studies/20261121T100521Z-live-account-cpu-repeat-6ee93b58/state.json) · [Devam protokolü](BankBackend-API/experiments/studies/account-cpu-retry-8766aa7f9861/20261121T100521Z-live-account-cpu-repeat-6ee93b58/protocol.json)

**Sonraki deney.** Aynı dengeli yük altında nominal kotaya karşı daha ılımlı bir kota düşüşü kaydet. 20.000 µs koşulları, önceki zayıf baskıyı tekrarlamak için yeterince seçici olmadı. Yeni dozda baskı 0,1598 sn/sn çevresinde veya altında kalırsa, mevcut CPU kanalının kararını sağlıklı kontrol ve gecikme etkisiyle birlikte karşılaştır.

Protokol, durum, teknik inceleme, aday kalibrasyonu ve sonuç olmak üzere beş SHA-256 mührü doğrulandı. Değerlendirme arşivden birebir tekrar üretildi. Canlı hat ve betik paketlerinde 95 Python testi geçti. Account geçici kota öncesi çekirdek durumuna döndü, test veritabanı başlangıçla eşleşti ve deney kilitleri kapandı. Olağan canlı izleyici yeniden başlatıldı. [Teknik inceleme](BankBackend-API/experiments/studies/account-cpu-retry-8766aa7f9861/20261121T100521Z-live-account-cpu-repeat-6ee93b58/review.json) · [Canlı izleyici kaydı](BankBackend-API/observability/runs/20261121T105730Z-live-53e7e801/status.json)

### 21 Kasım · Account’ta 30.000 µs ile zayıf CPU baskısı

Dengeli 8 istek/sn yük, 60.000 µs nominal kota, karşılaştırma aralığı ve ters sıralı iki çift korundu. Müdahale kotası **30.000 µs** olarak önceden kaydedildi. Başlangıç kontrolü ile dört geçerli ölçüm oturumu teknik kabulden geçti. İki çiftte 84 canlı pencere arşivden tekrar üretildi. Aday eşik, yeni ölçümler başlamadan önce önceki 45 nominal pencereyle yeniden mühürlendi ve 0 sn/sn olarak kaldı. Mevcut Account eşiği 0,1598 sn/sn idi. [Uygulama komutları](BankBackend-API/LIVE_VALIDATION.md#account-cpu-kotası-tekrarı) · [Mühürlü sonuç](BankBackend-API/experiments/studies/account-cpu-retry-1fb41c8b2cc3/20261121T121713Z-live-account-cpu-30000-5545c9b8/account-pressure-evaluation.json)

| Çift | Kısıtlanan CPU periyotları, nominal → düşük | İstemci p95, nominal → düşük | Düşük kotada en yüksek kalıcı baskı |
| --- | --- | --- | ---: |
| 1 · nominal önce | 0/779 → 23/779 (%2,95) | 63,65 → 71,40 ms | 0,00986 sn/sn |
| 2 · düşük kota önce | 0/777 → 16/778 (%2,06) | 66,37 → 66,91 ms | 0,01161 sn/sn |

Sayaçlar, tamamı doğrulanmış müdahale aralığına giren sekiz pencere ve nominal koşuldaki karşılıklarından hesaplandı. Daha geniş etkin kota makbuzunda 25/868 ve 16/867 periyot kısıtlandı. İstemci p95 ile HTTP sonuçları 90 saniyelik planlı karşılaştırma aralığından alındı. Düşük kota koşullarındaki **1.440 isteğin tamamı HTTP 200** döndü.

| Karar | İşaretlenen düşük kota olayı | Müdahale penceresinde alarm | Sağlıklı pencerede alarm | İlk teslim |
| --- | ---: | ---: | ---: | --- |
| Kalibre Account CPU baskısı | 0/2 | 0/16 | 0/54 | — |
| Uygulama alarmı | 0/2 | 0/16 | 0/54 | — |
| Yönlü r2 | 0/2 | 0/16 | 0/54 | — |
| Sıfır eşikli Account CPU adayı | 2/2 | 11/16 | 0/54 | 34,85 ve 44,69 sn |

İki geçerli çiftteki zayıf baskı, mevcut kalibre eşiğin altında ölçüldü. İki pencerelik pozitif baskıya dayanan aday, düşük kota koşullarını bu iş yükünde ayırdı. Aday çevrimdışı hesaplandı ve teslim süreleri seçilen pencerelerin arşivdeki gerçek API yanıt saatlerinden alındı. Gecikme ve HTTP sonuçları, alarmın zayıf kaynak baskısını gösterdiği kullanım alanını tanımlıyor. Önceki 20.000 µs çalışmasında aynı aday bir nominal pencerede alarm üretmişti. Canlı CPU politikası mevcut eşikle çalışıyor. [20.000 µs karşılaştırması](#21-kasım--eşlenmiş-account-cpu-kotası-deneyi)

İlk düşük kota denemesi sırasında kota 30.000 µs olarak gözlendi. 868 periyodun 83’ünde kısıtlama ve 0,0875 sn/sn tepe kalıcı baskı kaydedildi. Oturum sonundaki eksik Docker yanıtı CPU makbuzunun oluşmasını engelledi. Başarısız koşu ve eşsiz kalan nominal kontrol ilk arşivde saklandı. Salt okunur Docker çağrısı, geçici eksik yanıtı mevcut zaman bütçesinde yeniden deneyecek şekilde düzeltildi. Başlangıç kabulü ve mühürlü aday korundu, ilk çift yeni ortak tohumla tekrar edildi. [İlk denemenin durum kaydı](BankBackend-API/experiments/studies/20261121T121713Z-live-account-cpu-30000-5545c9b8/state.json) · [Devam protokolü](BankBackend-API/experiments/studies/account-cpu-retry-1fb41c8b2cc3/20261121T121713Z-live-account-cpu-30000-5545c9b8/protocol.json)

**Sonraki adım.** Sıfır eşikli adayı daha uzun nominal kayıtlar ve farklı sağlıklı trafik profilleri üzerinde değerlendir. Alarm penceresi, alarm serisi ve kararsız pencere sayılarını ölç. Düzenli aralıklarla yinelenen zayıf baskı olaylarını ve müşteri etkisini ayrı say. Bu veri, zayıf CPU baskısı uyarısının canlı panelde hangi düzeyde gösterileceğine karar vermeyi sağlayacak.

Beş SHA-256 mührü ve arşivden birebir tekrar doğrulandı. Arşiv, protokol, CPU çalıştırıcısı, canlı hat ve betik paketlerinde **138 Python testi** geçti. Account’un sınırsız çekirdek kotası geri geldi, test veritabanı başlangıçla eşleşti ve deney kilitleri kapandı. Olağan canlı izleyici yeniden pencere üretiyor. [Teknik inceleme](BankBackend-API/experiments/studies/account-cpu-retry-1fb41c8b2cc3/20261121T121713Z-live-account-cpu-30000-5545c9b8/review.json) · [Canlı izleyici](BankBackend-API/observability/runs/20261121T132127Z-live-a432498b/status.json)

### 22 Kasım · Sağlıklı trafikte Account CPU alarm yükü

60.000 µs nominal Account kotasında, müdahalesiz dört yedi dakikalık oturum tamamlandı. Dengeli 8 ve yazma ağırlıklı 10 istek/sn profilleri ikişer kez ölçüldü. **28 dakikada 168 pencere** arşivden tekrar üretildi ve **15.120 isteğin tamamı HTTP 200** döndü. Sıfır eşikli aday, ölçümün ilk dakikasından sonra hesaplanan mevcut iki pencerelik kalıcı baskı skoruna uygulandı. Dört oturumda adayın etkin olduğu süre 24 dakika ve 144 pencereydi. [Komutlar](BankBackend-API/LIVE_VALIDATION.md#account-cpu-adayının-nominal-alarm-yükü) · [Mühürlü nominal değerlendirme](BankBackend-API/experiments/studies/account-cpu-retry-2fab2b12c501/20261122T094722Z-live-account-cpu-nominal-7e33f1ba/account-nominal-alarm-evaluation.json)

| İlk dakika sonrası | Pencere | Aday alarmı | Aday alarm serisi | Aday kararsız | Mevcut Account CPU alarmı |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dengeli, 8 istek/sn | 72 | 4 | 2 | 1 | 0 |
| Yazma ağırlıklı, 10 istek/sn | 72 | 0 | 0 | 0 | 0 |
| Toplam | 144 | 4 | 2 | 1 | 0 |

Adayın iki alarm serisi ilk dengeli oturumdaki 7–8 ve 12–13 numaralı pencerelerdeydi. Dört alarm penceresinde 320 isteğin tamamı HTTP 200 döndü ve pencere p95 değerleri 151,4–163,9 ms aralığındaydı. En yüksek nominal kalıcı baskı 0,00347 sn/sn oldu. İlk dengeli oturumda 4.179 örneklenmiş CPU periyodunun 17’si kısıtlandı. Kalan üç oturumda 3, 9 ve 4 periyot kısıtlandı. Ölçüm boyunca kalibre Account CPU, uygulama ve yönlü r2 kanalları 168 pencerede sıfır alarm verdi. Account CPU kanalı ve aday aynı pencerede kararsız kaldı.

Adayın gözlenen alarm yükü, etkin olduğu 24 dakikaya göre **saat başına 5 seri**. Serilerin tek oturumda toplanması nedeniyle profil farkı için ek tekrar gerekiyor. Önceki 30.000 µs çiftlerinde aday iki zayıf baskıyı da işaretlemişti. Bu yeni sonuç, aynı kuralın nominal kısıtlanmayı da işaretlediğini gösterdi. Canlı Account CPU kanalı mevcut eşikle çalışıyor. [Zayıf baskı karşılaştırması](#21-kasım--accountta-30000-µs-ile-zayıf-cpu-baskısı)

İlk deneme, ölçümde 3.360 HTTP 200 ve tam sayaç/arşiv eşleşmesi bulunmasına rağmen, müdahale pilotundan gelen ısınma p95 koşuluna takıldı. Nominal sabit trafik ile müdahale kabul koşulu ayrıldı ve yeni protokol kaydedildi. İlk yazma ağırlıklı denemede üçü ısınmada, ikisi ölçümde beş gönderici kaybı görüldü. Gecikmenin tamamı planlanan zaman ile kabul denetimi arasındaydı ve **275–494 ms** sürdü. Geçerli dengeli kayıt korundu. Yalnız kayıplı nominal oturum aynı yük ve 250 ms sınırında yeni tohumla tekrar edildi. [Isınma incelemesi](BankBackend-API/experiments/studies/20261122T092509Z-live-account-cpu-nominal-a1d29326/state.json) · [Gönderici kayıpları ve devam protokolü](BankBackend-API/experiments/studies/account-cpu-retry-2fab2b12c501/20261122T094722Z-live-account-cpu-nominal-7e33f1ba/protocol.json)

**Sonraki adım.** Nominal geliştirme kayıtlarından sıfırın üzerinde bir aday eşik belirle ve dondur. Yeni nominal tekrarlar ile 30.000 µs zayıf baskı çiftlerinde alarm serisi, karar kapsamı ve ilk alarm süresini ölç. HTTP etkisini ayrı kaydet.

Dört SHA-256 mührü ve arşivden birebir tekrar doğrulandı. Protokol, arşiv, CPU çalıştırıcısı, canlı hat ve betik paketlerinde **141 Python testi** geçti. Account kotası geri alındı, test verileri başlangıçla eşleşti ve deney kilitleri kapandı. Olağan canlı izleyici yeniden başlatıldı. [Teknik inceleme](BankBackend-API/experiments/studies/account-cpu-retry-2fab2b12c501/20261122T094722Z-live-account-cpu-nominal-7e33f1ba/review.json) · [Canlı izleyici](BankBackend-API/observability/runs/20261122T105836Z-live-962554e7/status.json)

### 22 Kasım · Pozitif Account CPU eşiğinin yeni kayıtlarda doğrulanması

Önceki nominal geliştirme verisinin ilk dakika sonrası 144 penceresinin 143’ünde geçerli skor vardı. Bu skorların en büyüğü **0,003467894305390963 sn/sn**, kural ise bu değeri kesin olarak aşmak olarak kaydedildi. Mevcut kalibre Account eşiği 0,15978811840714768 sn/sn idi. Üç test protokolü ile aday eşik, ilk yeni ölçüm başlamadan önce kaynak kimlikleriyle birlikte mühürlendi. Aday ilk dakikadan sonra çevrimdışı karşılaştırıldı. [Mühürlü eşik ve tasarım](tmp/account-positive-threshold-20261122.json) · [Değerlendirme komutu](BankBackend-API/LIVE_VALIDATION.md#pozitif-account-cpu-eşiğinin-ileriye-dönük-doğrulaması)

Bir nominal paket ve iki 30.000 µs paketi toplam **12/12 ölçüm oturumu** ile tamamlandı. 56 dakikalık ana ölçümde 336 pencere kapandı. Üç kısa başlangıç kontrolü ayrıca teknik kabulden geçti. Nominal pakette dört yedi dakikalık oturumun 15.120 isteği HTTP 200 döndü. İki düşük kota paketinde aynı tohumla eşlenen dört nominal/müdahale çifti, aynı dengeli 8 istek/sn yükünü ve 60.000 µs nominal kotayı kullandı. [Nominal paket](BankBackend-API/experiments/studies/20261122T110814Z-live-account-cpu-nominal-4754da38/review.json) · [İlk düşük kota paketi](BankBackend-API/experiments/studies/20261122T110826Z-live-account-cpu-30000-79720ec7/review.json) · [İkinci düşük kota paketi](BankBackend-API/experiments/studies/20261122T110834Z-live-account-cpu-30000-b2bb268c/review.json)

| Account CPU kuralı | İlk dakika sonrası sağlıklı alarm | Sağlıklı alarm serisi | Zayıf baskı olayı | Müdahale penceresi alarmı |
| --- | ---: | ---: | ---: | ---: |
| Mevcut kalibre eşik | 0/204 | 0 | 0/4 | 0/32 |
| Sıfır eşik | 3/204 | 3 | 4/4 | 26/32 |
| Pozitif aday | 0/204 | 0 | 4/4 | 14/32 |

204 karşılaştırılabilir sağlıklı pencerede her üç kural da karar üretti. İlk dakikalar dahil sağlıklı 276 pencerenin birinde üç kural da kararsız kaldı. Sıfır eşikteki üç ayrı nominal alarmın ikisi uzun nominal pakette, biri ikinci düşük kota paketinin sağlıklı bölümündeydi. Pozitif aday bu üç seriyi eledi ve dört zayıf baskı olayını da işaretledi. Fiziksel zayıf baskı, doğrulanmış müdahale aralığındaki cgroup kısıtlanması ile tepe kalıcı skorun mevcut kalibre eşiğin altında kalması birlikte dikkate alınarak değerlendirildi.

| Düşük kota çifti | Kısıtlanan periyot | Tepe skor, sn/sn | İstemci p95, nominal → düşük | İlk alarm teslimi, sıfır → pozitif |
| --- | ---: | ---: | ---: | ---: |
| İlk paket, çift 1 | 71/777 | 0,07721 | 115,19 → 119,77 ms | 34,70 → 34,70 sn |
| İlk paket, çift 2 | 15/779 | 0,00513 | 63,84 → 64,09 ms | 54,89 → 84,93 sn |
| İkinci paket, çift 1 | 20/777 | 0,00379 | 64,52 → 65,09 ms | 34,67 → 54,71 sn |
| İkinci paket, çift 2 | 17/777 | 0,01269 | 66,66 → 65,25 ms | 34,74 → 34,74 sn |

Cgroup periyotları bütünüyle müdahale içinde kalan pencerelerde hesaplandı. İlk alarm süresi, kotanın etkin gözlendiği andan ilgili pencerenin arşivdeki API yanıtına kadar ölçüldü. Pozitif aday iki zayıf olayda ilk alarmı yaklaşık **20 ve 30 saniye** geciktirdi. Kota altındaki 2.880 karşılaştırma isteğinin tamamı HTTP 200 döndü. Dört çiftin tamamında önceki uygulama etkisi ölçütü negatifti. [Mühürlü olay ve karar tablosu](tmp/account-positive-threshold-validation-20261122.json)

**Sonraki adım.** Gecikmenin önemli olduğu kullanım için sıfır eşikten gelen erken baskı bilgisini ve pozitif eşikten gelen teyidi ayrı durumlar olarak sınayacak bir çevrimdışı karşılaştırma tasarla. Sağlıklı alarm serilerini, ilk belirtiyi ve teyit süresini ayrı ölç. Canlı panel davranışına karar vermeden önce yeni arşivde önceden tanımlı kabul ölçütlerini kullan.

Eşik ve sonuç mühürleri doğrulandı. Üç paket arşivden birebir tekrar üretildi. **143 Python testi** geçti. Yerel test verileri başlangıçla eşleşti, geçici kota kaldırıldı, deney kilitleri kapandı ve olağan canlı izleme pencere üretmeye yeniden başladı. [Sonuç mührü](tmp/account-positive-threshold-validation-20261122-seal.json) · [Canlı izleyici](BankBackend-API/observability/runs/20261122T132349Z-live-c20ec6f9/status.json)

### 22 Kasım · Erken Account CPU belirtisi ve teyit

İlk dakikadan sonra Account’un mevcut iki pencerelik kalıcı baskı skoru dört duruma ayrılır.

| Arşiv penceresindeki skor | Durum |
| --- | --- |
| 0 sn/sn | Açık baskı belirtisi yok |
| 0’ın üstü ve 0,0034678943 sn/sn’ye kadar | Erken belirti |
| 0,0034678943 sn/sn’nin kesin olarak üstü | Teyit |
| Karar için gereken sayaç bilgisi eksik | Kararsız |

Değerlendirme eşiğin mühürlü tam sayısal değerini kullanır. İlk dakikada durum mevcut kalibre CPU kararından çıkarılır. Ardışık erken belirti ve teyit pencereleri aynı baskı serisinde kalır. Sıfır, kararsızlık, pencere boşluğu ve oturum sınırı seriyi kapatır. Teyit alarm serileri ardışık teyit pencereleriyle ayrı sayılır. İlk işaret teyit olabiliyor. [Kural ve tekrar komutu](BankBackend-API/LIVE_VALIDATION.md#erken-account-cpu-belirtisi-ve-teyit) · [Mühürlü arşiv değerlendirmesi](tmp/account-cpu-pressure-states-20261122.json)

| Önceki pozitif eşik çalışmasının yeni durumlarla tekrarı | Açık baskı belirtisi yok | Erken belirti | Teyit | Kararsız |
| --- | ---: | ---: | ---: | ---: |
| İlk dakika sonrası sağlıklı, 204 pencere | 201 | 3 | 0 | 0 |
| Tümü müdahale içinde, 32 pencere | 6 | 12 | 14 | 0 |
| Müdahale sınırında, 8 pencere | 4 | 0 | 1 | 3 |
| Toparlanma, 20 pencere | 20 | 0 | 0 | 0 |

Dört zayıf olay da teyide ulaştı. İki olayda ilk işaret doğrudan teyitti. Diğer ikisinde erken belirti, kesintisiz aynı baskı serisi içinde teyitten önce geldi. 32 müdahale penceresindeki altı teyit serisi dört olaya aitti. Teyit eşiğinin çevresindeki iniş çıkışlar, olay sayısı ile alarm serisi sayısının ayrı ölçülmesini gerektiriyor.

| Birincil çift | İlk baskı işareti | İlk teyit | Erken belirtinin öne çektiği süre |
| --- | ---: | ---: | ---: |
| İlk paket, çift 1 | 34,70 sn | 34,70 sn | 0 sn |
| İlk paket, çift 2 | 54,89 sn | 84,93 sn | 30,04 sn |
| İkinci paket, çift 1 | 34,67 sn | 54,71 sn | 20,05 sn |
| İkinci paket, çift 2 | 34,74 sn | 34,74 sn | 0 sn |

Saatler kotanın etkin gözlendiği andan ilgili pencerenin arşivlenmiş API yanıtına kadar hesaplandı. Sağlıklı 34 dakikada üç seri yalnız erken belirti olarak kaldı. Bu örneklemdeki yük saat başına 5,29 belirti serisiydi. Yeni durumlar, önceki pozitif eşik karşılaştırmasındaki olay, ilk alarm ve sağlıklı alarm serisi kayıtlarıyla eşleşti. Dört birincil müdahaledeki 2.880 karşılaştırma isteği HTTP 200 döndü.

Eski 30.000 µs arşivindeki iki olaya aynı kural uygulandığında teyitten önce **19,79 ve 30,17 saniye** kazanıldı. Eski 20.000 µs arşivinde uygulama etkisi ölçütünü karşılayan iki güçlü olay ilk işarette teyit verdi. İki eski arşivin ilk dakika sonrası 60 sağlıklı penceresinde bir erken belirti ve sıfır teyit görüldü. Bu geçmiş kontroller raporda birincil 12 oturumdan ayrı verildi.

**Sonraki adım.** Aynı kuralı yeni 8 istek/sn dengeli, 10 istek/sn yazma ağırlıklı ve eşlenmiş 30.000 µs Account kayıtlarından önce mühürle. Sağlıklı trafikte yalnız belirti serilerinin saatlik yükünü ve teyit serilerini ayrı ölç. Zayıf baskı olaylarında ilk belirti, ilk teyit, aynı seri içinde kazanılan süre, kısıtlanma sayacı ve HTTP etkisini doğrula. Teyit sayısı ve ilk teslim saati sabit pozitif eşikle birebir örtüşmeli. Eksik sayaç ve kesik seri durumları ayrıca raporlanmalı.

Birincil ve eski arşivlerden sonuç birebir tekrar üretildi, SHA-256 mührü doğrulandı ve **45 betik testi** geçti. [Sonuç mührü](tmp/account-cpu-pressure-states-20261122-seal.json)

### 22 Kasım · Erken CPU belirtisi ve teyidin yeni koşularda doğrulanması

Erken belirti ve teyit kuralı, iki yeni protokol ve arşivde sınanan uygulama özetiyle birlikte ilk ölçümden önce mühürlendi. Dört nominal oturum ile 30.000 µs düşük kotayı içeren iki eşlenmiş çift tamamlandı. **Sekiz ölçüm oturumu ve iki başlangıç kontrolü** teknik kabulden geçti. Dengeli 8 ve yazma ağırlıklı 10 istek/sn nominal profillerinde 15.120 isteğin tamamı HTTP 200 döndü. [Mühürlü kayıt](tmp/account-cpu-state-validation-registration-20261122.json) · [Mühürlü sonuç](tmp/account-cpu-state-validation-result-20261122.json)

| İlk dakika sonrası sağlıklı bölüm | Pencere | Erken belirti penceresi | Yalnız belirti serisi | Teyit serisi | Kararsız |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dengeli 8 istek/sn nominal | 72 | 0 | 0 | 0 | 0 |
| Yazma ağırlıklı 10 istek/sn nominal | 72 | 12 | 6 | 3 | 1 |
| Eşlenmiş çiftlerin sağlıklı bölümü | 30 | 0 | 0 | 0 | 0 |
| Toplam | 174 | 12 | 6 | 3 | 1 |

Sağlıklı 29 dakikada ölçülen yük, saat başına 12,41 yalnız belirti ve 6,21 teyit serisiydi. Üç teyit tek yazma ağırlıklı oturumda ve tek pencerelik serilerde oluştu. Bu üç pencerenin 300 isteği HTTP 200 döndü, istemci p95 değerleri 113,92–190,50 ms aralığındaydı. Birinde sistem uygulama kanalı da alarm üretti. Nominal teyitlerin tepe skoru **0,07562 sn/sn**, iki düşük kota olayının tepe skorları **0,00525** ve **0,01237 sn/sn** idi. Üç nominal teyidi eleyecek kadar eşik yükseltmek bu örneklemde iki zayıf olayı da eler.

| 30.000 µs çifti | Kısıtlanan periyot | İstemci p95, nominal → düşük | İlk belirti → teyit teslimi | Baskı serisi |
| --- | ---: | ---: | ---: | --- |
| Çift 1 | 24/778 | 65,86 → 66,81 ms | 34,76 → 94,62 sn | Erken belirtili ilk seri kapandı, dört temiz pencere sonrasında ayrı teyit |
| Çift 2 | 21/778 | 70,65 → 65,10 ms | 44,83 → 54,82 sn | Aynı kesintisiz seride yaklaşık 10 sn erken belirti |

Her iki olay fiziksel zayıf baskı gösterdi ve teyide ulaştı. Birinci çiftte farklı serilerin teslim zamanları arasındaki 59,86 saniye, kesintisiz erken belirti metriğine alınmadı. Düşük kotadaki 1.440 karşılaştırma isteğinin tamamı HTTP 200 döndü. Toparlanmanın 10 penceresinde açık baskı kararı yoktu. Doğrulama, tüm arşiv pencerelerinde belirtinin sıfır eşikle ve teyidin pozitif eşikle eşleştiğini gösterdi. Teyidin ilk teslim saati de önceki pozitif karşılaştırma yöntemiyle birebir örtüştü. [Nominal teknik inceleme](BankBackend-API/experiments/studies/20261122T133716Z-live-account-cpu-nominal-78979eab/review.json) · [Düşük kota teknik incelemesi](BankBackend-API/experiments/studies/20261122T133728Z-live-account-cpu-30000-6497a1b8/review.json)

Kayıt ve sonuç mühürleri doğrulandı, iki deney arşivinden rapor birebir tekrar üretildi ve **150 Python testi** geçti. Account kotası geri yüklendi, test verileri başlangıçla eşleşti, deney kilitleri temizlendi ve olağan canlı izleme yeniden pencere üretmeye başladı. [Sonuç mührü](tmp/account-cpu-state-validation-result-20261122-seal.json) · [Canlı izleyici](BankBackend-API/observability/runs/20261122T151752Z-live-75fffd20/status.json)

### 22 Kasım · Account CPU göstergesi ve uçtan uca doğrulama

İzleme panelinde Account’a özgü kalıcı baskı skoru, teyit eşiği ve pencerenin durumu gösteriliyor. İlk dakika mevcut kalibre kararı kullanıyor. Sonrasında sıfır skor temiz, sıfırdan büyük ama eşikte veya altında olan skor erken belirti, eşiği aşan skor teyit olarak gösteriliyor. Skor veya uyumlu kalibrasyon kimliği eksikse **Veri yetersiz** gösteriliyor. Nominal trafikte görülen teyitler nedeniyle bu gösterge tanısal kullanılıyor. Müşteri etkisi uygulama kanalında değerlendiriliyor. [Panel](BankBackend-API/assets/ml-api/index.html) · [Canlı izleme rehberi](BankBackend-API/LIVE_MONITOR.md#account-cpu-baskısı)

Chrome’da mühürlü iki arşivden yedi gerçek Account penceresi `POST /analyze-window` üzerinden yeniden çalıştırıldı. Başlangıç, eksik önceki CPU penceresi, uygulama alarmı olan ve olmayan nominal teyit, düşük kotada erken belirti, teyit ve toparlanma beklenen değerleri gösterdi. Mevcut Risk 503 ve eksik iz demoları sırasıyla Risk ve kararsız HTTP kaynak kararını gösterdi. Mobil ve masaüstü görünümü ile eşit eşik sınırı da kontrol edildi. [Arşiv kontrolü](tmp/account-panel-proof-20261122/archive.json) · [Mobil görünüm](tmp/account-panel-proof-20261122/confirmed-mobile.png)

Aynı yedi pencerenin mühürlü yanıtları, ayrı bir tarayıcı testinde canlı yenileme yoluna beslendi. Nominal baskı, erken belirti, teyit, yetersiz veri ve toparlanma canlı görünümde de doğru işlendi. Tarayıcı testi arşiv zarflarını kullandı. [Canlı görünümün arşiv testi](tmp/account-panel-proof-20261122/poll-replay.json)

Canlı doğrulamada dengeli 8 istek/sn altında 60.000 µs normal kota ile 30.000 µs düşük kota karşılaştırıldı. İlk iki ölçüm oturumu teknik kabulden geçti. Chrome’da 20 kontrol ve 20 düşük kota penceresinin durumu, uygulama alarmı ve genel CPU kararı API ile eşleşti. Kontrolün tamamı temizdi. Düşük kota koşusunda bir yetersiz veri penceresi, kısıtlama sırasında altı teyit ve toparlanmada dört temiz pencere görüldü. Uygulama alarmı oluşmadı. [İlk canlı çift](tmp/account-panel-proof-20261122/live.json)

İkinci çiftle birlikte dört ölçüm oturumu teknik kabulden geçti ve tarayıcıdaki **80 gerçek canlı pencere** API ile eşleşti. İkinci düşük kota koşusunda 7. pencere **0,003435 sn/sn** ile erken belirti, bir sonraki pencere **0,003840 sn/sn** ile teyit gösterdi. Kısıtlama sırasında dört erken belirti ve dört teyit penceresi vardı. Her iki düşük kota koşusunun toplam sekiz tarayıcı toparlanma penceresi temizdi. Dört oturumun izlenen canlı pencerelerinde uygulama alarmı oluşmadı. [İkinci canlı çift](tmp/account-panel-proof-20261122/live-second.json)

**Mevcut üç adımlı teknik plan tamamlandı.** Dört oturum ve başlangıç kontrolünün arşiv mühürleri doğrulandı. Account kotası ve veritabanı başlangıç durumuna döndü, deney kilitleri temizlendi. Olağan izleyici yeniden açıldı ve Chrome’da yeni bir canlı pencere doğrulandı. **133 regresyon testi** geçti. Bunun 25’i ML API, 60’ı canlı izleme, 48’i analiz betiği testiydi. [Teknik inceleme](BankBackend-API/experiments/studies/20261122T153046Z-live-account-cpu-30000-ea4cf650/review.json) · [Ortam ve mühür denetimi](tmp/account-panel-proof-20261122/environment.json) · [Olağan canlı pencere](tmp/account-panel-proof-20261122/ordinary.json)

## 24 Kasım · Mezuniyet demosu ve teslim hazırlığı

[Mezuniyet değerlendirmesindeki](final1.md) bulgularla üç iş planlandı ve uygulandı.

1. **Canlı izleme ve demo.** İkisi panelin ilk alanına alındı. JSON yükleme ve hazır örnek açılır bölümde toplandı. “Veri yetersiz” durumunda sıfır gözlenen HTTP çağrısı ile eksik veya yetersiz ölçüm ayrı gösteriliyor. [Panel](BankBackend-API/assets/ml-api/index.html)
2. **Teslim belgeleri.** Ana sayfaya sürüm, kurulum, birincil deney tablosu, kaynak çalışmanın atfı ve öğrencinin katkısı eklendi. Teknik doküman canlı HTTP teşhisini ve 19 Kasım bağımsız deneyini kapsıyor. [README](README.md) · [Teknik doküman](proje_teknik_dokumani.md) · [Kurulum ve demo rehberi](BankBackend-API/REPRODUCTION.md)
3. **Prova.** Chrome’da sağlıklı pencere, Risk 503 ve eksik iz beklenen uygulama ve kaynak kararlarını gösterdi. Hazır örnek ve gerçek JSON dosyası analiz edildi. Hatalı JSON isteği uyarı üretti. Mobil genişlik de kontrol edildi. Sentetik müşteri hesabına yapılan gerçek okumaların canlı penceresinde Account için 18 çağrının HTTP durumu biliniyordu. Risk ve Transfer için panel çağrı gözlenmediğini gösterdi. 25 API ve 48 analiz betiği testi geçti. [Tarayıcı doğrulaması](tmp/panel-browser-20261124.json)

Bölümün teslim şablonu ve jüri takvimi doğrulandığında teknik doküman ilgili biçime aktarılabilir. Sunum farklı bilgisayarda yapılacaksa kurulum ve demo o bilgisayarda prova edilmeli.

### Canlı pencerenin JSON olarak indirilmesi

Panel, tarih ve pencere numarasının yanından ekrandaki canlı sonucun analiz girdisini indiriyor. İzleyici, sonucu ve aynı pencerenin JSON girdisini tek önbellek kaydında yayımlıyor. Dosya adı pencerenin UTC bitiş zamanını ve numarasını içeriyor. Dosya, mevcut tek pencere analizinde doğrudan açılıyor. [Canlı izleme rehberi](BankBackend-API/LIVE_MONITOR.md)

Chrome’da Account için 13 çağrı içeren canlı pencere indirildi. Dosya, ekrandaki pencereye ve izleyicinin `requests.jsonl` girdisine eşleşti. Dosya seçiciden tekrar yüklenince uygulama kararı eşleşti. Kayıtlı demo ve elle analiz görünümünden canlıya dönme adımları 390 piksel genişlikte doğrulandı. ML API, canlı izleme ve analiz betiklerinde toplam 114 regresyon testi geçti. [Tarayıcı doğrulaması](tmp/panel-download-proof-20261124.json)

### Geçmiş pencere, kaynak gerekçesi ve sağlıklı trafik tekrarı

Son 30 canlı pencerenin ayrıntısına ve JSON girdisine **Son analizler** listesinden erişilebiliyor. Kaynak kartı çağrı zincirindeki destek sayısını veya kararsızlığın gerekçesini gösteriyor. Chrome’da geçmiş kayıt açma, indirme, yeniden analiz ve canlıya dönüş tamamlandı. 116 regresyon testi geçti. [Geliştirme planı ve tarayıcı kontrolü](gelistirme_plani_gecmis_ve_yanlis_alarm_2026-11-24.md#panel-doğrulaması)

İki sağlıklı koşuda 5.412 istek HTTP 200 döndü. Yönlü r2, 42 ölçüm penceresinin hiçbirinde alarm vermedi. Uygulama kuralı yazma ağırlıklı koşuda iki Customer gecikmesini işaretledi. Model ve uygulama politikası kimlikleri önceki geliştirme tekrarıyla eşleşti. [Sonuç ve kapsam](gelistirme_plani_gecmis_ve_yanlis_alarm_2026-11-24.md#sağlıklı-trafik-tekrarının-sonucu)
