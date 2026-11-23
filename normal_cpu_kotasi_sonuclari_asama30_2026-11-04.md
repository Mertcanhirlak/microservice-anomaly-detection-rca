# Aşama 30 · Normal CPU kotası pilot sonuçları

4 Kasım 2026

## Teknik kabul

`20261104T120209Z-cpu-continuation-525d1680` paketi 8/8 oturum ve dört tam çiftle tamamlandı. İlk Account çifti önceki paketten aynen devralındı. İlk paketin yarım kalan Transfer oturumu dışarıda kaldı ve yeni 3. oturum ayrı kayıt olarak kabul edildi.

14.040 ölçüm isteği ve ısınma dahil 19.488 isteğin tamamı HTTP 200 döndü. Beş servisten 4.200 sayaç noktası hatasız okundu ve 840/840 servis penceresi kullanılabildi. Ham kayıt mühürleri, Parquet hazırlama, donmuş r2 değerlendirmesi ve arşivden yeniden hesaplanan sayaç özeti eşleşti. Deney kilitleri bırakıldı.

Yeni 0,200 çekirdek Transfer kotasıyla iki sağlıklı kontrolün ölçüm p95'i 139,5 ve 166,7 ms oldu. Account kontrollerinde 223,2 ve 118,1 ms ölçüldü. Dört değer de önceden seçilmiş teknik kabul sınırlarının içinde kaldı.

## Tespit ve kaynak baskısı

| Yöntem | Yakalanan olay | Alarmlı tam müdahale penceresi | Negatif pencerede yanlış alarm | Negatif kararsız |
| --- | ---: | ---: | ---: | ---: |
| Sabit r2 | 4/4 | 22/32 | 39/108 | 0 |
| p95 veya hata | 4/4 | 15/32 | 12/108 | 0 |
| İki ardışık pencerede sıfır üstü kısıtlanma | 4/4 | 32/32 | 84/100 | 8 |
| Sağlıklı kotadan öğrenilen sayaç eşiği | 2/4 | 16/32 | 7/100 | 8 |

Negatif alarm paydası karar verilen pencerelerdir. Geçiş ve toparlanma pencereleri ikili ölçüm dışında tutuldu. Sayaç kuralı iki ardışık pencerenin daha düşük kısıtlanma süresi hızını puan olarak kullanır. Eşik her servis için iki sabit trafik kontrolünde gözlenen en yüksek puandır. Bu iki kontrolün aynı pakette olduğu için toplam sonuçlar betimleyicidir.

Değişken trafik çiftleri eşik seçiminden ayrı tutuldu. Bu iki çiftte p95/hata 2/2 olayı ve 5/16 arıza penceresini yakaladı, 54 negatif pencerede beş yanlış alarm verdi. Kalibre sayaç kuralı Transfer'i yakaladı, Account'u kaçırdı. 50 karar verilen negatif pencerede beş yanlış alarm üretti ve dört negatif pencere kararsız kaldı.

Hedef serviste eşlenmiş tam müdahale pencerelerinin medyan kısıtlanma süresi saniye başına Account'ta 37,1 → 78,2 ms ve 16,1 → 74,1 ms değişti. Transfer'de 2,6 → 1.214,8 ms ve 3,1 → 543,8 ms oldu. Sayaç, çoklu iş parçacıklarında biriken kısıtlanma süresini raporlar. Bu yüzden süre/saniye oranı 1'i aşabilir ve CPU kullanım yüzdesi gibi okunmaz.

Account'un sabit sağlıklı kontrolündeki ardışık yüksek değerler eşiği 1.303,7 ms/s'ye çıkardı. Transfer için eşik 64,2 ms/s kaldı. Normal kota altında gözlenen bu dağılım farkı, sıfır üstü kuralın genel alarm üretmesi için yetersiz olduğunu ve iki sağlıklı oturumdan çıkarılan eşiğin Account için hassas olmadığını gösterdi. Kalibre kural ilk tam alarmda yakaladığı iki Transfer olayında doğru servisi işaretledi. [Ayrıntılı sonuç ve kalibrasyon seçkisi](validation/nominal-cpu-pilot-20261104/results.json) · [Yeniden üretim betiği](validation/nominal-cpu-pilot-20261104/review_nominal.py).

## Sıradaki işlem

p95/hata, uygulama belirtisi için mevcut aday olarak kalır. Kısıtlanma sayacı RCA sırasında kaynak baskısı kanıtı olarak gösterilir. Tek başına genel arıza alarmına dönüşmesi için sağlıklı kota altında daha geniş kalibrasyon gerekir. Değişken Account müdahalesi yalnız bir p95/hata penceresinde alarm verdiği için uygulama kuralına doğrudan iki pencere şartı koymak bu vakayı kaybettirir.

Bir sonraki paket, **sağlıklı kota altında farklı servis başlangıçları ve değişken trafik** üzerinde yoğunlaşacak. Account ağırlıklı ve Transfer karşılaştırmalı olacak. Kayıtlar oturum ve gün bazında kalibrasyon ile ayrı geliştirme doğrulamasına bölünecek. Yanlış alarmların ölçüm başlangıcında mı, yük değişiminde mi oluştuğu incelenecek. Yeterli sağlıklı örnek oluştuğunda aday eşikleri sabitlenip yeni eşlenmiş arıza oturumlarında tespit, karar kapsamı ve kaynak sırası birlikte ölçülecek.
