# Aşama 46 — Çağrı izleriyle kaynak sıralaması

A ve B’nin sekiz kayıtlı oturumu ve 168 penceresi çevrimdışı incelendi. Pencerelerin 108’i sağlıklı, 32’si tam müdahale, 8’i geçiş ve 20’si toparlanma. Kaynak karşılaştırması her müdahalenin ilk tam uygulama alarmında yapıldı. Alarm üretmeyen müdahale de dört olaylık paydaya dahil edildi. Kaynak sıralaması canlı API’ye eklenmeden çevrimdışı ölçüldü.

## Yöntem

Referans p95 süreleri, A ve B’den önceki iki sağlıklı pilot kontrolünden aynı iş yükü, servis ve işlem için ayrı ayrı hesaplandı. Her iş yükünde 10 servis–işlem referansı oluştu. Bir referans için en az 20, bir pencere puanı için en az 5 span arandı. Aday eşiği, ölçülen p95’in referans p95’in en az iki katı olmasıydı. Her pencere yalnızca kapanışına kadar kayda ulaşmış ve bitmiş span’larla değerlendirildi.

OpenTelemetry’nin üst ve alt span ilişkileriyle doğrulanmış servis çağrıları çıkarıldı. Toplam span süresiyle elde edilen sıralama, iç içe veya örtüşen alt çağrı sürelerini bir kez çıkaran sıralamayla karşılaştırıldı. Kalan süre yerel gecikmenin yaklaşık ölçüsüdür. Üçüncü yöntem, eşik aşımının bir önceki pencerede de sürdüğü durumlarda puanı pencere başına %20, en çok iki geçmiş pencere için artırdı. Bir servis izi bütünüyle eksikse, en yüksek puan eşitse veya öndeki servis için doğrulanmış çağrı bağlantısı yoksa yöntem tek aday vermedi. [OpenTelemetry iz tanımı](https://opentelemetry.io/docs/specs/otel/overview/#traces) · [Mikroservislerde bağımlılık temelli RCA örneği](https://ieeexplore.ieee.org/document/9110353/).

## Bulgular

Tablodaki hücreler **doğru aday / yanlış aday / aday yok** sayılarını gösterir. r2 sütunu aynı uygulama alarm penceresinde r2 puanının kendi eşiğine oranıyla yapılan sıralamadır. Bu sonuç r2’nin olay algılama oranından ayrı bir ölçümdür.

| Girdi | Toplam süre | Alt çağrı süresi çıkarılmış | Geçmiş pencere ağırlıklı | r2 puan sırası | Kalibre CPU |
|---|---:|---:|---:|---:|---:|
| Tam | 3 / 0 / 1 | 3 / 0 / 1 | 3 / 0 / 1 | 3 / 0 / 1 | 3 / 0 / 1 |
| Docker CPU sayaçları çıkarılmış | 3 / 0 / 1 | 3 / 0 / 1 | 3 / 0 / 1 | 3 / 0 / 1 | 0 / 0 / 4 |
| Account telemetrisi çıkarılmış | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 |
| Transfer telemetrisi çıkarılmış | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 | 0 / 0 / 4 |

- A/Transfer ve B/Transfer olaylarında Gateway toplam süre sıralamasında ikinciydi. Alt çağrı süreleri çıkarıldığında Gateway aday eşiğinin altına düştü. B/Account olayında da Account ile Gateway arasındaki puan farkı açıldı. Üç yöntemin birinci adayı aynı kaldı.
- A/Account olayında tam müdahale aralığında uygulama alarmı oluşmadı. Bu kuralla olay için kaynak adayı üretilmedi.
- Docker CPU sayaçları çıkarıldığında 168 pencerenin tamamında iz sıralaması aynı kaldı. Bir servisin telemetrisi çıkarıldığında iz sıralaması her iki varyantın bütün pencerelerinde tek aday vermedi.

Üç odaklı test geçti. Örtüşen çağrı sürelerinin hesabı, pencere kapandıktan sonra gelen span’ların geriye dönük etkisi ve eşitlik veya eksik servis durumunda adaydan kaçınma sınandı. Sonuç dosyasının ve uygulamanın SHA-256 özetleri doğrulandı. [Pencere sonuçları](validation/ml-live-performance-20261108/trace-source-evaluation.json) · [SHA-256 kaydı](validation/ml-live-performance-20261108/trace-source-evaluation-seal.json) · [Değerlendirme betiği](BankBackend-API/scripts/evaluate_trace_sources.py).

A ve B geliştirme kayıtlarıdır. Dört olay da CPU kısıtlaması içerdiği için, CPU sayaçlarının çıkarıldığı tekrar farklı arıza türlerindeki performansı ölçmez. Bir sonraki bağımsız doğrulamada gecikme ve hata yanıtı gibi farklı müdahaleleri eşlenmiş sağlıklı kontrollerle ölçmek, kuralları ölçümden önce sabitlemek ve hem olay tespitini hem kaynak sıralamasını ayrı raporlamak gerekir.
