# Bank anomali prototipi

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

Değerlendirmeye `--test-features` eklendi. Giriş, yalnız test oturumları ve eğitimle aynı özellik politikası/hesaplama kodunu içermelidir; kaynak hash'leri, gerçek uygulama yaşam döngüleri, zaman ve görüntüler denetlenir. Test yakalaması model dondurulduktan sonra başlamalıdır. Değerlendirici kaynakları ayrı ZIP'le sürümlenir; `detectors.py` donmuş kopyayla eşlenir. Eğitim özellikleri/model dosyaları değiştirilmez, yeniden fit/calibrate yapılmaz. Boş Bank test penceresi artık hata verir. Güncel sonuçlar ve sınırlar [aşama 8 raporunda](../kor_test_asama8_2026-10-29.md); sırada aynı modellerle yeni arıza testleri var.
