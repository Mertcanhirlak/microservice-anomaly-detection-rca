# Mikroservislerde Anomali Tespiti ve Kök Neden Yerelleştirme

*Microservice Anomaly Detection and Root Cause Localization*  
Teknik proje dokümanı · Mezuniyet projesi · 24 Kasım 2026

## Projenin amacı

Bir mikroserviste başlayan gecikme veya hata, onu çağıran servislerin ölçümlerine de yansır. Örneğin Account yavaşladığında Transfer işlemi ve Gateway yanıtı da yavaşlayabilir. Bu nedenle operatörün iki ayrı soruya yanıt vermesi gerekir. Sistemin davranışı normalden saptı mı? Sapma hangi serviste başlamış olabilir?

Proje, bu soruları beş mikroservisli bir banka uygulamasında inceler. Servislerin sağlıklı davranışını ölçümlerden öğrenir, çalışma sırasında yeni sapmaları işaretler ve dağıtık çağrı izleriyle olası kaynak servisi belirler. Panel alarmı, kaynak adayını, adayı destekleyen çağrı veya CPU kanıtını ve eksik gözlemleri gösterir. Kanıt tek aday için yetersiz kaldığında panel kararsızlığı belirtir.

## Mimari

Mevcut BankBackend-API ve banka arayüzü deney ortamı olarak kullanılır. Bankacılık işlemleri ASP.NET Core ve .NET 8 ile, veri hazırlama ve çıkarım Python ile çalışır. Docker Compose, banka servislerini, veri depolarını ve gözlemlenebilirlik bileşenlerini yerelde çalıştırır. Bankanın Risk servisi finansal iş kurallarını yürütür. Telemetri analizi ayrı bir araştırma bileşenidir.

| Servis | Sorumluluk |
|---|---|
| **Gateway** | Banka arayüzünden gelen HTTP isteklerini YARP ile ilgili servise yönlendirir. |
| **Customer** | Kimlik doğrulama, müşteri bilgileri ve müşteri durumunu yönetir. |
| **Account** | Hesap, bakiye ve hareket kayıtlarını yönetir. Transferin kalıcı kayıtlarını tek veritabanı işlemi içinde yazar ve aynı işlemin tekrar kaydedilmesini engeller. |
| **Transfer** | Müşteri durumunu kontrol eder, Risk değerlendirmesini çağırır ve işlemi Account’a iletir. |
| **Risk** | Transfer risk kurallarını uygular ve işlem olaylarından finansal risk kayıtlarını oluşturur. |

Account, Customer ve Risk ayrı PostgreSQL veritabanlarına sahiptir. Customer, Redis önbelleği kullanır. Gateway ve Transfer iş verilerini servislerin HTTP sözleşmeleri üzerinden alır. [Servis ve veri sahipliği kararı](BankBackend-API/docs/architecture/002-customer-risk-split.md)

```mermaid
flowchart LR
    UI["Banka arayüzü ve deney trafik üreteci"] --> BANK["Beş .NET banka servisi"]
    BANK -->|"OpenTelemetry metrikleri ve izleri"| OTEL["OpenTelemetry Collector"]
    OTEL --> JA["Jaeger"]
    OTEL --> PR["Prometheus"]
    OTEL --> RAW["Yerel OTLP arşivi"]
    RAW --> AD["Python canlı adaptör"]
    CPU["Docker CPU sayaçları"] --> AD
    AD -->|"10 saniyelik özellik penceresi"| API["Python analiz API’si"]
    API --> PANEL["Yerel analiz ekranı"]
```

Collector telemetriyi toplar. Jaeger çağrı zincirlerini, Prometheus ölçüm zaman serilerini incelemek için kullanılır. Canlı adaptör, arşivlenen OTLP kayıtlarını artımlı okur ve Docker CPU sayaçlarını salt okunur toplar. Analiz API’si hazır pencereleri değerlendirir. Yerel ekran servis puanlarını, alarm kanallarını, kaynak kanıtını ve karar kapsamını gösterir. [Canlı telemetri rehberi](BankBackend-API/LIVE_MONITOR.md) · [Analiz API’si](BankBackend-API/ML_API.md)

## Veri ve anomali tespiti

Eğitim ve kalibrasyon verisi, yerel banka ortamında sentetik hesaplar ve isteklerle üretildi. İstek üreteci transfer, bakiye sorgulama ve hareket geçmişi işlemlerini farklı hız, trafik biçimi ve işlem karışımlarında çalıştırır. İki ayrı günde toplanan sağlıklı paket 48 oturum ve 71.250 başarılı ölçüm isteği içerir. Oturumların 24’ü eğitim, 24’ü sağlıklı kalibrasyon için ayrıldı. Aynı uygulama süreç grubuna ait oturumlar tek rolde tutuldu. [Veri toplama sonuçları](dengeli_veri_ikinci_gun_asama20_2026-11-02.md) · [Eğitim düzeni](BankBackend-API/TWO_DAY_TRAINING.md)

Her servis için 10 saniyelik pencerede CPU kullanımı, bellek, istek hızı, medyan iz gecikmesi ve izlerdeki hata oranı hesaplanır. Önceki 60 saniyeden gelen CPU ve gecikme bağlamı ile toplam yedi özellik elde edilir. Karara yalnız olay zamanı pencere sonunu aşmayan ve kapanışa kadar ulaşan ölçümler girer. Geç telemetri için 15 saniyelik geliş payı vardır. Geçmişi veya gerekli ölçümü eksik olan servisler veri kalitesi kurallarına göre değerlendirme dışında kalabilir.

Karşılaştırma dört yaklaşımı kapsar. İlk ikisi dayanıklı istatistiksel sapma ve yönlü dayanıklı sapmadır. Diğer ikisi servis başına Isolation Forest ve bu modelin gecikme ile hata kontrollerini de içeren birleşik sürümüdür. Modeller normal davranışı sağlıklı kayıtlardan öğrenir. Alarm eşikleri ayrı sağlıklı pencerelerde kalibre edilir. Arıza etiketleri deney sonuçlarını puanlamak için saklanır. Şu anki canlı API, bu karşılaştırmadaki sabit **yönlü dayanıklı sapma** yöntemini kullanır. Gecikme ve hata oranındaki artışlara tek yönlü bakar. Isolation Forest deneysel karşılaştırmanın ML bileşenidir. [Yöntemler ve karar kuralları](BankBackend-API/V2_DEVELOPMENT.md) · [Canlı çıkarım sözleşmesi](BankBackend-API/ML_API.md)

## Kaynak servis nasıl belirlenir?

Anomali tespiti ve kaynak yerelleştirme ayrı çıktılardır. Uygulama gecikmesi ve hata oranı, model sapması ve CPU kısıtlanması ayrı sinyaller olarak tutulur. Canlı panel HTTP hata zincirini ve varsa CPU kaynak adayını gösterir. Gecikme sıralaması araştırma arşivlerinde çevrimdışı değerlendirilmiştir.

- **Gecikme.** Aynı iş yükünde, aynı servis ve işlem için sağlıklı p95 referansı kullanılır. Sunucu span’ının toplam süresinden alt çağrı beklemeleri çıkarılır. Çakışan beklemeler bir kez sayılır. Kalan süre, servise ait gecikmeyi yaklaşık olarak gösterir.
- **HTTP 5xx.** Gateway’in hata yanıtından başlanır. Aynı HTTP kodunu taşıyan istemci ve sunucu span’ları ebeveyn ilişkileriyle eşleştirilir. Tek bir doğrulanmış zincirin sonunda kalan servis kaynak adayıdır. Uygulanan kural, bir pencerede en az beş hata izinin aynı adayı desteklemesini ve gözlenen hata izlerinin bu adayla tutarlı olmasını ister.
- **Yetersiz kanıt.** Gecikme sıralamasında eksik servis görünürlüğü, HTTP zincirinde kopuk bağlantı veya çelişen kaynaklar tek aday verilmesini engelleyebilir. CPU sayaçlarının eksikliği, uygulama ve model kanallarından gelen geçerli alarmları tek başına kapatmaz.

Örneğin Gateway’in Transfer’den bir 503 alması tek başına Transfer’i kaynak yapmaz. Transfer’in Account’a yaptığı çağrı ve Account’un sunucu span’ı da aynı 503 ile bağlıysa Account aday olur. Aday, gözlenen hata yanıtının kaynağını ifade eder. Daha derin altyapı nedenlerini belirlemek için ek kanıt gerekir. [Gecikme sıralaması](canli_iz_kaynak_siralamasi_asama46_2026-11-08.md) · [HTTP hata zinciri](canli_http_hata_kaynagi_asama48_2026-11-08.md)

## Deney ve değerlendirme

Her kontrollü arıza oturumu, aynı tohum ve istek planını kullanan sağlıklı bir oturumla eşleştirilir. Gecikme, HTTP 503 ve CPU baskısı kontrollü olarak uygulanır. Hedef servis, müdahale zamanları, telemetri, istek kayıtları ve temizlik sonucu ayrı tutulur. Eksik telemetri etkisi, aynı kayıtlar üzerinde belirli sayaçları veya span’ları çıkararak ölçülür.

Değerlendirmede olay tespiti, sağlıklı pencerelerde yanlış alarm, ilk alarmın teslim süresi, kaynak sıralamasının birinci adayı ve aday verilemeyen olaylar ayrı sayılır. Geçiş ve toparlanma pencereleri ayrıca raporlanır. Komşu pencereler aynı oturuma ait olduğundan olay sayısı ve pencere sayısı ayrı yorumlanır. Deney manifestleri, sürüm ve SHA-256 kayıtları sonuçların yeniden üretilebilmesini sağlar.

19 Kasım’daki bağımsız Account ve Risk HTTP 503 çalışması 12 çift ve 24 oturumda tamamlandı. Uygulama kuralı ve yönlü r2 12/12 olayı, Isolation Forest 1/12 olayı yakaladı. 324 sağlıklı pencerede sırasıyla 3, 43 ve 50 alarm gözlendi. Tam çağrı zinciri 12/12 doğru aday verdi. Rastgele ve ardışık iz kaybında aynı olaylar için her koşuldaki 120 tekrar da kararsız kaldı. [Bağımsız sonuçlar ve deney sınırları](calisma_plani_2026-11-18.md#bağımsız-veri-setinin-teknik-kapanışı)

| Önceki geliştirme çalışması | Gözlenen sonuç |
|---|---|
| Canlı CPU baskısı, dört müdahale | Uygulama kuralı ve kalibre CPU ayrı ayrı 3/4 olay yakaladı. Yönlü model 2/4 olay yakaladı. Uygulama ve model 108 sağlıklı pencerede alarm vermedi. |
| Canlı gecikme ve HTTP 503, dört müdahale | Uygulama kuralı ve yönlü model ayrı ayrı 4/4 olayı yakaladı. 108 sağlıklı pencerede alarm oluşmadı. İlk tam alarm yaklaşık 35 saniyede teslim edildi. |
| Aynı gecikme ve 503 kayıtlarında çevrimdışı kaynak sıralaması | Gecikme dalı iki Account olayında, HTTP dalı iki Transfer olayında doğru kaynak verdi. Birlikte 4/4 doğru aday oluştu. Gateway istemci veya Transfer sunucu span’ları çıkarıldığında HTTP dalı aday vermedi. |

Bu sayılar yerel kontrollü deneyleri ve ilgili geliştirme kayıtlarını kapsar. Trafik profili, arıza şiddeti, eksik iz kapsamı ve karar verilemeyen pencereler yorumda önem taşır. [CPU sonuçları](canli_tekrar_ve_eksik_telemetri_asama45_2026-11-08.md) · [Canlı uygulama arızaları](canli_uygulama_arizasi_asama47_2026-11-08.md) · [Çevrimdışı kaynak sonuçları](canli_http_hata_kaynagi_asama48_2026-11-08.md)

## Gösterim ve yeniden kurulum

Analiz ekranında önce sağlıklı pencereyi, ardından Risk 503 ve eksik çağrı izi örneklerini aç. Uygulama kartını, kaynak adayını ve **HTTP çağrı zinciri** bölümünü karşılaştır. Canlı izlemeye dönüp banka arayüzünden bir hesap okuması yaptığında yeni pencere ve bu isteği işleyen servisler görünür. Jaeger’dan isteğin servisler arasındaki yolu incelenebilir. [Kurulum ve prova akışı](BankBackend-API/REPRODUCTION.md)

23 Kasım’da temiz kopyada beş servisin sağlık uçları, kayıtlı Risk 503 demosu ve yeni canlı hesap pencereleri doğrulandı. Donmuş model ve kalibrasyon paketi yerel demo için gerekli girdileri içerir. Tarihsel deneylerin tamamını yeniden çalıştırmak, ilgili arşivlere de erişim gerektirir. [Temiz kurulum kaydı](validation/release-20261123/clean-checkout.json) · [Deney arşivleri rehberi](BankBackend-API/LIVE_VALIDATION.md)
