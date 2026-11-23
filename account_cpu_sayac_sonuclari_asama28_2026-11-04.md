# Aşama 28 · Account CPU sayaç pilotu ve kaynak baskısı

4 Kasım 2026

## Teknik kabul

`20261104T103614Z-cpu-counter-pilot-5c342249` paketinde 4/4 oturum ve 2/2 eşlenmiş çift kabul edildi. 6.720 ölçüm isteği ve ısınma dahil 9.624 isteğin tamamı HTTP 200 döndü. İki çiftin saat kontrolleri ve CPU sınırını geri alma denetimleri geçti. Ham arşiv, hazırlanmış Parquet ve dondurulmuş r2 değerlendirmesinin mühürleri eşleşti. Her iki deney kilidi bırakılmıştı.

Beş servisten 2.100 zaman damgalı sayaç noktası okundu. Okuma hatası yok ve 420/420 servis penceresi kullanılabilir. Pencere özetleri mühürlü ham sayaçlardan tekrar hesaplandı ve kaydedilmiş özetle birebir eşleşti. [Makine okunur kanıt](validation/account-cpu-counter-20261104/results.json).

## İki ayrı karar

Aşama 27'deki sağlıklı kalibrasyondan gelen p95 ve hata eşikleriyle **uygulama belirtisi** ölçüldü. Buna paralel olarak aynı serviste iki ardışık 10 saniyelik pencerede CPU kısıtlanma süresi artmışsa **kaynak baskısı** işaretlendi. Negatif bir gözlem iki pencere koşulunu bozar. Gerekli gözlem eksikse ve karar belirlenemiyorsa bilinmeyen sonucu korunur. Kaynak adayı, beş servisin kararları bilindiğinde ve kalıcı baskı görülen servisler arasında kısıtlanma hızı en yüksek tek servis olduğunda verilir. Sayaç eşikleri pilot verisine uydurulmadı. Bu kural, sonuçları bilinen pilot üzerinde geliştirme karşılaştırması olarak sınandı.

| Yöntem | Yakalanan CPU olayı | Alarmlı tam müdahale penceresi | Negatif pencerelerde alarm |
| --- | ---: | ---: | ---: |
| Sabit r2 | 0/2 | 0/16 | 0/54 |
| p95 veya hata | 1/2 | 1/16 | 1/54 |
| CPU sayacında tek pozitif pencere | 2/2 | 16/16 | 0/54 |
| CPU sayacında iki ardışık pozitif pencere | 2/2 | 16/16 | 0/54 |

İki pencere kuralı, iki olayın ilk tam müdahale penceresinde de Account'u tek kaynak adayı olarak gösterdi. İlk tam penceredeki alarm olay zamanında yaklaşık 19,2 saniyede görüldü. Tek pencere kuralı her iki olayda ilk kez geçiş penceresinde pozitif oldu. Geçiş ve toparlanmadaki 14 pencere, tabloda doğru ve yanlış alarm hesabının dışında tutuldu. Account'un tam müdahale pencerelerinde kısıtlanma süresi saniyede 5,6–178,4 ms arasında değişti. Diğer dört serviste ve iki sağlıklı kontrolde artış görülmedi.

İstemci p95 farkları iki eşlenmiş çiftte −2,7 ms ve +40,6 ms idi. Kısıtlanma iki olayda da gözlenirken uygulama belirtisi yalnız birinde oluştu. Bu yüzden kullanıcıya yansıyan belirti ile kaynak baskısı ayrı sonuç olarak saklandı. Kaynak sırası, laboratuvarda müdahale edilen servise göre değerlendirildi. [Yeniden üretim betiği](validation/account-cpu-counter-20261104/evaluate.py).

## Sıradaki doğrulama

Pilot güçlü Account dozu, tek trafik profili ve varsayılan kotasız kontrollerden oluşur. Bu koşullarda kısıtlanma sayacının ölçülebilirliği doğrulandı. Normal çalışırken sabit CPU kotası bulunan bir servis de kısıtlanma yaşayabileceğinden, sıfır üzeri artışı genel arıza eşiğine çevirmeden önce şu karşılaştırma yapılacak.

1. Sağlıklı sabit kota altında olağan ve değişken trafik ölç. Hizmetin sağlıklı kabulü, CPU sayacından bağımsız gecikme, hata ve istek bütünlüğüyle denetlensin.
2. Başka tohumlar ve yeni süreçlerle Account ve Transfer'de eşlenmiş ek CPU baskısı ölç. Her çift aynı normal kota ve trafikle başlasın. Müdahale yalnız kendi oturumunda kotayı geçici düşürsün ve önceki kotaya dönsün.
3. Sağlıklı kota kayıtlarında aday eşik ve süreyi belirle. Ayrı oturumlarda negatif alarmı, kaynak eşleşmesini, karar kapsamını ve uygulama belirtisini birlikte raporla. Sağlıklı normal kota ile müdahale ayrışırsa iki kanallı aday bağımsız nihai test için sabitlenebilir.
