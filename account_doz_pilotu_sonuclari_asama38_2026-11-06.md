# Aşama 38 · Doz pilotu sonucu ve bağımsız tekrarlar

6 Kasım 2026

## Tamamlanan pilot

`20261106T114731Z-account-dose-check-2d1ea500` dört oturum ve iki eşlenmiş çiftle tamamlandı. Oturum mühürleri, istek/iz bütünlüğü, başlangıç gecikmesi, süreç ayrımı, kota geri alma ve veritabanı temizliği yeniden doğrulandı. 9.624 isteğin tamamı HTTP 200 döndü. 2.100 ham CPU sayaç noktasında okuma hatası yok. 420 kullanılabilir servis penceresinin kaydedilen özeti ham sayaçlardan yeniden hesaplanan sonuçlarla eşleşti. Hazırlanmış veri, r2 değerlendirmesi ve dondurulmuş politika girdileri doğrulandı.

Her iki çiftte normal Account kotası 0,60 çekirdek, ısınma 102 saniye, trafik sabit 8 istek/sn ve karışım %60 transfer, %25 bakiye, %15 geçmişti. Aşağıdaki p95 değerleri planlanan 90 saniyelik karşılaştırma aralığına aittir.

| Müdahale kotası | Eşlenmiş kontrol p95 | Müdahale p95 | Hata oranı | Ön kayıtlı etki koşulu |
| --- | ---: | ---: | ---: | --- |
| 0,24 çekirdek | 95,7 ms | 159,1 ms | %0 | Sağlanmadı |
| 0,20 çekirdek | 87,5 ms | 489,2 ms | %0 | Sağlandı |

Seçim kuralı p95'in en az 250 ms ve eşlenmiş kontrolün en az iki katı olması veya hata oranının en az %1 olmasıydı. Kuralı sağlayan en yüksek kota **0,20 çekirdek** oldu. Seçime model tahminleri girmedi. Daha hafif müdahale kaydı da düşük etkili kaynak baskısı örneği olarak korunur.

## Sabit yöntemlerin sonucu

Aşağıdaki karşılaştırma yalnız seçilen 0,20 çekirdeklik çift içindir. Sekiz pozitif pencere müdahale aralığının tamamen içindedir. 27 negatif pencere sağlıklı kontrol ve arıza öncesi dönemlerden gelir. Sınır ve toparlanma pencereleri ikili başarı hesabına girmez.

| Yöntem | Pozitif alarm | Karar verilen negatifte alarm | Negatif kararsız |
| --- | ---: | ---: | ---: |
| Donmuş r2 | 8/8 | 0/27 | 0 |
| Sabit p95 veya hata kuralı | 6/8 | 0/27 | 0 |
| İki ardışık pencerede sıfır üstü kısıtlanma | 8/8 | 4/26 | 1 |
| Birinci günden kalibre CPU sayacı | 8/8 | 0/25 | 2 |

r2 ve p95/hata kuralı bu tek olayı yaklaşık 19,1 saniyede yakaladı. Bu süre, müdahale başlangıcı ile ilk tam alarm penceresinin bitişi arasındadır. Canlı sistemin uçtan uca alarm teslim süresi değildir. Kalibre CPU kuralının ilk iki bağlam penceresinde kararsızlığı korunur. Ham CPU baskısını doğrudan alarm saymak sağlıklı dönemde de alarm üretmeye devam ediyor.

r2'nin ilk alarmdaki puan/eşik servis sıralamasında Account ikinci sırada, Transfer ilk sırada. Dolayısıyla arızayı yakalama bu pilotta iyileşse de doğru kaynak servisi tek başına r2 ile birinci sıraya koyma çözülmüş değil. İlk uygulama alarmında kalibre CPU kanıtı Account'u gösteriyor. Bu destekleyici kontrollü deney bulgusudur. Öğrenilmiş ve genellenmiş kök neden modeli başarısı olarak sunulmaz.

[Ayrıntılı yeniden hesaplama](validation/account-dose-check-20261106/20261106T114731Z-account-dose-check-2d1ea500-evaluation.json) ve [değerlendirme betiği](validation/account-dose-check-20261106/assess_dose.py) kaydedildi. CPU eşikleri önceki 0,38 çekirdeklik sağlıklı koşullardan geliyor. Bu değerlendirme, 0,60 çekirdeklik başlangıca geliştirme amaçlı aktarım kapsamındadır. Tek seçilmiş olay nihai başarı oranını belirlemez.

## Sıradaki paket

Amaç seçilen müdahalenin etkisini ve sabit yöntemlerin davranışını dört yeni bağımsız çiftte ölçmek. Sekiz oturumun dördü sağlıklı kontrol, dördü 0,20 çekirdek müdahalesidir.

- Dört çiftin trafik tohumu birbirinden ve doz pilotundan ayrılır. Her çiftin kontrolü ve müdahalesi aynı istek planını kullanır.
- Her oturum beş uygulama servisinin taze süreçleriyle başlar. İki çift kontrolle, iki çift müdahaleyle başlar.
- Normal kota 0,60 çekirdek ve ısınma 102 saniye kalır. 210 saniyelik ölçüm, 60 saniye normal + 90 saniye karşılaştırma + 60 saniye toparlanmadır.
- Çiftlerden önce Windows CPU/bellek gözlemi ve saat kontrolü yapılır. Başlangıç, istek/iz/sayaç, kota geri yükleme ve veritabanı denetimleri korunur.
- Yeni model veya eşik öğrenilmez. r2, p95/hata ve CPU kuralları aynı sabit girdilerle değerlendirilir.
- Etkisi küçük kalan teknik olarak geçerli kayıtlar sonuçlarda tutulur. Teknik hata veya sağlıksız başlangıç kaydı saklanır ve toplama durur. Başarılı örnek çıkana kadar otomatik tekrar yapılmaz.

Ölçülecek başlıca sonuçlar her çiftin p95/hata farkı, dört müdahalenin yakalanma sayısı, sağlıklı yanlış alarmlar, kararsızlıklar, olay gecikmeleri ve doğru kaynak servisidir. Tek tek çiftler raporlanır. Bir oturumdaki ardışık pencereler bağımsız olay sayılmaz.

Bu paket geliştirme doğrulamasıdır. Sonuçlar incelendikten sonra yöntem seçimi ve servis kaynağı kanıtını birleştirme kararı verilecek. Aynı paket otomatik yeniden toplanmayacak. Farklı iş yükü/servis koşullarına aktarım ve yöntem sabitlendikten sonraki yeni nihai test ayrı kapsam olarak kalır.

## PowerShell komutu

Yaklaşık 50–60 dakika ayır. Zaman bütçesi 100 dakikadır. Bu komut yeni paketi oluşturur ve çalıştırır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action ConfirmDose -DoseStudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261106T114731Z-account-dose-check-2d1ea500" -MaxMinutes 100
```

Docker ve PowerShell açık kalsın. Bilgisayar önceki ölçümlerdeki şarj ve güç ayarında olsun. Toplama ekran kapanmasına izin verir ve otomatik uykuyu engellemeye çalışır. Manuel uyku veya kapatmadan önce `Stop` ile çiftin bitmesini bekle.

Komutun `Paket:` satırı gerçek çalışma klasörünü gösterir. Temiz ara vermek için başka PowerShell penceresinde aşağıdaki komutu kullan. `<paket>` yerine o yeni klasör yazılır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action Stop -StudyPath "<paket>"
```

Temiz duraklama `paused` olduktan sonra aynı paket `-Action Resume -StudyPath "<paket>" -MaxMinutes 100` ile devam eder. `failed` veya `interrupted` durumunda dosyaları koru ve önce hatayı incelet. `ConfirmDose` komutunu yeniden çalıştırmak yeni paket oluşturur.

Deneme kaydı, eşlenmiş istek planları, dört yeni tohum, dengeli sıra, disk ve dondurulmuş girdiler [ön kontrol kanıtında](validation/account-dose-confirmation-20261106/preflight.json) tutulur. Bu ön kayıt trafik başlatmaz. 21 CPU deney testi ve PowerShell ayrıştırma kontrolü geçti. Gerçek toplama kullanıcının yukarıdaki komutuyla başlayacak.

Canlı ön kontrolde beş servisin CPU sayaçları okundu, Account ve Transfer kotasının başlangıç ayarına döndüğü ve veritabanının temiz olduğu doğrulandı. Windows/Docker saat kontrolü geçti. Yaklaşık 199 GiB boş disk var. Bu denetimler ölçüm trafiği üretmedi.
