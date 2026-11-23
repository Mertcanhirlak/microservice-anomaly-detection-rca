# V2 geliştirme planı, ilk deneme

**2 Kasım eğitim/deneme tamamlandı:** Yeni `20261102-r2` kaydı ve 48 oturumluk
özellik paketi hazır. İki günlük ana ve yalnız gün 1'den öğrenen tanı paketi
20'şer modelle kaydedildi. Ayrı günler arası sağlıklı sonuç istatistiksel/yönlü
1/360, IF/birleşik 92/360 sistem yanlış alarmıdır. Ana paketin arıza duyarlılığı
henüz ölçülmedi. Sırada hedefli eşlenmiş kontrol/arıza pilotu var.
[Aşama 21](../iki_gun_egitim_asama21_2026-11-02.md) ve
[TWO_DAY_TRAINING.md](TWO_DAY_TRAINING.md) günceldir. Aşağıdaki r1 protokolü
tarihsel kayıt olarak korunur; JSON veya mevcut paketlerin üzerine yazılmaz.

**2 Kasım veri kabulü:** İkinci gün 24/24 ve otomatik hazırlama tamamlandı.
İki gerçek günde 48 sağlıklı oturum, 24 eğitim/24 doğrulama, 7.117/7.200
kullanılabilir vektör ve 3.432 fit girdisi var. Sıradaki iş ilk günün kaynak
köprüsünü koruyan yeni girdi seçkisi/protokol revizyonu, ayrı eğitim/kalibrasyon
ve ana eğitimden ayrı günler arası geliştirme denemesidir. Mevcut r1 JSON ve
modeller korunur; yeni eğitim bu kabul incelemesinde yapılmadı.
[Aşama 20](../dengeli_veri_ikinci_gun_asama20_2026-11-02.md).

**1 Kasım veri güncellemesi:** Dengeli birinci gün 24/24 koşulla hazır; eksik
1/sn eğitim kapsamı tamamlandı. Farklı gerçek gün tekrarı hâlâ gerekiyor.
Ardından yeni protokol revizyonuyla eğitim/kalibrasyon yapılacak; mevcut r1
modelleri ve kayıtlı JSON politikası korunur. [Aşama 19 sonuçları](../dengeli_veri_tamamlama_asama19_2026-11-01.md).

**Sonuç güncellemesi:** İlk karşılaştırma tamamlandı. `directional_robust`
kayıtlı geliştirme hedeflerini geçti; referans istatistiksel yöntemle aynı
kararları verdi. Birleşik aday yüksek yanlış alarmla elendi. Ayrıntılar
[aşama 16 raporunda](../v2_degerlendirme_asama16_2026-10-31.md). Model/eşikler
değişmedi; nihai kör test ve ML iyileştirmesi henüz tamamlanmadı.

**Uygulama güncellemesi:** Dört yöntem beş serviste eğitildi ve
`models/runs/20261031-v2-development-r1` altında geliştirme için sabitlendi.
[Aşama 15 raporu](../v2_egitim_asama15_2026-10-31.md) gerçek eğitim ve doğrulama
kayıtlarını içerir. Dört çiftte geliştirme değerlendirmesi sonrasında yapıldı.
Aşağıdaki planın ilk kaydı ve o tarihteki belgesi, aşama 14'ün mühürlü
`protocol-snapshot.zip` dosyasında korunur; kayıtlı JSON politikası değişmedi.

31 Ekim 2026. Bu belge ve `ml_models/v2_development.json`, **adaylar henüz
eğitilip puanlanmadan** ilk V2 karşılaştırmasını tanımlar. Mevcut veri ve V1
test sonuçları daha önce incelendi; bu çalışma kör ön kayıt veya nihai test
değildir. İlk kayıt anında plan yazılmış ve girdi hazırlığı doğrulanmıştı;
V2 modelleri henüz uygulanmamış/eğitilmemişti. Eski `ml_models/policy.json` ve donmuş V1
paketleri korunur.

## Amaç ve öğrenme yöntemi

Sağlıklı işleyişi öğrenip yeni gözlemlerde sapma arıyoruz. Isolation Forest
yalnız sağlıklı eğitim verisinde öğrenilecek; arıza etiketli bir sınıflandırıcı
eğitmeyeceğiz. İstatistiksel yöntem ve birleşik model ayrı karşılaştırılacak.
Normal veriyle öğrenme / yenilik tespiti ayrımı
[resmî scikit-learn rehberinde](https://scikit-learn.org/stable/modules/outlier_detection.html)
anlatılır. Birleşik adayın içinde açık istatistiksel kontroller de bulunduğu
raporlanacak; katkının hangi parçadan geldiği görünür olacak.

Önceki bulgular iki hipotez veriyor: gecikmenin azalması iki yönlü sapma
yönteminde gereksiz alarm üretebiliyor; eğitimde sürekli sıfır hata oranı
Isolation Forest'a hata yükselişini öğretmiyor. İlk deneme bu iki noktayı
ayrı yöntemlerle araştıracak. Daha iyi sonuç alacağımız peşinen varsayılmaz.

## Kullanılacak veri ve roller

Girdi, kabul edilmiş
`datasets/collections/20261031T084208Z-collection-development-bdac35dc-reviewed/`
seçkisidir. [Aşama 13](../veri_toplama_analizi_asama13_2026-10-31.md) kullanım
kararını ve 16. oturumun dışlanma gerekçesini içerir.

| İş | Oturumlar | Kullanım |
|---|---|---|
| Öğrenme | 6, 8, 15 | Merkez, ölçek, sabit özellik seçimi ve IF eğitimi |
| Kalibrasyon | 1, 2, 5, 7 | Yalnız sağlıklı alarm eşikleri |
| Geliştirme karşılaştırması | 3–4, 9–10, 11–12, 13–14 | Tam dört kontrol/arıza çiftiyle adayların karşılaştırılması |
| Dışlanan | 16 | Hiçbir model veya eşik için kullanılmaz |

Rastgele pencere bölmesi yapmayacağız; mevcut oturum ve süreç grupları aynı
rolde kalacak. Eğitim/doğrulama gün içinde iç içe toplanmıştır; bu ayrımı
zamanda ileriye dönük kör test diye adlandırmayacağız. Yeni testler nihai
model dondurulduktan sonra toplanacak. Ön işleme yalnız eğitimden öğrenilir;
bu ayrım [veri sızıntısı rehberiyle](https://scikit-learn.org/stable/common_pitfalls.html)
uyumludur.

## Dört yöntem

İlk denemede mevcut yedi özellik, 10 saniye pencere ve önceki 60 saniye
bağlam değişmeyecek. Yeni özellik veya geniş hiperparametre taraması yok.
Model/özellik değişikliği ile veri miktarının etkisini birbirine karıştırmadan
başlangıç karşılaştırması alacağız.

| Kimlik | Hesaplama | Araştırdığı nokta |
|---|---|---|
| `reference_robust` | Yedi özellikte en büyük mutlak dayanıklı sapma | Mevcut temel yöntemin yeni verideki referansı |
| `reference_if` | 200 ağaçlı servis başına IF, mevcut parametreler | Mevcut ML yönteminin yeni verideki referansı |
| `directional_robust` | Gecikme ve hata artışları tek yönlü; diğer özellikler mutlak sapma | Sağlıklı gecikme düşüşlerinden gelen alarmlar azalıyor mu? |
| `hybrid_if_guards` | IF kararı veya ayrı güncel gecikme/hata artışı kontrolü | IF'nin yakalayamadığı gözlenen artışlar ve eksik geçmiş durumları |

Referanslar yeni veride ayrı paketlere eğitilecek; eski V1 paketi yeniden
eğitilmeyecek. IF parametreleri ve `-score_samples` puan yönü
[resmî API belgesinden](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)
doğrulandı. Yerleşik `predict` eşiği kullanılmayacak.

Merkez ve dayanıklı ölçek yalnız aynı sağlıklı eğitim anahtarlarından
öğrenilecek. Önceki sayısal ölçek alt sınırları korunur; bunlar SLA değildir.
IF eğitimde tam sabit sütunları çıkarır. İstatistiksel kontroller sabit
sütunları korur; böylece eğitimde hep sıfır olan hata oranındaki sonraki
artış ayrıca gözlenebilir. Birleşik yöntemin IF ve kontrol puanları farklı
ölçeklerde olduğundan toplanmaz veya ortalaması alınmaz.

## Eksik gözlem ve eşik kuralları

70 eksik vektör silinmez veya sıfırla doldurulmaz. Tam vektör isteyen üç
yöntem eksikte karar vermez. Birleşik aday, geçmiş gecikme eksik olsa bile
güncel gecikme/hata değeri gerçekten gözlenmiş ve teknik olarak geçerliyse
o kontrolü çalıştırabilir. Her kontrolün kullanılabilirliği ayrıca yazılır.

Birleşik servis kararı: kullanılabilir bir başlık alarm verirse `true`;
zorunlu başlıkların tamamı kullanılabilir ve hiçbiri alarm vermiyorsa
`false`; diğer durumlarda `null`. Sistem de aynı mantıkla beş servisi
birleştirir. Kısmi bir kontrolün susması, bütün servisin sağlıklı olduğu
anlamına gelmez.

Her servis/yöntem/başlık eşiği, o başlığın geçerli sağlıklı doğrulama
puanlarının maksimumudur; karar sıkı `score > threshold`. IF ve tam vektör
yöntemleri mevcut tam vektör seçkisini kullanır. Güncel değer kontrollerinin
kalibrasyonu, geçmiş eksik olsa da o güncel değerin geçerli olduğu doğrulama
pencerelerini kapsar. Başlık başına gerçek gözlem sayıları kaydedilir.
Arızalı geliştirme puanları eşik seçimine girmez. Doğrulamada sıfır alarm
bu kuralın sonucu olabilir; bağımsız başarı veya gelecekte yanlış alarm
garantisi sayılmaz.

## Uygulama sırası ve ölçülecek sonuçlar

1. Plan/seçki hash'leri, rol ayrımı ve deney kilitleri kontrol edilecek.
2. Ayrı V2 uygulaması ve anlamlı yapay örnek testleri yazılacak: sabit hata
   sütunu, tek yönlü gecikme, eşitlik sınırı, eksik başlık ve sızıntı engelleri.
3. Beş serviste dört yöntem eğitilecek; yalnız sağlıklı doğrulama ile eşikler
   belirlenecek. Bütün aday parametreleri ve eşikleri birlikte mühürlenecek.
4. Dört geliştirme çiftinin her servis-penceresi için tahmin üretilecek.
   Etiketler tahminlerden sonra değerlendirmeye katılacak.
5. Oturum bazında yanlış alarm, arıza aralığında alarm, karar verilemeyen
   pencere, enjeksiyon öncesi alarm ve olay zamanındaki ilk alarm fırsatı
   birlikte raporlanacak. Toparlanma `recovery_unknown` kalacak.

Müdahale yapılan servisi diğer servisler için sağlıklı/anormal etiketi
gibi kullanmayacağız. Bu aşamada kök-neden sıralaması başarısı ölçülmez.
Olay zamanındaki pencere gecikmesi gerçek çevrimiçi teslim gecikmesi değildir.

İki aday için önceden yazılmış **geliştirme hedefleri**: karar verilebilen
sağlıklı pencerelerde en çok %5 yanlış alarm; hem sağlıklı hem pozitif
pencerelerde en az %90 karar kapsamı. Sağlıklı payda, bütün kontrol
pencereleri ve arıza oturumlarının enjeksiyon öncesi pencereleridir.
Bu sayılar mühendislik hedefidir; istatistiksel güvence değildir.

Koşulları sağlayan adaylar önce enjeksiyon öncesinde alarm vermeden
yakaladıkları arıza oturumu sayısına, ardından oturum başına ortalama pozitif
alarm oranına göre karşılaştırılacak. Kararsız pozitifler paydada kalır.
Devamındaki eşitlik kuralları JSON'da sabittir. Hiçbiri geçmezse sonuç
`no_qualifying_candidate` olacak; hedefleri veya eşikleri aynı raporda
değiştirerek kazanmış aday üretmeyeceğiz. Dört yöntemin tamamı raporlanacak.

## Sonraki veri toplama ve iş paylaşımı

Bu veriyle ilk geliştirme başlayabilir. Nihai V2 dondurmadan önce eksik
**1 istek/sn, okuma ağırlıklı sağlıklı eğitim** ve farklı günlerden tekrarlar
tamamlanacak. 16. oturum veya doğrulama oturumu bunun yerine kullanılmaz.
Yeni eğitim verisi eklendiğinde yeni sürüm kaydıyla tüm eğitim/kalibrasyon
yeniden yapılır; önceki geliştirme raporu korunur.

Kod, testler, eğitim, karşılaştırma ve kayıt yönetimini asistan hazırlayacak.
Öğrenci, sonraki veri toplama paketini uygun bilgisayar koşullarında
çalıştıracak; danışman/teslim takvimi ve deney yorumlarını sahiplenmeye devam
edecek. Bu adımda yeni bir uzun toplama başlatılmadı.

Nihai model/politika dondurulduktan sonra yeni sağlıklı ve arızalı kör test
toplanacak. Kaynak sıralaması, kaynak/bağımlılık arızaları ve eksik telemetri
deneyleri sonraki kapsam olarak korunur.
