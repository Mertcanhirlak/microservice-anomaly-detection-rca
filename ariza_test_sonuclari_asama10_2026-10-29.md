# Aşama 10 — Donmuş modellerle gecikme ve hata test sonuçları

29 Ekim 2026. **Altı oturum tamamlandı; teknik kabul geçti.** Mevcut
istatistiksel yöntem arızayla kesişen 36 pencerenin tamamında alarm verdi,
sağlıklı ön bölümde 12/36 yanlış alarm üretti. Isolation Forest arıza sırasında
alarm üretmedi: 19 pozitif pencerede negatif karar, 17'sinde karar verememe;
sağlıklı ön bölümde 1/36 yanlış alarm. **Bu sonuçla IF başarılı bir arıza
algılayıcısı olarak sunulamaz; temel yöntemin de yanlış alarm sorunu sürüyor.**

Modeller, ölçekler, eşikler ve özellik politikası değiştirilmedi. Yeni veriden
fit/kalibrasyon veya test sonucuna göre yöntem seçimi yapılmadı. Sonuçlar
iyileştirilmeden kaydedildi; bu altı oturum artık açılmış test kanıtıdır.

## Gerçek toplama

Özgün çalışma: `BankBackend-API/experiments/studies/20261029T125927Z-fault-forward`.
İlerleme ayrı `collection.json` dosyasında `completed`, 6/6; özgün `study.json`
SHA-256 değeri aynı: `1cb722d2ddf9a7866df4dfda9c855d85625cc92772a412c2c95de18ad4ab24d6`.

Toplama **29 Ekim 16:44:56–17:25:34 Türkiye saati** arasında, yaklaşık
40 dakika 38 saniyede bitti. Ön kayıttaki 33 dakika trafik, yeniden başlatma,
hazırlık, telemetri boşaltma/dışa aktarım ve kapanış kontrolleriyle tamamlandı.
Her oturum: 90 s ısınma + 60 s sağlıklı ölçüm + 60 s arıza + 120 s toparlanma.
Karışım %60 transfer/%25 bakiye/%15 geçmiş; aynı hızdaki iki müdahale aynı
planlı işlem dizisiyle, her oturum beş yeni uygulama süreciyle çalıştı.

| Sıra | Müdahale | İstek/sn | Ölçüm isteği | HTTP 200 | Planlı 503 | İstemci p95 | Receipt hit |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | Hesap +700 ms | 1 | 240 | 240 | 0 | 922 ms | 60 |
| 2 | Transfer 503 | 4 | 960 | 820 | 140 | 46 ms | 140 |
| 3 | Hesap +700 ms | 10 | 2.400 | 2.400 | 0 | 766 ms | 600 |
| 4 | Transfer 503 | 1 | 240 | 199 | 41 | 78 ms | 41 |
| 5 | Hesap +700 ms | 4 | 960 | 960 | 0 | 766 ms | 240 |
| 6 | Transfer 503 | 10 | 2.400 | 2.031 | 369 | 94 ms | 369 |

Toplam **7.200 ölçüm isteği: 6.650 HTTP 200 ve 550 planlı HTTP 503**; sıfır
gönderici kaybı ve beklenmeyen HTTP sonucu. Isınmayla **9.900 planlı istek**
gözlendi. 503'ler müdahale kapsamındaki transferlere aitti; her hata
oturumunun receipt hit sayısı gözlenen 503 sayısıyla eşleşti. Gecikme
oturumlarının ölçüm isteklerinin tamamı HTTP 200 oldu. İstemci p95 değerleri
bütün ölçümün yanıt süreleridir; modelin servis p50 özelliği veya alarm
gecikmesi değildir. Hızlı 503 yanıtı düşük p95 ile birlikte görülebilir.

Altı gerçek test yaşam döngüsü grubu; geçmiş eğitim/doğrulama ve sağlıklı
testin süreç kimlikleri ve yakalama aralıklarıyla çakışma yok. Eğitimdeki
uygulama görüntüleri, özellik kodu/şeması/politikası aynı; test model
dondurulduktan sonra toplandı. 12 host/Docker anlık kaydı mevcut, bu
noktalardaki CPU yükü %12–53; sürekli yük ölçümü veya nedensel açıklama değildir.

## İki yöntemin sistem sonuçları

Her yöntem için 144 sistem penceresi: **36 sağlıklı ön bölüm, 36 müdahaleyle
kesişen ve 72 toparlanma**. Toparlanma `recovery_unknown` olarak ikili
başarı/yanlış alarm hesabının dışında tutuldu.

| Ölçüt | İstatistiksel temel yöntem | Isolation Forest |
|---|---:|---:|
| Arızayla kesişen pencere | 36 | 36 |
| Bu pencerelerde alarm | **36** | **0** |
| Alarm vermeyen, karar verilmiş pozitif | 0 | **19** |
| Karar verilemeyen pozitif | 0 | **17** |
| Tüm pozitifler içinde alarm oranı | 36/36 | 0/36 |
| Pozitif karar kapsamı | 36/36 | 19/36 (%52,78) |
| Sağlıklı ön bölümde yanlış alarm | **12/36 (%33,33)** | **1/36 (%2,78)** |
| Müdahale sırasında en az bir alarm veren oturum | 6/6 | 0/6 |
| Ön bölümde zaten alarm veren oturum | 3/6 | 1/6 |

Bu sayılar 36 bağımsız arıza deneyi anlamına gelmez; **altı oturum ve altı
süreç grubu** vardır. Kararsız pozitifler çıkarılıp IF'nin başarısı daha iyi
gösterilmedi; 19 kararın tümü negatif, kalan 17 pencere kararsızdır. Temel
yöntemin üç oturumda müdahaleden önce de alarm vermesi, müdahale sırasında
alarm bulunmasını tek başına iyi ayırt edicilik veya nedensel tespit kanıtı
olarak yorumlamayı engeller. Genel doğruluk/%100 başarı iddiası yapılmaz.

| Müdahale/hız | Temel: alarm/pozitif | Temel: ön bölüm yanlış alarm | IF: alarm / negatif karar / kararsız pozitif | IF: ön bölüm yanlış alarm |
|---|---:|---:|---:|---:|
| Hesap gecikmesi, 1 | 6/6 | 4/6 | 0 / 6 / 0 | 1/6 |
| Hesap gecikmesi, 4 | 6/6 | 0/6 | 0 / 6 / 0 | 0/6 |
| Hesap gecikmesi, 10 | 6/6 | 0/6 | 0 / 6 / 0 | 0/6 |
| Transfer hatası, 1 | 6/6 | 6/6 | 0 / 0 / 6 | 0/6 |
| Transfer hatası, 4 | 6/6 | 2/6 | 0 / 0 / 6 | 0/6 |
| Transfer hatası, 10 | 6/6 | 0/6 | 0 / 1 / 5 | 0/6 |

Temel yöntemin ilk müdahale alarmı her oturumda **10 s**; mevcut tanımdaki
ilk skorlama fırsatı da 10 s. Bu, olay zamanı pencere sonu eksi planlanan
müdahale başlangıcıdır; uçtan uca çevrimiçi algılama gecikmesi değildir.
IF'nin müdahale alarmı olmadığı için alarm gecikmesi `null` kalır. Hiçbiri
kaynak servis sıralaması doğruluğu olarak değerlendirilmedi.

Temel yöntemde Gateway ve Transfer, 36 pozitif pencerenin tamamında alarm
verdi; Hesap 18'inde alarm verdi. Alarmın birden çok serviste görülmesi,
kaynağın doğru yerelleştirildiği anlamına gelmez; yayılım ve kaynak sıralaması
ayrı araştırma hedefidir.

## Kayıp karar ve IF alarm yokluğu incelemesi

**Risk gözlemleri:** 720 ayrı servis-pencere vektörünün 685'i skorlanabildi;
35 kullanılamayan vektörün tamamı Risk'e aitti. İki yöntemle 1.440 tahmin
satırının 1.370'i skorlandı, 70'i `null`. Bu sayılar bağımsız örnek sayısını
iki katına çıkarmaz.

Transfer hata oturumlarında bağımlı çağrıların azalmasıyla 17 pozitif
pencerede Risk giriş izi yoktu; `trace_latency_p50_seconds` ve
`trace_error_fraction` üretilemedi. Bunların 14'ünde geçmiş gecikme özelliği
de eksikti. Toparlanmadaki 18 pencerede ise güncel izler dönmüşken önceki
60 saniyelik gecikme geçmişi henüz tamamlanmamıştı. Eksikler sıfırla
doldurulmadı. IF'de başka servis de alarm vermeyince bu 17 pozitif sistem
kararı `null` kaldı; temel yöntemde gözlenen diğer servis alarmları sistem
alarmı vermeye yetti. Bu kayıp kararlar Collector veri kaybı iddiası değildir;
oturumların genel telemetri/iz kökü/aktarımı kalite kontrolleri geçti.

**IF puan/eşik ilişkisi:** Hesap gecikmesinin 18 pozitif penceresinde güncel
servis p50'si **719,1–816,8 ms** idi; aynı özelliğin fit'e giren 102 eğitim
penceresindeki aralığı **21,2–69,5 ms**. Buna rağmen kaydedilmiş IF puanları
**0,5947–0,6530**, donmuş Hesap eşiği **0,6593** altında kaldı; skorlar
hesaplanmıştı, alarm koşulu aşılmadı. Hata oranı sağlıklı eğitimde sabit
olduğu için IF'nin kullanılan altı sütununa dahil değildi. Test için sütun
eklenmedi veya eşik düşürülmedi. Bu gözlemler yalnız başına eşik, model
yapısı ve özellik seçiminin ayrı nedensel payını belirlemez.

**Temel yöntemin yanlış alarmları:** Servis düzeyinde 3 Hesap alarmında en
büyük mutlak ölçekli sapma güncel p50 gecikmesi; 11 Risk alarmında geçmiş
p50 gecikmesiydi. Bazı servis alarmları aynı sistem penceresine denk
geldiğinden toplam 14 servis alarmı, 12 sistem yanlış alarmıdır. Bu,
kaydedilmiş skorun açıklamasıdır; altta yatan donanım/GC/işletim sistemi
sebebi ölçülmüş sayılmaz. [Salt okunur tanı kaydı](validation/fault-runtime/diagnostic-20261029-v1.json)
model/özellik/tahmin hash'lerine bağlanır; yeni eğitim veya kalibrasyon yapmaz.

## Dosyalar ve bütünlük

- **Ortak veri:** `BankBackend-API/datasets/prepared/20261029-fault-v1`;
  yalnız altı Bank/test oturumu, **119.623 metrik noktası ve 125.528 span**.
- **Özellik:** `datasets/features/20261029-fault-v1`; 7.920 uzun özellik,
  720 servis-pencere/matris satırı. Gelecek gözlem ihlali sıfır; fit girdisi
  ve testten üretilmiş eğitim grafı yok.
- **Değerlendirme:** `models/runs/20261029-fault-test-v1`; tahminler,
  `evaluation.json`, hash'li manifest ve değerlendirme kaynak ZIP'i.
  Kullanılan model `models/runs/20261029-bank-repeats-v1` olarak kaldı.
- **Teknik kabul:** [results-20261029-v1.json](validation/fault-runtime/results-20261029-v1.json)
  ve kaynak ZIP'i; işleme denemesi `completed`. Model/özellik/görüntü
  bağları, altı oturum, 7.200 istek ve 1.440 tahmin doğrulandı. Kabulün
  geçmesi model başarımı onayı değildir.
- **Tamamlanma kontrolü ve küçük kanıt arşivi:**
  [completion-20261029-v1.json](validation/fault-runtime/completion-20261029-v1.json),
  [collection-evidence-20261029-v1.zip](validation/fault-runtime/collection-evidence-20261029-v1.zip).
  Büyük ham telemetri yerel deney klasörlerinde korunur; küçük arşiv bunların
  tamamını içermez. Kaynak manifest/mühürleri ve değerlendirme/tanı kayıtlarını içerir.
- **Kod doğrulaması:** Toplama öncesi geçen 106 Python testiyle aynı kod
  kullanıldı; ölçüm boyunca kod/test/derleme/analiz yapılmadı. Bu adımda
  model/politika/kod düzeltmesi yapılmadığı için test paketi tekrar çalıştırılmadı.

Son DB: 3 hesap/1 seed hareketi/0 makbuz/0 outbox; 3 aktif müşteri;
0 risk alarmı/işlenmiş olay. Paket ve oturum kilitleri bırakıldı. Önceki
sağlıklı test ve ilk model sonuçları ayrı tarihsel kanıt olarak korunur.

## Sonraki öncelik

**V2 geliştirme ve değerlendirme protokolü:** IF'nin bu yapılandırmayla arıza
yakalama yetersizliğini ve temel yöntemin yanlış alarm sorununu eğitim ve
doğrulama üzerinde ele almak; özellik/kalibrasyon/karar kapsamı seçeneklerini
önceden tanımlamak. Mevcut test eşiklerini değiştirip bu aynı altı oturumda
başarıyı artırmak bir kör test sonucu sayılmaz. Yeni yöntem/sürüm yapılırsa
ayrı eğitim/doğrulama, yeniden dondurma ve **yeni dokunulmamış sağlıklı ve
arızalı testler** gerekir. Bu açılmış testler sonraki sürümde yalnız geliştirme
tanısı/tarihsel karşılaştırma olarak açıkça etiketlenebilir.

Kaynak servis sıralaması, kaynak baskısı/gerçek bağımlılık arızaları, eksik
telemetri ve yeterli tekrarlar ana kapsamda kalır. Bu ilk paket tek host/gün,
bir gecikme şiddeti ve hücre başına bir oturumdur; tam deney matrisinin veya
nihai bilimsel yeterliliğin tamamlandığı iddia edilmez. Tamamlanan altı arıza
oturumu ve önceki sağlıklı oturumlar yeniden toplanmaz.
