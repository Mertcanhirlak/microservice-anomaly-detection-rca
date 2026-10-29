# Karar 001 — İlk servis zinciri ve veri sahipliği

Tarih: 27 Ekim 2026. Durum: ilk uygulama dilimi. Kaynak başlangıcı: `1a2f10afc2b421c68d552fb05a2bd403d29e52c9` ve yerel başlangıç düzeltmeleri.

**Güncelleme:** Bu belge ilk üç süreçli dilimin tarihsel kararıdır. Güncel beş servis/veri sahipliği [Karar 002](002-customer-risk-split.md) ile uygulanmıştır.

## Hedef ve bu adımın sınırı

İlk hedef, mevcut ekranlardan yapılan transferi üç ayrı süreç/konteyner üzerinden çalıştırmak ve aynı trace içinde görmek: **bank-gateway → bank-transfer → bank-account**. Müşteri/kimlik ve risk ayrımı sonraki adımdır. Beş bağımsız iş bileşeni henüz tamamlanmış sayılmayacak.

`bank-account`, mevcut BankBackend uygulamasının geçiş konakçısıdır: hesap/işlem iş mantığı burada kalır; henüz taşınmamış müşteri/kimlik, risk, demo danışmanlık ve statik ekranlar da burada çalışır. Gateway bu uçlara HTTP üzerinden erişir. Mevcut kodu yeniden yazmadan güvenilir başlangıç karşılaştırması korunur. Yeni Gateway ve Transfer projeleri BankDbContext'e, EF modellerine veya veritabanı bağlantısına erişmez.

```mermaid
flowchart LR
    UI[Mevcut banka ekranları] --> G[bank-gateway]
    G -->|POST /api/Transfer/execute| T[bank-transfer]
    T -->|JWT + işlem anahtarı / HTTP| A[bank-account / geçiş konakçısı]
    G -->|Diğer mevcut uçlar ve statik dosyalar| A
    A --> P[(Bu konağa ait PostgreSQL)]
    A --> R[(Redis)]
    G -. OTLP .-> O[OpenTelemetry Collector]
    T -. OTLP .-> O
    A -. OTLP .-> O
    O --> J[Jaeger: izler]
    O --> M[Prometheus: metrikler]
```

## Nihai veri sahipliği

| Bileşen | Sahip olduğu veriler | Diğer veriye erişim |
|---|---|---|
| Gateway | Kalıcı iş verisi yok; yönlendirme ayarları | HTTP |
| Müşteri/kimlik | Müşteri kimliği, giriş bilgisi, rol | Hesap özetleri HTTP üzerinden; hesap tablolarına join yok |
| Hesap | Hesaplar, bakiyeler, para hareketleri, transfer tekrarını önleyen makbuz | Müşteri kimliği referans olarak taşınır; nihai ayrımda servisler arası FK yok |
| Transfer | Kalıcı bakiye/işlem tablosu yok; çağrı akışı | Müşteri/risk/hesap servislerinin HTTP sözleşmeleri |
| Risk | Risk kuralları ve değerlendirme kayıtları | Transfer girdisi ve servis sözleşmeleri |

İlk dilimde tek PostgreSQL yalnızca geçiş konakçısına aittir. Diğer iki süreçte veritabanı parolası bulunmaz. Sonraki ayırmada müşteri ve risk için ayrı veritabanları/kullanıcıları açılacak; ortak fiziksel sunucu kullanılırsa ortak arıza bağımlılığı deney manifestinde açıkça belirtilecek. Mevcut risk trigger'ı bu aşamada Hesap işlemi içinde kalır; gelecekte ayrı Risk servisine geçerken çift kayıt ve olay teslimi ayrıca çözülecek.

## Transfer sözleşmesi ve bütünlük

- Dış uç: `POST /api/Transfer/execute`. Mevcut JSON alanları korunur: `gonderenId`, `aliciId`, `miktar`, `aciklama`.
- Mikroservis yolunda JWT ve istemcinin ürettiği GUID biçiminde `Idempotency-Key` zorunludur. İstemci aynı mantıksal işlemin yeniden denemelerinde aynı anahtarı/gövdeyi kullanır.
- Transfer servisi JWT'yi doğrular, girdi kontrolü yapar ve Hesap servisine aynı token/anahtarla çağrı yapar. Hesap servisi de JWT'yi ve gönderen hesabın sahibini doğrular; ADMIN/PATRON demo yönetici rolleri istisnadır.
- İç uç: `POST /internal/transfers/execute`. Gateway bütün `/internal` yollarını engeller; Hesap ve Transfer için host portu açılmaz. Bu yerel deney ağının güvenlik sınırıdır; üretim için servis kimliği/mTLS ayrı çalışmadır.
- İki hesap satırı ID sırasıyla `FOR UPDATE` kilitlenir. İki bakiye, bir hareket ve idempotency makbuzu aynı PostgreSQL transaction'ında yazılır. Servisler arasında ayrı ayrı borç/alacak yazılmaz.
- Aynı anahtar aynı istek için kaydedilmiş sonucu döndürür; eşzamanlı tekrarlar transaction kapsamlı advisory lock ile sıralanır. Aynı anahtar farklı içerikte `409`; başka aktör tarafından kullanılırsa `403` döner. İş kuralı reddi de terminal sonuç olarak saklanır.
- Otomatik yeniden deneme yok. Transfer → Hesap zaman aşımı 5 saniye; Gateway üst sınırı 15 saniye. `504`, sunucuda işlemin kesin iptal edildiği anlamına gelmez: istemci aynı anahtarla sorguyu tekrarlar. `503` bağımlılık erişim hatası; iş kuralı reddi `400` olur.
- İptal sinyali aşağı taşınır; commit/yanıt arasında bağlantı kopabileceği için makbuz yine gereklidir. Pilot makbuzlar otomatik silinmez; ileride saklama süresi ve sorgulama ucu kararlaştırılacak.

## Telemetri ve deney verisi

Servis kimlikleri sabittir: `bank-gateway`, `bank-transfer`, `bank-account`. W3C trace context HTTP üzerinden taşınır. Pilot örnekleme %100; export aralığı ve Prometheus scrape aralığı 5 saniyedir. Collector OTLP alır, izleri Jaeger'e ve metrikleri Prometheus scrape ucuna yollar.

HTTP süre/istek/hata metrikleri, .NET çalışma zamanı ve süreç CPU zamanı/belleği toplanır. Hesap transferinin DB işlemi ayrıca span olarak işaretlenir. Ham trace/query verileri sonraki Python okuyucuya girdi olacaktır. Bu dilimde model/özellik üretimi veya Grafana paneli yoktur.

Fault etiketi, deney kimliği veya arıza hedefi ML girdisi olan span/metriklere yazılmaz. Kontrollü gecikme/hata ayrı yerel kontrol dosyasıyla, süre sonu zorunlu olacak şekilde yalnızca iç transfer ucuna uygulanır. Deney başlangıç/bitiş, hedef ve uygulanan ayarlar ayrı manifestte tutulur. Pilot çalıştırmalar eğitim/değerlendirme veri seti olarak sunulmaz.

Jaeger pilotta bellekte tutar: yeniden başlatma izleri kaybettirir. Doğrulama betiği seçilen ham trace'leri ve Prometheus sorgularını diske kanıt olarak yazar. Tam deney aşamasından önce kalıcı ham telemetri arşivi, saat hizası, trafik profilleri ve veri kaybı prosedürü eklenecek.

## Bu dilimin kabul koşulları

- Ayrı Gateway/Transfer/Hesap süreçleri; mevcut ekranların Gateway üzerinden açılması.
- Gerçek HTTP transferinde bakiye korunumu; JWT/sahiplik; aynı anahtarın eşzamanlı tekrarında tek hareket; değişen gövdede çatışma; iş kuralı reddi.
- Tek trace içinde üç servis ve gerçek parent-child çağrı ilişkileri.
- Prometheus'ta üç servis için HTTP süresi ve süreç kaynak metrikleri.
- Kontrollü Hesap gecikmesinin Hesap span'ında ve üst servislerde gözlenmesi; hatanın 503 olarak yayılması; arıza kapandıktan sonra toparlanma.
- Çalıştırma, durdurma, test, veriyi koruma ve mevcut sınırlamaların belgelenmesi.

## Dayanaklar

- [Microsoft YARP](https://dotnet.github.io/yarp/): yönlendirme ve küme yapılandırması.
- [OpenTelemetry .NET izler](https://opentelemetry.io/docs/languages/dotnet/traces/getting-started-aspnetcore/), [metrikler](https://opentelemetry.io/docs/languages/dotnet/metrics/getting-started-aspnetcore/) ve [Collector yapılandırması](https://opentelemetry.io/docs/collector/configuration/).
- [Jaeger v2](https://www.jaegertracing.io/docs/latest/getting-started/): pilot trace görüntüleme.

Paketler ve konteyner etiketleri kaynakta sabitlenecek; doğrulamada kullanılan image digest'leri kanıta kaydedilecek.
