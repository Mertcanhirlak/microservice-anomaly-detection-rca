# Aşama 39 · Dördüncü oturumdaki başlangıç zaman aşımı

6 Kasım 2026

## Doğrulanan neden

`20261106T125245Z-account-dose-confirmation-2287ffa9` dört denemeden sonra `failed` durumunda durdu. İlk üç oturum teknik kabulden geçti. Dördüncü oturum sağlıklı kontroldü. 27 numaralı transfer isteği HTTP 504 döndüğü için CPU deneyinin bütün ısınma isteklerinde HTTP 200 isteyen kuralı geçmedi.

İstek ısınmanın yaklaşık 14,7. saniyesinde, ölçümden 87,3 saniye önce gönderildi. Uçtan uca süre 5.230 ms. İzde Customer ve Risk çağrıları başarılı. Transfer → Account çağrısı yaklaşık 5.030 ms sonra `TaskCanceledException` ile bitiyor. Kodda Account istemci zaman aşımı 5 saniye. Account günlüğünde 13:13:24 UTC'de `OperationCanceledException` ve PostgreSQL `57014: canceling statement due to user request` görülüyor. İptal, hesapları `FOR UPDATE` ile okuyan aktarım sorgusuna kadar yayılmış.

Doğrudan doğrulanan olay Account yanıtını bekleyen bağımlılık zaman aşımıdır. Başlangıçtaki kuyruk/satır kilidi beklemesi ve sınırlı CPU altında ısınma bu durumla uyumludur. JIT, kilit tutma süresi ve anlık ana bilgisayar yükünün katkıları ayrı ayrı ölçülmedi. Kayıt bunu PostgreSQL deadlock'u veya kesin donanım yetersizliği diye adlandırmak için yeterli değil.

| Dördüncü oturum bölümü | HTTP sonucu | p95 |
| --- | --- | ---: |
| İlk 12 saniye, düşük hız | 6 × 200 | 5.492 ms |
| Sonraki 60 saniye ısınma | 479 × 200, 1 × 504 | 1.628 ms |
| Son 30 saniye ısınma | 240 × 200 | 102 ms |
| 210 saniyelik ölçüm | 1.680 × 200 | 92 ms |

Dolayısıyla sorun başlangıç döneminde. Ölçüm bölümünde istek kaybı veya HTTP hatası bulunmadı. Ön kayıtlı bütün oturum kabulü yine başarısız kalır. Orijinal kaydın durumu değiştirilmedi.

İkinci oturumdaki 71 adet 504 ise müdahale aralığıyla ilişkili ve deneyin izin verdiği kontrollü arıza sonucu. Paketi durduran bunlar değil, dördüncü sağlıklı kontrolün erken ısınma hatası.

## Makine ve veri durumu

Çift öncesi CPU gözlemleri %26 ve %33, boş bellek yaklaşık 2,34 ve 2,00 GiB. Bunlar olay anının sürekli ölçümü değil. Beş uygulama servisinde `OOMKilled=false`, yeniden başlama sayısı sıfır ve çalışma süreci değişmemiş. İlk üç oturumda sayaçların tüm 21 penceresi kullanılabilir. Dördüncüde de sayaç hatası yok.

Canlı kontrolde deney kilidi yok, beş servis çalışıyor, veritabanı temiz, Account ve Transfer CPU sınırı başlangıç ayarına dönmüş. Sayaç ve Windows/Docker saat kontrolü geçti. [Canlı kontrol kanıtı](validation/account-dose-confirmation-20261106/runtime-after-interruption.json) ve [istek/iz tanısı](validation/account-dose-confirmation-20261106/interruption-diagnosis.json) kaydedildi. Sınırlı ham uygulama günlüğü aynı tanı klasöründe yerel `.log` olarak korunur ve Git'e dahil edilmez.

## Yapılan düzenleme ve devam

Genel `CPU technical check failed` mesajına hangi oturumun durduğu, gerçek kabul hataları, sorunlu istek numarası, HTTP kodu ve ısınma/ölçüm konumu eklendi. Yeni başarısız kayıtlar bu ayrıntıları `failure_diagnostic` alanında taşır. Kabul eşikleri ve trafik/ısınma düzeni değişmedi. Bu düzenleme tanıyı iyileştirir. Başlangıç zaman aşımının tekrarını engelleyen bir çözüm olarak değerlendirilmez.

İlk tam çift, 1 ve 2 numaralı oturumlar, doğrulanıp yeni devam paketine aynen bağlandı. İkinci çiftin üçüncü oturumu da geçerli ham kayıt olarak korunuyor. Eşlenmiş karşılaştırmada dördüncü üye başarısız olduğu için ikinci çiftin iki üyesi yeni pakette yeniden çalışacak. Eski başarısız denemenin mühürleri ve deneme geçmişi saklı. Sonuç raporunda bu dışlama ve tekrar belirtilmeli.

Devam paketi `20261106T132742Z-cpu-continuation-2d89e4e5`. Durum `paused`, devralınan tam çift 1, sıradaki oturum 3, kalan oturum 6. Donmuş model ve CPU kalibrasyon girdileri doğrulandı. 21 CPU deney testi geçti. [Devam ön kontrolü](validation/account-dose-confirmation-20261106/continuation-preflight.json).

Yaklaşık 40–50 dakika ayır. Aşağıdaki komut mevcut devam paketini çalıştırır. `ConfirmDose` komutu yeni paket açar ve bu devralma yolunu kullanmaz.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action Resume -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261106T132742Z-cpu-continuation-2d89e4e5" -MaxMinutes 100
```

Başlangıç hatası yine oluşursa kayıt korunur ve durur. Aynı paketin çalışmasını sağlamak için eşikler değiştirilmez. Tekrar eden başlangıç sorununu azaltmak için tüm uç noktaları daha düşük hızda hazırlayan ayrı bir başlangıç protokolü ölçülüp önceden kaydedilebilir. Böyle bir revizyon bu doğrulama koşulundan ayrı raporlanmalıdır.
