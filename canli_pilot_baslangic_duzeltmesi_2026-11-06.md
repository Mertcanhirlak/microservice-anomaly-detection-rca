# Canlı pilot · Başlangıç hazırlığı ve otomatik kısa kontrol

6 Kasım 2026

**Yeni paket hazır; gerçek hazırlık/kısa kontrol/ana pilot henüz başlatılmadı.** [Tek komut ve kullanım](BankBackend-API/LIVE_VALIDATION.md). Eski başarısız `20261106T164945Z-live-validation-085711dd` korunur, devam ettirilmez veya başarılı sayılmaz.

Yeni paket: `BankBackend-API/experiments/studies/20261106T172317Z-live-validation-r2-fe8e2241`. Protokol revizyonu 2; ML modelinin sürümü/eşikleri değişmedi. 50 test geçti: 26 canlı akış/izin/protokol/hazırlık ve 24 API/çıkarım testi. PowerShell sözdizimi denetlendi. Yeni ortam ön kontrolü ayrıca kaydedildi.

## Değişiklik

İlk sağlıklı kontrolde soğuk Account normal kota altında yoğun kısıtlanmış ve Transfer'in 5 sn Account bekleme süresi 54 kez aşılmıştı. Yeni düzen bu başlangıç yolunu normal kota uygulanmadan önce sabit bir hazırlıkla çalıştırır. Kalite sınırı, istek zaman aşımı, model ve kalibrasyon değiştirilmedi.

Kısa kontrol ve dört ana oturumun her birinde sıra şöyledir:

1. Uygulamalar yeniden başlar; sağlık/saat/görüntü/temiz fixture denetimleri yapılır.
2. CPU sınırsızken ayrı Runner 12 sn ısınma + 60 sn trafik, sabit 2 istek/sn ile 144 istek gönderir. Transfer/bakiye/geçmiş ve iki yön önceden doğrulanır. Hiçbir kayıt iyi sonuç çıkana kadar tekrarlanmaz.
3. Bu Runner'ın kendi hesapları, idempotency anahtarları, receipt/outbox/risk kayıtları mevcut mutabakat/temizlikle kaldırılır. Telemetri boşaltılır; ham kayıtlar mühürlenir. Böylece ana deneyin sayımları ve istek planı kirletilmez. Hazırlıkta tek bir 504 veya gönderici kaybı da durma nedenidir.
4. Aynı uygulama süreçleri korunarak mevcut normal kota ve 102 sn ölçümlü ısınma başlar. Canlı hattın zaman referansı ve 60 sn geçmiş kuralı aynı kalır.

İlk gerçek oturum arızasız bir Account teknik kontrolüdür: 8 istek/sn, 102 sn ısınma, 100 sn ölçüm/10 pencere. Geçerse Account kontrol/müdahale, Transfer müdahale/kontrol olmak üzere dört oturum otomatik devam eder. İlk kontrol geçmezse ana paket başlamaz. Teknik kabul alarm başarısına bağlı değildir.

Hazırlık ve ölçüm farklı deney dizinlerindedir; her biri kendi fixture/istek kimliği ve mührüyle saklanır. Dört ana oturum yine 84 pencere; kısa kontrol ek 10 pencere üretir. Bunlar geliştirme/teknik kayıtlarıdır, eğitim veya nihai kör test değildir.

## Doğrulama ve sınır

Testler; eşlenmiş hazırlık planlarının aynı olduğunu, kota/arıza içermediğini, 144 isteği, iki yönlü tam yolu, hazırlık hatasının görünür reddini ve ikinci deneme yapılmamasını denetliyor. Yeni protokol beş ölçüm ve beş hazırlık yapılandırmasını, kaynak kopyalarını ve SHA256 mühürlerini bağlar. Mevcut API korumaları geçti.

Gerçek bilgisayarda yeni hazırlığın 504 sorununu kesin çözdüğü henüz iddia edilmiyor. Bunu tek komutun ilk kısa kontrolü ölçecek. Zaman aşımını artırarak veya erken hataları kabul ederek sonuç iyileştirilmedi. Yeni başlangıç koşulları iki tarafa eşit uygulanır; eski soğuk başlangıç verisiyle aynı dağılım olduğu iddia edilmez.

Yaklaşık 45–60 dakika ayır; bütçe 90 dakika ve temiz sınırlarda kontrol edilir. Sonunda `review.json`, kısa kontrolü, beş hazırlık kaydını ve dört ana kaydı yeniden denetler. Hata olursa otomatik tekrar yerine durur. [Hazırlık ve protokol kanıtı](validation/ml-live-startup-r2-20261106/readiness.json).
