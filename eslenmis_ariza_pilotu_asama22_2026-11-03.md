# Aşama 22 · r2 eşlenmiş arıza pilotu

3 Kasım 2026'da üç kontrol/arıza çifti kaydedildi. Altı oturumda 5.760 ölçüm isteği ve ısınma dâhil 10.080 istek tamamlandı. Gönderici kaybı sıfırdı. Üç arıza için uygulama kaydı ve HTTP denetimi geçti. Teknik kabul **5/6**, kullanılabilir eşlenmiş çift sayısı **2/3** oldu.

| Çift | Kontrol ve arıza karşılaştırması | Teknik durum |
| --- | --- | --- |
| 10 istek/sn, yazma ağırlıklı, Transfer HTTP 503 | Arıza aralığındaki 300 isteğin 240'ı beklenen HTTP 503 yanıtını aldı. | İki oturum kabul edildi. |
| 4 istek/sn, yazma ağırlıklı, Transfer 700 ms | Uçtan uca medyan 76,8 ms'den 791,1 ms'ye çıktı. Arıza 98 kez uygulandı. | İki oturum kabul edildi. |
| 10 istek/sn, dengeli, Account 250 ms | Uçtan uca medyan 69,7 ms'den 330,9 ms'ye çıktı. Arıza 300 kez uygulandı. | Kontrol kabul edildi. Arıza oturumu iz arşivi nedeniyle reddedildi. |

Son oturumun kaynak iz dosyasında, Transfer satırı 518'de tamamlanmamış bir JSON kaydının ardından ikinci bir kayıt başlıyordu. Arşivde kayıtlı kaynak özet değeri yeniden doğrulandı. İlk parçadaki okunabilen 111 span başlangıcı ısınmaya denk geldi. Eksik bölümün içeriği doğrulanamadığı için Account çifti model analizinden çıkarıldı. Orijinal pilotun durumu `failed` olarak korundu. HTTP ölçümleri ayrı raporlandı.

## Sağlam iki çiftin geliştirme değerlendirmesi

1–4. oturumlar, mevcut r2 ana paketi ve kayıtlı eşiklerle ayrı bir çıktıda değerlendirildi. 960 servis ve yöntem tahmininin 928'i karar içerdi. Her yöntemde 30 sağlıklı pencere, 6 arıza penceresi ve 12 ayrı toparlanma penceresi vardı. Sağlıklı pencereler iki kontrolü ve arıza öncesi bölümleri içerir. Temiz olay, arıza sırasında alarm ile arıza öncesindeki tüm pencerelerde normal karar gerektirir.

| Yöntem | Arıza penceresinde alarm | Sağlıklı pencerede yanlış alarm | Temiz olay |
| --- | ---: | ---: | ---: |
| İstatistiksel referans | 6/6 | 7/30 | 1/2 |
| Yönlü istatistiksel | 6/6 | 7/30 | 1/2 |
| Isolation Forest | 1/6 | 15/30 | 1/2 |
| IF + koruyucu kurallar | 6/6 | 15/30 | 1/2 |

Isolation Forest, 503 arızasının üç penceresinden ikisinde karar üretemedi ve diğerinde alarm vermedi. 700 ms gecikmede ilk alarmı üçüncü pencerenin sonunda verdi. İstatistiksel yöntemlerin 7 yanlış alarmının 5'i 10 istek/sn kontrolünde, 2'si aynı yükte 503 arızası başlamadan önceydi. IF ve birleşik yöntemde aynı 10 istek/sn sağlıklı kontrolün 12 penceresinin tamamında Risk alarm verdi. Arıza sırasında Gateway ve Transfer birlikte alarm verdi.

Bu tablo iki senaryonun tek tekrarını kapsar. Nihai yöntem seçimi, eşik ayarı ve kök neden değerlendirmesi sonraki deneylere bağlı.

## Kanıt ve sonraki iş

- Pilot kaydı `BankBackend-API/experiments/studies/20261103T100304Z-matched-r2-pilot-0d32155a`. İki çiftin hazırlanan girdisi `BankBackend-API/datasets/collections/20261103T100304Z-matched-r2-pilot-0d32155a-two-pair-diagnostic`. Puanlama çıktısı `BankBackend-API/models/runs/20261103-r2-matched-two-pair-diagnostic`.
- [Teknik inceleme](validation/matched-r2-pilot-20261103/technical-review.json), [yeniden üretim betiği](validation/matched-r2-pilot-20261103/score_verified_pairs.py) ve [test dökümü](validation/matched-r2-pilot-20261103/tests.json). 211 otomatik test geçti. Arıza kontrolleri kapalı, veritabanı başlangıç durumunda ve deney kilitleri bırakıldı.
- Önce yüksek yükte telemetri yazımını ayrı bir kısa deneyle incele ve arşiv bütünlüğünü doğrula. Sonra 250 ms Account çifti için yeni kayıt aç. Daha geniş kampanyada 10 istek/sn yazma ağırlıklı koşulu bağımsız tekrarlarla ölç ve sağlıklı yanlış alarmların hangi özelliklerden geldiğini incele. Geliştirme kararlarından sonra nihai test için yeni kayıtlar topla.
