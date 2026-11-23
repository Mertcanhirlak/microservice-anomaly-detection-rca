# Aşama 21 — İki günlük yeni eğitim ve günler arası deneme

2 Kasım 2026. **20261102-r2 protokolü kaydedildi, iki ayrı 20 modellik paket
eğitildi ve günler arası sağlıklı geliştirme değerlendirmesi tamamlandı.**
Önceki dört yöntemin matematiği ve hiperparametreleri, yedi özellik, 10 saniye
pencere/60 saniye geçmiş ve maksimum sağlıklı kalibrasyon puanı eşiği korundu.
Yeni veri toplama başlatılmadı. Bu paketler geliştirme için sabitlenmiştir;
nihai model/politika dondurması ve kör test henüz yapılmadı.

## Kayıt ve veri seçkisi

Yeni girdi `BankBackend-API/datasets/collections/20261102-balanced-two-day-r2/`.
İki günlük doğrulanmış özellikler değişmeden aktarılır; 48 kayıt, 24 eğitim,
24 doğrulama ve 24 süreç grubu korunur. 7.200 servis-penceresinin 7.117'si
skorlanabilir, 3.432'si fit'e uygundur. Eksikler doldurulmaz. İlk günün 16+8
kaynak köprüsü ve eski 17'nin dışlanması kaynak bağlarında açıkça kaydedildi.
Genel kohort kabul kuralı değişmedi; önceden ölçülmüş 194 kaynak dosyası aynı.

Girdi, yeniden üretilmiş ham Parquet yerine sayısal özellikleri ve iki
eğitim grafını içeren ayrı bir paket şemasıdır. Önceki günlük hazırlama
klasörleri korunur. Kimlik, tarih, senaryo ve etiketler sayısal izin listesine
katılmaz. Bütünlük kontrolü bile eğitim sırasında tutulmuş sayısal X'i
materialize etmeden, matrisin anahtar sütunlarıyla yapılır.

Protokol: `validation/two-day-protocol/20261102-r2/`.
Kayıt İstanbul saatiyle **19:39:16**; ana paket 19:40:25, günler arası paket
19:41:43'te sabitlendi. İlk ayrı değerlendirme 19:42:56'da başladı. Böylece
iki paketin de bütün parametre ve eşikleri ilk değerlendirmeden önce sabitti.

Kayıt manifesti SHA256:
`5f4b85912c632f81807b6a3e66e8cf56c9bf98573e061d9f9facc3dbb7a0731e`.
Girdi manifesti SHA256:
`3362c28f3094a0c211a7fd7d2a09749f8f5d953626453bfea4c2efcd94d09bc3`.

## Eğitimler

| Paket | Eğitim | Sağlıklı kalibrasyon | Graf | Modeller |
|---|---:|---:|---|---:|
| İki günlük ana paket (`joint`) | 3.432 vektör / 24 oturum | 3.567 vektör / 24 oturum | Yalnız 24 eğitim kaydı | 20 |
| Günler arası tanı (`cross_day`) | 1.706 vektör / gün 1'in 12 eğitim kaydı | 1.767 vektör / gün 1'in 12 doğrulaması | Yalnız gün 1'in 12 eğitim kaydı | 20 |

Ana paket:
`BankBackend-API/models/runs/20261102-v2-two-day-r2`.
Günler arası paket:
`BankBackend-API/models/runs/20261102-v2-cross-day-r2`.

Ana pakette Hesap/Müşteri/Gateway için 696'şar, Risk/Transfer için 672'şer
eğitim girdisi kullanıldı. Kalibrasyon sayıları sırasıyla 720, 720, 720,
707, 700. Her servis dört yöntemde aynı tam eğitim anahtarlarını kullanır;
guard başlıkları kendi geçerli güncel doğrulama gözlemleriyle kalibre edilir.
İkinci günün eğitim kayıtları günler arası tanı denemesine girmez.

## Günler arası sağlıklı sonuç

Yalnız birinci günden öğrenen/kalibre edilen paket, ikinci günün 12 ayrı
doğrulama oturumunda değerlendirildi. Altı süreç grubu, 1.800 servis-penceresi,
7.200 yöntem tahmini ve yöntem başına 360 sistem-penceresi var. Ölçüm
aralıklarının toplamı bir saattir; gün içine yayılmış kayıtlar tek kesintisiz
bir saatlik üretim gözlemi veya bağımsız 360 deney değildir.

| Yöntem | Yanlış-pozitif pencere / 360 | Yanlış alarm | Alarm bölümü | Karar kapsamı |
|---|---:|---:|---:|---:|
| `reference_robust` | 1 | %0,28 | 1 | %100 |
| `reference_if` | 92 | %25,56 | 12 | %100 |
| `directional_robust` | 1 | %0,28 | 1 | %100 |
| `hybrid_if_guards` | 92 | %25,56 | 12 | %100 |

İstatistiksel referans ve yönlü yöntem bütün servis ve sistem kararlarında
aynı sonucu verdi. IF ile birleşik yöntem de bütün servis kararlarında
aynıydı; bu denemede guard başlıkları IF'nin ötesinde alarm eklemedi.
İstatistiksel tek yanlış alarm Hesap servisindedir.

IF'nin servis başına yanlış-pozitif sayıları Hesap 62, Müşteri 82, Gateway 77,
Risk 0, Transfer 75. Aynı anda farklı servisler alarm verebildiğinden bu
sayılar sistemdeki 92'ye toplanmaz. 92 sistem alarmının 84'ü üç oturumdadır:
10/sn dengeli (30/30), 10/sn yazma ağırlıklı (30/30), 4/sn yazma ağırlıklı
(24/30). Bunlar teknik olarak geçerli sağlıklı koşullardır ve seçkide tutulur.

Puanlama sonrası betimsel tanıda bu pencerelerin bir kısmında CPU ve geçmiş
gecikme değerleri ilk gün eğitim aralığını aşıyor. Örneğin Gateway'in IF
alarmı verdiği 77 pencerenin 40'ında geçmiş gecikme eğitim maksimumunun
üzerinde. Bu ilişki nedensel özellik atfı veya arıza kanıtı değildir; farklı
gün, istek tohumları, süreç koşulları ve çalışma yükleri birlikte değişir.
Bu aşamada eşik, sütun veya hiperparametre ayarlanmadı.

## Sonucun anlamı ve sıradaki iş

Günler arası sonuç, iki günlük ana modelin bağımsız performans ölçümü
değildir. Ana model ikinci gün doğrulamasını kalibrasyonda kullanmıştır;
aynı veride sıfır alarm görülmesi başarı kanıtı olmaz. Arıza duyarlılığı,
tespit gecikmesi ve kök neden doğruluğu henüz ölçülmedi. Sağlıklı referans
hedefini geçen istatistiksel aday da bu nedenle nihai yöntem seçilmedi.

Sırada iki günlük ana paket için önceden tanımlanmış eşlenmiş kontrol/arıza
geliştirme pilotu var. Yeni kontrollerde IF'nin hassas olduğu 10/sn dengeli,
10/sn yazma ağırlıklı ve 4/sn yazma ağırlıklı koşullar temsil edilmeli.
Kontrolü eğitim/kalibrasyona geri katmadan aynı iş yüküyle arızalı eşini
ölçmek, ana paketin normal koşullara ve arızaya tepkisini birlikte gösterecek.
Teknik pilot sonrasında tekrarları belli kampanya planlanacak. IF'ye yönelik
özellik/yük koşullama veya eşik değişikliği gerekirse ayrı yeni protokol
revizyonu gerekir; r2 sonuçları sabit referans olarak kalır.

## Doğrulama ve kanıt

14 yeni test dahil **97 test geçti**: 59 model, 38 veri. Kayıt/rol/sızıntı,
guard erişilebilirliği, eksik kararlar, yeniden yazma engeli ve ölü sahip
kurtarması sınandı. Gerçek kayıtlarda ayrıca 40 tek-pencere tahmini mevcut
API ile yeniden hesaplanıp toplu sonuçlarla aynı bulundu. Modelleri açmadan
yapılan dosya/mühür/provenans doğrulamaları da geçti.

Önceki 150 kanıt dosyası, V1'in 13 ve V2'nin 14 korunan dosyası aynı.
Deney kilitleri yok; yeni servis veya trafik başlatılmadı.

Kanıtlar `validation/two-day-training-20261102/` içinde: `verification.json`,
`artifact-hashes.json`, `tests.json`, `completion.json`, `evidence.zip`.
Betimsel ek tanı `descriptive-diagnostics.json` ve kendi `diagnostics-seal.json`
dosyasında ayrıca saklanır. 55 dosyalı eğitim/değerlendirme arşivi SHA256:
`e766bd8aebcd034801a7bd214ef3127bd51d7c1a67e16949cb8b83d707575ed5`.

Komutlar ve yöntem sınırları:
[TWO_DAY_TRAINING.md](BankBackend-API/TWO_DAY_TRAINING.md).
