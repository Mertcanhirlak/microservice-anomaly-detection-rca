# Aşama 5 — Nedensel özellikler ve bağımsız doğrulama/test oturumları

28 Ekim 2026. **Bu aşama tamamlandı:** 10 saniyelik pencereler, önceki 60 saniyelik bağlam, güvenli model girdisi ve yalnız eğitimden çağrı grafı üretildi. Bağımsız doğrulama/test oturumları eklendi. Beş servis korunuyor. Model/eşik henüz öğrenilmedi; ilk teknik model denemesinin veri kapısı geçti.

## Yeni oturumlar

Protokol veri toplamadan önce `collect_validation_study.py` ve çalışma manifestine yazıldı: 4 istek/sn, 20 saniye ısınma + 120 saniye ölçüm, farklı tohumlar ve ayrı geçici hesaplar. Arızalar 40–70. saniyelerde uygulanır. Önceki üç sağlıklı eğitim adayı ayrı kaldı.

| Rol / oturum | Tohum | Ölçüm isteği | HTTP sonucu | Kalite |
|---|---:|---:|---|---|
| Sağlıklı doğrulama | 2026102820 | 480 | 480 × 200 | Geçti |
| Sağlıklı test | 2026102821 | 480 | 480 × 200 | Geçti |
| Hesap 700 ms gecikmeli test | 2026102822 | 480 | 480 × 200 | Geçti |
| Transfer hatalı test | 2026102823 | 480 | 411 × 200, 69 × 503 | Geçti |

Toplam **1.920 ölçüm isteği**, gönderici kaybı yok. Gecikme ve hata receipt'leri, iz/metrik kapsamı, mutabakat ve temizleme oturum kalite kontrolünden geçti. 69 hata yanıtı kontrollü enjeksiyonun sonucudur; modelin 69 olay bulduğu anlamına gelmez. Dört oturum tam tekrar matrisi değildir.

Çalışma: [study.json](BankBackend-API/experiments/studies/20261028T103911Z-validation/study.json). Oturum adları `BankBackend-API/experiments/runs/` altında:

- `20261028T103911Z-validation-healthy-4cc51376`
- `20261028T104204Z-test-healthy-c9b0637d`
- `20261028T104459Z-test-account-delay-31a77135`
- `20261028T104748Z-test-transfer-error-031f4670`

## Güncel çıktılar

- **Ortak veri:** `BankBackend-API/datasets/prepared/20261028-v3/`, sözleşme `telemetry-common/1.1`.
- **Özellikler:** `BankBackend-API/datasets/features/20261028-v2/`, sözleşme `telemetry-features/1.1`.
- **Kullanım ve hesaplama sözleşmesi:** [FEATURES.md](BankBackend-API/FEATURES.md).
- **Mimari karar:** [Karar 005](BankBackend-API/docs/architecture/005-causal-features.md).

Ortak veri artık **21 oturum/vaka** içerir: altı hazır RCAEval örneği + 15 geçerli Bank oturumu. 1.275.652 metrik noktası ve 2.246.967 span var. 735 vaka hâlâ yalnız katalogdur; tamamı indirilmedi. Başarısız/iptal/kısmi kayıtlar modele alınmadı.

Özellik çıktısı **513.777 uzun biçimli özellik satırı**, **23.691 servis-zaman penceresi** ve **675 Bank matris satırı** içerir. Null özellikler bu sayılara dahildir. Bunlar bağımsız deney sayısı değildir ve 675 satırın tamamı eğitime uygun değildir.

`features.parquet` değer ve kaynak zamanını; `windows.parquet` rol/kaliteyi; `bank-matrix.parquet` yedi aday sayısal sütun ile birleştirme anahtarlarını tutar. Etiketler ayrı `evaluation-labels.jsonl`; kod/politika `feature-sources.zip` ve hash'li manifesttedir. Eski çıktılar korunur.

## Kullanılabilir Bank girdisi

| Servis | Eğitim satırı | Doğrulama satırı | Üç test oturumunda skorlama satırı |
|---|---:|---:|---:|
| Hesap | 39 | 8 | 24 |
| Müşteri | 39 | 8 | 24 |
| Gateway | 39 | 8 | 24 |
| Risk | 39 | 8 | 17 |
| Transfer | 39 | 8 | 24 |

Eğitim satırları üç sağlıklı oturumdan gelir; servis başına 39 pencere, 39 bağımsız deney değildir. Geçmişi eksik başlangıç pencereleri kullanılmaz. Eğitim sınırında biten son pencere de konservatif olarak alınmaz. Risk'te hata sırasında geçerli gecikme/durum gözlemi bulunmayan bazı pencereler skorlama dışında kalır; eksik değer sıfır/sağlıklı yapılmaz. Bu kapsam kaybı model değerlendirmesinde raporlanmalıdır.

Önceden yazılan servis başına 30 pencere teknik alt sınırı beş serviste de geçti. Bu, ilk küçük modelin çalıştırılabileceğine ilişkin sayım kontrolüdür; akademik veri yeterliliği veya başarı garantisi değildir. Eğitimde üç, doğrulamada bir, testte üç bağımsız Bank oturumu vardır. Daha uzun ve tekrarlı kayıtlar nihai araştırma için hâlâ gereklidir.

Sayısal adaylar: CPU hızı, bellek, gözlenen sayaç hızı, kapanmış giriş spanı medyan gecikmesi ve hata payı, önceki 60 saniyenin CPU/medyan gecikme özetleri. Yükleyici `bank_partition(...)` yalnız bu yedi sütunu X'e verir; oturum/servis/zaman/etiket bilgileri ayrı tabloda kalır. Sabit sütunlar/ölçek/eşik seçimi sonraki model aşamasında yalnız eğitim/doğrulamada yapılacaktır.

## Nedensellik ve eğitim grafı

- Mevcut pencere `(T−10s,T]`, geçmiş `(T−70s,T−10s]`. Yalnız T'ye kadar gözlenmiş metrikler ve kapanmış spanlar kullanılır. Her özellikte son kaynak zamanı saklanır.
- Sayaç sıfırlanması, scope/instance/başlangıç değişimi ve uzun boşluklar arasında fark alınmaz. İlk kümülatif değer pencere artışı sayılmaz. Histogram yüzdelikleri geçerli kova farklarından çıkarılır; az gözlem/sonsuz üst kova null kalır.
- Bank HTTP durumu ile RCAEval'in bilinmeyen protokolü karıştırılmaz. RCAEval kendi `native.*` özelliklerinde kalır; bilinmeyen örneklemeden HTTP RPS uydurulmaz.
- Eğitim grafı yalnız üç sağlıklı Bank oturumu ve iki RCAEval eğitim vakasının enjeksiyon öncesi bölümünden kuruldu. Doğrulama/test girmedi. Bank'ta yedi servis ilişkisi gözlendi: Gateway→Hesap/Transfer, Transfer→Müşteri/Risk/Hesap, Hesap→Müşteri/Risk. Sistemlerin grafları ayrı tutulur.
- Gerçek varış zamanları kayıtta yoktur; bu olay zamanı ile çevrimdışı nedenselliktir. Gerçek zamanlı teslim gecikmesi ölçülmüş sayılmaz.

## Yakalanan ve düzeltilen iz semantiği

İlk üretimde Gateway'in eğitim sayımı sıfır kaldı; kalite kapısı sorunu görünür yaptı. Ham eğitim verisinde hem `Microsoft.AspNetCore` giriş spanı hem `Yarp.ReverseProxy` iç `proxy.forwarder` spanı `kind=server` idi. Sadece kind'e bakmak istekleri iki sayıyor, HTTP durumu olmayan iç spanları giriş isteği gibi değerlendiriyordu.

Ham OTLP zaten scope bilgisini içeriyordu. Ortak okuyucu bunu koruyacak şekilde 1.1'e çıkarıldı; Bank özellikleri yalnız ASP.NET giriş scope'unu seçer. Proxy spanları ve parent ilişkileri ham/graf verisinde kalır. Gerçek HTTP durumu eksikse sağlıklı kabul edilmez. Bu model/test başarısına göre ayar değildir; eğitim verisi üzerindeki ölçüm tanımının düzeltilmesidir. Pencere, geçmiş, nicelik ve veri bölme kuralları değişmedi.

İlk `datasets/features/20261028-v1/` inceleme içindir; Gateway çift sayımı ve başarısız hazırlık kapısı nedeniyle model girdisi olarak kullanılmamalı. Ortak `prepared/...-v1` ve `...-v2` 1.0 sürümleridir; dosya bütünlükleri doğrulanabilir, fakat yeni özellik üretimi scope içeren `...-v3` ister. Kaynak dosyaları/mühürlenmiş oturumlar değiştirilmedi.

## Kontroller ve sınır

**33 okuyucu/özellik/model yükleyici testi + 14 deney motoru testi, toplam 47 test geçti.** Yeni testler geleceğin geçmiş özellikleri değiştirmemesi, geç kapanan span, sayaç/histogram, proxy çift sayımı, çakışan roller ve sayısal etiket/kimliğin X'e sızmamasını kapsar. Uygulama kodu bu aşamada değişmedi; önceki 33 .NET ve 118 HTTP kabul testinin tarihsel kanıtları korunur, bu sayılar bu aşamada yeniden çalıştırılmış gibi sunulmaz.

[Birleşik kabul raporu](validation/feature-layer/acceptance.json) geçti: bütünlük, tüm özelliklerde **0 gelecek gözlem ihlali**, **0 geçmiş sınırı ihlali**, **0 eğitim aralığı/bölme ihlali**, gerçek yükleyicide beş servis için 39'ar saf sayısal eğitim satırı ve ayrı kontrol oturumları doğrulandı. DB üç müşteri/üç hesap/bir seed hareketine döndü; makbuz, outbox, risk/işlenmiş olay kalmadı. Aktif arıza veya deney kilidi yok.

Model, kalibrasyon/eşik, anomali doğruluğu, tespit gecikmesi ve kaynak sıralaması henüz ölçülmedi. Sonraki adım Bank için temel istatistik/eşik ve servis bazlı Isolation Forest prototipi; yalnız eğitimde özellik seçimi/normalleştirme, doğrulamada eşik, ardından sabit test değerlendirmesidir. Az oturum ve karar verilmeyen pencereler açık raporlanmalı. Tam bağımsız tekrarlar, kaynak baskısı/bağımlılık arızaları, telemetri kaybı, sıralama ve teşhis ekranı kapsamda kalır. Commit/push yapılmadı.
