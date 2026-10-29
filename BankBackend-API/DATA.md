# Ortak telemetri okuyucusu ve sağlıklı kayıt toplama

28 Ekim 2026. Beş servis korunur. Bu katman Bank oturumları ve indirilen altı RCAEval örneğini ortak sütunlarla okur; model öğrenmez, veri boşluğu doldurmaz. İlk kapasite taramasıyla bir sağlıklı kayıt başlangıcı üretir. [Deney motoru rehberi](EXPERIMENTS.md), [veri stratejisi](../research/veri_arastirmasi_2026-10-27.md).

## Çalıştırma

PowerShell'de depo klasöründen, ortam [MICROSERVICES.md](MICROSERVICES.md) ile açıkken:

```powershell
rtk proxy python scripts/collect_healthy_study.py
```

Bu komut 1, 4, 10 ve 20 istek/saniye seviyelerinde 20 saniye ısınma + 30 saniye ölçüm yapar. Her seviye temizleme ve veri aktarımı tamamlandıktan sonra başlar. Kalite başarısızsa veya p95 1 saniyeyi aşarsa artış durur. Bu eşik bir araştırma başarısı/SLA iddiası değil, başlangıç taramasının önceden yazılmış işletim sınırıdır.

Başarılı seviyelerden en düşük, bir iç seviye ve en yüksek geçen seviyenin en fazla yarısı seçilerek her birinde 180 saniyelik sağlıklı kayıt üretilir. Örneğin 20'ye kadar geçerse 1/4/10 seçilir. En yüksek seviye de geçerse gerçek kapasite sınırı bulunmuş sayılmaz; yalnız bu taramada kabul edilen yük aralığı bilinir. Seviyeler seçilen trafik karışımına, aynı bilgisayara ve kayıtlı çalışan görüntülere aittir. İncelenen aralıkta yeterli farklı seviye yoksa aynı sayıya farklı isimler verilmez.

Çıktı `experiments/studies/<UTC>-healthy/study.json`; her alt oturum yine `experiments/runs/` altında. Kaynak koduna veya oluşturulan JSON'a sonradan yapılan değişiklik çalışan Python sürecinin politikasını değiştirmez. Ölçüm sırasında başka test, derleme, veri dönüştürme veya banka işlemi çalıştırılmamalı. Kesintiyle durdurulmuş çalışmayı otomatik devam ettirme yok; önce sahip oturumun durumunu inceleyip gerekirse [Recover](EXPERIMENTS.md) kullanın. Başka bir çalışma başlatmak yeni kimlik ve ayrı deneydir.

Parquet okuyucu için yalnız `requirements-data.txt` içindeki PyArrow 26.0.0 gerekir. Bu bilgisayarda önceki araştırmadan `../tmp/research_runtime` altında mevcut; araç onu bulur. Başka ortamda uygun Python'a:

```powershell
rtk proxy python -m pip install -r requirements-data.txt
```

Trafik denemeleri bitince yeni ve mevcut olmayan bir çıktı klasörü verin:

```powershell
rtk proxy python scripts/prepare_ml_data.py --output datasets/prepared/ilk-hazirlik
rtk proxy python scripts/prepare_ml_data.py --output datasets/prepared/ilk-hazirlik --verify
rtk proxy python -m unittest discover -s ml_data/tests -v
```

Gerekirse `python` yerine mevcut Python çalıştırıcısının tam yolunu kullanın; `--dependency-path` PyArrow klasörünü, `--research` kaynak araştırma klasörünü seçer. Dönüştürme ve doğrulama mevcut deney kilidi varken çalışmaz. Çıktı veya ham veri üzerine yazılmaz. Hatalı dönüştürme `manifest.json` içinde `failed` kalır; sonraki denemede yeni bir çıktı dizini seçin.

## Ortak sözleşme: telemetry-common/1.1

1.1, Bank spanlarının ham OTLP instrumentation scope adı/sürümünü de korur. 1.0 çıktıları çevrimdışı doğrulanmaya devam eder. Pencere/özellik ve eğitim grafı için [FEATURES.md](FEATURES.md) kullanılır; güncel hazırlanmış sürüm `datasets/prepared/20261028-v3`, özellik çıktısı `datasets/features/20261028-v2`.

| Çıktı | İçerik |
|---|---|
| `metrics.parquet` | Oturum/kaynak, UTC nanosaniye, servis/instance, metrik/birim/semantics, ayrı int64/float64 değer, gözlem durumu, eksiklik nedeni, scope, temporality, histogram ve attribute JSON'u |
| `spans.parquet` | Metin trace/span/parent kimlikleri, kaynak/kanonik servis adı, operasyon, varsa kind ve scope, UTC nanosaniye, normalize ve özgün süre, ham/protokol durum alanları |
| `incidents.jsonl` | Kaynak servis, arıza, enjeksiyon zamanları ve etiket kaynağı; telemetri tablolarından ayrı |
| `split-catalog.json` | 735 vaka için zaman çakışma grupları ve bölme politikası; indirilmiş veri listesi değildir |
| `topology.json` | Tek anlamlı gözlenmiş parent referanslarından servis ilişkileri; mevcut dosyalardaki tüm spanlarla çıkarılmış inceleme çıktısı |
| `quality.json` | Kaynak başına satır/servis kapsamı, eksik durumlar, metrik boşluk/tekrarları, çözülemeyen/çok anlamlı parent kimlikleri, korunan yinelenen kayıtlar |
| `manifest.json` | Girdi hash'leri, gerçek okunan oturumlar, reddedilen Bank kayıtları, okuyucu hash/sürümü, çıktı hash'leri ve durum |

Ham kaynaklar değişmez; ortak dosyalar seçilmiş alanların tipli izdüşümüdür, kaynakların tüm sütunlarının birebir kopyası değildir. Bank dosyalarının oturum mührü/kalitesi; RCAEval'in önceki sabit sürüm indirme hash'leri okunmadan önce doğrulanır. Başarısız/iptal/kısmi kurtarma Bank kayıtları alınmaz, ret gerekçeleri kaydedilir. Parquet çıktıları parça parça yazılır; milyonlarca spanın tamamı belleğe yüklenmez. İlişki indeksi geçici SQLite dosyasıdır; yalnız bu dönüştürmenin oluşturduğu dosya iş bittikten sonra kaldırılır.

Zamanlar tamsayıdır; nanosaniyeler float üzerinden dönüştürülmez. Büyük metrik tamsayıları ayrı int64 sütununda korunur. Kaynaktaki null/NaN sonlu değere dönüştürülmez. Bank'ta dosyada bulunmayan bir zaman için yeni satır üretilmez; boşluk kalite raporunda görünür. Histogramlarda tek bir skaler değer uydurulmaz; dağılım ve birim korunur. Kümülatif sayaçları fark/hıza dönüştürmek henüz bu okuyucunun işi değildir.

## Kaynak farkları

- Bank zamanları nanosaniye, RCAEval metrik zamanı saniye. RCAEval `startTime` ve Jaeger biçimindeki `duration` mikro-saniye sözleşmesiyle dönüştürülür; her spanın `startTimeMillis == startTime // 1000` ilişkisi kontrol edilir. Görüntüleme amaçlı `time` metni hizalamada kullanılmaz.
- Yalnız Online Boutique izlerindeki `frontendservice → frontend` eşlemesi uygulanır; özgün ad ayrı sütunda kalır. Diğer sistemlere aynı eşleme yayılmaz. Metrik öneki her zaman iş servisi demek değildir; proxy/Redis gibi bileşenler otomatik atılmaz.
- RCAEval metriklerinin fiziksel birimleri/hesap türleri dosyada tam tanımlı olmadığı için `unit=null`, `semantics=provider_derived_unspecified` tutulur. Bank CPU saniyesi, bellek baytı veya istek sayısı ile doğrudan eşdeğer sayılmaz. Ayrı sistemlerde ayrı özellik/model kurulacak.
- Bank HTTP durumu mevcutsa hata göstergesi çıkarılır; 4xx gözlenmesi arıza kaynağı etiketi değildir. RCAEval'de 0/9/13/14/400 veya null tek bir HTTP/GRPC eşiğine sokulmaz: `error_observed=null`, özgün durum korunur. Eksik durum sağlıklı sayılmaz. Bank OTEL status da ayrı ham alandadır.
- Bir parent kimliği birden çok servise karşılık geliyorsa ilişki uydurulmaz. Olmayan parent, özellikle dışarıda kalan yük üretici parent'ı, kaynak servisin sağlıklı olduğunu göstermez. Yinelenen spanlar silinmeden raporlanır; sonraki özellik katmanı bunları ele almalıdır.
- RCAEval enjeksiyon bitişi bilinmiyorsa null kalır; kayıt sonu arıza bitişi sayılmaz. Bank kontrol bitişi bilinir ama gözlenen kullanıcı etkisi başlangıç/bitişi ayrıca ölçülmeden doldurulmaz.

## Bölme ve veri sızıntısı

Katalogda RE2-OB tekrar 1/2/3 sırasıyla eğitim/doğrulama/teste ayrılır. Aynı sistemde zamanları çakışan vakalar bağlı grup olur; farklı roller çakışırsa grup karantinaya alınır. RE2-TT dış değerlendirme tasarımı bekleyen bölüm, diğer veri aileleri geliştirme/audit bölümüdür. Katalogda bulunmak, dosyanın indirildiği veya değerlendirildiği anlamına gelmez. İndirilen altı örnek biçim geliştirmek içindir; tam 90 vakalık deney henüz yoktur. Test tekrarları indirilip yöntem ayarı için incelenmedi.

Yeni uzun Bank kayıtları farklı tohumlarla `train_candidate` olarak işaretlidir. Başlangıç kalibrasyonu ve eski kısa pilotlar `development_only` kalır. Aynı oturumun komşu pencereleri rastgele farklı bölmelere dağıtılmaz. Yeni bağımsız doğrulama ve test oturumları daha sonra üretilecek; bu kayıtlarla henüz model eğitilmedi veya eğitim yeterliliği kanıtlanmadı.

Bu dosyalar özellik matrisi değildir. Oturum/vaka/trace/span/hesap kimlikleri, dosya yolu, arıza etiketleri/zamanları, trafik yapılandırmasındaki cevabı ele verebilecek alanlar modele verilmemeli. Özellik üretiminde izin verilen sayısal ölçümler açıkça seçilmeli; bütün Parquet sütunları otomatik öğrenmeye verilmemeli. Model ayarları/ölçekler/eşikler ve sabit metrik seçimi yalnız eğitim/doğrulamada öğrenilecek. `topology.json` tam gözlemle üretilir; testin geleceği veya maskelenmiş spanlar kullanılarak elde edilmiş bu graf eksik veri yöntemine gizlice verilmez. Sağlıklı eğitim grafı ile o anda gözlenebilir graf sonraki aşamada ayrı kurulacak.

## Ölçüm düzeltmesi ve dayanaklar

Yeni Bank `Bank.Service` Meter sürümü 1.1.0'dır. Süre zaten saniye kaydediliyordu; varsayılan `[0,5,10,...]` histogram aralıkları kısa isteklerde fazla kaba kaldığı için 5 ms–10 saniye aralığına uygun sınırlar eklendi. Eski 1.0.0 kayıtları değiştirilmedi; scope/instance/boundary farklılıkları sonraki fark alma ve özellik üretiminde korunmalı. Önceki istemci p95 sonuçları bu histogramdan hesaplanmadı.

- [OpenTelemetry .NET histogram view yapılandırması](https://github.com/open-telemetry/opentelemetry-dotnet/blob/main/docs/metrics/customizing-the-sdk/README.md).
- [Jaeger JSON modelindeki startTime/duration mikro-saniye alanları](https://pkg.go.dev/github.com/uber/jaeger@v1.17.0/model/json#Span).
- [RCAEval yayıncı veri kartı](https://huggingface.co/datasets/phamquiluan/RCAEval); gerçek dosyalar `afeacb11bcc94dadfd1c8f483ee4377b2b8b614e` sürümünden ve mevcut SHA256 kanıtlarından okunur. Veri atıf/lisans kaydı önceki araştırmada korunur.
