# Karar 003 — Kalıcı telemetri ve tekrarlanabilir pilot oturumları

27 Ekim 2026. Bu adım veri toplama motorudur; model eğitimi veya tam deney matrisi değildir.

## Kalıcı veri yolu

Beş uygulamanın OTLP verisi Collector'da iki hedefe gider: Jaeger/Prometheus ile canlı inceleme ve host'a bağlı dosya arşivi ile kalıcı ham kayıt. Arşivde servis adına göre newline-delimited OTLP JSON tutulur; deney/arıza etiketi resource veya span/metrik attribute olarak eklenmez. File exporter sürümü Collector 0.164.0'a sabittir.

Sürekli arşiv bir spool'dur: servis/sinyal başına 32 MB dosya, 4 yedek rotasyon. Tamamlanan oturum kendi zaman aralığındaki kayıtları `experiments/runs/` altına kopyalar; bu kopyalar otomatik silinmez. Jaeger bellekte kalabilir; oturum kaydı ona veya Prometheus'un 24 saatlik saklamasına bağlı değildir. File exporter OS tamponlarını fsync etmediğinden ani güç kaybına karşı sıfır veri kaybı garantisi verilmez. Süreç/konteyner yeniden başlatmasında dosyanın korunması ayrıca doğrulanır.

## Tekrarlanabilir trafik

Tüm eylemler, yön/tutar seçimi ve göreli gönderim zamanları sabit tohumla önceden oluşturulur. Plan hash'i, gerçek saat/hesap ID'si/trace ID'sinden bağımsızdır. Her mantıksal transferin farklı ve oturuma ait işlem anahtarı vardır. Otomatik HTTP tekrar yoktur. İş yükü transfer, bakiye ve geçmiş okumalarından oluşur; ATM tekrarlarının belirsizliğini veri hattına taşımamak için ilk trafik karışımında ATM yoktur.

Gönderici açık döngülüdür: cevap bekleyerek sonraki isteği geciktirmez. Eşzamanlılık ve gecikme sınırını aşan istekler uygulama hatası sayılmadan `generator_drop` olarak kaydedilir; gizli kuyruk ve sonradan hızlandırma yapılmaz. Gerçek gönderim gecikmesi ve tamamlanamayan istekler raporlanır. Düşük/orta/yüksek isimleri kapasite pilotu olmadan kesin performans düzeyi sayılmaz.

İlk örnekler aynı plan/tohumla sağlıklı ve Hesap gecikmeli oturumdur. Değişken trafik planı da tanımlanabilir. Pilotlar ML eğitim/değerlendirmesi için yeterli veri sayılmaz; uzun sağlıklı kayıt ve bağımsız tekrarlar sonraki adımdır.

## Etiket ve zaman sözleşmesi

Manifest ayrı dosyada planlanan ve gerçekleşen UTC zamanlarını, monotonic saat ankrajını, kod/ayar/görüntü kimliklerini, trafik planını ve arıza koşulunu tutar. Bütün normalize zamanlar Unix nanosaniyedir. SDK örnekleme %100, metrik export ve scrape 5 saniyedir.

Arıza kontrolü HTTP dışında dosyayla yapılır. Beş serviste seçili iş uçlarına gecikme veya hata uygulanabilir. Başlama/bitiş ve kısa süreli kalp atışı geçerliliği vardır; kontrol sahibi kapanırsa etki kendi kendine sona erer. Uygulama ilk/son uygulama zamanını ve isabet sayısını ayrı receipt dosyasına yazar; bu dosya telemetriye gönderilmez. Etiketler planlanan aralıktan uydurulmaz; uygulanmış etkiye ilişkin receipt kanıtı da saklanır.

Bir oturumun lock dosyası varken başlatma, geçiş, kabul testleri ve elle arıza ayarı reddedilir. Başka araçlar/user trafiği bütünüyle engellenmiş sayılmaz; deney sırasında aynı sisteme ek iş yükü gönderilmemelidir.

## Oturum çıktıları ve kalite

- Manifest, yapılandırma ve deterministik istek planı.
- Gerçek istek kayıtları: zamanlar, plan sırası, HTTP sonucu, trace kimliği, gönderici kaybı. JWT/parola kaydedilmez.
- Oturuma ait ham OTLP JSON; normalize span/metrik noktaları. ID, ham URL ve arıza etiketleri gelecekte ML özelliği olarak kullanılmayacak.
- Prometheus'tan gerçek scrape örnekleri: instant query içindeki range selector. `query_range` değerlendirme ızgarasının önceki değeri yeniden kullanması gerçek gözlem sanılmayacak.
- Etiket/receipt, veritabanı mutabakatı, cleanup ve dosya SHA256 listesi.
- Kalite raporu: servis kapsamı, beklenen trace kökleri, başarılı transferlerde beş servis, yinelenen/çelişen kayıtlar, saat sapması, gönderici kaybı ve eksik metrikler. Eksik veri sıfır/sağlıklı doldurulmaz.

Oturum kendi geçici hesaplarını kullanır. Ölçüm sonrasında arıza kapatılır, isteklerin/olay tesliminin durulması beklenir, sonuçlar uzlaştırılır ve yalnız oturumun hesap/hareket/olay/makbuzları temizlenir. Hata/iptal olmuş oturumlar tamamlanmış veya eğitim için uygun diye işaretlenmez. Zorla kapanmada kalan lock/fixture'lar açık kurtarma komutuyla ele alınır.

## Sonraki genişletmeler

Kaynak baskısı ve gerçek bağımlılık kesintileri, gerçek telemetri toplama kaybı ile çevrimdışı maskeleme, kapsamlı kapasite ölçümü ve bağımsız tekrar/bölme manifesti bu temelin üzerine eklenecek. İlk iki pilotla araştırma kapsamının tamamlandığı veya model başarısı ölçüldüğü söylenmeyecek.

## Dayanaklar

- [Collector File Exporter v0.164.0](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.164.0/exporter/fileexporter/README.md), okunan README blob'u `8e8d0a23b8d0f5b8113c609cf797b0940327f24b`.
- [Collector iç telemetrisi](https://opentelemetry.io/docs/collector/internal-telemetry/).
- [Prometheus HTTP API / range selector](https://prometheus.io/docs/prometheus/latest/querying/api/).
