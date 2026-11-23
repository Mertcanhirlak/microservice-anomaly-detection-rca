# Donmuş modeller için gecikme ve hata deneyleri — plan v1

29 Ekim 2026. **Altı oturum tamamlandı ve aynı donmuş modellerle değerlendirildi.**
7.200 ölçüm isteği, 550 planlı HTTP 503, sıfır gönderici kaybı. Temel yöntem
36/36 pozitif pencerede alarm ve 12/36 sağlıklı yanlış alarm; IF 0 pozitif
alarm, 19 negatif karar/17 kararsız pozitif ve 1/36 sağlıklı yanlış alarm.
Sonuç ve sınırlar [aşama 10 raporundadır](../ariza_test_sonuclari_asama10_2026-10-29.md).
**Bu ön kaydı tekrar çalıştırmayın veya yeni yöntem için kör test saymayın.** Makinece okunur tasarım
[fault-forward-v1.json](experiments/designs/fault-forward-v1.json) dosyasındadır.
Model paketi `models/runs/20261029-bank-repeats-v1` sabit kalır.

## İlk deney matrisi

| Sıra | Müdahale | İstek/sn | Tohum | Süreç koşulu |
|---|---|---:|---:|---|
| 1 | Hesap, iş uçlarına +700 ms gecikme | 1 | 2026102921 | Beş uygulama yeniden başlar |
| 2 | Transfer yürütme uç noktasında HTTP 503 | 4 | 2026102922 | Beş uygulama yeniden başlar |
| 3 | Hesap, iş uçlarına +700 ms gecikme | 10 | 2026102923 | Beş uygulama yeniden başlar |
| 4 | Transfer yürütme uç noktasında HTTP 503 | 1 | 2026102921 | Beş uygulama yeniden başlar |
| 5 | Hesap, iş uçlarına +700 ms gecikme | 4 | 2026102922 | Beş uygulama yeniden başlar |
| 6 | Transfer yürütme uç noktasında HTTP 503 | 10 | 2026102923 | Beş uygulama yeniden başlar |

Her oturum: **90 s ısınma + 60 s sağlıklı ölçüm + 60 s müdahale + 120 s toparlanma**.
Ölçüm 240 s, toplam trafik 330 s. Trafik karışımı %60 transfer, %25 bakiye,
%15 işlem geçmişi; 32 eşzamanlı istek sınırı ve 250 ms gönderim gecikmesi sınırı
önceki çalışmalarla aynıdır. Arıza ölçüm başlangıcından 60 s sonra başlar,
120 s sonra biter; sağlık uçları müdahale dışındadır.

Ölçümde toplam **7.200**, ısınmayla **9.900 planlı istek**; **33 dakika trafik**.
Altı yeniden başlatma, hazır olma, bağlam kaydı ve dışa aktarma süreleri buna
eklenir. İstek/sn başına ölçüm/toplam: 1 için 240/330, 4 için 960/1.320,
10 için 2.400/3.300; her hız iki kez kullanılır.

Aynı hızdaki iki müdahale aynı tohumla **birebir aynı planlı işlem dizisini**
kullanır. Gerçek gönderim/yanıt zamanları farklı olabilir. Altı farklı süreç
grubu ve ayrı deney hesapları kullanılır; DB/Redis hacimleri korunur. Tek host,
aynı altyapı ve zamansal sıra etkileri sürer. Hücre başına **bir oturum** vardır;
bu ilk tarama paketi nihai tekrar sayısı veya bilimsel yeterlilik iddiası değildir.
Çıktıya göre kötü oturum eleme veya başarılı olana kadar tekrar yoktur.

## Müdahalelerin anlamı

Hesap gecikmesi, mevcut `ServiceFaultMiddleware` ile `business` kapsamındaki
Hesap uçlarına ve `/internal/transfers/execute` çağrılarına uygulanır. +700 ms,
mevcut istemci zaman aşımı sınırlarından küçüktür. Bu senaryo için ölçümde
HTTP 200 beklenir; zamanaşımı/hata görülmesi ayrıca teknik sorun sayılır.

Transfer hatası, `/api/Transfer/execute` üzerinde HTTP 503 döndürür. Bakiye ve
geçmiş istekleri normal çalışmalıdır. İlgili bağımlı çağrılara ulaşılmadan hata
dönmesi, Risk servisinin iz sayısını azaltabilir. Sağlıklı eğitimde sabit olan
`trace_error_fraction` Isolation Forest'tan çıkarılmıştır; bu sütun test için
geri eklenmez. İstatistiksel yöntem bu özelliği sabit ölçek tabanıyla korur.
Bu farkın sonucu gözlenir; testten sonra yöntem/eşik değiştirilmez.

## Değerlendirme önceden sabit

- Beş servis ve iki mevcut yöntem, aynı yedi özellik politikası ve 10 s pencere.
  Ölçekler, model ağırlıkları, IF'nin seçtiği sütunlar ve eşikler korunur.
- Her iki müdahalenin sağlıklı ön bölümü dahil **bütün yeni veri test rolündedir**.
  Önceki altı sağlıklı test açılmış kanıt olarak kalır; tekrar toplanmaz.
- Tahminler etiketlerden önce yazılır. Müdahale adı, kaynak servis, zaman ve
  receipt kayıtları sayısal model girdisine girmez.
- Negatif pencere `pre_injection`; pozitif pencere müdahaleyle kesişen
  `injection_overlap`. Sonraki **bütün** pencereler `recovery_unknown`;
  toparlanma anı doğrulanmış kabul edilmez, ikili başarı hesabına girmez.
- Yöntem başına 144 sistem penceresi beklenir: 36 ön bölüm, 36 müdahale,
  72 toparlanma. Beş servis/iki yöntemle 1.440 tahmin satırı beklenir.
  Bunlar planlanan sayılardır; kullanılabilir karar sayısı ölçülecektir.
- Herhangi bir gözlenen servis alarmı sistem alarmıdır. Hiç alarm yoksa
  ancak beş servisin tümü skorlandığında sistem kararı `false` olur;
  aksi halde `null`. Eksik özellik doldurma veya karar dışı satır silme yoktur.
- Yöntem/oturum/hız/müdahale bazında yakalanan, kaçırılan ve karar verilemeyen
  pozitif pencereler; karar kapsamı, sağlıklı ön bölüm yanlış alarmları ve
  müdahale sırasında en az bir alarm veren oturumlar raporlanır.
- İlk alarm ve ilk skorlama fırsatı ayrı ölçülür. Mevcut fırsat ölçütü,
  en az bir servisin skorlanmasıdır. Süre, olay zamanındaki pencere sonu ile
  planlanan müdahale başlangıcı arasındaki farktır; uçtan uca çevrimiçi
  algılama gecikmesi veya Collector aktarım gecikmesi değildir.
- Takvim etiketi, gerçek etki veya servis bazında kesin anormallik etiketi
  sayılmaz. Müdahale receipt'inin ilk/son uygulanma zamanı ve hit sayısı
  ayrıca raporlanır. Alarm veren servis, kök nedenin doğru bulunduğu anlamına gelmez.
- Sayısal bir başarı eşiği konmaz. Teknik kabul başarısı ve model sonuçları
  ayrı raporlanır; pencereler bağımsız örnek kabul edilmez.

## Ön kayıt oluşturma ve doğrulama

`BankBackend-API/` içinde, mevcut ML ortamıyla:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/plan_fault_study.py plan --bundle models/runs/20261029-bank-repeats-v1 --report ../validation/fault-plan/acceptance-20261029-v1.json
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/plan_fault_study.py verify --study experiments/studies/OLUSTURULAN_FAULT_FORWARD
```

Araç yeni, zaman damgalı çalışma klasörüne özgün tasarımı, altı gerçek Runner
yapılandırmasını, bunların ve deterministik istek planlarının hash'lerini ve
planlama kodu ZIP'ini yazar. Model/eğitim manifesti ve ağırlık hash'leri,
özellik kaynak kodu/politikası, mevcut değerlendirme kodu, Python/paket ortamı
ve eğitimdeki uygulama görüntüleri ön kayda bağlanır. Python model dosyası
deserileştirilmez, test X'i/etiketleri okunmaz, trafik başlatılmaz.

Ön kaydın şeması `bank-fault-plan/1.0`'dır. İlk kaydın
`collector_implemented=false` alanı **plan oluşturulduğu andaki tarihsel durumu**
gösterir; özgün `study.json` değiştirilmez. Güncel uygulama durumu ayrı
`validation/fault-runtime/` kayıtlarındadır. `healthy_repeats.execute_study`, yapılandırmayı
sağlıklı oturum şablonuyla eşlediği için bu arıza planını çalıştıramaz.
Planlama aracında `run` komutu yoktur; toplama `scripts/fault_study.py` ile yapılır.

## Uygulanan çalıştırma kontrolleri

1. Bütün ön kayıt/config/hash/model/görüntü bağlarını, aktif kilidi ve geçmiş
   eğitim/test süreçleriyle ayrımı doğrula. Her oturum öncesi beş uygulamayı
   yeniden başlat; öncesi/sonrası gerçek süreç zamanlarını sakla.
2. Mevcut Runner'ın OTLP/Prometheus/kök iz kapsamı, saat, istek planı,
   mutabakat, sadece deneye ait hesapları temizleme ve mühür kontrollerini koru.
3. İlave HTTP kontrolü uygula: gecikmede 200; hatada normal okumalarda 200,
   yalnız müdahale aralığıyla gerçek istek zamanı kesişen transferlerde 503.
   Taşıma hatası, diğer kodlar veya sağlıklı bölümde beklenmeyen hata teknik
   başarısızlıktır. 503 gözlemi ve aynı lease/servis receipt'iyle müdahaleyi doğrula.
   Zaman sınırındaki isteğin gecikmeli sunucuya ulaşabileceğini hesaba kat.
4. İlk teknik başarısızlıkta dur, tamamlanmış/kısmi kayıtları koru; otomatik
   devam/tekrar veya başarım düşük diye durma yoktur. Kesinti kurtarması mevcut
   sahiplik/TTL/temizleme kurallarını kullanır; kısmi veri eğitim/teste kabul edilmez.
5. Altı oturumdan sonra yalnız bu çalışma seçilerek ayrı ortak veri/özellik
   üret; mevcut `evaluate --test-features` yoluyla yeniden fit/kalibrasyon
   yapmadan puanla. Sonuç, karar dışı pencereler, HTTP/receipt bulguları ve
   teknik kabul ayrı kaydedilsin. Geriye dönük plan değiştirme yapılmasın.

Kaynak baskısı, gerçek bağımlılık erişim arızaları, kaynak servis sıralaması,
eksik telemetri ve daha fazla tekrar sonraki paketlerdir; ana kapsam korunur.

## Çalıştırma ve kesinti kurtarma

`experiments/fault_study.py`, ilk ön kayıt/kod/model/ortam hash'lerini ve ayrı
kabul kanıtındaki `study_sha256` değerini doğrular. Eğitim/doğrulama ile önceki
sağlıklı testin gerçek süreç kimlikleri ve yakalama aralıkları dışlanır. Ayrı
`collection.json` ilerleme kaydı, kaynak ZIP'i, ön/son bağlamlar, müdahale kalite
kayıtları ve `collection-seal.json` üretilir. `study.json` baytları aynı kalır.

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/fault_study.py preflight --study experiments/studies/20261029T125927Z-fault-forward --preregistration-proof ../validation/fault-plan/acceptance-20261029-v1.json --live
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/fault_study.py run --study experiments/studies/20261029T125927Z-fault-forward --preregistration-proof ../validation/fault-plan/acceptance-20261029-v1.json
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/fault_study.py verify --study experiments/studies/20261029T125927Z-fault-forward --preregistration-proof ../validation/fault-plan/acceptance-20261029-v1.json
```

`preflight` trafik üretmez. `run` altı oturumu bir kez ve sırayla çalıştırır;
mevcut `collection.json` varken yeniden deneme yapılmaz. Gecikmede bütün
planlı istekler HTTP 200 olmalıdır. Hata senaryosunda arıza aralığının tamamen
içinde kalan transferlerin 503 olması, 503'lerin doğru uç/zaman aralığında
kalması ve receipt hit sayısının gözlenen 503 sayısıyla eşleşmesi gerekir.
Arıza sınırını kesen istekler ayrı ele alınır. Planlı istek kaybı/tekrarı,
taşıma hatası, beklenmeyen kod ve yanlış lease/servis/zamanlı receipt reddedilir.

`fault-study.lock` bütün paket boyunca tutulur; başka süreçteki Runner ve
başlatma/test/elle arıza betikleri bu kilide saygı gösterir. Oturum kilidi ve
TTL tabanlı arıza temizliği mevcut Runner'a aittir. Kesinti sonrası:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/fault_study.py recover --study experiments/studies/20261029T125927Z-fault-forward
```

Canlı sahip, farklı kilit sahibi veya belirsiz aktif oturum varsa kurtarma
reddedilir. Ölü sahibin oturumu mevcut `recover` yoluyla temizlenir; kısmi paket
`interrupted` kalır ve değerlendirmeye kabul edilmez. Tamamlanıp mühürlenmiş,
yalnız son kilit bırakma adımı kesilmiş pakette ise bütünlük yeniden kontrol
edilir; geçerse tamamlanmış kayıt korunur. Kilitleri elle silmeyin.

## Altı oturum tamamlandıktan sonra işleme

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/process_fault_study.py --study experiments/studies/20261029T125927Z-fault-forward --preregistration-proof ../validation/fault-plan/acceptance-20261029-v1.json --prepared datasets/prepared/20261029-fault-v1 --features datasets/features/20261029-fault-v1 --evaluation models/runs/20261029-fault-test-v1 --report ../validation/fault-runtime/results-20261029-v1.json
```

İşlemci önce altı oturumun tamamlanmasını, tüm kaynak ve bağlam mühürlerini,
gerçek süreç/zaman ayrımını, HTTP/receipt kurallarını ve DB temizliği kanıtını
doğrular. Bundan önce yeni veri/model çıktısı yaratılmaz. Sonrasında yalnız bu
altı Bank/test kaydı ortak veri ve özellik üretimine girer. RCAEval katılmaz;
mevcut `evaluate_study(..., test_features=...)` kullanılır, fit/kalibrasyon yoktur.

Özetler yöntem/müdahale/hız/oturum bazındadır. Karar verilemeyen pozitifler hem
sayılır hem tüm pozitif paydasında tutulur; karar verilmişler içindeki duyarlılık
ve karar kapsamı ayrıca gösterilir. Tamamı kararsız veya hiç alarm olmayan bir
model teknik bütünlük kontrolünden geçebilir. Ön bölümde zaten alarm üreten
oturum işaretlenir; alarm müdahalenin etkisine ilişkin nedensel kanıt sayılmaz.
Toparlanma ikili başarı hesabına girmez. HTTP/receipt kanıtı, mevcut temel kalite,
işleme kodu ZIP/hash'i ve başarısız işleme denemesinin kaydı da saklanır.

29 Ekim toplama öncesi doğrulaması: **106 Python testi** (45 deney, 24 model/işlemci, 37 veri)
geçti. Deney testleri standart Python'da da geçti. Canlı ön kontrol eğitimdeki
uygulama görüntülerini ve temiz DB durumunu doğruladı. C# görüntüleri yeniden
derlenmedi. Sonraki gerçek toplama 6/6 geçti; ortak veri/özellik
`datasets/{prepared,features}/20261029-fault-v1`, değerlendirme
`models/runs/20261029-fault-test-v1`, teknik kabul
`../validation/fault-runtime/results-20261029-v1.json` altında kaydedildi.
Teknik kabul geçmesi, model başarımının yeterli bulunması değildir.
