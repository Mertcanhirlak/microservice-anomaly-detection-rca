# Aşama 40 · Account doğrulaması ve kanıt birleştirme katmanı

6 Kasım 2026

## Doğrulanan veri

`20261106T132742Z-cpu-continuation-2d89e4e5` sekiz seçilmiş oturum ve dört eşlenmiş çiftle tamamlandı. İlk çift önceki paketten aynen devralındı. Kalan altı kayıt yeni süreçlerle toplandı. Mühürler, ham istek/iz bütünlüğü, süreç ayrımı, kota gözlemi/geri alma, DB temizliği ve hazırlanmış veri/model değerlendirmesi doğrulandı. 4.200 ham sayaç noktasında okuma hatası yok. 840 kullanılabilir servis penceresi ham sayaçlardan yeniden hesaplandı ve kayıtlı özetle eşleşti.

19.248 isteğin 19.177'si HTTP 200, 71'i HTTP 504. 504'ler ilk çiftin kontrollü müdahale oturumunda. Teknik kabul, yanıtların izin verilen müdahale/geçiş aralığına ait olduğunu doğruluyor. Sağlıklı kontrollerde ve arıza öncesi başlangıçta hata yok. Son canlı kontrolde beş servis çalışıyor, OOM/yeniden başlama yok, CPU kotası başlangıç ayarında, DB temiz, saat ve sayaç kontrolü geçerli. [Canlı kontrol](validation/evidence-fusion-20261106/runtime-after-confirmation.json).

İki bağlı pakette toplam 10 benzersiz deneme yapıldı. Dokuzu teknik kabul aldı. Bunların sekizi tam çiftlerde kullanıldı. Önceki paketin geçerli üçüncü oturumu eksik çiftin tek üyesi olarak saklı. Önceki dördüncü oturum erken ısınmadaki 504 nedeniyle dışarıda. Bu iki kayıt silinmedi veya yeni başarılı kayıtlarla aynı örnek gibi sayılmadı. [Deneme dökümü](validation/evidence-fusion-20261106/legacy-nominal-v1/confirmation-attempts.json).

## Müdahalenin etkisi

Normal Account kotası 0,60, müdahale 0,20 çekirdek. Trafik sabit 8 istek/sn, dengeli karışım. Her çift aynı istek planını kullanır. Farklı çiftlerin tohumları ve her oturumun uygulama süreçleri ayrı. Isınma 102 saniye, ölçüm 60 saniye normal + 90 saniye müdahale/karşılaştırma + 60 saniye toparlanma.

| Çift | Kontrol p95 | Müdahale p95 | Müdahale hata oranı | Pilotun etki ölçütü |
| --- | ---: | ---: | ---: | --- |
| 1 | 107,8 ms | 5.049,5 ms | %9,86 | Sağlandı |
| 2 | 105,1 ms | 230,4 ms | %0 | Sağlanmadı |
| 3 | 86,8 ms | 207,2 ms | %0 | Sağlanmadı |
| 4 | 89,2 ms | 349,4 ms | %0 | Sağlandı |

Değerler planlanan 90 saniyelik karşılaştırma aralığının istemci ölçümleri. Pilotun ölçütü p95 ≥250 ms ve kontrolün ≥2 katı veya hata oranı ≥%1 idi. Seçilen doz bu ölçütü dört tekrardan ikisinde sağladı. Diğer iki kayıtta da gecikme artışı var, fakat bu ön kayıtlı etki koşulunu geçmiyor. Dört çiftin tamamı sonuçlarda tutuluyor. Bu durum müdahale etkisinin makine/oturum koşullarına göre değiştiğini gösterir. [Etki dökümü](validation/evidence-fusion-20261106/legacy-nominal-v1/confirmation-effects.json).

## Sabit yöntemler

32 pozitif pencere müdahale aralığının tamamen içinde. 108 negatif pencere sağlıklı kontroller ve arıza öncesi bölümlerden geliyor. Geçiş/toparlanma pencereleri ikili başarı hesabına alınmadı. Tek bir oturumdaki pencereler bağımsız olay sayılmaz.

| Yöntem | Yakalanan müdahale | Alarmlı pozitif pencere | Karar verilen negatifte alarm | Negatif kararsız |
| --- | ---: | ---: | ---: | ---: |
| Donmuş r2 | 2/4 | 9/32 | 2/108 | 0 |
| Sabit p95 veya hata | 4/4 | 14/32 | 0/108 | 0 |
| Birinci günden kalibre CPU | 4/4 | 32/32 | 0/102 | 6 |
| Uygulama alarmı + CPU desteği | 4/4 | 14/32 | 0/108 | 0 |
| r2 alarmı + CPU desteği | 2/4 | 9/32 | 0/107 | 1 |

Uygulama kuralı ayrı servislerin önceki sağlıklı kayıtlardan sabitlenmiş p95/hata sınırlarını kullanır. Tablodaki olay tespiti, yukarıdaki 90 saniyelik istemci etki ölçütünden farklıdır. Birkaç pencere alarm verebilirken bütün karşılaştırma aralığının p95'i 250 ms'nin altında kalabilir.

Uygulama alarmının ilk tam penceresinde CPU kanıtı dört olayın dördünde Account'u kaynak adayı gösteriyor. Medyan olay zamanı gecikmesi yaklaşık 19,1 saniye, en geç olay yaklaşık 49,2 saniye. Süre ilk tam alarm penceresinin bitişinden hesaplanır. Canlı alarm teslim gecikmesi ölçülmedi.

r2'nin tek başına puan/eşik sıralaması yakaladığı iki olayda Account'u ikinci sıraya koyuyor, birinci sırada Transfer var. CPU destekli kaynak çıktısı bu iki olayda Account'u gösteriyor. Bu, kontrollü müdahale etiketine göre kaynak adayının doğruluğudur. Genellenmiş nedensellik kanıtı veya yeni öğrenilmiş RCA modeli değildir.

[Sabit yöntemlerin ayrıntısı](validation/account-dose-check-20261106/20261106T132742Z-cpu-continuation-2d89e4e5-evaluation.json).

## Kurulan katman

`BankBackend-API/ml_models/evidence_fusion.py` uygulama, r2 ve kalibre CPU kararlarını bir araya getiriyor. Model yeniden eğitilmedi. Yeni eşik öğrenilmedi. Adaptör arıza hedefini, müdahale zamanını veya etiketi girdi olarak almıyor.

Çıktılar ayrı tutulur.

- Uygulama alarmı ve ML alarmı kendi kararlarını korur.
- CPU baskısı kendi kanalı olarak görünür. Kaynak baskısı tek başına kullanıcıya yansıyan uygulama arızası demek değildir.
- CPU destekli uygulama/ML alarmları aynı penceredeki iki kanıtı gösterir.
- Kaynak adayı için bütün servislerin CPU kararı ve tek en yüksek kısıtlanma değeri gerekir. Eksik gözlemde veya eşitlikte kaynak kararsız kalır.
- CPU gözlemi eksikken uygulama alarmı korunur. CPU destekli kapıyı tek genel arıza detektörü gibi kullanmak uygun değil.

Eksik gözlem, kaynak eşitliği, kısmi telemetri, kaynağın aşağı akıştaki ML alarmından farklı olabilmesi ve etiketin arayüze girememesi dahil sekiz anlamlı test geçti. Çevrimdışı tekrar üretim sonuçları ve pencere çıktıları SHA256 ile mühürlendi. Henüz canlı ML API'si eklenmedi.

## Diğer kayıtlarda kontrol

Yalnız başarılı yeni Account paketi üzerinde karar vermemek için aynı kurallar eski kayıtlara da uygulandı.

| Geliştirme kaydı | CPU destekli uygulama sonucu |
| --- | --- |
| Yeni Account doğrulaması | 4/4 olay, 0/108 negatif alarm, 4 doğru kaynak adayı |
| Eski Transfer normal-kota pilotu | 2/2 olay, 12/16 pozitif pencere, 0/54 negatif alarm, 2 doğru kaynak adayı |
| Eski Account normal-kota pilotu | 0/2 olay. Uygulama kanalı bu iki olayı yakalıyor, CPU desteği kaçırıyor |
| 0,38/0,32 çekirdek zayıf müdahaleler | Uygulama ve kalibre CPU kanalları 0/4 olay. Etkisi küçük kalan kayıtlar saklı |
| Doz seçim pilotu | CPU destekli uygulama 1/2 olay. Uygulama kanalı 2/2; zayıf dozun geç alarmında eşzamanlı CPU desteği bulunmuyor |

Eski Transfer/Account pilotu daha önce incelenmiş geliştirme verisi. Eski keşif amaçlı CPU eşiği yeniden kullanılmadı. Aynı ham sayaç pencerelerinde birinci günden sabit CPU eşikleri tekrar uygulandı. Bu sonuç yeni bağımsız test sayılmaz.

Önceki ikinci günün enjeksiyonsuz kayıtları da değerlendirildi. Önceden tanımlanmış gecikme inceleme sınırına uyan altı oturumda uygulama kanalı 27/126 alarm veriyor. CPU destekli uygulama 5/123 alarm ve 3 kararsız pencere veriyor. Kabul edilen on oturumun tamamında bu sayı 29/201 alarm ve 9 kararsız. Gecikme sınırı dışındaki dört oturum ile iki HTTP karantinası görünür tutuluyor.

Bu eski koşullardaki alarmlar nedeniyle bütün ortamlar için düşük yanlış alarm iddiası yapılamaz. Geliştirme adayının farklı normal kotalara, trafik koşullarına ve günlere aktarımı hâlâ eksik. Özellikle CPU desteğinin eski Account olaylarını kaçırması, kapının tek başına kullanılmaması gerektiğini gösteriyor.

[Ana tekrar üretim özeti](validation/evidence-fusion-20261106/replay-v1/summary.json), [eski servis karşılaştırması](validation/evidence-fusion-20261106/legacy-nominal-v1/summary.json) ve [doğru kaynak örnekleri ile enjeksiyonsuz karşı örnek](validation/evidence-fusion-20261106/legacy-nominal-v1/examples.json).

## Sıradaki uygulama adımı

Bu aşama için yeni uzun toplama gerekmiyor. Çevrimdışı alarm/kanıt çıktısı tamamlandı. Sıradaki uygulama işi bu sözleşmeyi deneysel bir ML servis/API katmanına taşımak.

1. Sağlık ve model bilgisi uçları ile pencere analiz sözleşmesi kurulsun. Model, kalibrasyon ve politika kimlikleri yanıtta bulunsun.
2. Sunucu donmuş model/kuralları kullanarak karar hesaplasın. API dışarıdan gelen arıza hedefini karar girdisi olarak kabul etmesin. Eksik telemetri ve çalışma koşulu kapsamı görünür olsun.
3. Uygulama, ML, CPU ve destekli kaynak adayı ayrı alanlarda sunulsun. Canlı bağlantı kurulduğunda özelliklerin zaman yönü ve 60 saniyelik bağlamı korunsun.
4. Mevcut sabit pencere örnekleriyle API'nin çevrimdışı çıktıyla eşleşmesi doğrulansın. Arayüzde basit bir alarm listesi yeterli.
5. Sonraki bağımsız doğrulama, sabit aday ve önceden ilan edilmiş çalışma koşullarıyla ayrı gün/yeni tohumlarda yapılsın. Önce başlangıç hatalarını azaltacak hazırlama değişikliği ayrı protokol olarak ele alınsın. Nihai kör test yöntem sabitlendikten sonra toplansın.

Bu adaptör doğrulama sonuçları görüldükten sonra seçildi. Bütün buradaki karşılaştırmalar geliştirme değerlendirmesi olarak raporlanır. ML yönteminin r2 üzerinde iyileştirilmesi, kaynak/bağımlılık/telemetri kapsamı ve nihai test proje planında korunur.
