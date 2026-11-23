# Aşama 27 · Gecikme ve hata sinyalleri

4 Kasım 2026

Her servis için 10 saniyelik sunucu izi p95 değeri ve hata oranı ayrı değerlendirilir. Eşikler, r2'nin önceden ayrılmış 24 sağlıklı doğrulama oturumundaki gözlenen maksimumlardır. Hata sinyalinde iz durumlarının gözlem kapsamı doğrulanır. Herhangi bir sinyal eşiği aşarsa alarm çıkar. Alarm yoksa ve gerekli gözlemler eksikse karar bilinmeyen olarak kalır. CPU, gecikme ve HTTP 503 etiketleri yalnız değerlendirmede kullanılır.

| Geliştirme paketi | r2 olay tespiti | p95 veya hata olayı | r2 yanlış alarm | p95 veya hata yanlış alarm |
| --- | ---: | ---: | ---: | ---: |
| CPU, 16 çift | 8/16 | 10/16 | 57/432 | 11/432 |
| Takip, 3 çift | 3/3 | 3/3 | 2/45 | 0/45 |
| İlk pilot, 2 tam çift | 2/2 | 2/2 | 7/30 | 1/30 |

Birleşik kural takipte 9/9, ilk pilotta 6/6 arıza penceresinde alarm verdi. Hata oranı, p95'in kaçırdığı üç HTTP 503 olayının hepsini karşıladı. CPU paketinde birleşik kural 57/128 arıza penceresine alarm verdi. Tek başına p95 ile aynı CPU sonucunu üretti. Account'ta iki olay yakalandı ve altı olay kaçırıldı. Birleşik kural geliştirme adayıdır. Bağımsız testten önce Account için çalışma anında gözlenebilir bir kaynak sinyali değerlendirilecek. [Yeniden üretim betiği](validation/trace-guards-20261104/compare.py) · [Mühürlü girdi özetleri ve sonuçlar](validation/trace-guards-20261104/results.json).

## Account CPU sayaç pilotu

İki bağımsız trafik tohumu ve ters sırada iki eşlenmiş çift kullanılır. Her çiftte sağlıklı kontrol ve Account CPU müdahalesi aynı 8 istek/sn dengeli iş yükünü kullanır. Müdahale dozu önceki kabul edilmiş güçlü Account koşulundaki 0,320 çekirdektir. Çalışma yaklaşık 25–35 dakika sürer.

Ayrı bir okuyucu, beş konteynerin kümülatif CPU kısıtlanma sayaçlarını yerel Docker motorundan yaklaşık iki saniyede bir örnekler. Okuyucu her iki koşulda da aynı sayaçları okur. Kısıtlamayı uygulama ve geri alma mevcut deney işçisinin sorumluluğundadır. Zaman damgaları ve okuma süreleri ham dosyaya yazılır. 10 saniyelik bir pencere en az üç ölçüm ve beş saniye gözlem ister. Uzun boşluklar, sayaç geriye gidişi ve saat tutarsızlığı denetlenir. Gözlenemeyen değerler boş kalır. Hiç periyot sayılmadığında periyot oranı tanımsız, gözlenen kısıtlanma süresi sıfır olabilir.

Her oturum için servis başına en az %90 kullanılabilir kısıtlanma süresi penceresi gerekir. Sonuç paketi r2 değerlendirmesine ek olarak `counter-review.json` üretir. Bu dosya yalnız pilot analizi içindir. Kısıtlanma sinyalinin sağlıklı arka plan davranışı, müdahalede ayrışması ve kaynak servisi gösterme gücü ayrı değerlendirilir. [Toplama ve durdurma kılavuzu](BankBackend-API/CPU_STUDY.md).

İlk kısa provada paralel yerel Docker okumaları bağlantı hatası üretti. Okuyucu sıralı okumaya geçirildi. 30 saniyelik salt okunur tekrarda 75/75 ölçüm ve her serviste 3/3 pencere kabul edildi. Dört oturumluk trafik pilotu kullanıcı komutuyla başlayacak.
