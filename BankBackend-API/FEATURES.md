# Zaman pencereleri ve güvenli model girdisi

28 Ekim 2026. Bu katman ortak telemetriden sayısal özellikler, ayrı kalite/bölme bilgileri ve yalnız eğitim verisine dayanan çağrı grafı üretir. Model/eşik öğrenmez. [Karar 005](docs/architecture/005-causal-features.md), [ortak okuyucu](DATA.md), [deney motoru](EXPERIMENTS.md).

## Kullanım

Önce bağımsız doğrulama/test oturumları gerekiyorsa çalışan ortamda:

```powershell
rtk proxy python scripts/collect_validation_study.py
```

Politika çalıştırılmadan yazılır: 4 istek/sn, 20 saniye ısınma + 120 saniye ölçüm; sağlıklı doğrulama, sağlıklı test, Hesap 700 ms gecikmeli test ve Transfer hatalı test. Arızalar 40–70. saniye. Roller farklı tohumlu ayrı oturumlara aittir; planlı trafik değerleri model özelliği değildir. Komut yeni bir çalışma oluşturur; var olan başarılı oturumları tekrar üretmek gerekmez. Kesinti sonrası önce deney kilidi/kurtarma durumunu inceleyin.

Veri toplama bittikten sonra mevcut olmayan dizinlerle:

```powershell
rtk proxy python scripts/prepare_ml_data.py --output datasets/prepared/YENI_SURUM
rtk proxy python scripts/build_features.py --prepared datasets/prepared/YENI_SURUM --output datasets/features/YENI_SURUM
rtk proxy python scripts/build_features.py --output datasets/features/YENI_SURUM --verify
```

Python 3 ve `requirements-data.txt` içindeki PyArrow yeterli. Bu bilgisayarda mevcut `../tmp/research_runtime` kullanılır; gerekirse `python` yerine çalıştırıcının tam yolunu verin. Komutlar etkin deney kilidi varken çalışmaz. Çıktı dizinleri üzerine yazılmaz. Standart 20261028 sürüm yolları güncel aşama raporunda belirtilir; yeni bir dönüştürme için farklı ad seçilmelidir.

## Nedensellik ve zaman

Politika `ml_data/feature_policy.json`: **(T−10 saniye, T]** aralığı mevcut pencere, **(T−70, T−10]** önceki 60 saniye bağlamdır. Her pencere karar zamanı T'de biter. Yalnız zamanı T'yi geçmeyen metrik noktaları ve T'ye kadar kapanmış spanlar kullanılır. Uzun bir işlem daha sonra kapandığında eski pencereye eklenmez. Zaman binlemesi tamsayı nanosaniyeyle yapılır.

Gerçek Collector varış zamanları kayıtta yoktur; bu, olay zamanıyla çevrimdışı nedensellik kontrolüdür. Çevrimiçi alarmın teslim gecikmesi veya geç gelen kayıt davranışı ölçülmüş sayılmaz. Gerçek zamanlı katmanda ayrıca gecikme/watermark politikası gerekecek.

Önceki 60 saniye başka oturumdan taşınmaz. İlk pencerelerde yeterli geçmiş yoksa `history_ready=false`; ilgili özellik null kalır. Her geçmiş özelliğin kaynak zamanı mevcut pencere başlamadan öncedir veya başlangıç sınırındadır. Eğitim/test ayırımı, ölçek veya sabit sütun seçimi pencere değerlerine göre değiştirilmez.

## Hesaplananlar

Bank başlangıç modelinin açık sayısal aday listesi:

1. `cpu_cores`: kümülatif CPU saniyesindeki geçerli farkların gözlenen zamanına oranı.
2. `memory_bytes`: pencere içindeki mevcut bellek gözlemlerinin ortalaması.
3. `request_rate`: aynı sayaç serisinde hesaplanan hızların HTTP attribute serileri üzerinden toplamı.
4. `trace_latency_p50_seconds`: pencerede kapanan ASP.NET server spanlarının medyanı.
5. `trace_error_fraction`: HTTP durumu bilinen giriş isteklerinde 4xx/5xx payı; bu arıza kaynağı etiketi değildir.
6. `history_cpu_cores`: önceki altı pencerenin CPU hız özetlerinin ortalaması.
7. `history_trace_latency_p50_seconds`: önceki altı pencerenin medyan gecikme özetlerinin ortalaması; bu, birleşik 60 saniye p50'si diye sunulmaz.

İz p95'i, kapanmış server span hızı, durum kapsamı ve histogram p95'i ek inceleme özellikleridir. P95 için en az beş gözlem gerekir; bu sayı istatistiksel kesinlik garantisi değildir. İz hızı kapanış sayımıdır; başlangıç yoğunluğu veya bilinmeyen örneklemeli dış verinin gerçek RPS'si değildir.

Sayaçlar aynı instance/scope/sürüm/attribute/başlangıç/birimde eşlenir. İlk kümülatif değer doğrudan fark değildir. Sıfırlanma, ters zaman, 12 saniyeden uzun boşluk ve aynı mantıksal seride farklı nesiller arasında fark alınmaz. Hızlar gözlenen, pencere içinde biten aralıklardan tahmin edilir; pencere sınırlarına değer uydurulmaz. Yeni HTTP attribute serisinin ilk sayımı ölçülemeyebilir; kapanmış izler ayrı kanıttır.

Histogramda geçerli kümülatif kova farkları birleştirilir; yüzdeliklerin ortalaması alınmaz. Sürüm/kovalar uyumsuzsa birleştirilmez. Son sonsuz kovaya düşen yüzdelik son sonlu sınıra kırpılmaz; null kalır. Kova içi düzgün dağılım varsayımıyla yapılan tahmin kesin örnek yüzdeliği değildir. Eski 1.0.0 histogramları eğitim adayı rolünde değildir.

RCAEval, `native.cpu`, `native.mem`, `native.latency-50` gibi kendi birimleri henüz açıklanmamış türetilmiş metrikleriyle ayrı tutulur. Bilinmeyen kind/protokol/örnekleme nedeniyle server RPS veya HTTP hata oranı üretilmez. Yalnız tüm spanlara ait olduğu açıkça yazılan `untyped_span_latency_*` özetleri vardır. Sistemlerin özellikleri tek modele doğrudan karıştırılmaz.

## Gateway iz kaynağı düzeltmesi

Gateway'de `Microsoft.AspNetCore` giriş spanı yanında `Yarp.ReverseProxy` de `kind=server` olan `proxy.forwarder` spanı üretir. İkisini birden istek saymak çift sayım ve yanlış durum kapsamı oluşturuyordu. Ortak sözleşme **telemetry-common/1.1**, ham OTLP'den spanın instrumentation scope adı/sürümünü korur. **telemetry-features/1.1** yalnız `Microsoft.AspNetCore` scope'undaki server spanlarını Bank istek özelliklerine alır; proxy spanları ham veride ve parent grafında korunur. Bilinmeyen gerçek HTTP durumu hâlâ sağlıklı sayılmaz.

Önceki ortak 1.0 dosyaları çevrimdışı doğrulanabilir; özellik üretimi scope korunmuş 1.1 ister. İlk özellik çıktısı bu sorunu kalite kapısında yakalamıştır ve güncel eğitim kaynağı değildir. Düzeltme model/test başarısına göre parametre ayarı değil, ham eğitim verisindeki iz semantiğinin düzeltilmesidir.

## Çıktılar ve model yükleyicisi

| Dosya | Kullanım |
|---|---|
| `features.parquet` | Uzun biçimde özellik adı/değeri, birim, gözlem sayısı, son kaynak zamanı ve eksiklik nedeni |
| `windows.parquet` | Oturum/servis/pencere anahtarları, rol, geçmiş/kalite ve eğitim/skorlama uygunluğu; model özelliği değildir |
| `bank-matrix.parquet` | Yedi aday sayısal sütun ve birleştirme anahtarları; tamamını otomatik model girdisi yapmayın |
| `evaluation-labels.jsonl` | Enjeksiyon/kaynak etiketleri, ayrı değerlendirme dosyası; gözlenen kullanıcı etkisi olarak sunulmaz |
| `training-topology.json` | Yalnız eğitimdeki sağlıklı aralıklardan gözlenen parent ilişkileri ve hangi oturumların kullanıldığı |
| `readiness.json` | Servis başına kullanılabilir Bank pencere sayıları ve ilk teknik model denemesi için sayım kontrolü |
| `feature-sources.zip`, `manifest.json` | Kullanılan kod/politika kopyası, sürüm, girdi/çıktı hash'leri ve satır sayıları |

Güvenli model arayüzü `ml_data.features.bank_partition(output, partition, service)` iki ayrı tablo döndürür: **X yalnız yedi aday sayısal sütun**, anahtarlar ayrı tabloda. `train` yalnız uygun sağlıklı eğitim adaylarını; `validation` ve `test` yalnız kendi uygun satırlarını verir. Sayısal etiket/kimlik sütunu eklense bile izin listesine girmez. Bilinmeyen veya sonlu olmayan değer içeren satır uygun diye işaretlenmişse yükleyici hata verir. Model bundan sonra eğitim verisinde sabit özellikleri seçip ölçek/eşik öğrenebilir.

Uygunluk geçmişin dolu olmasını, gereken sayısal alanların varlığını, bilinen HTTP durum kapsamını ve sayaç/instance kalite kontrollerini ister. Sessiz Risk servisinde gecikme/hata gözlemi yoksa null kalabilir; eksik değeri sağlıklı sıfır sayarak karar verilmez. İlgili satır skorlama dışında kalır ve bu kapsam kaybı değerlendirmede ayrıca raporlanmalıdır.

RCAEval eğitim rolündeki pencerelerde ayrıca yalnız enjeksiyondan kesin önce biten ve geçmişi mevcut pencereler `eligible_for_unsupervised_fitting` olabilir. `partition=train` tek başına bütün arıza vakasını sağlıklı eğitim verisi yapmaz. Bank için `eligible_for_bank_fitting` kullanılmalıdır.

Eğitim grafına doğrulama/test giremez. İki ucu da sağlıklı eğitim aralığında kapanmış parent referansları kullanılır; tam kaynak `topology.json` buraya kopyalanmaz. Sonradan eksiltilmiş veriyle çalışırken eğitimde bilinen graf ile yalnız eldeki veriden oluşturulmuş graf ayrı deney koşulları olacaktır.

Servis başına en az 30 kullanılabilir eğitim penceresi yalnız **ilk prototipin teknik sayım kontrolüdür**. Komşu pencereler/60 saniyelik geçmişler ilişkilidir; bağımsız birim oturumdur. Bu eşik akademik veri yeterliliği veya başarı garantisi değildir. Özellik üretimi model/normalleştirici/eşik öğrenmez. Sonraki [model katmanı](MODELS.md) ayrı eğitim/kalibrasyon ve sabit test uygular; ilk prototipte sağlıklı yanlış alarm sorunu gözlendi.

## Doğrulama

```powershell
rtk proxy python -m unittest discover -s ml_data/tests -v
rtk proxy python -m unittest discover -s experiments/tests -v
```

Kontroller gelecekteki gözlemin eski özellikleri değiştirmemesi, uzun spanın erken kullanılmaması, sayaç/histogram farkı, proxy çift sayımı, zaman/bölme sınırları ve sayısal etiketin X'e sızmamasını sınar. Çıktı doğrulayıcı bütünlük ve bütün özelliklerin `last_used <= asof` ilişkisini yeniden kontrol eder. Birleşik kabul aracı ayrıca geçmiş sınırlarını, eğitim yükleyicisini, graf rollerini, yeni oturumları ve DB temizliğini doğrular.

Teknik dayanak: [OpenTelemetry metrik veri modeli](https://opentelemetry.io/docs/specs/otel/metrics/data-model/); zaman aralıkları, kümülatif/delta ayrımı ve histogram sınırları bu sözleşmeye göre yorumlanır.
