# Beş servisli ortam — yerel çalıştırma

27 Ekim 2026. **Gateway, Transfer, Hesap, Müşteri/kimlik ve Risk** ayrı uygulama süreçleridir. Güncel [mimari karar ve veri sahipliği](docs/architecture/002-customer-risk-split.md); önceki [üç süreçli dilim](docs/architecture/001-service-boundaries.md) tarihsel başlangıçtır.

Müşteri/kimlik, Hesap ve Risk'in verileri üç ayrı PostgreSQL/kullanıcıya aittir. Gateway ve Transfer'in DB bağlantısı yoktur. Mevcut ekran dosyaları Hesap uygulamasından Gateway üzerinden sunulur. Beş uygulama ve yedi altyapı bileşeni toplam 12 konteynerdir. ML eğitimi başlamadı.

## Başlatma

Docker Desktop açıkken bu depo klasöründe PowerShell kullanın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1
```

İlk çalıştırma görüntüleri ve .NET paketlerini indirir. Sonraki çalıştırmalarda kod değişmediyse `-NoBuild` eklenebilir. Betik arıza kontrolünü temizler ve uygulama/telemetri adreslerini kontrol eder.

Gateway, Transfer, Müşteri ve Risk ortak Docker bağlamını kullanır. [Bağlam kuralları](.dockerignore) bu bağlama `services/`, `global.json` ve servis projelerinin bağladığı ortak C# dosyalarını alır. Bir servis projesine BankBackend'den yeni bir `Compile Include` eklendiğinde dosyayı bu kurallara da ekleyin. Hesap servisi için `BankBackend/` kendi derleme bağlamıdır. Deney dosyaları ve Collector arşivi çalışma anında Compose bağları üzerinden kullanılır.

Eski üç süreçli hacim varsa betik yazar servisleri durdurur; önceki Hesap DB'sini `../validation/service-split/backups/` altına yedekler ve müşteri/risk verilerini taşır. Eski tablolar uygulama rolünün erişemediği `legacy_archive` şemasında korunur. Geçiş sürümü üç DB'de doğrulanır; sonraki başlatma eski verileri tekrar içe aktarmaz. Geçiş yarım kalırsa veya hacimler uyuşmazsa başlatma durur. Yedek, yeni müşteri/risk DB'lerinin sonraki değişikliklerini içermez; bu bir sürekli yedekleme sistemi değildir.

| Adres | Amaç |
|---|---|
| http://localhost:18081 | Mevcut banka ekranı; bütün istekler Gateway'den girer |
| http://localhost:16686 | Jaeger: servisler arasındaki işlem izleri |
| http://localhost:19090 | Prometheus: servis süreleri, istekler ve kaynak metrikleri |
| 127.0.0.1:15434 | Hesap PostgreSQL'i; yerel entegrasyon testleri kullanır |

Demo müşteri: `22222222222`; demo yönetici: `11111111111`; parola: `12345`. Yapay seed verileridir. Banka ve telemetri portları yalnızca yerel bilgisayara bağlıdır. Dört iş servisinin iç HTTP portları, Müşteri/Risk DB'leri ve Collector dışarı açılmaz. İç API'ler yerel servis anahtarı ister; Gateway `/internal` isteklerini engeller. Anahtarlar ve parolalar bu deney ortamının demo ayarlarıdır.

Başlangıç monoliti `compose.baseline.yml`, 18080 ve ayrı veri hacmi kullanır. Yeni ortam kendi seed verisiyle başlar; eski hacmi taşımaz/silmez. İki ortamın bakiyeleri eşitlenmez. Bellek tüketimini azaltmak için aynı anda tek ortamı çalıştırmak yeterlidir.

## Doğrulama

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Test-Microservices.ps1
```

Bu komut gerçek PostgreSQL testlerini ve HTTP/telemetri kontrollerini çalıştırır. .NET 8 SDK, RTK ve Python 3 gerekir; Python tarafı yalnızca standart kütüphane kullanır. Betik mevcut Codex Python'ını veya sistem Python'ını bulur; gerekirse `-PythonPath C:/.../python.exe` verilebilir. Yalnız HTTP kontrolleri için `-HttpOnly` kullanılır.

Güncel kanıtlar deponun üst klasöründeki `validation/service-split/` altında: `service-split-tests.trx`, `acceptance.json`, `service-ownership-acceptance.json`, altı ham trace ve `prometheus-queries.json`. Önceki üç süreçli kanıtlar `validation/microservices/` altında korunur. Testler kendi müşteri/hesap/hareket/olay/makbuz kayıtlarını temizler; PostgreSQL testleri ayrı geçici şemalar kullanır.

Doğrulananlar: 33 .NET testi (önceki 21 + 12 arıza kapsamı/süre/kalp atışı vakası, atlanan yok), 61 transfer/telemetri ve 57 servis sahipliği/toparlanma kontrolü. Trace kontrolleri beş servisin bulunmasını ve Gateway/Transfer/Hesap parent-child ilişkilerini doğrular. Risk olayının tekrar teslimi, kesintide kalıcı kuyruk, pasifleştirme sonrası eski JWT'nin reddi ve servisler arası özetler sınanır. Bu sayılar yük/başarı oranı veya ML doğruluğu değildir. Uzak GitHub CI çalıştırılmadı.

Servis sahipliği testi yalnız bu projenin Risk/Müşteri konteynerlerini kısa süre durdurup yeniden başlatır. Veri toplama deneyiyle aynı anda çalıştırılmamalıdır. Boş hacimden kurulum ayrıca şu betikle, ana veri hacimlerinden ayrı geçici bir projede sınanır:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Test-FreshBootstrap.ps1
```

Geçici proje/volümler test sonunda temizlenir. Kanıt: `validation/service-split/fresh-bootstrap/acceptance.json`.

## Transfer davranışı

Arayüz işlem öncesinde bir `Idempotency-Key` üretir. Sunucu hatası veya kayıp yanıttan sonra anahtar ve içerik tarayıcıda saklanır; sayfa yenilense bile transfer penceresi bekleyen bilgileri geri getirir. Sonuç kesinleşmeden farklı içerikte transfer gönderilmez. Aynı anda ikinci tıklama engellenir.

API kullanan istemci GUID anahtarı kendisi üretmeli ve belirsiz sonuçta **aynı anahtar + aynı gövdeyi** tekrar göndermelidir. Yeni anahtar yeni işlem sayılır. `504` işlemin kesin iptal edildiği anlamına gelmez. Kayıtlı sonucun `newBalance` alanı o işlemin sonucudur; güncel bakiye hesap sorgusundan alınır.

Transfer servisi otomatik yeniden deneme yapmaz; Müşteri/Risk çağrıları 3 saniyede, Hesap çağrısı 5 saniyede, Gateway yönlendirmesi 15 saniyede zaman aşımına uğrar. Bağlantı hatası 503, zaman aşımı 504 olabilir. Hesap tarafındaki satır kilitleri, makbuz ve olay kuyruğu aynı transaction içindedir.

Risk ön kontrolü başarısızsa transfer başlamaz. Başarıyla commit edilen her para hareketi kalıcı `risk_outbox` olayı üretir. Teslim görevi Risk'e iletir; Risk 50.000 üzerindeki hareketler için tek risk kaydı oluşturur. Teslim aksarsa kuyruk korunur; toparlanmada tekrar denenir. Risk ekranı/istatistiği kısa gecikmeyle güncellenebilir. Olayların küresel FIFO sırası garanti edilmez; mevcut politika sıraya bağlı değildir.

Müşteri silme pasifleştirmedir; hesaplar/geçmiş korunur. Eski JWT ile yeni transfer/ATM işlemi engellenir. Yönetici hesap kapatması sıfır bakiye ister ve geçmişi korur. Bakiye/sahip değişikliği genel hesap güncellemesiyle yapılmaz.

ATM yatırma ve çekme uçları isteğe bağlı bir GUID `Idempotency-Key` kabul eder. Panel her işlem için bir anahtar gönderir. Yanıt kaybolursa aynı hesap, işlem türü, tutar ve anahtar tekrar gönderilir. API, ilk işlemin yanıtını ve o sırada kaydedilen bakiyeyi döndürür. Başka içerikle kullanılan aynı anahtar 409 döner. Bakiye, hareket ve makbuz aynı PostgreSQL işleminde kaydedilir. Anahtarsız ATM çağrıları da desteklenir ve her çağrı ayrı bir işlem olarak değerlendirilir.

## Kontrollü pilot arıza

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Set-AccountFault.ps1 -DelayMs 1500 -DurationSeconds 30
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Set-AccountFault.ps1 -Fail -DurationSeconds 30
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Set-AccountFault.ps1 -Clear
```

Kontrol dosyası yalnız iç transfer ucunu etkiler; HTTP üzerinden ayar ucu yoktur. Süre bittiğinde etki otomatik sonlanır; yeniden başlatma gerekmez. Deney ayarları/etiketleri trace ve metriklere eklenmez; kabul betiği bunları ayrı `fault_events` kaydına yazar. Manuel kullanım tek başına tam deney manifesti üretmez.

Jaeger izleri bellekte tutulur ve Jaeger yeniden başladığında silinir. Prometheus verisi ayrı hacimde, 24 saat saklanır. Collector ayrıca host klasörüne ham OTLP kayıtları yazar; tamamlanan deney kendi zaman aralığını kalıcı oturum klasörüne kopyalar. Trafik/arıza planı, kalite kontrolü ve kurtarma komutları [EXPERIMENTS.md](EXPERIMENTS.md) içindedir. Kontrollü telemetri kaybı, kaynak baskısı ve teşhis paneli sonraki aşamadır.

Prometheus örnek sorguları:

```promql
sum by (service_name) (rate(bank_requests_total[1m]))
histogram_quantile(0.95, sum by (service_name, le) (rate(bank_request_duration_seconds_bucket[1m])))
rate(bank_process_cpu_time_seconds_total[1m])
bank_process_memory_bytes
```

Kısa pilotta 1 dakikalık hız/p95 sorguları yeterli örnek gelene kadar boş görünebilir. CPU zamanı ve bellek uygulama süreçlerine aittir; tüm Docker ortamının ek yük ölçümü henüz yapılmadı.

## Durdurma ve veri

```powershell
rtk proxy docker compose -f compose.microservices.yml stop
rtk proxy docker compose -f compose.microservices.yml down
```

`stop` ve `down` veri hacimlerini korur. `down -v` verileri siler; normal durdurma adımı değildir. Mevcut hacim varken başlangıç SQL dosyaları yeniden çalışmaz; ileride şema değişiklikleri için sürümlü geçiş gerekir.

## Sonraki adım

Beş servis ve temel veri sahipliği ayrımı tamamlandı. Yönetici istatistikleri HTTP özetlerinden üretilir. Müşteri pasifleştirme, temel hesap/ATM/yönetim sahiplik kontrolleri, transfer/ATM eşzamanlılığı ve Risk teslimi doğrulandı. Dağıtık anlık yetki iptali, bağımlılıklar arasında atomik istatistik görüntüsü ve üretim kimlik altyapısı tamamlanmış sayılmaz. Bu sürüm yerel araştırma ortamıdır.

Tekrarlanabilir trafik/arıza oturumları ve kalıcı telemetri [EXPERIMENTS.md](EXPERIMENTS.md), ortak veri okuyucusu [DATA.md](DATA.md) içindedir. Geçmişi kullanan özellikler ve eğitim grafı [FEATURES.md](FEATURES.md) ile hazırlandı. [12 sağlıklı tekrar](HEALTHY_REPEATS.md) sonrası 10 model donduruldu; [altı ayrı sağlıklı kör testte](HEALTHY_HOLDOUT.md) IF 0/108, temel yöntem 16/108 sistem yanlış alarmı verdi. Modeller değişmedi, karar kapsamı tam. Sırada aynı donmuş modellerle yeni gecikme/hata testleri var; arıza yakalama ve kaynak sıralaması bu sağlıklı sonuçlardan çıkarılmaz. Tam kapsam korunur. Oturum manifesti kaynak hash'lerini, görüntü kimliklerini ve temizleme sonucunu taşır. Servis ayrımı aşamasının tarihsel ortam/yedek kanıtları `record_microservices_environment.py` çıktılarında korunur.
