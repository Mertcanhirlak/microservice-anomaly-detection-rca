# Aşama 49 — İki servis çağrısı üzerinden taşınan 503

## 9 Kasım 2026 kontrolü

İlk Account çiftinin iki oturumu ve 42 penceresi ham arşivden yeniden doğrulandı. Kontrolde uygulama alarmı yoktu. Müdahalede 425 beklenen HTTP 503 kaydedildi. İlk tam uygulama alarmındaki 39 hata izi sabit kuralla Account’u işaret etti. Bu sonuç tek eşlenmiş çifti kapsıyor.

2209-A için önerilen kayıp karşılaştırması bu arızalı oturumda ön deneme olarak çalıştırıldı. Transfer’in dış HTTP çağrılarındaki 2.985 eşleşmiş istemci–sunucu çiftinden her kopyada 597 çift çıkarıldı. Çağrılar istemci başlangıç zamanına göre sıralandı. 0–9 tohumlarının her biri için bir kopyada eşit olasılıklı seçki, diğerinde aynı uzunlukta ardışık bir bölüm kullanıldı. Rastgele kaybın 10 kopyasında da aday verilmedi. Ardışık kaybın 5 kopyasında Account doğru seçildi, 4’ünde Transfer yanlış seçildi, 1’inde aday verilmedi. Pencere ve yöntem sabitti. Kopyaların tamamı aynı olaya aittir.

Paket üçüncü oturumun Risk CPU denetiminde `Unknown CPU target` ile durdu. Salt okunur denetim banka servislerine açıldı. Kota değiştirme işçisi kayıtlı hedeflerle sınırlı kaldı. Gerçek Risk konteynerindeki Docker ve cgroup okumaları geçti. 41 canlı izleme ve 21 CPU deney testi geçti. Kayıtlı ilk paket, önceki çalıştırıcı sürümüne bağlıdır. Kalan oturumlar yeni bir çalışma kaydı gerektirir.

Paket `20261108T170828Z-live-http-chain-189640f2`. Dört bağımsız tohumla dört eşlenmiş çift kaydedildi. Bir çiftin kontrol ve müdahale oturumu aynı istek planına sahiptir. Her oturumda servisler yeniden başlar ve aynı hazırlık uygulanır. Ölçüm 210 saniye sürer. 503 müdahalesi ölçümün 60. saniyesinden itibaren 90 saniye boyunca uygulanır.

| Çift | Arızanın uygulandığı yol | İş yükü | Sıra |
|---|---|---|---|
| 1 | Gateway → Transfer → Account | 8 istek/sn, dengeli | Kontrol, müdahale |
| 2 | Gateway → Transfer → Risk | 10 istek/sn, yazma ağırlıklı | Kontrol, müdahale |
| 3 | Gateway → Transfer → Account | 10 istek/sn, yazma ağırlıklı | Müdahale, kontrol |
| 4 | Gateway → Transfer → Risk | 8 istek/sn, dengeli | Müdahale, kontrol |

Müdahale yalnızca Account’un iç transfer uç noktasına veya Risk’in transfer değerlendirme uç noktasına uygulanır. Bakiye ve geçmiş okumalarının 200 dönmesi, müdahale penceresi içindeki transferlerin 503 dönmesi beklenir. Teknik inceleme, middleware isabet sayısını alınan 503 sayısıyla, kayıtlı istekleri önceden üretilen planla ve canlı pencereleri ham telemetriyle karşılaştırır. Model başarısı teknik kabulü belirlemez.

Aşama 48’deki HTTP kaynak kodu ve geliştirme çıktısı SHA-256 ile ön kayda bağlandı. Aşama 46 sağlıklı gecikme referansları ve dondurulmuş çıkarım kimlikleri aynı ön kayda dahil. Birincil sonuç, her müdahalenin ilk tam uygulama alarmında birleşik kuralın doğru, yanlış veya adaysız karar sayısıdır. Dört müdahale de paydaya girer. Tespit ve sağlıklı pencere alarmları ayrı raporlanır. Sentetik karşılaştırmada ikinci çağrıdaki 503 doğru servise bağlandı. Alt çağrının kodu 500’e dönüştürüldüğünde kural aday vermedi. Bu paketin canlı senaryoları 503’ün iletilmesini ölçer.

81 test geçti. PowerShell sözdizimi, sekiz oturumun istek planları, hazırlık kayıtları ve ön kayıt mührü doğrulandı. Ölçümde toplam 15.120 istek planlandı.

## Çalıştırma

Aşağıdaki satır ilk denemenin çalıştırma kaydıdır. Bu paket iki kabul edilmiş oturumla durdu.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-LiveValidation.ps1" -Action Run -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261108T170828Z-live-http-chain-189640f2" -MaxMinutes 120
```

`TAMAMLANDI: 8/8` sonrasında paket klasöründe `review.json`, `application-fault-evaluation.json` ve `http-error-source-evaluation.json` oluşur. Durum `completed` olduğu halde son değerlendirme aşaması kesildiyse aynı komutta `-Action Run` yerine `-Action Evaluate` kullan. Bu seçenek mevcut mühürleri kontrol eder ve eksik değerlendirmeyi kayıtlardan üretir. Ara vermek için ayrı pencerede `-Action Stop` kullan. `paused` görüldüğünde aynı `Run` komutu kalan çiftlerden devam eder.
