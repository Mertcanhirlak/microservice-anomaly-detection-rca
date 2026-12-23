# Donmuş modelle pencere analiz API'si

Bu servis, hazırlanmış zaman pencerelerinden ML, uygulama ve CPU kararlarını sunucu tarafında hesaplar. Yerel Python ortamında ayrı HTTP süreci olarak çalışır. Dinleme adresi `127.0.0.1:18100`. Geliştirme kapsamındadır. Canlı okuma ve otomatik pencere gönderme ayrı adaptörle eklendi. [Canlı izleme rehberi](LIVE_MONITOR.md).

## Açma ve kapatma

Projenin Python ortamı ve sabit model/kalibrasyon dosyaları mevcut olmalı. Yeni paket kurulumu gerekmez. Komutları `BankBackend-API` dizininden çalıştır.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-MLApi.ps1 -Background
```

[Analiz ekranındaki](http://127.0.0.1:18100/) **Tek JSON penceresini incele** bölümünde hazır örneği veya kendi pencere JSON dosyanı kullanabilirsin. **Pencereyi analiz et** uygulama, ML, CPU ve kaynak adayı kartlarını doldurur. Son sekiz elle analiz tarayıcı sayfasında tutulur.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Stop-MLApi.ps1
```

Arka plan başlatıcısı PID, başlangıç zamanı ve örnek kimliğini `../tmp/ml-api` altında kaydeder. Durdurucu bu süreç kimliğini doğrular. Banka/Docker servislerini durdurmaz. Günlükler aynı klasörde yerel `.log` dosyalarıdır. `-Background` verilmezse API o PowerShell penceresinde çalışır ve Ctrl+C ile durur. Varsayılan port `-Port` ile değişebilir.

Kod değişikliğinden sonra eski süreci durdurup yeniden başlat. Başlatıcı açık bir ML API bulursa yeniden süreç açmaz.

## Uçlar

| İstek | Sonuç |
| --- | --- |
| `GET /health` | Hazır durumu, PID, örnek kimliği ve sabit girdi kimlikleri |
| `GET /model-info` | Yöntem, yedi özellik, servisler, pencere/geçmiş ve kapsam |
| `GET /example` | Etiketsiz örnek pencere isteği |
| `POST /analyze-window` | Beş servis için model puanları, uygulama/CPU kararları ve birleşik kaynak kanıtı |
| `GET /monitor/status` | Canlı adaptör süreci, heartbeat ve bağlantı |
| `GET /monitor/recent` | Son canlı yanıt, en fazla 30 özet ve varsa canlı pencerenin `latest.request_json` girdisi |
| `GET /monitor/window/{izleyici}/{dönem}/{bitiş_ns}` | Son 30 kayıttan seçilen pencerenin sonucu, çağrı kanıtı ve analiz girdisi. Kayıt artık erişilemiyorsa 404 döner. |
| `GET /` | Basit analiz ekranı |

`POST` için `Content-Type: application/json`, en fazla 64 KiB gövde gerekir. Hatalı alan/JSON/zaman `400`, büyük gövde `413`, yanlış içerik türü `415` döndürür. Mevcut geliştirme tekrar üretimi veri toplama kilidi varken `503 experiment_active` döndürür. Böylece elle tekrar üretim ölçümle yarışmaz.

[Kayıtlı canlı pilot](LIVE_VALIDATION.md) yalnız kendi protokolü, canlı sahibi, API örneği ve pencere referansı/aralığıyla eşleşen taşıma iznini kullanabilir. İzin HTTP başlığındadır; ML gövdesine hedef/arıza etiketi eklenmez. Genel kilit koruması sürer. `/health` içindeki `live_validation_supported` bu desteği belirtir.

Pilot hazırlığında mevcut 24 API ve 23 canlı hat/izin/plan testi geçti; toplam 47. Bu doğrulama yeni bir model başarı ölçümü değildir.

## Karar girdileri

Tam örnek `assets/ml-api-example.json` dosyasındadır. Üst alanlar şunlar.

- `schema` değeri `bank-ml-window/1.0`.
- `reference_start_unix_ns` oturumun pencere başlangıç referansı, `capture_start_unix_ns` gözlem başlangıcı. Nanosaniyeler ondalık **string** olarak aktarılır. Tarayıcıda sayı yuvarlanması önlenir.
- `window_index` sıfırdan başlayan 10 saniyelik pencere numarası.
- `services` her servis için özellikler, kalite sayımları/zamanları, gözlenmiş p95 ve CPU pencere oranlarını içerir. Eksik servis/ölçüm bilinmeyen olarak korunur.

Yedi ML girdisi `cpu_cores`, `memory_bytes`, `request_rate`, `trace_latency_p50_seconds`, `trace_error_fraction`, `history_cpu_cores`, `history_trace_latency_p50_seconds`.

Sunucu geçmişin hazır olmasını, altı geçmiş pencere gözlemini, yapısal kalite işaretlerini ve iz durum kapsamını kontrol ederek model uygunluğunu hesaplar. Gelecek zamanlı gözlem veya güncel pencerenin geçmiş diye kullanılması reddedilir. p95 ve hata kararları sabit uygulama politikasından hesaplanır.

CPU için güncel/önceki kısıtlanma oranı, önceki pencere bitişi ve iki süreç nesli alınır. Bitişik pencere veya aynı süreç nesli yoksa önceki kanıt kullanılamaz. İlk pencerede ve 60. saniye bağlam geçişinde önceki değer sunucu tarafından sıfırlanır. Bunlar önceki kalibrasyonun sabit kurallarıdır. Arıza başlangıcı bu hesabın girdisi değildir.

`target`, `root_service`, `fault`, `phase`, hazır `alarm`, model dosya yolu veya uygunluk bayrağı istek alanı olarak kabul edilmez. API, verilen toplulaştırılmış değerlerin metaveri tutarlılığını kontrol eder. Ham OTLP'den özellikleri kendisi üretmez. Bu girdileri aynı özellik hattına bağlı ayrı canlı adaptör sağlar.

## Sonuç ve bütünlük

`services` bölümünde her servisin gerçek r2 puanı/eşiği, ML kararı, p95/hata ve CPU kararı bulunur. `evidence` alanı mevcut kanıt adaptörünün beş ayrı sinyalini ve destekli kaynak adayını korur. Kaynak adayı eksik/eşit kanıtta boş kalır. CPU eksikliği uygulama alarmını kapatmaz. `coverage` bilinmeyen servisleri görünür yapar.

`identities`, model manifesti, uygulama politikası, CPU kalibrasyonu, kanıt adaptörü, dağıtım sözleşmesi ve API uygulamasının SHA256 kimliklerini taşır. Açılışta `ml_api/contract.json` sabit girdilerle karşılaştırılır. Model dosyaları ve kaynakları doğrulanmadan `joblib` yüklenmez. İstek üzerinden model/kalibrasyon değiştirilemez. Yeni eğitim veya eşik ayarı yapılmaz.

## Doğrulama

İlk API sürümünde 20 test geçti. Canlı adaptörle toplam 40 API/önbellek/akış testi geçti. Beş mevcut gruptaki **798 pencere / 3.990 servis tahmini** güncel HTTP sürümünde de puan, eşik, alarm, kararsızlık ve kaynak adayında çevrimdışı çıktıyla eşleşti. Bu mühendislik eşdeğerliği kontrolüdür. Yeni model başarısı veya yeni kör test değildir. [Canlı kabul raporu](../canli_telemetri_asama42_2026-11-06.md).

[Aşama 41 raporu](../ml_api_asama41_2026-11-06.md), [son mühürlü HTTP çıktısı](../validation/ml-api-20261106/http-replay-v2/summary.json) ve [kabul kaydı](../validation/ml-api-20261106/acceptance.json).
