# Temiz kopyadan yerel çalıştırma

Bu yönerge beş banka servisi, donmuş ML çıkarımı, kayıtlı Risk 503 demosu ve olağan canlı izleme için geçerlidir. Windows’ta Docker Desktop Linux motoru, PowerShell, RTK ve **Python 3.12.14** gerekir. ML paket sürümleri `requirements-ml.txt` dosyasında sabittir.

## Model ve kalibrasyon paketi

`bank-ml-runtime-20261123.zip` dosyasını doğrulanmış sürümün yanındaki yerel paketten al. [Dosya ve SHA-256 envanteri](../validation/release-20261123/runtime-inputs.json) arşivdeki 45 bağımlılığı, kaynak kopyasındaki 28 sabit dosyayı ve Python sürümlerini kaydeder. Arşiv yaklaşık 7,9 MB. SHA-256 değeri `13c5cbd8473994e5116aea888c657751501a14bb745834af116f83d1cddd1368`.

Temiz Git kopyasının **kök dizininde** arşivi doğrulayıp aç. `$releaseArchive` değerine arşivinin yerel yolunu ver. Paket dosyaları mevcut Git dosyalarından ayrı yerleşir.

```powershell
$releaseManifest = Get-Content -Raw -LiteralPath 'validation/release-20261123/runtime-inputs.json' | ConvertFrom-Json
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $releaseArchive).Hash -ne $releaseManifest.archive_sha256) {
    throw 'ML çalışma paketi SHA-256 değeri uyuşmuyor.'
}
Expand-Archive -LiteralPath $releaseArchive -DestinationPath (Get-Location).Path
rtk proxy python -m venv tmp/ml_venv
rtk proxy ./tmp/ml_venv/Scripts/python.exe -m pip install -r BankBackend-API/requirements-ml.txt
```

Arşiv yalnızca çıkarımı başlatmak için gerekli donmuş modeli, kalibrasyon dayanaklarını ve sınırlı CPU sayaç kanıtını içerir. Çevrimdışı deneylerin tam OTLP arşivleri `BankBackend-API/experiments/runs/`, çalışma protokolleri `BankBackend-API/experiments/studies/`, işlenmiş Parquet verileri `BankBackend-API/datasets/` altında tutulur. 22 Kasım Account paneli için [küçük doğrulama özeti](../validation/release-20261123/account-panel-20261122.json), arşiv koşularının kimliklerini ve canlı çalışmanın mühürlerini verir.

## Başlatma

Git kopyasında `BankBackend-API` klasörüne geç. Varsayılan kurulumda API 18100, Gateway 18081 portunda çalışır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Background
```

[Yerel izleme panelinde](http://127.0.0.1:18100/) **Risk · HTTP 503** demosunu aç. Uygulama kartı **Alarm** ve kaynak adayı **bank-risk** göstermeli. **Canlı sonuçları göster** seçeneğiyle canlıya dön. İlk yeni pencere yaklaşık 25–35 saniyede gelir. Aktif bir oturum ve bağlandığı API örneği `GET /monitor/status` üzerinden görülebilir. [Canlı izleme rehberi](LIVE_MONITOR.md) · [ML API rehberi](ML_API.md)

## Mevcut yerel kurulumla yan yana doğrulama

Temiz kopya doğrulamasında başlatıcı [Compose port ve imaj ayarlarını](compose.reproduction.yml) kullanır ve boş veritabanlarına servis ayrımı göçünü uygular. Compose proje adı `mikroservis-ml-release-20261123`, Gateway portu 28081 ve ML API portu 28101’dir. İzleyicinin aynı konteynerleri bulması için `COMPOSE_PROJECT_NAME` değeri ilgili PowerShell oturumunda açıkça ayarlanır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1 -Reproduction
$env:COMPOSE_PROJECT_NAME = 'mikroservis-ml-release-20261123'
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Port 28101 -Background
```

Bu yerleşimde [temiz kopyanın paneli](http://127.0.0.1:28101/) kullanılır. Aynı portları kullanan bir doğrulama projesi zaten açıksa önce proje adını ve portları kontrol et.

## 23 Kasım doğrulaması

Yeni PostgreSQL birimlerinde servis ayrımı göçü tamamlandı. Beş servis sağlık kontrolü HTTP 200 döndü. İzleyicinin CPU sayaçları aynı yalıtılmış projedeki beş konteynere karşılaştırıldı. Python ortamı temiz kopyada yeniden kuruldu. Chrome’da Risk 503 kayıtlı örneği ve yeni hesap okuması içeren iki canlı pencere doğrulandı. [Temiz kopya kabul kaydı](../validation/release-20261123/clean-checkout.json)

İlk canlı pencerede HTTP sunucu hatası görülmedi ve Account p95 yaklaşık 3,57 saniyeydi. Uygulama kanalı gecikme alarmı verdi. Sonraki ölçümde Account p95 yaklaşık 92 ms oldu. Hesap okuması Risk ve Transfer çağrısı üretmediği için genel uygulama kartında **Veri yetersiz** gösterildi.

**115 taşınabilir regresyon testi** geçti. Tam canlı deney test serisindeki dokuz tarihsel test, bu çalışma paketinin dışında bulunan mühürlü araştırma girdilerini gerektiriyor.
