# Bank anomali prototipi

**6 Kasım / canlı adaptör hazır:** Mevcut OTLP ve salt okunur CPU'dan
pencereler otomatik API'ye gidiyor. 40 test, ham 84 pencere eşdeğerliği ve
canlı HTTP hata alarmı kontrolü geçti. Model/eşikler aynı. Bunlar mühendislik
kontrolleri, yeni model başarısı değil. [Canlı rehber](LIVE_MONITOR.md) ve
[Aşama 42](../canli_telemetri_asama42_2026-11-06.md).

**6 Kasım / ML pencere API'si hazır:** Yerel HTTP servisi sabit model ve
kurallardan karar üretiyor. 20 test ve 798 pencere/3.990 servis tahmininde
HTTP eşdeğerlik kontrolü geçti. Basit ekran ve PowerShell süreç yönetimi
eklendi. Canlı telemetri adaptörü sırada. [API rehberi](ML_API.md) ve
[Aşama 41](../ml_api_asama41_2026-11-06.md).

**6 Kasım / kanıt adaptörü tamamlandı:** Yeni Account doğrulamasında r2 2/4
olay, sabit uygulama kuralı 4/4 olay yakaladı. CPU destekli uygulama çıktısı
aynı dört olayda Account'u kaynak adayı gösterdi. Model ve eşikler sabit.
`ml_models/evidence_fusion.py` bağımsız alarm kanallarını ve destekli kaynak
adayını sunar. Sekiz test geçti. Eski koşullardaki yanlış alarmlar ve CPU
desteğinin kaçırdığı Account olayları sürüyor. Bu geliştirme adaptörü canlı
API veya nihai başarı kanıtı değildir. [Adaptör rehberi](EVIDENCE_FUSION.md)
ve [Aşama 40](../account_dogrulama_ve_kanit_birlestirme_asama40_2026-11-06.md).

**2 Kasım / r2 tamamlandı:** İki günlük ana paket 20 modelle
`models/runs/20261102-v2-two-day-r2` altında; 3.432 eğitim/3.567 kalibrasyon
vektörü kullanıldı. Ayrı `20261102-v2-cross-day-r2` yalnız gün 1'den öğrendi.
Gün 2 doğrulamasında istatistiksel/yönlü 1/360 (%0,28), IF/birleşik 92/360
(%25,56) sağlıklı sistem alarmı verdi; kapsam %100. Ana paketin bağımsız
arıza/kontrol değerlendirmesi ve nihai aday seçimi bekliyor. 97 test geçti;
önceki modeller aynı. [Aşama 21](../iki_gun_egitim_asama21_2026-11-02.md) ve
[yeni çalıştırıcı rehberi](TWO_DAY_TRAINING.md) güncel başlangıç noktasıdır.

**V2 geliştirme değerlendirmesi tamamlandı:** Dört kontrol/arıza çiftinde
4.800 tahmin üretildi. Yönlü istatistiksel aday 17/17 pozitif alarm,
6/136 (%4,41) yanlış alarm ve üç temiz olay tespitiyle kayıtlı hedefleri geçti;
istatistiksel referansla aynı sistem kararlarını verdi. IF 11/17 pozitif,
7/133 yanlış alarm; birleşik 17/17 pozitif fakat 21/136 (%15,44) yanlış alarm.
45 model/değerlendirme testi geçti. [Aşama 16 raporu](../v2_degerlendirme_asama16_2026-10-31.md).
Sonuç `models/runs/20261031-v2-development-evaluation-r1`; model/eşikler aynı.
Bu, nihai test veya referansa üstünlük kanıtı değildir. Sonraki iş eksik 1/sn
sağlıklı eğitim ve bağımsız tekrarlar, ardından yeni revizyonda ML/kalibrasyon
geliştirmesidir.

**31 Ekim eğitim anındaki durum:** V2'nin dört kayıtlı yöntemi beş serviste eğitildi;
`models/runs/20261031-v2-development-r1` paketi geliştirme için sabitlendi.
417 eğitim/582 tam doğrulama vektörü; iki güncel başlık için 598'er geçerli
doğrulama gözlemi kullanıldı. Yeni 12 test dahil 36 model testi geçti.
O aşamada arıza geliştirme seçkisi henüz puanlanmamıştı; nihai V2 dondurulmadı.
[Eğitim raporu](../v2_egitim_asama15_2026-10-31.md),
[V2 planı](V2_DEVELOPMENT.md). V2 için `scripts/train_anomaly_v2.py` kullanılır;
aşağıdaki komutlar önceki V1 arayüzüne aittir. V1 paketi ve eşikleri korunur.

28 Ekim 2026. İstatistiksel temel yöntem ve servis başına Isolation Forest, [özellik katmanının](FEATURES.md) güvenli `bank_partition` arayüzünü kullanır. Eğitim/kalibrasyon ve test ayrı komutlardır. Bu ilk teknik prototiptir; nihai yöntem veya bilimsel yeterlilik iddiası değildir. [Karar 006](docs/architecture/006-anomaly-prototype.md).

## Ortam ve kullanım

Python 3.12 için ayrı bir sanal ortam ve sürümleri sabit `requirements-ml.txt` kullanılır. Bu bilgisayarda çalışma klasörünün `tmp/ml_venv` ortamı hazırdır. Depo klasöründen PowerShell:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/train_anomaly_models.py fit --features datasets/features/20261028-v2 --output models/runs/YENI_MODEL
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/train_anomaly_models.py evaluate --bundle models/runs/YENI_MODEL --output models/runs/YENI_TEST
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/train_anomaly_models.py verify --bundle models/runs/YENI_MODEL --evaluation models/runs/YENI_TEST
rtk proxy ../tmp/ml_venv/Scripts/python.exe -m unittest discover -s ml_models/tests -v
```

Başka bilgisayarda `python -m venv` ile ayrı ortam oluşturup `rtk proxy <ortam-python> -m pip install --only-binary=:all: -r requirements-ml.txt` çalıştırın. Veri toplama sırasında model/test çalıştırmayın; komutlar etkin deney kilidini reddeder. Model ve test çıktıları yeni klasör ister, mevcut kayıtların üzerine yazılmaz. Docker bu çevrimdışı adım için gerekli değildir.

## Önceden yazılan yöntem

`ml_models/policy.json` test X okunmadan ve modeller eğitilmeden yazıldı. Her serviste yalnız eğitimde:

- Yedi açık izinli sayısal özellik kullanılır; kimlik/zaman/etiket X'e alınmaz.
- Merkez, eğitim medyanıdır. Ölçek; `1.4826 × MAD`, `IQR / 1.349` ve sabit fiziksel alt sınırın en büyüğüdür. Alt sınırlar politikada açıkça kayıtlıdır; testten öğrenilmez.
- **robust_deviation:** yedi özelliğin en büyük mutlak ölçekli sapması. Eğitimde sabit olan sütun da fiziksel alt sınırla korunur; örneğin hep sıfır hata payının sonradan artması gözlenebilir. Bu sapma olasılık veya kesin nedensel açıklama değildir.
- **isolation_forest:** eğitimde tam sabit sütunları çıkarır, kalan ölçekli özelliklerle 200 ağaç kurar. Sabit tohum `20261028`, tek iş parçacığı, `max_samples=auto`, `contamination=auto`. Puan `-score_samples`; büyük puan daha anormaldir. Yerleşik `predict` eşiği kullanılmaz.

Isolation Forest bir sütun eğitimde sabitse bu değişken üzerinden ayrım öğrenemez. Bu prototipte hata payının bu durumda çıkarılması yöntemin açık sınırlamasıdır; testi gördükten sonra modele hata kuralı eklenmez. Temel yöntem ve IF farklı varsayımları karşılaştırır; sonuçlara göre kazanan seçip nihai yöntem ilan edilmez.

Algoritma/API dayanağı: [resmî Isolation Forest belgesi](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html). Kurulum için [resmî ortam rehberi](https://scikit-learn.org/stable/install.html).

## Kalibrasyon ve dondurma

Her yöntem/servis için alarm eşiği, ayrı sağlıklı doğrulamadaki **en büyük puandır**; karar `score > threshold`. Bu kural test sonuçlarına bakılmadan seçildi. Doğrulamada yalnız sekiz ilişkili pencere/bir oturum var: eşikte sıfır doğrulama alarmı kuralın sonucudur, bağımsız başarı kanıtı veya gelecekte yanlış alarm garantisi değildir.

`(1 + doğrulamada puanı yeni puandan büyük/eşit gözlem sayısı) / (n + 1)` tanımlayıcı üst kuyruk sırası ayrıca kaydedilir. Sekiz gözlemde en küçük değer `1/9` olur. Bu kalibre edilmiş arıza olasılığı, FPR garantisi veya güvenilir servisler arası kök neden sıralaması değildir; ilişkili pencereler için bağımsızlık varsayılmaz. Ham servis puanları doğrudan sıralanmaz.

`fit` bütün servislerin modellerini, ön işleme kararlarını, doğrulama puanlarını ve eşiklerini önce bitirir. Kaynak kodu/politika ZIP'i, sürümler, train/validation anahtarları, X hash'leri ve çıktı SHA256'larıyla manifesti `frozen` durumuna getirir. Bu komut test X ve etiket dosyasını okumaz. Sonraki `evaluate`, manifest/girdi hash'lerini ve aynı çalışma zamanı sürümlerini kontrol eder. Bütün tahminleri yazdıktan sonra etiketleri değerlendirmeye birleştirir. Model dosyaları/eşikler değişmez.

`models.joblib` yalnız bu yerel hattın ürettiği güvenilir model dosyası içindir; dışarıdan indirilmiş dosya yüklenmez. `verify` modeli deserialize etmeden bütünlüğü kontrol eder. [Resmî model saklama belgesi](https://scikit-learn.org/stable/model_persistence.html) gereği çalışma zamanı sürümleri kaydedilir ve eşlenir.

## Değerlendirmenin anlamı

Testte tüm Bank servis-pencere satırları muhasebeleştirilir. Özelliği/geçmişi eksik olanlar `alarm=null` ve gerekçeyle kaydedilir; sıfır/sağlıklı doldurulmaz. Sistem kararı:

- Herhangi bir gözlenen serviste alarm varsa alarm.
- Alarm yoksa ve beş servisin tamamı skorlandıysa alarm yok.
- Alarm yoksa ve servislerden biri skorlanamadıysa karar yok.

Karşılaştırma hedefi **sistem alarmı ile enjeksiyon zaman örtüşmesidir**. Arızanın kaynağı olmayan çağıran servislerde de gerçek belirtiler yayılabilir; bu yüzden `service != root_service` yanlış alarm etiketi yapılmaz. Arızanın gözlenen etki başlangıcı/bitişi ayrıca ölçülmüş değildir.

Pencere `(a,b]`, enjeksiyon `[s,e)` ise `b > s ve a < e` pozitif örtüşmedir. Sağlıklı kontrol ve enjeksiyon öncesi negatif referanstır. Enjeksiyon bittikten sonraki pencereler `recovery_unknown` olur; ikili başarı/yanlış alarm hesabından çıkarılır, tahminler dosyada kalır. Önceki 60 saniyelik bağlam arıza sonrası iz taşıyabilir; bunları doğrudan sağlıklı etiketlemek yanıltıcıdır.

Yanlış alarm hesabının paydası karar verilebilen negatif pencerelerle birlikte kapsam sayısını da gösterir. Pozitif alarm oranının paydası karar verilmeyen pozitifleri de içerir. İlk alarm gecikmesi enjeksiyon başlangıcı ile olay zamanı pencere bitişi arasındadır; ilk skorlama fırsatı da ayrı yazılır. Bu çevrimiçi teslim gecikmesi değildir. İlk geçmişi tamamlanmamış pencereler görünür kalır.

Her oturum ayrı raporlanır. Komşu pencereler ve geçmişler ilişkili olduğu için pencere sayısından güven aralığı veya bağımsız tekrar iddiası üretilmez. Bu adımda Top-1/Top-3/MRR ve kök neden doğruluğu hesaplanmaz; graf destekli kaynak sıralaması sonraki adımdır.

## Çıktılar

Model klasöründe `models.joblib`, `fit-provenance.json`, `policy.json`, `model-sources.zip`, `manifest.json`; ayrı test klasöründe `predictions.json`, `evaluation.json`, `manifest.json` bulunur. Önceki ortak/özellik/ham dosyalar değişmez. Tam yollar ve gerçek sonuçlar [altıncı aşama raporunda](../model_asama6_2026-10-28.md) kaydedilir.

29 Ekim [sağlıklı tekrarları](HEALTHY_REPEATS.md) tamamlandı. Yeni `models/runs/20261029-bank-repeats-v1` paketi aynı politikayla, her serviste 102 eğitim/108 doğrulama penceresinden donduruldu. Bu paketin bağlı olduğu `datasets/features/20261029-repeats-v1` yalnız eğitim/doğrulama içerir. Sonraki [sağlıklı kör testler](HEALTHY_HOLDOUT.md) ayrı `datasets/features/20261029-holdout-v1` girdisiyle değerlendirildi; paket/eşikler değişmedi. IF 108 sistem penceresinde 0, temel yöntem 16 yanlış alarm üretti; arıza yakalama bu aşamada ölçülmedi.

Değerlendirmeye `--test-features` eklendi. Giriş, yalnız test oturumları ve eğitimle aynı özellik politikası/hesaplama kodunu içermelidir; kaynak hash'leri, gerçek uygulama yaşam döngüleri, zaman ve görüntüler denetlenir. Test yakalaması model dondurulduktan sonra başlamalıdır. Değerlendirici kaynakları ayrı ZIP'le sürümlenir; `detectors.py` donmuş kopyayla eşlenir. Eğitim özellikleri/model dosyaları değiştirilmez, yeniden fit/calibrate yapılmaz. Boş Bank test penceresi artık hata verir.

29 Ekim [arıza testleri](FAULT_TESTS.md) de tamamlandı: altı yeni test oturumu,
7.200 ölçüm isteği, 550 planlı 503, sıfır gönderici kaybı. Aynı donmuş paket
`datasets/features/20261029-fault-v1` ile puanlandı; sonuç
`models/runs/20261029-fault-test-v1`. Temel yöntem 36/36 pozitif pencerede
alarm ve 12/36 sağlıklı ön bölüm yanlış alarmı verdi. IF pozitif alarm
üretmedi: 19 negatif karar, 17 kararsız pozitif; sağlıklı ön bölümde 1/36
yanlış alarm. Risk'in 35 servis-penceresinde eksik iz/geçmiş özellikleri
korundu. 1.440 tahminin 1.370'i skorlandı, 70'i `null`; 72 toparlanma
penceresi/yöntem ikili metriklerden dışlandı. Hesap gecikmesi altında IF
puanlarının donmuş eşiği aşmadığı doğrudan gözlendi. Teknik kabul geçti,
model başarımı yeterli kabul edilmedi. [Aşama 10 raporu](../ariza_test_sonuclari_asama10_2026-10-29.md)
tanı ve sınırları içerir. Bu testler artık açılmış kanıttır; V2 için ayrı
geliştirme/doğrulama politikası ve yeni kör testler gerekir. Eşik/model
test sonucuna göre değiştirilmedi.
