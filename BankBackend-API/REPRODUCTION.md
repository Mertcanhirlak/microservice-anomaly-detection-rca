# Yerel kurulum ve jüri provası

Paneli göstermek için Windows, PowerShell ve Python **3.12.14** kullan ([RTK](https://github.com/rtk-ai/rtk) isteğe bağlıdır; başlatıcı betikler `rtk` yoksa doğrudan `docker`/`python` çağırır). `FrozenInference`, sabit model manifestiyle eşleşen tam Python **3.12.14** yama sürümünü ve [requirements-ml.txt](requirements-ml.txt) paket sürümlerini doğrular. Canlı uygulama için Docker Desktop’ın Linux motorunu da aç.

## Kaynak ve çalışma paketi

23 Kasım’da temiz kopyadan doğrulanan temel sürüm `codex/2026-11-23-reproducible-release` dalında, `b2bc7dd` commit’inde (`main` ile birleştirildi). Bu çalışma ağacındaki güncel panel aynı model paketini kullanır. Kaynağı paylaşırken **`bank-ml-runtime-20261123.zip`** dosyasını da yanında ver (veya ikisini içeren teslim paketini aç).

Temiz kaynak kopyasının kökünde çalışma paketinin SHA-256 değerini doğrula ve arşivi aç. Komuttaki arşiv yolunu kendi dosyanın konumuyla değiştir.

```powershell
$runtimeArchive = 'C:\teslim\bank-ml-runtime-20261123.zip'
$releaseManifest = Get-Content -Raw -LiteralPath 'validation/release-20261123/runtime-inputs.json' | ConvertFrom-Json
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $runtimeArchive).Hash -ne $releaseManifest.archive_sha256) {
    throw 'Çalışma paketi SHA-256 değeri uyuşmuyor.'
}
Expand-Archive -LiteralPath $runtimeArchive -DestinationPath (Get-Location).Path
python -m venv tmp/ml_venv
./tmp/ml_venv/Scripts/python.exe -m pip install -r BankBackend-API/requirements-ml.txt
```

Beklenen `bank-ml-runtime-20261123.zip` SHA-256 değeri `13c5cbd8473994e5116aea888c657751501a14bb745834af116f83d1cddd1368`. Arşiv, demo ve canlı çıkarım için gereken donmuş modeli ve kalibrasyonu içerir. Tarihsel deneyleri baştan hesaplamak için ilgili OTLP, oturum ve işlenmiş veri arşivlerine erişim gerekir. [Temel sürümün paket envanteri](../validation/release-20261123/runtime-inputs.json) · [22 Kasım Account paneli özeti](../validation/release-20261123/account-panel-20261122.json) · [Deney arşivleri rehberi](LIVE_VALIDATION.md)

## Kayıtlı demo

Komutu `BankBackend-API` dizininden çalıştır.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-MLApi.ps1 -Background
```

[Analiz panelini aç](http://127.0.0.1:18100/). **Kayıtlı demo** için aşağıdaki pencereleri sırayla aç. Bu akış yalnız ML API ile çalışır.

| Seçim | Jürinin ekranda bakacağı yer |
| --- | --- |
| **Sağlıklı pencere** | Uygulama kartında **Alarm yok**. |
| **Risk · HTTP 503** | Uygulama kartında **Alarm**, kaynak adayında **bank-risk**. Çağrı zinciri kartı adayı destekleyen izleri gösterir. |
| **Eksik çağrı izi** | Uygulama kartında **Alarm**, kaynak adayında **Kararsız**. Çağrı zinciri kartı eksik kanıtı gösterir. |
| **r2 uyarısının nedeni** | Uygulama kartında **Alarm yok**, ML kartında **Alarm**. **r2 alarmının dayanağı** kartı `bank-gateway` geçmiş p50 gecikme katkısını gösterir. |

Tek bir hazır pencereyi API’ye yeniden göndermek için **Tek JSON penceresini incele → Örneği yükle → Pencereyi analiz et** yolunu kullan. Dosya seçerek denemek istersen aynı örnek depoda da var. [Örnek pencere JSON’u](assets/ml-api-example.json)

## Canlı prova

`BankBackend-API` dizininde önce banka servislerini, ardından izleyiciyi başlat.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Background
```

1. [Banka arayüzünü](http://127.0.0.1:18081/) aç. Demo müşteriyle giriş bilgileri servis rehberinde. [Demo hesapları](MICROSERVICES.md)
2. [Panelde](http://127.0.0.1:18100/) **Canlı sonuçları göster** kutusunu işaretle. Bankada hesap sayfasını açıp yeni zaman damgalı pencereyi bekle. İlk pencere yaklaşık 25–35 saniyede gelir.
3. **Servis kanıtları** bölümünde Account gecikmesini ve bilinen HTTP kodu kapsamını göster. Bu hesap okuması Risk veya Transfer’e çağrı üretmediyse, panelin uygulama kartının altında bu servisler için çağrı gözlenmediğini belirtmesini bekle.
4. Ekrandaki pencereyi saklamak için **Bu pencereyi JSON olarak indir** düğmesine bas. Sonra **Tek JSON penceresini incele → Dosya seç → Pencereyi analiz et** yoluyla aynı pencerenin ölçümlerini yeniden inceleyebilirsin.
5. **Son analizler** listesinden daha eski bir pencereyi aç. Aynı indirme düğmesi seçilen geçmiş pencereyi kaydeder. En yeni pencereye dönmek için **Canlı sonuçları göster** kutusunu yeniden işaretle.

## Mevcut yerel kurulumla yan yana doğrulama

Temiz kopya doğrulamasında başlatıcı [Compose port ve imaj ayarlarını](compose.reproduction.yml) kullanır ve boş veritabanlarına servis ayrımı göçünü uygular. Compose proje adı `mikroservis-ml-release-20261123`, Gateway portu 28081 ve ML API portu 28101’dir. İzleyicinin aynı konteynerleri bulması için `COMPOSE_PROJECT_NAME` değeri ilgili PowerShell oturumunda açıkça ayarlanır.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1 -Reproduction
$env:COMPOSE_PROJECT_NAME = 'mikroservis-ml-release-20261123'
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Port 28101 -Background
```

Bu yerleşimde [temiz kopyanın paneli](http://127.0.0.1:28101/) kullanılır. Aynı portları kullanan bir doğrulama projesi zaten açıksa önce proje adını ve portları kontrol et. [23 Kasım kabul kaydı](../validation/release-20261123/clean-checkout.json)
