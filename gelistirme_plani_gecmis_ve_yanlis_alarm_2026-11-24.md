# Geçmiş pencereler, kaynak gerekçesi ve yanlış alarm tekrarı

**Başlangıç · 24 Kasım 2026**

| İş | Uygulama | Kabul ölçütü |
| --- | --- | --- |
| Geçmiş pencere | Canlı izleyici son 30 pencerenin sonucunu ve analiz girdisini sınırlı bir önbellekte tutar. Her satır, izleyici kimliği, akış dönemi ve pencere bitiş zamanıyla açılır. Seçili geçmiş pencere kullanıcı canlıya dönene kadar ekranda kalır. | Önceki bir pencerenin servis ve çağrı zinciri kanıtı görünür. İndirilen dosya tam o pencereye aittir ve elle analizde kabul edilir. Canlıya dönünce en yeni pencere görüntülenir. |
| Kaynak gerekçesi | Kaynak kartı mevcut HTTP kararından kısa bir gerekçe gösterir. Doğrulanmış aday için destek sayısı, belirsizlik için eksik bağlantı, çelişen iz veya yetersiz destek gibi bir cümle kullanılır. Ayrıntılı sayımlar çağrı zinciri kartında kalır. | Risk 503 ve eksik çağrı izi demolarında metin kararla uyumludur. Mevcut kaynak seçimi ve alarm sonuçları korunur. |
| Sağlıklı trafik tekrarı | Bir dengeli ve bir yazma ağırlıklı oturumda önceki 19–21 Kasım profilleri yeniden kullanılır. İki yöntemin sonuçları, müdahale içermeyen kabul edilmiş 10 saniyelik pencereler üzerinden ayrı hesaplanır. | Her profil için sağlıklı pencere sayısı, karar kapsamı, alarm penceresi, kesintisiz alarm bölümü ve saat başına bölüm raporlanır. Önceki 43/324 ve 0/84 bulguları kendi deney kapsamlarıyla birlikte gösterilir. |

## Ölçüm protokolü

- 19 Kasım’da kabul edilmiş dengeli ve yazma ağırlıklı yapılandırmaları aynı tohumlarla kullan. Dengeli profil 8 istek/sn ve %60 transfer, %25 bakiye, %15 geçmiş içerir. Yazma ağırlıklı profil 10 istek/sn ve %80 transfer, %10 bakiye, %10 geçmiş içerir. Her oturum 102 saniye ısınma ve 210 saniye ölçüm içerir. Profil sırası dengeli, ardından yazma ağırlıklı. [Dengeli yapılandırma](tmp/r2-healthy-dev-balanced-replacement-20261119.json) · [Yazma ağırlıklı yapılandırma](tmp/r2-healthy-dev-write-heavy-repeat-20261119.json)
- `FrozenInference` içindeki mevcut yönlü r2 modeli ve uygulama politikasını kullan. Model ve politika kimliklerini önceki sağlıklı tekrarla eşleştir. Toplama sırasında olağan canlı izleyiciyi durdur. Başlangıç ve bitişte servis nesilleri ve sentetik test veritabanı durumunu denetle.
- Teknik kabul için mühür ve arşiv doğrulaması, temizlik ve mutabakat, planlanan isteklerin tamamında HTTP 200 ve sıfır gönderici kaybı ara. Başarısız koşuyu kaydıyla birlikte raporla. Teknik kabulden geçen koşuların ısınma sonrası 21 penceresini olay zamanına göre arşivden tekrar oynat.
- Alarm bölümü, aynı oturumda ardışık alarm pencerelerinden oluşur. Durum temiz veya kararsız olduğunda bölüm sona erer. Pencere paydasında bütün ölçüm pencerelerini kullan ve kararsızları ayrıca say. Saatlik alarm oranını oturumların toplam ölçüm süresinden hesapla.
- Bu çalışma iki profilde birer yeni oturum sağlar. 19 Kasım bağımsız çalışması birden fazla oturum ve farklı deney evreleri içeriyordu. Sonuçlar profil ve ölçüm sınırları belirtilerek yorumlanır.

## Sağlıklı trafik tekrarının sonucu

İki oturum teknik kabulden geçti. Isınma dahil 5.412 planlı isteğin tamamı HTTP 200 döndü. Gönderici kaybı görülmedi. Temizlik ve mutabakat tamamlandı, beş uygulama servisinin süreç nesli iki koşuda eşleşti. Model ve uygulama politikası kimlikleri önceki sağlıklı tekrarla eşleşti. Her iki yöntem 42 ölçüm penceresinin tamamında karar verdi. [Mühürlü pencere tekrarı](validation/healthy-alarm-repeat-20261124/replay.json) · [Sonuç özeti](validation/healthy-alarm-repeat-20261124/summary.json)

| Profil | Yönlü r2 alarmı | Uygulama alarmı | r2 bölüm/saat | Uygulama bölüm/saat |
| --- | ---: | ---: | ---: | ---: |
| Dengeli | 0/21 | 0/21 | 0 | 0 |
| Yazma ağırlıklı | 0/21 | 2/21 | 0 | 34,29 |
| Toplam | 0/42 | 2/42 | 0 | 17,14 |

Uygulama kuralındaki iki alarm, yazma ağırlıklı oturumun ayrı 5 ve 8 numaralı pencerelerinde `bank-customer` servisinden geldi. p95 gecikmesi bu pencerelerde **40,87 ms** ve **50,57 ms** ile **31,90 ms** eşiğini aştı. İki pencerenin de hata oranı sıfırdı. Bu yüzden sonuç, sağlıklı olarak planlanan trafikte bir gecikme eşiğinin aşıldığını da kaydediyor. Saatlik oranlar iki alarm bölümünün kısa ölçüm süresine bölünmesiyle elde edildi. Her profil 3,5 dakika, toplam ölçüm 7 dakika sürdü.

Önceki sağlıklı geliştirme tekrarlarında iki yöntem de 0/84 alarm verdi. Bağımsız HTTP 503 deneyinin sağlıklı kısmında yönlü r2 43/324, uygulama kuralı 3/324 alarm verdi. Yeni r2 sonucu, bu iki kısa sağlıklı profilde 43/324 düzeyindeki alarm yükünün tekrar görülmediğini gösteriyor. Üretim alarm oranını ve hangi koşulun önceki alarmları oluşturduğunu tahmin etmek için daha geniş ölçüm gerekir. [Önceki sağlıklı tekrar](tmp/r2-healthy-development-replay-20261121.json) · [19 Kasım bağımsız karşılaştırması](calisma_plani_2026-11-18.md#donmuş-dedektörlerin-bağımsız-karşılaştırması)

## Panel doğrulaması

Chrome’da önceki bir canlı pencere **Son analizler** listesinden açıldı. Bir sonraki pencere üretilirken seçili ayrıntı ekranda kaldı. İndirilen geçmiş JSON aynı pencerenin analiz girdisiyle eşleşti ve dosya seçiciden tekrar analiz edildi. Canlı görünüm açıldığında yeni pencereye dönüldü. Risk 503 demosunda kaynak kartı 77 uyumlu hata izini, eksik çağrı izi demosunda eksik servis bağlantısı veya yanıt kaydını gösterdi. 27 ML API, 41 canlı izleme ve 48 analiz betiği testi geçti. [Tarayıcı doğrulaması](tmp/panel-history-proof-20261124.json)
