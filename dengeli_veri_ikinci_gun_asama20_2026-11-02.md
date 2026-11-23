# Aşama 20 — İkinci gün kabulü ve iki günlük veri kararı

2 Kasım 2026. İkinci gün **24/24 başarılı tamamlandı**. Kullanıcının istediği
18. oturum sonrası temiz duraklamanın ardından aynı paket 19–24 ile sürmüş;
otomatik Parquet ve özellik hazırlaması tamamlanmış. Arşiv/plan/durum mühürleri,
hazırlanmış dosyalar ve özellik nedenselliği yeniden doğrulandı.

## Kabul edilen veri

| Kontrol | 1 Kasım | 2 Kasım | Toplam |
|---|---:|---:|---:|
| Oturum | 24 | 24 | 48 |
| Eğitim adayı / doğrulama | 12 / 12 | 12 / 12 | 24 / 24 |
| Rol başına süreç grubu | 6 | 6 | 12 |
| Ölçüm isteği | 35.775 | 35.475 | 71.250 |
| Isınmayla toplam istek | 45.225 | 44.925 | 90.150 |
| Normalize metrik | 587.060 | 590.543 | 1.177.603 |
| Normalize span | 581.175 | 578.802 | 1.159.977 |
| Servis-pencere | 3.600 | 3.600 | 7.200 |
| Skorlamaya uygun vektör | 3.531 | 3.586 | 7.117 |
| Fit'e uygun eğitim vektörü | 1.706 | 1.726 | 3.432 |

Kabul edilen 90.150 isteğin tamamı HTTP 200; gönderici kaybı yok. Her gün iki
rolde de dört trafik × üç işlem karışımı tam birer kez bulunuyor. 48 istek
planı farklı; aynı süreç grubu eğitim/doğrulama arasında paylaşılmıyor.
Toplam 24 iki üyeli süreç grubu var; 48 oturum 48 bağımsız süreç tekrarı değildir.
Gerçek İstanbul tarihleri 1 ve 2 Kasım. İkinci günün 24 hücresinin tamamında
fresh/continuing ataması ilk güne göre ters; bütün 12 çalışma görüntüsü,
Python/paket ortamı ve ikinci gün/tamamlama kaynakları eşleşiyor.

## Eksik özellikler

İkinci gün **14 eksik vektör**: Risk 7, Transfer 7. Hepsi 1 istek/sn,
okuma ağırlıklı eğitim koşulunda. 12 vektörde geçmiş altı aralığın yalnız
beşinde giriş gecikmesi gözlenmiş; ikisinde güncel aralıkta giriş spanı yok.
Metrik/süreç bozulması yok; doğrulamadaki 1.800 vektörün tamamı kullanılabilir.

İki günlük toplam 83 eksik vektör var: Risk 38, Transfer 45. Skorlama kapsamı
**%98,8472**. Eksikler sıfırla doldurulmadı veya özellik politikası değiştirilmedi.
Gelecekten gözlem ihlali yok; her özellik grafı yalnız kendi 12 eğitim
oturumundan üretilmiş. Bu kapsam, ilk yeni eğitim denemesi için aday veriyi
hazır kılar; model başarısı veya nihai veri yeterliliği ölçümü değildir.

## Seçki ve kaynak uyumu

İlk günün kullanılacak çıktısı:
`BankBackend-API/datasets/collections/20261101T090704Z-collection-balanced-healthy-df8802e2-completed-r1`.

İkinci günün kampanyası:
`BankBackend-API/experiments/studies/20261102T064638Z-collection-balanced-healthy-c85c882e`.
İkinci günün hazır çıktısı:
`BankBackend-API/datasets/collections/20261102T064638Z-collection-balanced-healthy-c85c882e`.

48 sayısı bu iki doğrulanmış seçkinin toplamıdır; bu inceleme yeni bir birleşik
48 oturumluk veri klasörü üretmedi. Birinci günün eski 16 kaydı ile yeni
8 kaydı arasındaki açık kaynak uyum köprüsü yeni eğitim girdisinde korunmalı.
Genel farklı-kohort kabul kuralı gevşetilmez. Yeni revizyon, bu iki seçkinin
plan/durum/çıktı hashlerini ve kabul edilen 48 kimliği açıkça kaydetmeli;
birleşik özellik/graf çıktısı üretilecekse yeni klasörde hazırlanmalıdır.

Eski orijinal kampanya `failed` kalıyor; onun eski 17. kaydı hâlâ dışarıda.
Önceki 150 kanıt dosyası, V1'in 13 dosyası ve V2 eğitim/değerlendirmesinin
14 korunan dosyası aynı. İki günün kaynak/özellik kodu değiştirilmedi.
Güncel deney kilitleri yok; bu incelemede servis başlatılmadı veya durdurulmadı.

## Kullanım kararı ve sıradaki iş

Şu anda üçüncü bir aynı sağlıklı paket önerilmiyor. Öncelik yeni eğitim
protokolü ve girdi seçkisini kaydetmek, ardından ayrı çıktı klasöründe
eğitim/kalibrasyon yapmak. Mevcut yöntemleri ilk karşılaştırmada korumak,
veri artışının etkisini yöntem değişikliğiyle karıştırmamayı sağlar.

1. İki günlük 24 eğitim / 24 doğrulama rolünü ve süreç ayrımını yeni revizyona
   bağla; ölçek, sabit sütun seçimi ve graf yalnız eğitimden öğrenilsin.
2. Ana iki günlük eğitimden ayrı bir günler arası geliştirme denemesi tanımla:
   gün 1 eğitimle öğrenme, gün 1 doğrulamayla kalibrasyon ve gün 2 doğrulamada
   değerlendirme. Bu denemenin öğrenme/kalibrasyonuna gün 2 girdisi katılmasın.
3. Sağlıklı kalibrasyonda görülen sıfır alarmı bağımsız başarı sayma. Eski
   maksimum-doğrulama eşiğinin daha çok veriyle nasıl davranacağı ve sağlıklı
   sabit hata sütununun IF'de çıkarılması yeni protokolde açıkça yazılsın.
4. Yeni eğitimden sonra hedefli geliştirme kontrol/arıza paketi tasarla.
   Önce küçük teknik pilot, sonra tekrarları tanımlanmış eşlenmiş ölçümler;
   önceki görüşmedeki 4 koşul × 3 tekrar × 2 ölçüm yalnız aday tasarımdır.
5. Model seçimi ve dondurma sonrasında yeni nihai kör test topla. RCA,
   kaynak/bağımlılık ve telemetri deneyleri sonraki kapsamda kalır.

Yeni model eğitilmedi veya geliştirme tahmini üretilmedi. Algoritma kaynağı
değişmediğinden test takımları tekrar çalıştırılmadı; gerçek arşiv ve hazırlanmış
çıktı doğrulayıcıları ile iki günlük seçim/istek/kapsam denetimleri çalıştırıldı.

## Kanıtlar

`validation/balanced-day2-review-20261102/`: `analysis.json`,
`missing-observations.json`, `preservation.json`, `completion.json` ve `evidence.zip`.
264 dosyalı arşiv SHA256:
`6495e5262f44455423163c6f60b6eabbb972b235df6cefdfc8d0e7b1fdda3640`.
