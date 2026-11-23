# İki günlük eğitim — 20261102-r2

**Tamamlandı:** Ana 20 model ve ayrı günler arası 20 model kaydedildi.
Gün 2 sağlıklı doğrulamada istatistiksel/yönlü 1/360, IF/birleşik 92/360
sistem alarmı; karar kapsamı %100. 97 test ve gerçek kayıtlarda 40 tek-satır
kontrolü geçti. [Aşama 21 sonuçları](../iki_gun_egitim_asama21_2026-11-02.md).
Çıktıları yeniden üretmek yerine doğrulayın; sırada ana paket için yeni
kontrol/arıza geliştirme pilotu var.

Bu sürüm, kabul edilmiş 1 ve 2 Kasım sağlıklı kayıtlarını kullanır. Dört
yöntemin hesaplaması, yedi özellik, 10 saniyelik pencere, 60 saniyelik geçmiş,
200 ağaçlı IF ve maksimum sağlıklı doğrulama puanı eşiği önceki V2 ile aynıdır.
Yeni kayıtlar eski modele eklenmez; yeni modeller ayrı klasörlerde eğitilir.

## Girdi ve veri rolleri

`datasets/collections/20261102-balanced-two-day-r2/` yalnız eğitim için
gerekli özellik tablolarını birleştiren yeni bir girdi paketidir. Ham verinin
veya önceki günlük hazırlama klasörlerinin üzerine yazmaz. 48 oturumun 24'ü
eğitim, 24'ü sağlıklı kalibrasyondur. 24 süreç grubunun hiçbiri iki role bölünmez.
Birinci günün eski 16 + yeni 8 kabul köprüsü kaynak bağlarında saklanır;
genel farklı-kohort kabul kuralı gevşetilmez. Eski başarısız 17 dışarıda kalır.

Girdide `selection.json`, `source-bindings.json`, `windows.parquet`,
`bank-matrix.parquet`, iki eğitim grafı ve mühürlü `manifest.json` vardır.
Özellikler önceki doğrulanmış tablolardan değişmeden aktarılır; etiket, kimlik
ve zaman bilgileri sayısal özellik listesine katılmaz. Model girdisinin
izin listesi ve parametre kaynakları JSON kayıtlarında açıkça bağlanır.

## Önceden kaydedilen iki deneme

| Deneme | Öğrenme | Eşik kalibrasyonu | Ayrı değerlendirme |
|---|---|---|---|
| `joint` | Gün 1 + 2 eğitim | Gün 1 + 2 doğrulama | Sonraki bağımsız kontrol/arıza geliştirme paketi |
| `cross_day` | Gün 1 eğitim | Gün 1 doğrulama | Gün 2 doğrulama |

İkinci günün eğitim oturumları `cross_day` denemesine girmez. Günler arası
modelin ölçeği, sabit sütun seçimi ve grafı yalnız birinci gün eğitimindendir.
İki denemenin beş servis × dört yöntemi, ilk günler arası tahminden önce
birlikte kaydedilir ve eğitimleri ayrı ayrı mühürlenir. Çalışma geliştirme
denemesidir; daha önce açılmış veriler üzerinde kör test iddiası yapılmaz.

Kayıt `validation/two-day-protocol/20261102-r2/` altında saklanır. Veri
anahtarları ve sayısal eğitim/kalibrasyon değerleri ile guard başlıklarının
kendi gözlem seçimleri de hash ile bağlanır. Sonradan kod veya veri değişirse
çalıştırıcı yeni tahmini reddeder. Mevcut r1 kaynakları ve sonuçları korunur.

## Çalıştırıcı

İşlemler çevrimdışıdır; yeni istek trafiği başlatmaz. Deney kilidi varken
çalışmaz ve kendi kilidini tutarak başka ölçümün aynı ortamı kullanmasını önler.
`scripts/two_day_study.py` komutları `prepare`, `register`, `fit`, `evaluate`,
`verify`, `recover` şeklindedir. Tamamlanmış çıktıları tekrar oluşturmayın;
kontrol için `verify` kullanın. Örnek:

```powershell
rtk proxy "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\tmp\ml_venv\Scripts\python.exe" -X utf8 scripts/two_day_study.py verify --kind model --path models/runs/20261102-v2-two-day-r2
```

Bu örnek `BankBackend-API` klasöründe çalıştırılır. Kısmi çıktı yeniden
yazılmaz; ölü sahip için `recover --path ...` inceleme kaydını korur ve kilidi
bırakır. Canlı/kimliği belirsiz sahip veya başka işin kilidi kaldırılmaz.

## Sonuçların yorumu

Maksimum kalibrasyon puanı eşiği kalibrasyonda sıfır alarm üretebilir; bu
bağımsız başarı değildir. Daha çok sağlıklı kalibrasyon verisi eşikleri
yükseltebilir; arıza yakalamanın iyileştiği varsayılmaz. Sağlıklı hata oranı
sabit sıfırsa IF bunu eğitimde değişen bir özellik olarak öğrenmez; istatistiksel
hata kontrolünün katkısı ayrı kalır.

Günler arası rapor yanlış alarmı, bilinmeyen kararları, karar kapsamını,
oturum/servis/koşul sonuçlarını, yanlış-pozitif pencere/saat ve ardışık
alarmlardan oluşan olay/saat sayısını içerir. Bu olaylar gerçek çevrimiçi
uyarı teslimleri değildir. Pencereler bağımsız deney tekrarı sayılmaz.

Bu aşamada arıza duyarlılığı veya kök neden başarısı ölçülmez; sağlıklı
geliştirme hedefini geçmek aday seçimi için tek başına yeterli değildir.
Sırada hedefli eşlenmiş kontrol/arıza pilotu ve tekrarları belli geliştirme
kampanyası, sonra model/politika dondurma ve yeni nihai kör test vardır.
RCA, kaynak/bağımlılık ve telemetri deneyleri kapsamda kalır.
