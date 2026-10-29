# Aşama 7 — Sağlıklı tekrarlar ve yeni eğitim/doğrulama

28 Ekim 2026; son güncelleme 29 Ekim 2026. **Aşama tamamlandı:** ayrı yeni çalışmada 12/12 sağlıklı oturum geçti; 10.800 ölçüm isteği başarılı. Yeni ortak veri, özellikler ve 10 donmuş model üretildi. Her serviste 102 eğitim/108 doğrulama penceresi var. Yeni test henüz toplanmadı veya değerlendirilmedi; yanlış alarm sorununun düzeldiği iddia edilmiyor. 28 Ekim kısmi çalışması ayrı korunuyor.

Önce [aşama 6 raporu](model_asama6_2026-10-28.md) ve deney kuralları okundu. Önceki testteki yanlış alarmlara göre eşik değiştirilmedi. Algoritma ve yedi özellik aynı tutularak yeni sağlıklı kayıtların kapsamı genişletiliyor.

- [Tasarım ve çalıştırma rehberi](BankBackend-API/HEALTHY_REPEATS.md).
- Ön kayıt: `BankBackend-API/experiments/studies/20261028T160815Z-healthy-repeats/study.json`.
- 12 oturum: 6 eğitim, 6 doğrulama. Her trafik/bölmede bir yeni başlatılmış ve bir devam eden süreç koşulu.
- 6 uygulama yaşam döngüsü grubu: eğitim ve doğrulama arasında süreç paylaşımı yok. Aynı gruptaki iki oturum ilişkili olabilir; aynı host/gün ortak etkisi korunur.
- 90 saniye ısınma + 180 saniye ölçüm; yalnız trafik 54 dakika. Plan: 10.800 ölçüm ve 5.400 ısınma isteği.
- Yeni testler bu aşamada toplanmıyor. Sonraki altı sağlıklı test için trafik/koşul/tohumlar önceden ayrıldı; modeller dondurulduktan sonra farklı süreç gruplarında alınacak.

Deney motoru 90 saniyelik ısınmayı destekleyecek şekilde genişletildi. Toplama öncesinde 17 deney motoru/tasarım, 33 veri/özellik ve 12 model testi, toplam **62 Python testi geçti**. Yeni tasarım denge/maliyet/plan değişikliği kontrollerini içerir. Kaynak/görüntü/yaşam döngüsü değişikliği veya ilk kalite hatasında çalışma durur; başarısız kayıt korunur.

Veri toplama sırasında banka ekranından işlem, başka test/derleme/model analizi ve kaynak değişikliği yapılmamalı. Çalışma kesilirse otomatik devam yok; deney kilidi ve kurtarma rehberi incelenir.

## 29 Ekim kesinti kontrolü ve kurtarma

Denetleyici süreç artık çalışmıyordu; Docker kapalıydı. Çalışma manifesti eski `running` durumunda, üçüncü oturum kilidi ise 28 Ekim 16:26 UTC kalp atışında kalmıştı. İlk iki kayıt yeniden çevrimdışı doğrulandı:

| Oturum | Bölme / koşul | Ölçüm isteği | p95 | Sonuç |
|---|---|---:|---:|---|
| 1 | Eğitim, yeni süreçler, 1 istek/sn | 180 | 94 ms | Bütünlük ve kalite geçti |
| 2 | Eğitim, aynı süreçler, 4 istek/sn | 720 | 156 ms | Bütünlük ve kalite geçti |

İlk iki oturum toplam **900 başarılı ölçüm isteği**, sıfır gönderici kaybı. Bunlar ayrı trafik oturumları olsa da **aynı tek uygulama yaşam döngüsü grubuna** aittir; tamamlanmış 12 oturumluk çalışma yerine geçmez.

Üçüncü oturum `20261028T162153Z-repeat-03-validation-4rps-a5f22726`, standart `recover` komutuyla `recovered_partial` olarak saklandı. Bütünlük kontrolü geçti; kalite başarısızlığı beklenen biçimde `request_plan_not_fully_observed`, `prometheus_snapshot_missing`, `session_did_not_finish_normally` gerekçelerini taşıyor. Bu kayıt eğitim/doğrulama verisi olarak kullanılmaz.

Kurtarma yalnız oturuma ait iki hesabı ve ilişkili 623 olayı temizledi; deney kilidi kalktı. Hesap DB'si tekrar 3 hesap, 1 seed hareketi, 0 transfer makbuzu ve 0 outbox kaydına döndü. Kanıt: [recovery-20261029.json](validation/healthy-repeats/recovery-20261029.json). Çalışma manifesti özgün tasarımı ve tamamlanan iki kaydı koruyarak `interrupted` olarak düzeltildi. İlk modeller/testler değiştirilmedi; yeni model veya yeni test sonucu üretilmedi.

## Sonraki başlangıç

Kesinti kontrolündeki karar: kısmi çalışma otomatik devam ettirilmedi, yeni bir ön kayıt oluşturuldu. Aşağıdaki 29 Ekim tam çalışma bu kararı uygular; **bu 12 oturumu yeniden toplamak gerekmez**. Önceki iki başarılı kayıt ayrı geliştirme kanıtı olarak korunur.

## 29 Ekim yeni çalışma

Kullanıcının devam isteği üzerine aynı tasarımla `BankBackend-API/experiments/studies/20261029T065158Z-healthy-repeats/` ön kaydı oluşturuldu. Eski çalışma dosyalarına ekleme yapılmadı. Yeni çalışma **29 Ekim 09:53–11:03 Türkiye saati** arasında tamamlandı; trafik 54 dakika, hazırlık/yeniden başlatma/aktarımıyla toplam yaklaşık 69 dakika.

| Oturum | Bölme | Koşul | İstek/sn | Ölçüm isteği | p95 |
|---|---|---|---:|---:|---:|
| 1 | Eğitim | Yeni süreçler | 1 | 180 | 140 ms |
| 2 | Eğitim | Aynı süreçler | 4 | 720 | 172 ms |
| 3 | Doğrulama | Yeni süreçler | 4 | 720 | 172 ms |
| 4 | Doğrulama | Aynı süreçler | 10 | 1.800 | 110 ms |
| 5 | Eğitim | Yeni süreçler | 10 | 1.800 | 141 ms |
| 6 | Eğitim | Aynı süreçler | 1 | 180 | 157 ms |
| 7 | Doğrulama | Yeni süreçler | 1 | 180 | 172 ms |
| 8 | Doğrulama | Aynı süreçler | 4 | 720 | 172 ms |
| 9 | Eğitim | Yeni süreçler | 4 | 720 | 172 ms |
| 10 | Eğitim | Aynı süreçler | 10 | 1.800 | 156 ms |
| 11 | Doğrulama | Yeni süreçler | 10 | 1.800 | 157 ms |
| 12 | Doğrulama | Aynı süreçler | 1 | 180 | 203 ms |

**Tüm oturumlar geçti:** 10.800 ölçüm isteği HTTP 200; sıfır gönderici kaybı. Isınmayla birlikte 16.200 planlı istek. Oturum mutabakatı, iz/metrik kapsamı, Collector, ham arşiv, kaynak/görüntü ve temizleme kontrolleri geçti. Bu p95 değerleri istemcinin HTTP süresidir; model puanı veya servis medyan gecikmesi değildir.

## Güncel çıktı ve kabul

- **Ortak veri:** `BankBackend-API/datasets/prepared/20261029-repeats-v1`, `telemetry-common/1.1`; yalnız bu çalışmanın 12 Bank oturumu. **206.583 metrik noktası, 216.810 span**. RCAEval katalog erişimi doğrulandı; hazır telemetri ve eski pilotlar bu eğitim seçkisine karıştırılmadı.
- **Özellik:** `BankBackend-API/datasets/features/20261029-repeats-v1`, `telemetry-features/1.1`; **11.880 uzun özellik satırı ve 1.080 servis-pencere**. 1.080 pencerenin tamamı skorlamaya uygun; geçmiş/kalite nedeniyle karar dışı pencere yok. 90 saniyelik ön kayıt bu çalışmada başlangıç geçmiş eksikliğini giderdi. Bu hâlâ olay zamanı sözleşmesidir; gerçek teslim gecikmesi ölçümü değildir.
- **Donmuş model:** `BankBackend-API/models/runs/20261029-bank-repeats-v1`; beş servis × iki yöntem = **10 model**. Her serviste **102 eğitim ve 108 doğrulama penceresi**. Eğitim oturumlarının son penceresi önceki kesin sınır kuralıyla hâlâ dışarıda; 6 × 17 = 102. Her rol altı oturum/üç uygulama yaşam döngüsü grubudur; 102/108 bağımsız deney sayısı değildir.
- **Kabul:** [acceptance-20261029-v1.json](validation/healthy-repeats/acceptance-20261029-v1.json) geçti. İşleme kodu kopyası yanında `.sources.zip` olarak, hash'i kabul raporunda korunur. Eğitim/doğrulama yükleyicileri, kaynak bütünlüğü, nedensellik, model hash/sürümü ve DB temizliği doğrulandı. Özelliklerde gelecek gözlem ihlali sıfır. Eğitim grafı yalnız altı yeni eğitim oturumundan üretildi.

Model politikası ilk prototiple **birebir aynı**: yedi özellik, yalnız eğitimden medyan/robust ölçek, IF için yalnız eğitimde sabit sütun seçimi, 200 ağaç ve aynı tohum, ayrı sağlıklı doğrulamanın maksimum puanını aşma eşiği. Yeni modellerde değişenler veri ve bu veriden öğrenilen istatistik/eşiklerdir. Açılmış eski testlere göre yöntem/parametre araması yapılmadı. Model paketleri test X ve etiketi okunmadan donduruldu; yeni özellik çıktısında test oturumu sayısı sıfır.

## Gerçek yaşam döngüsü ve test denetimi

Ölçüm bittikten sonra eklenen çevrimdışı `ml_data/repeat_context.py`, plan etiketlerinin yanında gerçek başlama zamanlarını kontrol eder: her oturum öncesi/ölçüm başlangıcı/sonrasında aynı beş süreç; yeni grupta beşinin de değişmesi; devam oturumunda bir öncekiyle aynı kalması; aynı uygulama görüntüleri ve rol ayrımı. **Altı grup ve altı devam çifti doğrulandı; eğitimde üç, doğrulamada üç grup.** Ölçüm kaynakları değiştirilmedi; bu ek denetim yalnız kaydedilmiş bağlamı okur.

24 Windows/Docker bağlam kaydı var; 24 CPU anlık gözlemi erişilebilir. CPU yükü anlık gözlemlerde %13–57 aralığında. Bu sürekli ölçüm değildir; ölçüm sırasındaki bütün arka plan etkilerinin bilindiği veya kontrol edildiği anlamına gelmez. Aynı bilgisayar/gün ve ortak DB/Redis koşulları sürer.

Yeni dört yaşam döngüsü testiyle birlikte **veri katmanının 37 testi bu aşamada geçti**. 17 deney/tasarım + 12 model testinin önceki toplama öncesi geçmişi korunur; hepsi bugün tekrar çalıştırılmış gibi sunulmaz. Yeni model ve ortak/özellik verisinin gerçek dosya kabulü geçti. `git diff --check` geçti. C# uygulama değişmedi; .NET/HTTP kabul paketi bu adımda tekrar çalıştırılmadı. Commit/push yok.

Son DB durumu: 3 hesap, 1 seed hareketi, 0 transfer makbuzu, 0 outbox; 3 aktif müşteri; 0 risk alarmı/işlenmiş olay. Deney kilidi yok; eski kısmi oturumlar ve ilk modeller korunuyor.

## Bulguların anlamı ve sıradaki iş

Sağlıklı değişkenlik hâlâ görülüyor: Hesap servisinin oturum içi pencere medyan gecikmelerinin medyanı yeni eğitim oturumlarında yaklaşık **27,64–60,46 ms**, doğrulamada **26,99–67,79 ms**. Önceki daha dar eğitim başlangıcına göre farklı sağlıklı koşullar kapsandı; değişimin teknik sebebi veya yanlış alarmın düzeldiği bu sayılardan çıkarılmaz. Doğrulama maksimumu kuralıyla doğrulamada alarm olmaması kuralın sonucudur, test başarısı değildir.

**Sonraki somut aşama:** dondurulmuş yeni modeller için önceden ayrılan altı sağlıklı kör testi, farklı süreç gruplarında 1/4/10 trafik/başlatma koşullarıyla toplamak; yanlış alarmı ve karar kapsamını oturum/grup bazında ölçmek. Bu altı testin tasarımı/tohumları yeni çalışma manifestindeki `reserved_healthy_test` alanında var ve henüz kullanılmadı. Arıza testleri ve sonra kaynak baskısı/bağımlılık/telemetri kaybı kapsamı ayrıca genişletilecek.

**Sonraki kod işi:** mevcut `evaluate` komutu modelin eğitimde bağlandığı aynı özellik manifestini bekler; bu manifestte test yoktur. Yeni kör test için ayrı, değişmez bir test özellik çıktısı alabilen değerlendirme girişi eklenmeli; eğitim özellik manifesti ve model dosyaları değiştirilmemeli, model yeniden eğitilmemeli. Test özellik politikası/şeması eşlenmeli, yaşam döngüsü/oturumlar eğitim-doğrulamadan ayrılmalı, tahminlerden sonra etiketler birleştirilmeli. Mevcut `evaluate` komutuyla boş test çıktısı üretmek başarı sayılmaz. Tamamlanan bu 12 eğitim/doğrulama oturumu yeniden toplanmaz.
