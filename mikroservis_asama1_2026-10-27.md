# İlk mikroservis zinciri — durum ve devir notu

27 Ekim 2026. Bu aşama kullanıcının “mikroservislere geçelim” onayıyla uygulandı. [Ana plan](plan1.0.md), [çalıştırma rehberi](BankBackend-API/MICROSERVICES.md), [mimari karar](BankBackend-API/docs/architecture/001-service-boundaries.md).

## Çalışan sonuç

`http://localhost:18081` üzerindeki mevcut banka ekranının transfer isteği üç ayrı süreçten geçiyor: `bank-gateway → bank-transfer → bank-account`. Gateway YARP ile yönlendiriyor. Transfer uygulamasında veri tabanı/EF bağımlılığı yok. Hesap, mevcut BankBackend kodlarının geçiş konakçısı; henüz ayrılmamış müşteri/kimlik, risk, demo danışmanlık ve ekranlar aynı konakta bulunuyor. Bu nedenle beş bağımsız servis tamamlandı denmeyecek.

Üç uygulama, PostgreSQL, Redis, Collector, Jaeger ve Prometheus toplam sekiz konteyner. Yeni ortamın DB hacmi ve 15434 portu eski başlangıçtan ayrıdır. 18080 eski karşılaştırma kurulumu olarak korunur; bu aşamada veri taşınmadı ve GitHub'a commit/push yapılmadı.

## Uygulanan kararlar

- İki bakiye ve para hareketi tek Hesap transaction'ında kaldı; ID sırasıyla satır kilitleme korunuyor.
- Aynı transaction'a `transfer_requests` makbuzu eklendi. GUID işlem anahtarı, aktör ve istek özeti ile eşzamanlı tekrarlar tek işlem üretiyor. Farklı içerikte aynı anahtar 409; başka aktörün makbuzuna erişim 403.
- Mikroservis transfer yolu JWT ister; gönderen sahipliği Hesap tarafında doğrulanır. ADMIN/PATRON demo yönetici rolü istisnası tanımlı. Tutar en fazla iki ondalıklı olur.
- İç transfer ucu host'a açılmadı; Gateway `/internal` yollarını engeller. Geçiş konakçısındaki eski dış transfer ucu mikroservis modunda 404 döner.
- Hesap çağrısının zaman aşımı 5 saniye, Gateway sınırı 15 saniye; otomatik retry yok. 504 sonrasında aynı anahtarla tekrar gerekir; commit durumu yalnız zaman aşımı yanıtından çıkarılmaz.
- Arayüz anahtarı istek öncesinde üretir, belirsiz sunucu yanıtında saklar; yenileme sonrası alanları geri getirir ve farklı içerikle yeni işlem başlatmayı engeller. İki eşzamanlı tıklama da engellenir.
- OpenTelemetry 1.20.1, YARP 2.3.0, .NET JWT paketi 8.0.33 kullanıldı. Collector 0.164.0, Jaeger 2.22.0 ve Prometheus 3.5.0 indirildi/çalıştırıldı. Kaynak ve image kimlikleri kanıtta kayıtlı.
- %100 pilot trace örneklemesi, 5 saniye metrik export/scrape. HTTP süre/istekleri, runtime ve süreç CPU zamanı/belleği var. Hesap transaction'ı özel span üretir. Arıza hedefi/türü/etiketi ML girdisi olan telemetriye eklenmez.
- Süreli Hesap gecikmesi/hata yanıtı yalnız yerel dosya kontrolüyle uygulanır. HTTP kontrol ucu yoktur. Tam deney sistemi henüz değildir.

## Doğrulama kanıtları

`validation/microservices/`:

| Kanıt | Sonuç |
|---|---|
| `microservices-tests.trx` | 18 başarılı, 0 başarısız, 0 atlanan .NET testi; gerçek PostgreSQL |
| `acceptance.json` | 61 HTTP/telemetri kontrolü; kendi fixture kayıtlarının temizliği |
| Altı `*-trace.json` | Normal, gecikme, hata, toparlanma, zaman aşımı ve toparlanması; üç servis ve gerçek parent-child bağları |
| `prometheus-queries.json` | Üç serviste HTTP süreleri, süreç CPU zamanı ve bellek |
| `ui-fixture.json` | Tarayıcıda 503 → yenileme → aynı bilgiler → toparlanma; 10'dan 9'a bakiye, tek hareket/tek makbuz; geçici hesaplar temizlendi |
| `ui-transfer-success.png` | Geçici hesabın başarılı arayüz transferi sonrasındaki ekranı |
| `environment.json` | Kaynak hash'leri, konteyner/image kimlikleri, portlar, temizleme sonrası DB durumu |

İlk kabul koşusunda normal transfer yaklaşık 0,406 saniye; 1,5 saniye eklenen transfer yaklaşık 1,562 saniye; Hesap server span'ı 1,553 saniye görüldü. Zaman aşımı yaklaşık 5,032 saniyede 504 döndü. Bunlar tekil pilot gözlemleri; performans karşılaştırması veya ML başarı sonucu değildir. Son kabul koşusunun gerçek süreleri JSON kanıtında bulunur.

Tarayıcıda mevcut müşteri girişi, hesaplar ve transfer formu Gateway üzerinden doğrulandı. Bekleyen transfer farklı tutarla gönderilmeye çalışıldığında engellendi; hata kaldırılıp özgün içerik tekrar gönderildiğinde tek hareket oluşturdu. Kalıcı seed hesaplarına test transferi yapılmadı. Uzak GitHub CI ve JMeter yük deneyi çalıştırılmadı.

## Açık kalan işler

1. Müşteri/kimlik ve Risk'i ayrı süreç/veritabanı sahibi yapmak. Yönetici istatistikleri, müşteri silme ve risk trigger'ının dönüşümü önce netleştirilecek. Geçişte ortak DbContext/table join başka servise taşınmayacak.
2. Mevcut diğer hesap/ATM/yönetim uçlarının rol-sahiplik ve eşzamanlı yazma davranışlarını tamamlamak. Transfer yolu dışında tüm API güvenliği bitmiş sayılmaz.
3. Kalıcı ham telemetri arşivi, sürümlü şema geçişleri ve deney manifesti. Jaeger pilotta bellek kullanır; seçilen altı iz diske aktarılmıştır. Prometheus saklaması 24 saattir.
4. Trafik kapasitesi/profilleri, kaynak baskısı ve bağımlılık arızaları, gerçek veri toplama kaybı ve çevrimdışı maskeleme ayrımı.
5. Sonra hazır veri okuyucusu, Bank sağlıklı verisiyle Isolation Forest ve bağımlılık/zaman/veri kalitesi kullanan kaynak sıralaması. Araştırma kapsamı ve veri stratejisi değişmedi.

## Sonraki çalışma

Yerel değişiklikleri koru; repoyu yeniden klonlama. `MICROSERVICES.md` ve Karar 001'i okuyarak Müşteri/kimlik ayrımından devam et. Üç servisli kanıtlar tamamlanmış kabul edilir; ilgili kod değişmedikçe aynı araştırma veya testleri tekrar tekrar çalıştırma. Açık teslim tarihi/haftalık süre/danışman soruları ana planda hâlâ açık.
