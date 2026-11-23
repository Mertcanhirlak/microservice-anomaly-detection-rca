# Aşama 47 — Gecikme ve HTTP 503 ile bağımsız doğrulama

## Sonuçlar

Düzeltilmiş paket sekiz oturumun sekizini kabul etti. Sekiz hazırlık da geçti. Her ana oturumun 21 penceresi ham Collector arşivinden tekrar eşleşti. Toplam 168 pencere, 15.120 ölçüm isteği ve 1.140 planlı HTTP 503 kaydedildi. Teknik inceleme, değerlendirme ve kayıt mühürleri doğrulandı. Terminalde görülen hata metni paket günlüklerinde yer almıyor. [Paket durumu](BankBackend-API/experiments/studies/20261108T140807Z-live-application-faults-8fe422eb/state.json) · [Teknik inceleme](BankBackend-API/experiments/studies/20261108T140807Z-live-application-faults-8fe422eb/review.json) · [Değerlendirme](BankBackend-API/experiments/studies/20261108T140807Z-live-application-faults-8fe422eb/application-fault-evaluation.json).

| Arıza | Uygulama tespiti | r2 tespiti | İz sıralaması ilk adayı |
|---|---:|---:|---|
| Account +700 ms | 2/2 | 2/2 | 2 doğru |
| Transfer HTTP 503 | 2/2 | 2/2 | 2 aday yok |
| Toplam | 4/4 | 4/4 | 2 doğru, 0 yanlış, 2 aday yok |

108 sağlıklı pencerede uygulama ve r2 alarmı oluşmadı. İkisi de 28 tam müdahale penceresinin tamamında alarm verdi. İlk tam alarmın kullanıcıya teslimi, ilk doğrulanmış arıza isabetinden sonra 34,7–35,5 saniye sürdü. Toparlanmanın 24 penceresinde uygulama kuralı iki kez alarm verdi. r2, gecikme olaylarının 12 toparlanma penceresinde alarm verdi ve HTTP 503 olaylarının 12 toparlanma penceresinde kararsız kaldı. Kalibre CPU kanalı dört olayda da sessiz kaldı.

Account’ta kontrol ve müdahale p95 değerleri 8 istek/sn’de 108,2 ms ve 799,1 ms, 10 istek/sn’de 112,6 ms ve 815,6 ms oldu. Transfer müdahalelerinde sırasıyla 715 ve 425 HTTP 503 beklenen arıza yanıtıydı. Transfer arızasının ilk alarm pencerelerinde Risk sunucu izi bulunmadı. Her iki olayın yedi tam penceresinde de iz sıralaması eksik servis nedeniyle tek aday vermedi. Sırada hatayı ilk döndüren servis ile o hatayı ileten servisi span bilgileriyle ayıran bir karşılaştırma var. Bu kayıtlar sonraki değişiklik için geliştirme girdisi olarak ayrılmalı.

## Tasarım

Güncel paket `20261108T140807Z-live-application-faults-8fe422eb`. Dört yeni tohumla dört eşlenmiş çift kaydedildi. Bir çiftin iki oturumu aynı istek zamanlamasını, işlem karışımını ve tutarları kullanır. Her oturum taze servis süreçleri, ayrı deney hesapları ve sabit 72 saniyelik hazırlıkla başlar. Ölçüm 210 saniye sürer. Müdahale ölçümün 60. saniyesinde başlar ve 90 saniye sürer.

| Çift | Arıza | İş yükü | Sıra |
|---|---|---|---|
| 1 | Account iş uçlarına +700 ms | 8 istek/sn, dengeli | Kontrol, müdahale |
| 2 | Transfer iş ucunda HTTP 503 | 10 istek/sn, yazma ağırlıklı | Kontrol, müdahale |
| 3 | Account iş uçlarına +700 ms | 10 istek/sn, yazma ağırlıklı | Müdahale, kontrol |
| 4 | Transfer iş ucunda HTTP 503 | 8 istek/sn, dengeli | Müdahale, kontrol |

Sekiz oturumda 15.120 ölçüm isteği planlandı. Her arıza türü iki iş yükünde gözlenecek. Bu tasarımda arıza türü ile hedef servis eşleşmesi sabittir. Dolayısıyla arıza türünün etkisini hedef servis etkisinden ayırmak için çapraz hedef deneyleri gerekir.

Birincil kaynak sıralaması, Aşama 46’daki alt çağrı beklemelerini çıkaran yöntemdir. İki sağlıklı pilot referansı, sıralama kodu ve eşikler ön kayıtla bağlandı. Karşılaştırma olarak toplam süre, geçmiş pencere ağırlığı ve kalibre CPU kaynak adayı kaydedilir. Müdahale penceresinin bütünü, middleware kaydındaki ilk ve son doğrulanmış uygulama arasında kalmalıdır. Olay tespiti ilk tam alarmı, kaynak başarısı ilk tam uygulama alarmındaki adayı ölçer. Arıza öncesi ve kontrol pencerelerinde sağlıklı alarm sayısı ayrıca çıkarılır. Girdi ve yanıtların ham telemetriden yeniden üretilebilmesi, istek bütünlüğü, müdahale makbuzu ve temizleme teknik kabulü belirler.

## Çalıştırma

Aşağıdaki komut tamamlanmış deneyin çalıştırma kaydıdır. Paket durumu `completed` olarak kaydedildi.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-LiveValidation.ps1" -Action Run -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261108T140807Z-live-application-faults-8fe422eb" -MaxMinutes 120
```

- Durumu görmek için ikinci pencerede `-Action Status` kullan.
- Ara vermek için ikinci pencerede `-Action Stop` kullan. Durum `paused` olduğunda aynı `Run` komutu kalan çiftlerden devam eder.
- Tamamlandığında teknik inceleme `review.json`, yöntem sonuçları `application-fault-evaluation.json` ve dosya özeti `application-fault-evaluation-seal.json` içinde aynı paket klasörüne yazılır.

## İlk denemenin durması

İlk paket `20261108T130002Z-live-application-faults-addf327e` ilk sağlıklı oturumun ısınmasında durdu. Ayrı hazırlık koşusu geçti. Isınmada 539 isteğin tamamı HTTP 200 döndü, sıfır ölçüm isteği ve pencere oluştu. Canlı izleyicinin durumu `stopped_for_collection` oldu. Deney hesaplarının uzlaştırması ve temizliği geçti. [Paket durumu](BankBackend-API/experiments/studies/20261108T130002Z-live-application-faults-addf327e/state.json) · [İzleyici durumu](BankBackend-API/experiments/runs/20261108T130430Z-live-01-bank-account-control-5bade48b/live/status.json).

Canlı uygulama arızası oturumu, izleyicinin ve ML API’nin okuduğu sahiplik dosyasını 3 saniyede bir değiştiriyordu. Aynı dosyayı eşzamanlı okuyup yenileyen kontrollü denemede 600 yenileme sırasında 48 geçici `PermissionError` gözlendi. Önceki izleyici, geçici okuma hatasıyla geçersiz oturum iznini aynı durum koduyla kaydediyordu. Düzeltme, sahiplik dosyasını oturum boyunca sabit tutar, süreli arıza kontrolünü yeniler ve izin doğrulamasındaki geçici erişim hatalarını kısa aralıklarla yeniden dener. Kalıcı izin hatasında oturum reddedilir.

Düzeltilen sürüm, 600 arıza kontrolü yenilemesi sırasında 12.285 başarılı sahiplik okuması yaptı. 33 canlı izleme ve 14 deney protokolü testi geçti. Önceki kayıt ayrı bırakıldı. Yeni ön kayıt aynı deney koşullarını, arıza dozlarını, iz referanslarını ve ML kimliklerini kullandı. İlk denemede sıfır ölçüm oluştuğu için dört yeni tohum seçildi. Yeni paketin ön kayıt mührü ve sekiz oturumun istek planı doğrulandı.
