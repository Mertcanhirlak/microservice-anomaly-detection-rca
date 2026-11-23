# Aşama 33 · İkinci gün doğrulaması ve aday kararı

5 Kasım 2026

## Tamamlanma ve veri kapsamı

`20261105T140638Z-healthy-quota-continuation-9a2a6a38` paketindeki 12 planlı deneme tamamlandı. 10 oturum teknik olarak kabul edildi, 3 ve 11. Account oturumları 15 toplam HTTP 504 nedeniyle karantinada kaldı. İki kayıt aynı sabit 8 istek/sn, 72 saniye ısınma koşulunda oluştu.

Bütün planlı denemelerde 27.072 isteğin 27.057'si HTTP 200 ve 15'i HTTP 504 döndü. Hazırlanan seçkide 10 kabul edilmiş oturum, 22.740 HTTP 200, 5.250 sayaç noktası ve 1.050 kullanılabilir servis penceresi bulunuyor. Donmuş r2 için 1.050 tahmin kaydedildi. Arşiv, hazırlama ve değerlendirme mühürleri doğrulandı. Birinci günün kalibrasyon mührü ve kaynak bağları eşleşti. Sabitlenmiş eşikler kullanıldı.

Teknik kabul almış oturumların 6'sı önceden belirlenen istemci p95 inceleme sınırının içinde kaldı. Account'un 5, 6, 9 ve 12. oturumları HTTP hatası üretmedi, ancak p95 sınırını aştı. Bu kayıtlar yanıtları başarılı yavaş kontroller olarak ayrıca raporlandı.

## Sabit eşiklerle sonuç

Aşağıdaki tablo, gecikme inceleme sınırının içinde kalan altı oturumun 126 sistem penceresidir.

| Karar | Alarmlı pencere / karar verilen negatif | Kararsız pencere |
| --- | ---: | ---: |
| Sabit r2 | 62/126 (%49,2) | 0 |
| p95 veya hata | 27/126 (%21,4) | 0 |
| Birinci gün kalibre edilen CPU sayacı | 6/117 (%5,13) | 9 |

Sayaç alarmının beşi ilk dakika içinde, biri daha sonraki pencerelerde oluştu. İlk dakika sonrası sayaç oranı 1/86, kararsız pencere sayısı 4. Bu alt gruplar, zaman bağlamının rolünü gösterir.

Teknik olarak kabul edilmiş 10 oturumun tamamında r2 117/210, p95/hata 65/210 ve sayaç 30/193 alarmlı pencere verdi. Sayaçta 17 pencere kararsız kaldı. Bu toplamlar, gecikmesi yüksek dört kontrolü de içerdiği için tamamı doğrudan yanlış alarm diye yorumlanmaz.

Birinci gün kalibrasyon dışında kalan Account sabit trafik ve kısa ısınma hücresinin iki ikinci gün denemesi de 504 üretti. Bu hücre için sağlıklı doğrulama kapsamı oluşmadı. Karantina kayıtları, başarısız deneme sayısıyla birlikte değerlendirmede gösterildi. [Toplu doğrulama sonuçları](validation/healthy-quota-20261104/day2-assessment.json) · [Oturum sonuçları](validation/healthy-quota-20261104/20261105T140638Z-healthy-quota-continuation-9a2a6a38-results.json).

## Karar ve sıradaki işlem

Kalibre sayaç sağlıklı inceleme sınırının içindeki kayıtlarda diğer iki kurala göre daha az alarm verdi. %5 mühendislik hedefini aşan 6/117 oranı, eksik hücre ve kararsız pencereler kaydedildi. Bu kampanya yalnız normal kota kontrollerini içerdiğinden arıza yakalama ve kök neden doğruluğu için yeni bağımsız ölçüm gerekir.

Account'un 0,380 çekirdek kotası bu iş yükünde her başlangıç için sağlıklı çalışma sağlamadı. Yeni arıza deneyleri için önce kapasite ve ısınma ön kontrolü hazırlanacak. Amaç, arızasız durumda HTTP bütünlüğü ve gecikme sınırını birden fazla bağımsız başlangıçta sağlayan normal kota ve ısınmayı seçmek. Sonraki karşılaştırmada bu normal durumdan kontrollü bozulmaya geçilecek.

Ön kontrol sonrasında uygulama belirtisi için p95/hata referansı, kaynak baskısı için sayaç kanıtı birlikte değerlendirilecek. Deneydeki ölçüm başlangıcına göre seçilen zaman bağlamının canlı uygulamada gözlenebilir servis yaşıyla nasıl temsil edileceği de tanımlanacak. Nihai yöntem ve eşikler bundan sonraki bağımsız testten önce kaydedilecek.
