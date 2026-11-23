# Canlı hat için eşlenmiş teknik pilot

**8 Kasım durumu.** Yeni pilot dört ana oturumu ve kısa kontrolü geçti. 94 pencere ham arşivden yeniden üretildi. Kalan çalışma yeni tohumlu performans tekrarları. [Sonuç ve güncel komutlar](../canli_performans_asama44_2026-11-08.md).

**7 Kasım, 11.23 durumu.** Aşağıdaki devam komutu `failed` durumunda kaldı. İkinci oturumda Account 0,20 çekirdek kotasındayken 413 HTTP 504 ve 54 istemci zaman aşımı oluştu. Mevcut kabul kuralı 54 isteği reddetti. Canlı 21 pencere ham arşivle eşleşti. Kotalar geri alındı, veritabanı temiz ve kilitler kapalı. Geçmiş komutun yerine önerilen sonraki adım, iki koşulu aynı güç ayarında tutarak 0,24 çekirdekte kısa bir ön pilot. Hata anındaki işlemci frekansı ölçülmedi. [Deneme kaydı](experiments/studies/20261107T080814Z-live-cont-7bc3238d/state.json) · [Önceki doz pilotu](../account_doz_pilotu_sonuclari_asama38_2026-11-06.md).

**7 Kasım güncel durum.** Başlangıç kontrolü ve birinci ana oturum geçti. İkinci oturumda izleyicinin ilk Docker örneği 21,7 saniyede geldi ve 12 saniyelik sınır aşıldı. Devam paketi geçmiş kayıtları yeniden denetleyerek korur ve 2. oturumdan başlar. Yeni izleyici ayrılmış Collector arşivini baştan okur ve ölçümden en az 10 saniye önce hazır olmalıdır. Pencere zamanları ve ham veri eşleşme şartı korunur. [İlk başlangıç hazırlığı](../canli_pilot_baslangic_duzeltmesi_2026-11-06.md).

Bu paket canlı izleyiciyle araştırma oturumunu aynı zaman referansında çalıştırır. Model/eşik değiştirmez. Geliştirme pilotudur; nihai kör test değildir.

Devam paketi `experiments/studies/20261107T080814Z-live-cont-7bc3238d`.

| Oturum | Servis | Koşul | Normal / müdahale kotası | Trafik |
| --- | --- | --- | --- | --- |
| 1 | Account | Kontrol | 0,600 / aynı | 8 istek/sn, dengeli |
| 2 | Account | Müdahale | 0,600 / 0,200 çekirdek | Aynı istek planı |
| 3 | Transfer | Müdahale | 0,200 / 0,080 çekirdek | 10 istek/sn, yazma ağırlıklı |
| 4 | Transfer | Kontrol | 0,200 / aynı | Aynı istek planı |

Ayrı sağlıklı Account kontrolü 102 sn ısınma ve 100 sn ölçümle 10 pencere üretti. Devam paketi bu kontrolü ve ilk ana oturumun 21 penceresini mühürlü kaynaklarından yeniden denetledi. Ana pilot dört oturumda toplam 84 pencereyi hedefler. Devam paketi iki izleyici açılış sürümünün kayıtlarını teknik doğrulama kapsamında birleştirir.

Kısa kontrol ve dört oturumun her birinden önce uygulamalar yeniden başlar, ardından CPU kısıtı uygulanmadan sabit **72 sn / 2 istek/sn / 144 istek** hazırlık yapılır. Transfer, bakiye, geçmiş ve her iki transfer yönü çalışır. Ayrı Runner kendi hesap/anahtar/receipt/outbox kayıtlarını mutabakat ve temizliğe alır; kayıtlar ayrı mühürlenir. Hazırlık bitince uygulamalar tekrar başlatılmaz. 504/gönderici kaybı hazırlığı da başarısız yapar; otomatik tekrar yoktur.

Ana oturumlarda 102 sn ısınma (ilk 12 sn düşük trafik), 210 sn ölçüm; müdahale 60–150. saniyelerde. Pencere 10 sn, geçmiş 60 sn, geliş payı 15 sn. CPU önce normal kotaya, oturum sonunda sınırsız ayara döner. İki koşul aynı hazırlığı/işçiyi/okuyucuyu/API'yi kullanır. Collector arşivi silinmez; mevcut saklama düzeniyle ayrılır.

Her çift yeni tohumlu, çift içindeki zamanlama/işlem/tutar planı aynıdır. İki hedefin sıraları ters çevrilir. Hedef başına bir çift olduğundan hedef içi sıra dengesi/genelleme iddiası yoktur.

## Çalıştırma

Kalan üç oturum için yaklaşık **25–35 dakika** ayır. Docker ve PowerShell açık kalsın. Bilgisayarı aynı güç ayarında, tercihen şarjda kullan.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-LiveValidation.ps1" -Action Run -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261107T080814Z-live-cont-7bc3238d" -MaxMinutes 90
```

Başlatıcı sıradan canlı izleyiciyi durdurur, API'yi açar ve kaynak/model/ortam/saat/veritabanı/kota kontrollerini tekrar yapar. Görüntüler yeniden oluşturulmaz. Eski araştırma paketleri yeni moda kendiliğinden alınmaz. Durum çıktısında kabul edilen/denenen oturumlar ve `active_phase` ayrı gösterilir.

Sonunda `TAMAMLANDI: 4/4 oturum` ve `review.json` yolu görünür. Teknik kabul, modelin bütün arızaları bulduğu anlamına gelmez. Başarısız oturum sonuç iyi çıkana kadar otomatik tekrarlanmaz.

Başka bir PowerShell'den aynı komutta `-Action Run` yerine:

- `-Action Status`: Durumu okur; trafik başlatmaz.
- `-Action Stop`: Mevcut çiftin bitişinde durma ister. İki oturumun tamamlanması gerekebilir; `paused` görülene kadar kapatma.
- `-Action Run`: Mühürlü, temiz `paused` durumundan kalan çiftlere devam eder. Tamamlanmış paketi tekrar çalıştırmaz.
- `-Action Recover`: Yalnız ölü ve eşleşen sahibin kilit/kota/fixture temizliği. Kısmi kaydı başarılı saymaz veya otomatik tekrar başlatmaz. Farklı sürece/ayara müdahale etmez.

90 dakika bütçesi kısa kontrol/çift sınırında kontrol edilir; devam eden çift zorla kesilmez. Hatalı/kesilmiş kayıt incelenmeden yeni paket başlatılmaz.

## Koruma ve inceleme

Genel toplama kilidi korunur. Yalnız aynı protokol özeti, deney sahibi, oturum, API örneği, zaman referansı ve pencere aralığıyla eşleşen izin kabul edilir. İzin HTTP başlığındadır; hedef/arıza/beklenen karar ML gövdesine eklenmez. Elle tekrar üretim yine reddedilir.

İzleyici ölçüm başlangıcına hizalanır; oturum içinde yeni nesle/geçmişe sessizce geçmez. Yeniden başlama, kaynak boşluğu, uyku/saat kayması ve kalıcı API hatası görünür başarısızlıktır. Geçici Docker hataları sınırlı tekrarlanır; eksik veri doldurulmaz.

Her deneyin `live/` dizinine geliş günlüğü, girdiler, yanıtlar, gerçek gecikme, olaylar ve süreç kaynak örnekleri yazılır. Deney mührü bunları da kapsar. CPU aynı okuyucudan gelir; ikinci okuyucu eklenmez. API/izleyici/okuyucunun gözlenen CPU farkı ve örneklenmiş belleği raporlanır. Bu, izleyicisiz koşula göre nedensel ek yük farkı veya tam başlangıç maliyeti değildir.

Teknik kabul şunları denetler:

1. Gerçek geliş sırası ve kapanış işaretlerinden aynı girdiyi/yanıtı üretmek.
2. Bağımsız Collector ham arşivinden aynı pencereleri üretmek.
3. Mevcut veri/istek/kota/temizlik denetimleri; en az %95 CPU pencere kapsamı, tek dönem ve en fazla 25 sn teslim gecikmesi.

Alarm başarısı kabul filtresi değildir. Kontrol gecikmesi yükselirse performans sonucuna göre elemek yerine inceleme bilgisi saklanır. Teknik bozulma/eksik kayıt görünür şekilde çalışmayı durdurur.

Sonuçtan sonra önce 4 oturum/84 pencerenin teknik kabulü incelenecek. Ardından yeni tohumlu bağımsız tekrarlar ve hedef başına dengeli sıralamayla ayrı performans protokolü hazırlanacak. Bu pilotta ayar yapıp aynı kaydı nihai başarı kanıtı olarak kullanmayacağız.

## Arşivden çevrimdışı tekrar

19 Kasım araçları tamamlanmış yerel Account ve Risk HTTP 503 oturumlarını kullanır. İlk komut her olayın ilk tam uygulama alarmı penceresinde eşit sayıda ve eşit hedef dağılımında iz kaybı uygular. Maskesiz, rastgele ve ardışık koşullarda p95, 5xx oranı ve HTTP çağrı zincirini karşılaştırır. İkinci komut aynı mühürlü girdilerde donmuş yönlü dedektörü ve Isolation Forest'ı puanlar. Her komut yeni bir JSON ve SHA-256 mührü yazar. Arşiv dosyaları ve model paketi için [ML API ortamı](ML_API.md) kullanılır.

`BankBackend-API/` dizininden, bu iki yerel paket mevcutsa çalıştır.

```powershell
$archiveStudies = @(
    "--study", "experiments/studies/20261117T094152Z-live-guarded-http-check-balanced-9d210858",
    "--study", "experiments/studies/20261115T094648Z-live-guarded-http-check-bd9e34d1"
)
rtk proxy python -B -X utf8 scripts/evaluate_window_trace_loss.py @archiveStudies --output ../tmp/window-trace-loss-replay.json
rtk proxy python -B -X utf8 scripts/evaluate_archive_detectors.py @archiveStudies --output ../tmp/archive-detector-replay.json
```

## Bağımsız Account ve Risk HTTP 503 çalışması

Üç turun her birinde Account ve Risk, 8 istek/sn dengeli ve 10 istek/sn yazma ağırlıklı yükle sınanır. Her hücre üç sağlıklı–503 çifti verir. Toplam 12 eşin altısı kontrol, altısı müdahale ile başlar. Her eş tek yeni ölçüm tohumu ve aynı istek planını kullanır. Ölçüm kayıtlarının rolü `test` olarak sabittir. Aynı yerel makinedeki 24 oturumun her birinden önce beş uygulama yeniden başlatılır, veritabanı ve arıza anahtarları denetlenir ve aynı hazırlık uygulanır. Docker imajları, Windows güç planı, Docker kaynakları, model kimlikleri ve analiz kaynakları mühürlenir. Eğitim ortamının imaj kimlikleri protokolde ayrıca saklanır.

Komutları `BankBackend-API` dizininde çalıştır. Mevcut çalışmaya devam etmek için daha önce üretilmiş yolu `$study` değişkenine ver. `plan` komutu yeni bir çalışma açar.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Stop-LiveMonitor.ps1
$study = rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_live_application_faults.py plan --independent-http-study | ConvertFrom-Json
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Preflight -StudyPath $study -Port 18100
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Run -StudyPath $study -Port 18100 -MaxMinutes 30 -MaxPairs 1
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Status -StudyPath $study
```

`-MaxPairs 1` kabul edilen tam çiftin ardından seansı mühürleyerek duraklatır. Aynı çalışma yolu ile tekrar çalıştırıldığında sıradaki çift alınır. Kontrol ve müdahale birlikte planlanır ve uygulama her eş için 22 dakika bütçe ister. 24 oturumun tamamı yerel sürelere göre yaklaşık 180–240 dakika sürer. Bir teknik kabul başarısızlığında durum ve ham kayıtlar korunur. İncelemede kilit, hazırlık veya oturum dizini ve servis kayıtları kullanılır.

24 oturum teknik kabulden geçtiğinde `Run` veri envanterini mühürler ve değerlendirmeyi başlatır. Tamamlanan bir çalışmanın değerlendirmesine devam etmek için aşağıdaki komutu kullan. Komut gerektiğinde veri envanterini mühürler ve yönlü r2 ile Isolation Forest tekrarını, ilk tam uygulama alarmı penceresindeki p95, 5xx ve HTTP zinciri sonuçlarını ve korumalı zincir tanısını üretir. Pencere başına yaklaşık %20 iz kaybı koşullarında aynı sayıda ve aynı hedef servis kotalarında çağrı çifti silinir. Karar farkları olay düzeyinde ve dört hücrede kaydedilir. Alarm çıkmayan olaylar maskesiz kaynak paydasına kararsız olarak girer. Maske karşılaştırmasının değerlendirilemediği olaylar gerekçeleriyle kaydedilir.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Evaluate -StudyPath $study
```

### Gönderim gecikmesi nedeniyle yarıda kalan çift

Trafik üreticisinin geç kaldığı için istek düşürdüğü bir müdahale oturumu teknik kabul dışı kalır. `continue_independent_http.py`, yalnız son müdahalesinde bu nedenle duran, temiz kapanmış ve diğer teknik denetimleri geçen bir bağımsız çalışma için devam protokolü oluşturur. Önceki tam çiftler yeniden denetlenip mühürleriyle aktarılır. Yarım çiftin başarısız kaydı ve varsa kabul edilmiş ama eşsiz kalan kontrolü ilk pakette saklanır. Yalnız bu iki koşul ortak yeni bir tohum alır. Hücre sırası, eşikler, modeller ve sonraki çiftlerin tohumları korunur. Yeni Collector arşiv dizini önceki ham kayıtlarla çakışmayı önler.

`$study` durdurulan paketi gösterirken `--failed-ordinal` değerine teknik kabulden kalan müdahalenin sıra numarasını ver. Aşağıdaki örnekte bu sayı 10. Devam komutlarında aracın döndürdüğü yolu kullan.

```powershell
$study = rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/continue_independent_http.py --study $study --failed-ordinal 10 | ConvertFrom-Json
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Preflight -StudyPath $study -Port 18100
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Run -StudyPath $study -Port 18100 -MaxMinutes 90 -MaxPairs 4
```

### Tamamlanan 19 Kasım paketi

Son devam paketinde 12 çift ve 24 ölçümün teknik incelemesi tamamlandı. `review.json`, `application-fault-evaluation.json`, `detector-replay.json` ve `window-trace-loss.json` kendi SHA-256 mühürleriyle aynı dizinde saklanır. Önceki iki denemenin geçersiz müdahale ve eşsiz kontrol kayıtlarına protokoldeki devam zincirinden ulaşılır. Tamamlanan paketin sonuçlarını açmak veya kesintiden sonra değerlendirmeye devam etmek için `-Action Evaluate` ve bu paketin yolu kullanılır. [Son paket](experiments/studies/retry-018-301e8923/20261119T084555Z-independent-http503-301e8923/protocol.json) · [Sonuç özeti](../calisma_plani_2026-11-18.md#bağımsız-veri-setinin-teknik-kapanışı)

## Mühürlü geliştirme arşivlerinde tanı

`evaluate_r2_confirmation.py` ham r2 kararını mühürlü pencerelerden doğrular. Bir aday aynı serviste uygulama alarmı arar. Diğeri r2’ye en az bir anlık özellik katkısının eşlik etmesini veya aynı serviste uygulama ya da CPU doğrulamasını ister. Sonuç dosyası sağlıklı alarm pencerelerini, art arda gelen alarmların oluşturduğu bölümleri, kararsız pencereleri ve olay kaçırma veya gecikmeyi ayrı hesaplar. `--study` ile HTTP 503 ve gecikme kayıtları, `--cpu-study` ile kabul edilmiş CPU kota paketi verilebilir.

`evaluate_partial_http_source.py` mühürlü geliştirme paketindeki ilk tam uygulama alarmı penceresinde korumalı zinciri ve kısmi kanıt adayını karşılaştırır. Kısmi aday için Gateway 503 izlerinin en az %80’i ve en az beşi aynı Account veya Risk terminalini açıkça bağlamalı. Geri kalan izlerde görünür Transfer uç noktasının `handler` aşaması açıkça kayıtlı olmalı. Bağlı bir kaynak çatışırsa, Transfer aşaması eksikse veya farklı bir belirsizlik varsa aday çekimser kalır. Tam doğrulanmış korumalı zincir kararları aynen raporlanır. Kısmi aday ayrı bir güven düzeyinde gösterilir. `handler` kaydı, Transfer’in 503’ü kendi üretmiş olabileceği durumları kapsar.

Komutlar `BankBackend-API` dizininden çalıştırılır. Keşif çıktıları ve mühürleri yeni bir dosya adıyla yazılır. Bağımsız test paketleri bu komutların geliştirme girdileri arasında kabul edilmez.

```powershell
$http = 'experiments/studies/20261117T094152Z-live-guarded-http-check-balanced-9d210858'
$cpu = 'experiments/studies/20261117T110640Z-live-cpu-clock-continuation-bb3ea8f3'
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_r2_confirmation.py --study $http --cpu-study $cpu --output ../tmp/r2-development-example.json
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_partial_http_source.py --study $http --output ../tmp/partial-http-development-example.json
```

Karar kapsamı, olay sayısı ve kaynak atfı sonuçlarını birlikte değerlendir. Bir olay üzerindeki on maske tekrar ölçümüdür. Dedektör karşılaştırmasındaki gecikme, arşivdeki teslim saatine göre hesaplanır. [19 Kasım teknik pilot çıktıları](../calisma_plani_2026-11-18.md)

### Account CPU kotası tekrarı

`--account-cpu-repeat` iki Account çifti kaydeder. Her çift aynı tohumla aynı dengeli 8 istek/sn yükü oluşturur. Nominal koşul 60.000 µs, müdahale 20.000 µs kota kullanır. İlk çift nominal koşulla, ikinci çift müdahaleyle başlar. Ölçüm oturumlarının her biri 210 saniyedir ve müdahale 60–150. saniyeler için planlanır. Deneyde yeni süreçler ve ayrı Collector arşivleri kullanılır. Teknik kabul, uygulanan kotaya, sayaçlara, isteklerin tamamlanmasına ve canlı/arşiv pencere eşleşmesine dayanır.

Daha ılımlı bir müdahale için plan komutuna `--account-cpu-quota-us 30000` ekle. Nominal kota, trafik ve çiftlerin sırası korunur. 20.000 µs üzerindeki dozlarda, uygulanan kotanın çekirdek kayıtları ve zaman çizelgesi doğrulandığında kısıtlama sayacının artmaması geçerli bir ölçüm sonucudur. Mevcut 20.000 µs profili asgari kısıtlanma koşulunu kullanmaya devam eder.

Olağan canlı izleyici durduktan sonra PowerShell’de `BankBackend-API` klasöründen çalıştır.

```powershell
$study = rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/live_validation.py plan --account-cpu-repeat | ConvertFrom-Json
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_account_cpu_repeat.py calibrate --study $study `
  --reference experiments/studies/20261108T101129Z-live-validation-r2-76ddcf8e `
  --reference experiments/studies/20261108T101133Z-live-validation-r2-e18e1d71-direct `
  --reference experiments/studies/20261117T110640Z-live-cpu-clock-continuation-bb3ea8f3
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Run -StudyPath $study -MaxMinutes 80
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_account_cpu_repeat.py evaluate --study $study
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Background -MaxMinutes 60
```

`calibrate` eski nominal koşul pencerelerinden ilk dakikadan sonraki kalıcı baskı dağılımının p95 değerini alır ve adayı ilk ölçüm oturumu başlamadan mühürler. Aday eşiği mevcut eşikle sınırlıdır. `evaluate` yeni çiftleri okur, tamamen doğrulanmış müdahale pencerelerinin nominal koşul karşılıklarında aynı süreyi kullanır ve cgroup kısıtlanma sıklığı, Account baskısı ve alarm gecikmesini raporlar. Aday değerlendirme betiğinde hesaplanır.

`continue_account_cpu_repeat.py`, doğrulanmış düşük kota aralığında başlayan istemci zaman aşımlarını veya kota geri alındığı hâlde son Docker sayaç okumasının eksik döndüğü durumu yeniden denetler. Tam çiftleri ve dondurulmuş aday kalibrasyonunu mühürleriyle taşır. Başarısız çiftin iki koşulu ortak yeni tohumla kaydedilir ve ilk deneme arşivde kalır. Devam klasörü ayrı Collector arşivi kullanır.

```powershell
$study = rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/continue_account_cpu_repeat.py --study $study | ConvertFrom-Json
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Run -StudyPath $study -MaxMinutes 50
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_account_cpu_repeat.py evaluate --study $study
```

### Account CPU adayının nominal alarm yükü

`--account-cpu-nominal` dört yedi dakikalık müdahalesiz oturumu kaydeder. Account kotası 60.000 µs olarak ısınmadan önce uygulanır ve oturum sonunda geri alınır. Dengeli 8 ve yazma ağırlıklı 10 istek/sn profilleri dengeli, yazma ağırlıklı, yazma ağırlıklı, dengeli sırasıyla çalışır. Her oturumun tohumu ve uygulama süreçleri ayrıdır. Isınma gecikmesi tanı için kaydedilir. Teknik kabul, uygun kota yaşam döngüsü, HTTP sonuçları ve tam sayaç/arşiv eşleşmesini gerektirir.

Planı kaydetmeden önce olağan canlı izleyiciyi durdur.

```powershell
$study = rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/live_validation.py plan --account-cpu-nominal | ConvertFrom-Json
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Collect-LiveValidation.ps1 -Action Run -StudyPath $study -MaxMinutes 90
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_account_cpu_nominal.py --study $study
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Background -MaxMinutes 60
```

Kalibre Account CPU alarmı ve ilk dakikadan sonra kalıcı baskısı sıfırın üstüne çıkan sıfır eşikli aday aynı mühürlü pencerelerde karşılaştırılır. Rapor toplam ve profil bazında alarm, kararsız pencere, ardışık alarm dizisi ve saat başına dizi sayılarını kaydeder. Adayın etkin olduğu ilk dakika sonrası süre ayrıca verilir. HTTP sonucu ve cgroup kısıtlanma sayacı, aday alarmı oluşan pencereleri yorumlamak için raporda yer alır.

Bir nominal oturum yalnızca doğrulanmış gönderim gecikmesi nedeniyle kabul dışı kalırsa `continue_account_cpu_repeat.py --study` ile devam protokolü oluştur. Önceki geçerli oturumlar korunur ve kayıplı oturum aynı trafik profiliyle yeni tohum alır.

### Pozitif Account CPU eşiğinin ileriye dönük doğrulaması

`evaluate_account_cpu_threshold.py freeze`, tamamlanmış nominal geliştirme raporundaki ilk dakika sonrası en yüksek geçerli kalıcı baskı skorunu eşik olarak alır. Yeni nominal çalışmanın ve sıralı iki 30.000 µs çalışmasının protokol mühürleriyle birlikte bu eşiği ölçümden önce kaydeder. Pencerenin skoru eşiği kesin olarak aşarsa aday alarm verir. İlk dakika ve eksik sayaç verisi mevcut karar kurallarını kullanır.

`evaluate_account_cpu_threshold.py evaluate`, `--rule`, `--nominal-study`, sıralı iki `--mild-study` ve yeni `--output` yoluyla çalışır. Tamamlanmış kayıtların mühürlerini ve varsa devam protokollerinin kaynağını denetler. Mevcut kalibre eşiği, sıfır eşiğini ve pozitif adayı aynı pencerelerde karşılaştırır. Sağlıklı alarm yükü, doğrulanmış kota olayındaki ilk alarm, gerçek kısıtlanma ve HTTP etkisi ayrı raporlanır.

### Erken Account CPU belirtisi ve teyit

`evaluate_account_cpu_pressure_states.py` önceki eşik ve karşılaştırma mühürlerinden Account CPU pencerelerini yeniden puanlar. İlk dakika mevcut CPU kararını kullanır. Sonrasında sıfır skor açık baskı belirtisi üretmez, sıfırın üzerindeki ve pozitif eşiğe eşit veya altındaki skor erken belirti, pozitif eşiğin kesin olarak üzerindeki skor teyit üretir. Eksik karar kararsız olarak kalır.

Ardışık erken belirti ve teyit pencereleri bir baskı serisidir. Sıfır, kararsızlık ve pencere boşluğu seriyi kapatır. Ayrı oturumlardaki pencereler kendi süreç kimlikleriyle sayılır. Teyit alarm serileri, ardışık teyit pencereleri üzerinden hesaplanır. Rapor ilk belirtinin ve teyidin teslim saatlerini, başlangıçların aynı baskı serisine ait olup olmadığını, sağlıklı koşullardaki yalnız belirti yükünü ve HTTP etkisini kaydeder.

```powershell
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_account_cpu_pressure_states.py `
  --rule ../tmp/account-positive-threshold-20261122.json `
  --reference-result ../tmp/account-positive-threshold-validation-20261122.json `
  --output ../tmp/account-cpu-pressure-states-example.json
```

Önceki teknik Account 20.000 ve 30.000 µs kayıtları `--historical-study` ile ayrıca karşılaştırılabilir. Yeni doğrulamada aynı kuralı önceden kaydet. Sağlıklı koşuda erken belirti ile teyit serilerini ayrı say. Düşük kota koşusunda fiziksel baskıyı doğrula ve teyide aynı seri içinde ulaşan erken belirtilerin kazandırdığı zamanı ölç. Teyit kararları sabit pozitif eşikle birebir eşleşmeli.

`validate_account_cpu_pressure_states.py freeze`, mühürlü eşik ve arşiv tasarımını `--rule` ile `--design` üzerinden alır. Yeni nominal paketi `--nominal-study`, iki eşlenmiş 30.000 µs çifti içeren paketi `--mild-study` ile ver. `--output` konumunda kayıt ve mührü oluştur. Bu işlem her iki çalışma başlamadan yapılır. Ölçümler tamamlandığında aynı betiğin `evaluate` işlemini `--registration`, nihai iki paket yolu ve yeni bir `--output` dosyasıyla çalıştır. Devam paketi kullanıldığında son paket yolunu ver. Rapor ilk aşama ile teyit zamanını sabit iki eşikle birlikte denetler.

### Gönderici zamanlaması

Zamanlama aracı, standart trafik kabul kuralıyla yerel Gateway sağlık ucunu 8 ve 10 istek/sn hızlarında yoklar. Her istek için planlanan zaman, kabul sonrasında işçiye gönderim, işçi başlangıcı ve HTTP bitişi kayda geçer. Kuyruğa alınmadan düşen isteklerde neden ve kabul anı bulunur. Kuyruğa alınmış istekler için worker başlangıcına kadar geçen süre ve 250 ms üstüne çıkanlar ayrıca raporlanır. Bu ölçüm sağlık isteğiyle çalışır ve geliştirme tanısı içindir.

```powershell
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/probe_dispatch_timing.py --seconds-per-profile 300 --output ../tmp/dispatch-timing-example.json
```
