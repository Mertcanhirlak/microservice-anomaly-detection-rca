# Aşama 11 — Kullanıcının bağımsız çalıştırabileceği veri toplama düzeneği

30 Ekim 2026. Yerel, tek komutla çalışan geliştirme verisi toplama aracı
hazırlandı. **Üç gerçek pilot oturum tamamlandı; teknik kontroller geçti.**
Bir oturum sınırıyla duraklatma, ayrı terminalden duraklatma isteği ve iki
kez sürdürme sınandı. Üç farklı oturum birer kez toplandı; otomatik tekrar yok.

## Kullanım ve paketler

Başlangıç noktası [Türkçe kullanım rehberi](BankBackend-API/DATA_COLLECTION.md)
ve `BankBackend-API/scripts/Collect-Data.ps1` betiğidir. Yerel Python ve Docker
ile çalışır; yapay zekâ veya dış model API'si gerekmez. `Start`, `Plan`, `Run`,
`Status`, `Stop`, `Verify`, `Recover` işlemleri vardır.

| Paket | Varsayılan oturum | Rol | Trafik süresi |
|---|---:|---|---:|
| pilot | 3 | development_only | 10,5 dk |
| healthy-train | 8 | train_candidate, yalnız sağlıklı | 52 dk |
| healthy-validation | 8 | validation, yalnız sağlıklı | 52 dk |
| fault-development | 32 | development_only | 176 dk |

Pilot dışındakiler koşul başına iki tekrar içerir; 1–5 tekrar seçilebilir.
Sabit 1/4/10 ve değişken 1→10→4 istek/sn vardır. Arıza geliştirme senaryoları
Hesap +250/+700 ms, Transfer +700 ms ve Transfer 503'tür. Her oturum ayrı
uygulama yaşam döngüsü grubunda, 90 saniye ısınmayla çalışır. Koşul sırası ve
tohumlar baştan kaydedilir; roller çalışma sonrasında değiştirilmez.

Sağlıklı uzun ölçüm 300 saniye, arızalı uzun ölçüm 240 saniyedir. Toparlanma
otomatik sağlıklı sayılmaz. Nihai kör test paketi bu araca eklenmedi: V2
model/politika dondurulduktan sonra yeni protokolle ayrılacak.

## Gerçek pilot

Çalışma: `BankBackend-API/experiments/studies/20261030T123019Z-collection-pilot-e20604f4`.
Plan SHA-256: `3e8226e0f205b6bc8ed1be8fcc8fd6dc8fc08c3ca245851d7745a26ad7cd79c1`.
Paket sahibi başlangıcı **15:30:49**, son kayıt **15:47:44 Türkiye saati**;
duraklamalar ve kontroller dahil yaklaşık 16 dakika 55 saniye. Üç çalıştırmanın
toplam çalışma süresi yaklaşık 15 dakika 55 saniye, planlı trafik 10 dakika
30 saniyedir. Pilot ölçümü oturum başına 120 saniyedir; arızalar 30 saniye
sağlıklı ön bölüm, 30 saniye müdahale ve 60 saniye toparlanma içerir.

| Oturum | Koşul | Ölçüm isteği | HTTP 200 | Planlı HTTP 503 | Gönderici kaybı | Receipt hit |
|---|---|---:|---:|---:|---:|---:|
| 1 | Sağlıklı, 1→10→4 istek/sn | 600 | 600 | 0 | 0 | — |
| 2 | Hesap +250 ms, 4 istek/sn | 480 | 480 | 0 | 0 | 120 |
| 3 | Transfer 503, 4 istek/sn | 480 | 400 | 80 | 0 | 80 |

**1.560 ölçüm isteği: 1.480 HTTP 200 + 80 planlı HTTP 503**, sıfır gönderici
kaybı. Isınma dahil **2.370 isteğin tamamı** kaydedildi: 2.290 HTTP 200 + 80
planlı 503. Beklenmeyen HTTP sonucu yok. Arıza receipt'leri doğru servis,
lease ve müdahale zamanı ile eşleşti; Transfer receipt hit sayısı 80 adet
503 ile aynıydı. Her oturumun temel telemetri/istek/temizleme kalite kontrolü
ve mühürleri doğrulandı.

1. `MaxSessions=1`: birinci oturumdan sonra `paused/session_limit`.
2. Aynı paket `Run`: ikinci oturum; ayrı terminalde `Stop` kabul edildi.
3. İkinci oturum tam bitip doğrulanınca `paused/operator_stop`.
4. Aynı paket tekrar `Run`: yalnız üçüncü oturum; sonuç `completed`, 3/3.

Duraklama anlarındaki durum ve doğrulamalar
`validation/collection-campaign/pause-01-20261030.json` ve
`pause-02-20261030.json` dosyalarında. Bunlar sonraki durum güncellemelerinden
bağımsız tarihsel kopyalardır. Tamamlanan paket `Verify` ile kabul edildi.

## Teknik davranış ve doğrulama

- Değişmeyen `campaign.json`, üç config, deterministik istek planı hash'leri,
  kaynak ZIP'i, Python/paket ortamı ve plan mührü birlikte doğrulanır.
- Her oturum öncesi beş uygulama yeniden başlatılır. Kaynak kod, görüntü,
  süreç veya DB değişirse paket durur; rol/grup ve kayıt aralıkları ayrıdır.
- Mevcut `fault-study.lock` paket boyunca tutulur; eski Runner ve PowerShell
  başlatma/test araçları da bu kilide saygı gösterir. Eski sağlıklı çalışma ve
  doğrudan kabul betiklerinin paket aralarındaki giriş kontrolleri genişletildi.
- İlk teknik hatada durur; başarısız/yarım kayıt korunur. Temiz `paused` durum
  sürdürülebilir; `failed/interrupted` paket otomatik tekrar çalıştırılmaz.
  Ölü sahip için kurtarma vardır; canlı sahip reddedilir.
- Serbest disk/büyüme ve süre bütçeleri oturum aralarında uygulanır. Varsayılan
  10 GiB serbest alan, 8 GiB büyüme, 512 MiB sonraki oturum payı ve çalıştırma
  başına dört saat. Bunlar ani dış tüketimi engelleyen kesin kotalar değildir.
- **118 Python testi geçti:** deney 57 (12 yeni paket testi dahil), veri 37,
  model/işlemci 24. PowerShell sözdizimi ve gerçek Plan/Run/Status/Stop/Verify
  komutları sınandı. Ölçümler sürerken test/derleme/kod değişikliği yapılmadı.

Son veritabanı başlangıçla aynı: 3 hesap/1 seed hareketi/0 makbuz/0 outbox;
3 aktif müşteri; 0 risk alarmı/işlenmiş olay. Deney ve paket kilitleri bırakıldı.
İzlenen run/spool/paket dosyaları yaklaşık 156 MiB net büyüdü; serbest diskteki
toplam değişim yaklaşık 418 MiB idi. Rotasyon ve başka disk kullanıcıları
nedeniyle bu sayılar gelecekteki her oturum için sabit maliyet tahmini değildir.

V1 donmuş model ve iki değerlendirme dizinindeki **13 dosya**, pilot öncesi
hash'leriyle karşılaştırıldı; aynı kaldı. Model, eşik veya özellik değişmedi.
Bu aşamada yeni model eğitilmedi, puanlanmadı, Parquet/özellik üretilmedi.

## Kanıtlar ve sonraki adım

- [Tamamlanma doğrulaması](validation/collection-campaign/completion-20261030-v1.json).
- [Küçük kanıt arşivi](validation/collection-campaign/pilot-evidence-20261030-v1.zip):
  plan, kaynak, durum, bağlamlar, kalite ve oturum mühürleri. Büyük ham kayıtlar
  ZIP'te değildir; `experiments/runs/` altında korunur.
- [V1 korunma başlangıç kaydı](validation/collection-campaign/v1-baseline-20261030.json).

Kullanıcı hazır `healthy-train`, `healthy-validation` ve `fault-development`
paketlerini uygun zamanlarda çalıştırıp klasör yollarını iletebilir. Mümkünse
farklı günlerde rol başına yeni paketler alınır; bütün eğitim ve doğrulamayı
tek bir güne/koşula bağlamamak tercih edilir. Sonraki inceleme önce teknik
kalite ve eksik gözlemleri, sonra koşul/tekrar kapsamını değerlendirecek.

Bu pilot tek host/gün ve üç kısa oturumdur. Düzenek kabulü, nihai veri
yeterliliği veya model başarımı anlamına gelmez. Daha fazla veri V1 IF'nin
alarm sorununun kendiliğinden çözüleceğini göstermiyor. V2 özellik/kalibrasyon/
karar kapsamı protokolü ayrı yapılacak. Kaynak servis sıralaması, kaynak baskısı,
bağımlılık arızaları ve eksik telemetri deneyleri ana kapsamda kalıyor.
