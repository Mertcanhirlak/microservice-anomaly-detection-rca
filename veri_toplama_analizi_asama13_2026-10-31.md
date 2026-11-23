# Aşama 13: İlk günlük veri paketinin analizi ve kullanım kararı

Tarih: 31 Ekim 2026. Kampanya: `20261031T084208Z-collection-development-bdac35dc`.
Tarif 2, tohum `229086030`. Bu çalışma veri kabulü ve hazırlığıdır; yeni model
eğitimi veya model başarı ölçümü değildir.

## 1. Karar

**1–15. oturumları kayıtlı rolleriyle kullanacağız. 16. oturumun tamamını
eğitim, doğrulama ve arıza değerlendirmesinden dışladık.** Ham kayıtlar ve
orijinal kampanya değiştirilmedi. Kampanya `failed` kalır; bu durum, son
oturumun protokolü bozduğunu gösterir. İlk 15 oturumun geçerli kayıtları kayıp değildir.

| Kullanım | Oturumlar | Karar |
|---|---|---|
| Sağlıklı eğitim adayı | 6, 8, 15 | V2 geliştirmesinde eğitim için kullanılabilir |
| Sağlıklı doğrulama | 1, 2, 5, 7 | Ayrı doğrulama olarak korunur; eğitime taşınmaz |
| Eşlenmiş arıza/kontrol | 3–4, 9–10, 11–12, 13–14 | V2 geliştirme ve tanı karşılaştırmalarında kullanılabilir |
| Kesintili sağlıklı eğitim | 16 | Bütünü dışlandı; denetim kanıtı olarak saklanır |

Sağlam 15 oturum yeniden toplanmayacak. Hiçbir oturum model puanı, beklenen
başarı veya arıza etkisinin büyüklüğüne göre seçilmedi. Seçim yalnız teknik
kabul ve kullanıcının bildirdiği kesintinin kayıtlarla doğrulanmasına dayanır.

## 2. Kesinti gerçekten yalnız 16. oturumda mı?

Kampanyanın plan/state mühürleri, kaynak ZIP'i, oturum manifestleri, ham
arşiv bütünlüğü, HTTP planı, arıza receipt'leri, süreç ömürleri ve oturum
sonrası DB temizliği yeniden doğrulandı. İlk 15 oturumda:

- Her oturumun teknik kabulü, bağımsız HTTP denetimi ve arşiv bütünlüğü geçti.
- Uygulamalar ve altyapı dahil 12 konteynerin başlangıç/bitiş bağlamları
  oturum içinde aynı kaldı. Oturumlar arasında planlanan uygulama restart'ları
  ayrı süreç grupları oluşturdu.
- Ölçümde 22.500 isteğin tamamı gönderildi; gönderici kaybı, beklenmeyen
  bağlantı hatası ve plansız HTTP hatası yok.
- Ölçüm sonuçları 22.402 adet HTTP 200 ve **98 planlı HTTP 503**. Isınmaların
  6.870 isteği de HTTP 200. Toplam 29.370 istek kaydı var.
- Planlı ölçüm isteklerinin Gateway iz kapsamı her oturumda %100.
- Gerekli metriklerde en büyük ardışık gözlem aralığı yaklaşık 5,012 saniye;
  5 saniyelik dışa aktarım düzeniyle uyumlu. Collector hata serisi yok.
- Aynı kayıtlı kaynak ve görüntü grubu korundu. İstemci saati QPC tabanlı
  `perf_counter_ns`; bildirilen çözünürlük 100 ns. Bu, uçtan uca ölçümün
  hatasının 100 ns olduğu anlamına gelmez.

16. oturumda kayıtlardaki fark belirgin:

| Kontrol | Sonuç |
|---|---|
| Isınma | 90 istekte 25 HTTP 200, **65 bağlantı hatası** |
| Ölçüm | 300 istekte 300 HTTP 200, sıfır gönderici kaybı |
| Konteyner yaşam döngüsü | **12 konteynerin tamamı** capture sırasında yeniden başladı |
| Yeniden açılış | Türkiye saatiyle yaklaşık 13:40:36–13:40:45 |
| Ölçüm başlangıcı | 13:41:07,940; tanımlı temiz 90 saniyelik ısınma yeniden yapılmadı |
| Oturuma özel sıkı denetim | Başarısız |
| Kullanım | Tam oturum dışlandı; başarılı ölçüm parçası ayrıca kurtarılmadı |

Temel `quality.json` yalnız ölçümdeki 300 başarılı isteği gördüğü için `passed`
diyebilir. Kampanya kabulü ayrıca ısınmayı ve süreç sürekliliğini denetler;
16. oturumu doğru biçimde reddeden katman budur. Bu iki alanı birbirine
karıştırmamak gerekir. Önceki oturumların capture bitişleri kesintiden öncedir.

## 3. Hazırlanan ve doğrulanan çıktı

Yeni, ayrı çıktı:

`BankBackend-API/datasets/collections/20261031T084208Z-collection-development-bdac35dc-reviewed/`

| Veri | Sayı |
|---|---:|
| Kabul edilen oturum | 15 |
| Metrik kaydı | 356.827 |
| Span kaydı | 384.733 |
| Uzun biçimde özellik satırı | 24.750 |
| 10 saniyelik servis-penceresi / sayısal vektör | 2.250 |
| Mevcut yedi özellik politikasına göre skorlanabilir vektör | **2.180 / 2.250 (%96,89)** |
| Eksik gözlem nedeniyle skorlanamayan vektör | 70 |
| Sağlıklı eğitimde fit için uygun vektör | 417 |
| Eğitim grafına alınan oturum | 3 |
| Gelecek zamandan özellik kullanımı | 0 |

`prepared/` ortak Parquet verisini, `features/` sayısal girdileri ve ayrı
etiketleri içerir. `selection.json` hangi oturumların neden seçildiğini,
`processing.json` ve `processing-seal.json` kaynak/çıktı hash'lerini kaydeder.
`quality.md` ve `quality.json` servis/rol kapsamını ve eşlenmiş etkileri gösterir.

Hazırlanan veride yinelenmiş span kimliği, aynı metrik serisinde yinelenmiş
zaman, sıra dışı zaman sırası veya açık eksik metrik kaydı saptanmadı.
29.370 çözümlenemeyen parent referansının tamamı, tasarım gereği dışa
aktarılmayan yük üreticisi parent'larıyla bire bir açıklandı. Bu sayı plansız
span kaybı sayılmaz; hayali parent veya graf kenarı eklenmedi.

## 4. Hangi servislerde ne kadar veri kullanılabilir?

Eğitim sütunu gerçekten fit'e uygun pencereyi, diğer sütunlar eksiksiz
sayısal vektörle skorlanabilir pencereyi gösterir.

| Servis | Eğitim: fit'e uygun / 90 | Doğrulama / 120 | Kontrol/arıza / 240 |
|---|---:|---:|---:|
| Account | 87 | 120 | 240 |
| Customer | 87 | 120 | 240 |
| Gateway | 87 | 120 | 240 |
| Risk | 78 | 111 | 220 |
| Transfer | 78 | 111 | 228 |

Eğitimde son pencerenin bitişi sağlıklı eğitim aralığının bitişine tam denk
geldiğinde mevcut sıkı `< end` kuralı onu fit'e almaz. Bu, kayıt kaybı değildir;
eğitimdeki skorlanabilir 430 vektörün 417'sinin fit'e alınmasının bir nedenidir.
Mevcut servis başına en az 30 pencere mühendislik kontrolü geçer. Bu kontrol,
bağımsız tekrar sayısının veya bilimsel yeterliliğin kanıtı değildir.

Eksik 70 vektörün dağılımı:

| Oturum | Risk | Transfer | Koşul |
|---|---:|---:|---|
| 5 | 9 | 9 | Sağlıklı doğrulama, 1 istek/sn, okuma ağırlıklı |
| 10 | 8 | 0 | Transfer 503; aşağı akış Risk çağrıları azalıyor |
| 13 | 6 | 6 | Sağlıklı kontrol, 1 istek/sn, okuma ağırlıklı |
| 14 | 6 | 6 | Account +700 ms, 1 istek/sn, okuma ağırlıklı |
| 15 | 10 | 10 | Sağlıklı eğitim, değişken trafik, okuma ağırlıklı |
| Toplam | **39** | **31** | Diğer servislerde eksik vektör yok |

Her eksik güncel gecikme değeri, ilgili 10 saniyede sıfır tamamlanmış ASP.NET
giriş spanıyla doğrulandı. Her eksik geçmiş gecikmesi de önceki altı pencerenin
en az birinde giriş spanı bulunmamasıyla açıklandı. 63 geçmiş gecikme hücresi,
10 güncel gecikme hücresi ve aynı 10 pencerede hata oranı hücresi eksik;
çakışmalar nedeniyle bunların birleşimi 70 vektördür.

Okuma ağırlıklı düşük trafikte her pencere Transfer/Risk yoluna uğramaz.
Bir boş pencere, 60 saniyelik geçmiş şartı nedeniyle takip eden kararlara da
yansır. Bu bulgu teknik kesintiyle aynı şey değildir. Mevcut yedi özellikli
yükleyici bu 70 vektörü skorlamaz; ham veri ve pencereler saklanır. Eksikler
sıfırla doldurulmadı ve bütün sağlıklı oturumlar bu nedenle atılmadı.

Sağlıklı eğitim ve doğrulamada hata oranının gözlenen değerleri sıfırdır.
Bu doğal bir sabit özelliktir; arıza verisini eğitime karıştırmak için gerekçe
değildir. V2'de sabit özellik ve eksik gözlem davranışı ayrı protokolde ele alınacak.

## 5. Arızalar gözlenebilir etki üretmiş mi?

Aynı trafik planına sahip kontrol/arıza çiftlerinde yalnız **önceden kayıtlı
müdahale aralığına planlanmış istekler** karşılaştırıldı. Aşağıdaki medyan
istemci süresidir; servis içi süre veya model tespit başarısı değildir.

| Arıza | Trafik | Her kolda karşılaştırılan istek | Kontrol p50 | Arıza p50 | Fark |
|---|---|---:|---:|---:|---:|
| Transfer +700 ms | 10/sn | 450 | 34,94 ms | 736,29 ms | +701,35 ms |
| Account +250 ms | Değişken | 120 | 43,17 ms | 296,05 ms | +252,88 ms |
| Account +700 ms | 1/sn | 60 | 40,86 ms | 777,04 ms | +736,18 ms |
| Transfer 503 | 4/sn | 120 | 48,83 ms | 27,72 ms | 98/120 yanıt HTTP 503 |

Transfer 503 kolundaki aralıkta 98 transferin **98'i de 503**; kalan 22
okuma isteği başarılı. Kontroldeki aynı 98 transfer başarılıdır. Hataların
daha erken dönmesi medyan süreyi düşürüyor; hızlanma sağlıklılık işareti
olarak yorumlanamaz. Hata özelliğini ayrıca değerlendirmemiz gerekecek.

İşlem türü aynı tutularak yalnız transfer istekleri karşılaştırıldığında da
etki korunuyor: Transfer +700 ms için medyan 37,52 → 750,56 ms; Account
+250 ms için 53,68 → 309,72 ms; Account +700 ms için 50,17 → 805,77 ms.
Gözlenen farkın enjekte edilen sayıdan bire bir aynı olması beklenmez;
uygulama, ağ ve zamanlama etkileri de vardır.

Dört çiftin tamamı eksiksiz. Ölçüm başlangıçları arası fark yaklaşık
451–494 saniye; 30 dakikalık uzun ara uyarısı yok. Kontrol/arıza eşleri
amaçlı olarak aynı iş yükünü kullanır. 15 oturumda **11 farklı istek planı**
ve dört amaçlı çift tekrarı var; roller arasında aynı iş yükü yok.
Bu karşılaştırmalar betimleyicidir; istatistiksel anlamlılık, bağımsız
genelleme veya kök-neden sıralama başarısı iddiası taşımaz.

## 6. Yeterlilik ve sıradaki iş

**Bu veri V2 geliştirmesine başlamak için kullanılabilir. Nihai deney
yeterliliği ve model başarısı henüz gösterilmiş değildir.** Üç işlem karışımı,
sağlıklı doğrulamada dört trafik ailesi ve dört farklı kontrol/arıza senaryosu
var. Eğitimde 4/sn, 10/sn ve değişken trafik var; 16. oturum dışlandığından
**sabit 1/sn sağlıklı eğitim koşulu eksik**. Doğrulama oturumunu eğitime
taşıyarak bu açığı kapatmayacağız.

Önerilen sıra:

1. Bu kabul edilmiş seçkiyi sabitle. Sağlam 15 oturumu tekrar çalıştırma.
2. V2 özellik/eksik gözlem/karar kapsamı ve kalibrasyon protokolünü yaz.
   İlk geliştirme bu veride yapılabilir; V1 model ve eşikleri korunur.
3. V2'yi son kez dondurmadan önce, yeni seed ve yeni süreçlerle 1/sn sağlıklı
   eğitim koşulunu ve tercihen başka günlerden tekrarları tamamla. Bu yeni
   toplama bu incelemede başlatılmadı.
4. Dört eşlenmiş çifti geliştirme/tanı için kullan. Bunları veya açılmış eski
   testleri yeni kör test diye sunma. V2 dondurulduktan sonra yeni sağlıklı
   ve arızalı kör testler topla.
5. Kaynak baskısı, gerçek bağımlılık arızaları, telemetri maskeleme ve kaynak
   servis sıralaması için kalan deney matrisini ayrıca tamamla.

Aynı bilgisayar/gün ortak etkisi, koşul başına az tekrar, 10 saniye
pencerelerinin bağımlılığı ve tek uygulama ortamı sınırlamaları devam eder.
Pencere veya span sayısı bağımsız deney sayısı değildir. Model başarısı
düşük çıksa da geçerli veriler bu nedenle gizlenmeyecek.

## 7. Uygulanan hazırlama düzeltmesi ve doğrulama

Normal otomatik hazırlama yalnız tam başarılı kampanyaları kabul etmeye
devam eder. İncelenmiş bir teknik alt seçki için Python hazırlama CLI'ına
`--exclude-failed-session` ve zorunlu `--review-reason` eklendi. Bu yol:

- Yalnız mühürlü, etkin oturumu olmayan ve tüm planlı girişimleri kaydedilmiş
  `failed` kampanyada çalışır.
- Tam olarak teknik kabulü başarısız oturumları dışlamayı gerektirir;
  başarılı oturumları keyfî çıkarmayı veya başarısızı içeri almayı reddeder.
- Bütün kalan rolleri korur, yarım kontrol/arıza çiftini reddeder.
- Ayrı `-reviewed` çıktısı üretir; orijinal kampanyayı başarılıya çevirmez.
- Önceki hazırlamayı tekrar üretmez; aynı seçkinin mevcut bütünlüğünü doğrular.

Altı yeni kabul testi ve toplam **77 deney testi** geçti. İlk toplu test
çağrısında dört test, eşzamanlı çalışan çevrimdışı hazırlamanın gerçek paket
kilidini gördü; hazırlama bittikten sonra boş ortamda tekrarlanan 77 testin
tamamı geçti. Toplamaya veya hazırlanmış verilere bu test çağrıları müdahale etmedi.

15 oturumun Parquet/özellik bütünlüğü ve nedensellik kontrolleri geçti.
Orijinal kampanya metadata hash'leri korundu. Önceki V1 model ve test
paketlerindeki **13 dosyanın hash'i aynı**. Model eğitilmedi, eşik ayarlanmadı.
DB başlangıç durumuna dönmüş, arıza kontrolleri kapalı ve kilitler bırakılmıştır.

## 8. Kanıtlar ve devretme

- [Ham kayıt denetimi](validation/collection-review-20261031/capture-audit.json)
- [Özellik, eksik gözlem ve eşlenmiş etki analizi](validation/collection-review-20261031/analysis.json)
- [Son bütünlük kontrolü](validation/collection-review-20261031/completion.json)
- [Kompakt kanıt paketi](validation/collection-review-20261031/evidence.zip)

Ham arşivler `experiments/runs/`, kampanya `experiments/studies/`, hazırlanmış
seçki `datasets/collections/...-reviewed/` altında yereldir ve Git dışında
kalır. Kanıt ZIP'i metadata/kod/rapor içerir; ham telemetri ve Parquet yedeği
yerine geçmez. Sonraki kişi önce bu raporu ve `selection.json` dosyasını okumalı;
başarısız 16. oturumu atlayıp kampanya durumunu elle düzenlememelidir.
