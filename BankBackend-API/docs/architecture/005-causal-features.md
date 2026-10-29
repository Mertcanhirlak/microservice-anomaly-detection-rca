# Karar 005 — Geçmişi kullanan özellikler ve bağımsız kontrol oturumları

28 Ekim 2026. Karar 004'ün ortak Parquet çıktısı özelliklere dönüştürülür. Model eğitimi, eşik seçimi ve nihai araştırma başarısı bu adımın sonucu değildir. Beş servis ve araştırma kapsamı korunur.

## Önceden belirlenen politika

`ml_data/feature_policy.json` politika kaydıdır: 10 saniyelik tamamlanmış pencereler, mevcut pencereden önceki 60 saniye geçmiş, Bank metriklerinde en çok 12 saniye örnek aralığı, p95 için en az 5 gözlem. Bu kurallar test sonuçlarına göre seçilmez. Eğitim adayı sayısı kontrolündeki servis başına 30 pencere yalnız ilk teknik model denemesinin mühendislik alt sınırıdır; bağımsız örnek/power analizi veya akademik veri yeterliliği değildir.

Karar zamanı T için yalnız `time <= T` metrik noktaları ve `start+duration <= T` kapanmış spanlar kullanılacak. Gelecekte kapanacak span erken pencereye girmez. Metrik dışa aktarım gecikmesi ve spanların gerçek varış zamanı kaynakta tutulmadığından, bu **olay zamanına göre nedensel çevrimdışı özellik** sözleşmesidir; gerçek zamanlı teslim gecikmesi ölçülmüş sayılmaz. Boş gözlem null; gelecekteki değerden geriye doldurma yoktur.

Sayaç ve histogram farkları yalnız aynı instance/scope/sürüm/attribute/başlangıç/birim serisinde, artan zamanda ve izin verilen aralıkta alınır. Sıfırlanma, negatif fark, değişen kovalar veya uzun boşluk aradan atlanarak birleştirilmez. İlk kümülatif örnek doğrudan pencere sayımı olmaz. Histogram yüzdelikleri birleştirilmiş pencere kovalarından tahmin edilir; seri yüzdeliklerinin ortalaması alınmaz. Sonsuz üst kova ve az gözlemde p95 bilinmiyor kalır.

Bank için CPU/bellek, gözlenen istek hızı, kapanmış server span gecikmesi/hatası ve önceki 60 saniye özeti adaydır. Ham kimlikler, enjeksiyon zamanı/kaynağı, dosya yolu ve planlanan trafik modeli girdisi olmaz. RCAEval türetilmiş metrikleri kendi kaynak birimlerinde ayrı `native.*` adlarıyla tutulur; bilinmeyen span kind/protokol/sampling durumundan HTTP RPS/hata oranı uydurulmaz. Sistemler tek modelde doğrudan birleştirilmez.

## Bölmeler ve graf

Önceki üç Bank sağlıklı oturumu eğitim adayı olarak korunur. Yeni ve farklı tohumlu dört oturum: 4 istek/sn, 20 saniye ısınma + 120 saniye ölçüm; biri sağlıklı doğrulama, biri sağlıklı test, biri Hesap 700 ms gecikmeli test ve biri Transfer hatalı test. Arızalar 40–70. saniyelerde; protokol çalıştırılmadan önce kaydedilir. Bunlar tam tekrar matrisi değildir. Test oturumlarının değerleriyle özellik/eşik/yöntem ayarı yapılmaz; mevcut adımda yalnız toplama, şema ve nedensellik kontrolleri yapılır.

Eğitim grafı yalnız eğitim rolünün sağlıklı bölümünden ve iki ucu da bu bölümde kapanmış parent referanslarından kurulur. Test/doğrulama oturumları bu grafa katkı yapmaz. Önceki `topology.json` içindeki tam kayıt grafı kullanılmaz. RCAEval eğitim rolünde yalnız yayıncının enjeksiyon öncesi bölümünden yararlanılabilir; kaynak etiketinin sağlıklı kısıt seçmede kullanılması özellik sütununa alınması değildir.

Her özellik için son kullanılan kaynak zamanı, gözlem sayısı ve eksiklik nedeni saklanır. Etiketler ayrı değerlendirme dosyasına gider. Pencere/oturum kimlikleri birleştirme anahtarıdır; model yalnız açık aday isim listesinden sayısal sütun alacaktır. Oturumlar bölmeler arasında ayrıdır; geçmiş bağlamı başka oturumdan taşınmaz. Çakışan oturumları veya aynı içeriği farklı rollere ayırmak reddedilir.
