# Aşama 23 · r2 takip paketi sonuçları

3 Kasım 2026'da `20261103T110118Z-matched-r2-followup-1b4ed904` altı oturumu tamamladı. Ayrı arşiv ön koşusu ve altı oturum teknik denetimden geçti. Altı oturumda 7.200 ölçüm isteği, ısınmayla birlikte 12.636 istek kaydedildi. Toplam 475 planlı HTTP 503 ve 12.161 HTTP 200 var. Gönderici kaybı, arşiv JSON hatası ve iz kimliği çakışması sıfır. Hazırlama ve puanlama mühürleri doğrulandı. Önceki pilotun 48 kanıt dosyası ve iki günlük eğitimin 36 çıktı özeti eşleşti.

| Çift | 30 saniyelik arıza aralığındaki gözlem |
| --- | --- |
| Account gecikmesi | 250 ms arıza 300 kez uygulandı. İstemci medyanı 69,4 ms'den 332,0 ms'ye çıktı. |
| Transfer HTTP 503, tekrar 1 | 300 isteğin 240'ı beklenen 503 yanıtını aldı. Eşlenmiş kontrolde hata sıfır. |
| Transfer HTTP 503, tekrar 2 | 300 isteğin 235'i beklenen 503 yanıtını aldı. Eşlenmiş kontrolde hata sıfır. |

## Model sonuçları

Sabit r2 ana paketi 1.440 servis-yöntem tahmini üretti. 1.376 tahmin karar içerdi. Her yöntemde 9 arıza, 45 sağlıklı ve 18 ayrı toparlanma penceresi var. Sağlıklı pencereler üç kontrolü ve arıza oturumlarının arıza öncesini içerir. Temiz olay, arıza öncesindeki tüm pencerelerde normal karar ve arıza sırasında en az bir alarm gerektirir.

| Yöntem | Arıza penceresinde alarm | Sağlıklı pencerede yanlış alarm | Temiz olay |
| --- | ---: | ---: | ---: |
| İstatistiksel referans | 9/9 | 2/45 | 3/3 |
| Yönlü istatistiksel | 9/9 | 2/45 | 3/3 |
| Isolation Forest | 3/9 | 28/45 | 0/3 |
| IF + koruyucu kurallar | 9/9 | 28/45 | 0/3 |

İki istatistiksel yöntem servis düzeyindeki 360 kararın tamamında aynı sonucu verdi. Her iki Transfer arızasında Transfer ve Gateway, Account gecikmesinde Account, Transfer ve Gateway alarm verdi. İlk alarm üç olayda da arıza başladıktan 10 saniye sonra, ilk ölçüm penceresinin sonunda geldi. Bu süre çevrimdışı pencere zamanına göre hesaplandı.

Transfer 503 oturumlarında IF dört arıza penceresinde kararsız kaldı ve diğer iki arıza penceresinde alarm vermedi. Risk servisinde eksik anlık veya geçmiş iz özellikleri iki oturumda sekizer servis kararını etkiledi. Koruyucu kurallar arıza duyarlılığını artırdı. Sağlıklı yanlış alarmlar IF bileşeninden geldi.

## Yanlış alarm incelemesi

- **İstatistiksel yöntemler.** İki yanlış alarm da 10 istek/sn yazma ağırlıklı sağlıklı kontrolün **40–50. saniyesinde**, yalnız Transfer servisindeydi. Eşiği geçen tek özellik anlık CPU kullanımıydı. İki skor 5,75 ve 5,33, eşik 5,21. CPU yaklaşık 0,115 ve 0,108 çekirdek, hata oranı sıfırdı. Arızalı Transfer pencerelerinde hata oranı, Account arızasında gecikme eşiği aştı.
- **Isolation Forest.** 28 yanlış alarmın tamamında Risk servisi alarm verdi. Bunların 17'si 30. saniye ve sonrasındaki sağlıklı kontrol pencerelerindeydi. Yanlış alarm verilen Risk pencerelerinin 15'inde geçmiş CPU, sağlıklı kalibrasyonda görülen en yüksek değeri aştı. Bu karşılaştırma bir özellik kaymasını gösterir. IF kararına tekil özellik katkısı hesaplanmadı.
- İlk pilotta aynı yazma ağırlıklı koşulun kontrolünde istatistiksel yöntemler 5/12, iki yeni kontrolde ayrı ayrı 1/12 yanlış alarm verdi. Yeni oturumlar farklı istek planları ve düşük hızlı başlangıç kullandı. Gözlenen farkın kaynağını ayırmak için kontrollü karşılaştırma gerekir.

## Sonraki deney

Mevcut iki günlük sağlıklı veriyi kullanarak Transfer CPU beklentisini servis istek hızına göre koşullayan bir istatistiksel aday tasarla. Trafik düzeylerinin sağlıklı eğitim ve doğrulama kapsamını kontrol et. Eşikleri sağlıklı doğrulamada belirle ve mevcut r2 istatistiksel referansıyla karşılaştır. Açılmış geliştirme kayıtları arıza duyarlılığını ve ilk alarm zamanını karşılaştırmak için kullanılabilir. Nihai ölçüm için yeni, ayrı kayıtlar gerekecek.

[Sayısal inceleme ve dosya özetleri](validation/r2-followup-20261103/review.json) · [Takip paketi kılavuzu](BankBackend-API/R2_FOLLOWUP.md)
