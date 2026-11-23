# Veri toplama — son kullanıcı sürümü 2

**1 Kasım güncellemesi:** Yeni normal trafik kapsamı için
[dengeli tarif 3 rehberini](BALANCED_DATA_COLLECTION.md) kullanın.
`Collect-BalancedData.ps1 -CollectionDay 1/2`, her gün 12 eğitim + 12 ayrı
doğrulama koşulu üretir. İkili süreç grupları fresh/continuing durumlarını
roller arasında paylaşmadan kapsar. Aşağıdaki sürüm 2 komutları önceki
arıza/geliştirme paketleri için korunur; eski planlar değiştirilmez.

Bu araç yerel bilgisayarda çalışır; açık bir yapay zekâ sohbeti/API gerekmez.
Çalışan beş mikroservisin gerçek metriklerini ve işlem izlerini kaydeder.
Toplama sonunda otomatik olarak **Parquet, sayısal özellik tabloları ve veri
kalite raporu** üretir. Model eğitimi ve model başarısı ölçümü ayrı aşamadır.

## Önerilen tek komut

Docker Desktop ve mevcut mikroservis ortamı açıkken herhangi bir PowerShell
penceresinde çalıştırın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-Data.ps1"
```

Varsayılan `development` paketi **16 oturumdur**: dört sağlıklı eğitim adayı,
dört ayrı sağlıklı doğrulama, dört sağlıklı kontrol ve bunlarla eşlenmiş dört
arıza deneyi. Yaklaşık **2–2,5 saat** sürer; kesin planlı süre başta yazılır.
Koşullar kayıtlı bir sırayla iç içe yürütülür. Aynı paketi farklı günlerde
yeni varsayılan tohumlarla toplamak yararlıdır. İlk çalışma, nihai veri
yeterliliği taahhüdü değildir; sonrasında kapsam raporunu inceleyeceğiz.

Ortam kapalıysa, Docker Desktop'ı açtıktan sonra mevcut görüntülerle başlatın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Start-Microservices.ps1" -NoBuild
```

`rtk` ve `../tmp/ml_venv/Scripts/python.exe` kurulu olmalıdır; mevcut bilgisayarda
hazırdır. Başka konum için `-PythonPath` verilebilir. Bir paketi sürdürürken
Python/kod/görüntü ortamını değiştirmeyin. Görüntü/veritabanı hacmi silinmez.

## Aynı veri mi üretilecek?

- Her yeni paket varsayılan olarak yeni bir rastgele tohum alır. İşlem sırası,
  tutarlar, gönderen yönleri ve isteklerin zamanları buna göre yeniden belirlenir.
- İstekler her zaman eşit aralıkta gelmez; her istek dilimi içinde kontrollü
  zaman sapması vardır. Bu, üretim trafiğinin tam modeli değildir.
- İstemci süreleri ve gönderim planlaması `perf_counter_ns` ile aynı yüksek
  çözünürlüklü saat alanında ölçülür; saat uygulaması/çözünürlüğü manifestte
  kaydedilir. Servis içi metrik ve iz süreleri kendi telemetrisinden gelir.
- Dengeli, okuma ağırlıklı ve yazma ağırlıklı üç işlem karışımı vardır.
- 1/4/10 istek/sn yanında yükselme, düşme, rampa ve patlama desenlerinden seçilen
  değişken trafik bulunur. Isınma uzun paketlerde 90/120 saniye arasında değişir.
- Her arızalı oturumun **aynı istek planını** kullanan sağlıklı kontrolü vardır.
  Bu iki planın aynı olması amaçlıdır; iki ayrı iş yükü çeşitliliği sayılmaz.
  Farklı servis süreçleriyle, sırası baştan rastgele belirlenerek çalıştırılır.
- Normal eğitim ve doğrulama oturumları farklı plan/tohum ve süreç gruplarıdır.
  Kontrol ve arızalı eşler `development_only` rolündedir; eğitime katılmaz.

`-Seed 12345` özellikle verilirse aynı paket tarifinin iş yükü tekrarlanır;
ölçülen gecikme/CPU gibi değerler yine gerçek çalışma koşullarına bağlıdır.
Yeni çeşitlilik için varsayılan yeni tohum kullanın. Kimlik/trace ID farkı
tek başına veri çeşitliliği sayılmaz. Plan hash'leri gerçek iş yüküne göre
hesaplanır; beklenmeyen tekrarlar ve roller arası aynı plan kontrol edilir.

## Paketler ve roller

| Paket | Varsayılan oturum | Yaklaşık süre | Amaç |
|---|---:|---|---|
| `development` | 16 | 2–2,5 saat | Önerilen günlük geliştirme paketi; eğitim/doğrulama + dört kontrol/arıza çifti |
| `healthy-train` | 8 | 1–1,25 saat | Yalnız sağlıklı eğitim adayı |
| `healthy-validation` | 8 | 1–1,25 saat | Yalnız ayrı sağlıklı doğrulama |
| `fault-development` | 32 | 4–5 saat | Dört arıza × dört trafik ailesi; her hücrede sağlıklı kontrol/arıza çifti |
| `pilot` | 4 | 17–22 dk | İki eşlenmiş çiftle düzeneğin kontrolü; bütün kayıtlar geliştirme rolünde |

Paket seçmek için komuta `-Package healthy-train` gibi ekleyin. `development`,
`fault-development`, `pilot` varsayılan bir tekrar; sağlıklı özel paketler iki
tekrar içerir. `-Repeats 2` ile artırılabilir; en çok beş, pilot hep bir tekrar.
Günlük pakette her arıza türü bir trafik ailesinde çalışır; bütün arıza×trafik
çarpımı aynı gün kapsanmış sayılmaz. Tam çapraz seçki için `fault-development`
vardır. Koşul/karışım/tekrar kapsamı kalite raporunda görünür.

Arızalar: Hesap +250/+700 ms, Transfer +700 ms ve Transfer 503. Uzun ölçümler
300 saniye; arıza başlangıcı 40/60/80, süresi 30/45/60 saniyeden plan sırasında
seçilir. Kontrol aynı karşılaştırma aralığına sahiptir. Toparlanma otomatik
sağlıklı sayılmaz. Kaynak baskısı, gerçek bağımlılık arızaları ve telemetri
maskeleme sonraki araştırma paketleridir; bu sürüm bunları üretmiş sayılmaz.

## Durum, duraklatma, devam

Başta yazılan **Kampanya:** klasör yolunu saklayın. İlerleme `console.log` ve
`state.json` içinde tutulur. Aşağıdaki `PAKET_KLASORU` yerine bu yolu yazın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-Data.ps1" -Action Status -CampaignPath "PAKET_KLASORU"
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-Data.ps1" -Action Stop -CampaignPath "PAKET_KLASORU"
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-Data.ps1" -Action Run -CampaignPath "PAKET_KLASORU"
```

`Stop` ikinci terminalden verilir; mevcut oturum bitip doğrulanınca duraklar.
`Run` yalnız temiz `paused` paketi sürdürür; biten oturumları tekrarlamaz.
Eşlenmiş çiftin ortasında uzun ara verilirse karşılaştırma raporu 30 dakikadan
uzun ölçüm başlangıcı farkını işaretler. Kayıt silinmez, yorumda dikkate alınır.

`-MaxSessions 1` ile bir oturumdan sonra duraklatılabilir. Varsayılan çalışma
süre bütçesi dört saattir; `fault-development` için `-MaxMinutes 360` kullanın.
Bütçe, sıradaki oturum ve iki dakikalık hazırlık payı sığmıyorsa oturum
arasında duraklatır; kesin zamanlı sonlandırıcı değildir. Duraklayan paket
aynı `Run` komutuyla sürdürülebilir. Önce plan için `-Action Plan` kullanın.

Ctrl+C, terminal kapanması, uyku veya elektrik kesintisi normal duraklatma
değildir. Kısmi kayıt korunur; otomatik tekrar/atlama yoktur. Ölü sahibi olan
kilit `-Action Recover -CampaignPath "PAKET_KLASORU"` ile incelenir; canlı sahip
reddedilir. Kurtarılan kısmi toplama `interrupted` kalır; sonrasında yeni paket
gerekir. Kilitleri elle silmeyin. Teknik hata veren paket otomatik sürdürülmez.

## Hazırlanan veriyi kullanmak

Tam toplama sonrası `Start`/`Run` otomatik hazırlama yapar. Sonuç:

`BankBackend-API/datasets/collections/KAMPANYA_ADI/`

- `prepared/`: birimleri, zamanları ve rolleri korunan metrik/iz Parquet'leri.
- `features/`: 10 saniyelik pencere ve önceki 60 saniyelik bağlamdan özellikler.
  Sayısal model sütunları etiket/arıza türü/plan meta verisinden ayrıdır.
- `quality.md`, `quality.json`: rol/servis başına kullanılabilir pencere,
  özellik eksikleri, sabit özellikler, kapsam, iş yükü tekrarları ve eşlenmiş
  kontrol/arıza yanıt farkları.
- `processing.json`, `processing-seal.json`: giriş seçkisi, kaynaklar ve
  bütünlük kanıtı. Model eğitilmediği ayrıca kaydedilir.

Ham JSON dosyaları doğrudan modele verilmez; otomatik hazırlama bu dönüşümü
yapar. Rapor, veri seçimini incelemek için hazırdır. Her satırın her modelde
kullanılabilir olacağı veya daha fazla veriyle modelin mutlaka düzeleceği
garanti edilmez. Örneğin arıza sırasında Risk servisine çağrı gitmeyebilir;
eksik gecikme gözlemi boş kalır ve karar kapsamına yansır, sıfır yapılmaz.
Sağlıklı hata oranının sürekli sıfır olması da normal olabilir; raporda görünür.

Hazırlamayı ertelemek için `-SkipPrepare` kullanın. Sonradan:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-Data.ps1" -Action Prepare -CampaignPath "PAKET_KLASORU"
```

Tamamlanmış aynı seçki tekrar hazırlanmaz; mevcut hazırlanmış kayıtların
bütünlüğü doğrulanır. Hazırlama sırasında da deney kilidi tutulur. Birden
fazla günün paketlerini birleştirmek, farklı kaynak/görüntüleri ayırmak ve
nihai model seçkisini belirlemek sonraki incelemede yapılır. Dış veri indirme
veya RCAEval kataloğu yerel Bank hazırlığı için gerekmez.

Teknik hata yüzünden `failed` kalan paketin sağlam kayıtları silinmez.
Normal `Prepare` böyle bir paketi reddetmeye devam eder. Bütün girişimleri
mühürlü ve incelenmiş bir kampanyada Python CLI'ının
`prepare --exclude-failed-session 16 --review-reason "TEKNIK_GEREKCE"` yolu,
yalnız teknik kabulü başarısız oturumu dışlayan ayrı `-reviewed` seçki
hazırlayabilir. Bu bir devam/retry komutu değildir; orijinal kampanya ve
roller değişmez. Başarılı kayıtların keyfî çıkarılması ve yarım eşlenmiş
çiftler reddedilir. 31 Ekim'deki ilk günlük kampanyanın 15 sağlam oturumu
bu yolla hazırlandı; ayrıntılar
[aşama 13 raporunda](../veri_toplama_analizi_asama13_2026-10-31.md).

## Kalite ve yeterlilik

Teknik hata, kaynak/görüntü/süreç değişikliği, beklenmeyen HTTP, istek kaybı,
yanlış arıza receipt'i ve DB temizleme sorunu ilk hatada durdurur. Düşük model
başarısı, zayıf gözlenen arıza etkisi veya eksik özellik oturumu gizleme/silme
gerekçesi değildir. Müdahale receipt'i uygulamayı doğrular; bütün arıza aralığının
her serviste anormal olduğunu kanıtlamaz. Eşlenmiş yanıt farkları betimleyicidir;
istatistiksel anlamlılık veya kesin kaynak sıralaması değildir.

Bu düzenek kontrollü beş servis/iki deney hesabı/tek bilgisayar ortamını temsil
eder. Farklı günlerde paketler alınsa da aynı hostun ortak etkisi kalır. Pencere
sayısı bağımsız deney sayısı değildir. Nihai yeterlilik; koşul kapsamı, bağımsız
tekrarlar, karar kapsamı ve daha sonra yeni kör testlerdeki belirsizlikle
değerlendirilir. Kör testler V2 modeli/eşikleri dondurulduktan sonra toplanacak;
bu paketler ve açılmış V1 testleri kör test sayılmayacak.

Varsayılan 10 GiB serbest disk/8 GiB büyüme bütçesi ve 512 MiB oturum payı vardır.
`-MinFreeGiB`/`-MaxGrowthGiB` planlamada değiştirilebilir; denetim oturum
aralarındadır. Bunlar ani dış disk tüketimine karşı kesin kota değildir.
Ölçümde bilgisayarı uyutmayın; kod/ortam değiştirmeyin veya derleme/test/ağır
analiz çalıştırmayın. Otomatik veri silme yapılmaz.

Windows'ta toplama ve hazırlama süresince otomatik boşta uykuya geçiş geçici
olarak engellenir; çıkışta bu istek bırakılır, kayıtlı güç planı değiştirilmez.
Ekran kapanabilir. Elle uyutma, kapağı kapatma, yeniden başlatma ve elektrik
kesintisi bu korumanın dışındadır. Gerçek pilotta otomatik uyku nedeniyle
istek kaybı yakalanmış, paket reddedilmiş ve bu koruma eklenmiştir.

Bittiğinde bana **kampanya klasörünü** iletmeniz yeterli. Ham veriler Git
dışındadır; yedeklerken kampanyayla birlikte `state.json` içindeki `run_path`
klasörlerini ve `datasets/collections/` çıktısını da kopyalayın.
