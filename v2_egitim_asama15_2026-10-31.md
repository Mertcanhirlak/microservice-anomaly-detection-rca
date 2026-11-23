# Aşama 15: V2 adaylarının eğitimi ve kalibrasyonu tamamlandı

31 Ekim 2026. Kayıtlı `20261031-r1` protokolü uygulandı; beş serviste dört
yöntem, toplam **20 servis-yöntem modeli** eğitilip sağlıklı doğrulamayla
kalibre edildi. Paket `frozen_for_development` durumunda. Bu, geliştirme
karşılaştırması öncesindeki aday paketinin sabitlenmesidir; nihai V2 modeli
veya yeni kör test dondurması değildir.

Model: `BankBackend-API/models/runs/20261031-v2-development-r1/`.
Eğitim başlangıcı 15:02:09,809; dondurma 15:02:13,909 Türkiye saati.
Komutun ortam/girdi denetimleriyle birlikte tamamı yaklaşık 9 saniye sürdü.
Veri küçük ve ağaçlar CPU üzerinde çalışıyor; GPU veya derin öğrenme eğitimi yok.

## Kullanılan veri

Girdi yalnız aşama 13'te kabul edilen `...development-bdac35dc-reviewed`
seçkisidir. 6/8/15. sağlıklı oturumlar öğrenmede; 1/2/5/7. sağlıklı oturumlar
kalibrasyonda kullanıldı. Kesintili 16. oturum dışarıda. Dört kontrol/arıza
çiftinin sayısal verisi eğitim yükleyicisinde seçilmedi ve puanlanmadı.
Etiketler eğitim veya eşik hesabı için okunup yorumlanmadı; bütünlük
doğrulamasının dosya hash'i hesaplaması etiket öğrenme işlemi değildir.

| Servis | Her yöntemde eğitim | Ana yöntem doğrulama | Güncel gecikme/hata kontrolü doğrulama |
|---|---:|---:|---:|
| Account | 87 | 120 | 120 |
| Customer | 87 | 120 | 120 |
| Gateway | 87 | 120 | 120 |
| Risk | 78 | 111 | 119 |
| Transfer | 78 | 111 | 119 |
| Toplam | **417** | **582** | **598 / başlık** |

Bu 417 eğitim vektörü dört yöntemde tekrar kullanılır; 1.668 bağımsız örnek
sayılmaz. Başlıkların parametreleri de aynı tam eğitim anahtarlarından
öğrenildi. Geçmişi eksik, güncel değeri geçerli ek sağlıklı doğrulama
pencereleri yalnız ilgili güncel kontrolün kalibrasyonuna katıldı.
Gerçek anahtarlar ve sayısal girdiler aşama 14'teki hash'lerle bire bir eşleşti.

## Eğitilen yöntemler ve uygulama

| Yöntem | İşlev |
|---|---|
| `reference_robust` | Yedi özellikte mevcut mutlak dayanıklı sapma referansı |
| `reference_if` | Mevcut parametrelerle 200 ağaçlı IF referansı |
| `directional_robust` | Güncel/geçmiş gecikme ve hatada artışa duyarlı sapma; diğerlerinde mutlak sapma |
| `hybrid_if_guards` | Aynı IF omurgası ile ayrı güncel gecikme/hata artışı kontrolleri |

Kod `ml_models/v2_detectors.py` ve `v2_training.py`; CLI
`scripts/train_anomaly_v2.py`. V1'in `detectors.py`, `study.py` ve politikası
değiştirilmedi. Merkez/ölçek yalnız eğitimden, eşikler yalnız sağlıklı
doğrulamadan hesaplandı. Otomatik parametre taraması veya arıza verisine
göre eşik düzenlemesi yapılmadı.

Eğitimde hata oranı beş serviste de sabitti. IF bu sütunu kendi dallanmalarından
çıkarırken istatistiksel kontrol korudu. Güncel hata kontrolünün doğrulama
eşiği sıfırdır: gözlenen pozitif hata oranı bu başlıkta alarm verebilir.
Bu açık bir birleşik yöntem bileşenidir; saf IF başarısı diye sunulmayacak.

Birleşik yöntemde ayrı gecikme kontrolünün sayısal sınırları aşağıdadır.
Bunlar 10 saniyelik pencerede **servis giriş spanlarının medyan süresine**
ait sağlıklı doğrulama sınırlarıdır; istemci süresi veya SLA değildir.

| Servis | Güncel p50 için üst sınır |
|---|---:|
| Account | 20,6925 ms |
| Customer | 4,7410 ms |
| Gateway | 37,6997 ms |
| Risk | 10,8290 ms |
| Transfer | 126,0442 ms |

Karar sıkı `score > threshold` olduğu için eşitlik alarm sayılmaz. Eksik
değer doldurulmaz. Kullanılabilir bir başlığın alarmı servis alarmı olabilir;
hiçbiri alarm vermiyor ama zorunlu başlık eksikse sonuç `null` kalır.

## Doğrulama ve kayıt

- Yeni 12 V2 testi dahil **36 model testi geçti**. V1 referansıyla sayısal
  eşleşme, tek yönlü gecikme, sabit hata sütunu, eşik eşitliği, eksik karar,
  gelecek gözlem, rol ayrımı, güvenli çıktı ve canlı kilit kuralları denetlendi.
- Bir kalibrasyon girdisi eksikse önceki geçerli durum kısmen güncellenmiyor;
  bütün başlıklar geçmeden yeni eşikler yayımlanmıyor.
- Kaydedilmiş 20 model güvenilir yerel paketten tekrar yüklendi; metadata ve
  doğrulama puanları bire bir eşleşti. Birleşik modelin IF puanları her
  serviste IF referansıyla aynı.
- Doğrulamada ana yöntem ve başlık puanları kendi maksimum eşiklerini
  aşmıyor. Bu, kalibrasyon kuralının sonucudur; bağımsız yanlış alarm veya
  arıza yakalama başarısı değildir.
- Paket doğrulaması model dosyasını deserialize etmeden dosya hash'lerini
  ve rol/anahtar bağlarını kontrol eder. Tahrif edilmiş model reddedilir.
- Eğitim sırasında ortam genelindeki paket kilidi tutuldu; çıkışta bırakıldı.
  Ani süreç kapanması için yalnız ölü sahibin kilidini alan `recover` komutu
  var; yarım paket üzerine yazılmaz veya otomatik sürdürülmez.
- Önceki V1 model/değerlendirme paketlerindeki 13 dosyanın hash'i aynı.
  Veri seçkisi, protokol revizyonu ve kayıtlı girdi bağları değişmedi.

Paket `models.joblib`, `manifest.json`, `bundle-seal.json`, `protocol.json`,
`registration.json`, `fit-provenance.json` ve `model-sources.zip` içerir.
Provenance dosyası her servis için eğitim, tam doğrulama ve başlık doğrulama
anahtarlarını ayrı saklar. Kaynak ZIP'i uygulama ve bağımlılık sürümlerini
yeniden incelemek için korunur. Dışarıdan gelen joblib dosyaları yüklenmez.

Tamamlanan paketi yalnız doğrulamak için, uygulama klasöründe:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe -X utf8 scripts/train_anomaly_v2.py verify --bundle models/runs/20261031-v2-development-r1
```

## Sıradaki iş

Şimdi dört kayıtlı kontrol/arıza çiftinde bütün yöntemlerin tahminleri
üretilecek, sonra etiketlerle değerlendirme yapılacak. Yanlış alarm,
yakalama, enjeksiyondan önce alarm ve karar kapsamı birlikte raporlanacak;
kayıtlı %5/%90 geliştirme hedefleri aynen uygulanacak. Henüz kazanan aday
veya yeni arıza tespit sonucu yoktur. Sonuçlar görülünce bu paketin eşikleri
sessizce değiştirilmeyecek.

Nihai V2 dondurma öncesi eksik 1/sn sağlıklı eğitim ve farklı günlerden
tekrarlar hâlâ gerekli. Yeni eğitim verisi geldiğinde yeni revizyon/model
paketiyle eğitim ve kalibrasyon yenilenir. Kör testler bu son dondurmanın
ardından toplanır; mevcut geliştirme verisi kör test değildir.

Kanıtlar [eğitim doğrulaması](validation/v2-training-20261031/verification.json),
[tamamlama kaydı](validation/v2-training-20261031/completion.json) ve
[modeli de içeren kanıt paketi](validation/v2-training-20261031/evidence.zip)
altında. Ana model klasörü yereldir ve Git dışındadır; bu adımda commit/push yapılmadı.
