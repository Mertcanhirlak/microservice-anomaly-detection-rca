# Aşama 34 · Account normal kapasite kontrolü

5 Kasım 2026

İkinci günün iki kısa ısınmalı Account kontrolünde HTTP 504, diğer dört kabul edilmiş Account kaydında yüksek gecikme görüldü. Bu çalışma, sonraki arıza karşılaştırmaları için hatasız bir başlangıç koşulu seçer.

## Deney

| CPU koşulu | Isınma | Bağımsız tekrar |
| --- | --- | ---: |
| Kotasız karşılaştırma | 102 saniye | 2 |
| 0,60 çekirdek | 72 saniye | 2 |
| 0,60 çekirdek | 102 saniye | 2 |
| 1,00 çekirdek | 72 saniye | 2 |
| 1,00 çekirdek | 102 saniye | 2 |

Toplam 10 oturum, yaklaşık 60–75 dakika. Her oturumda beş uygulama servisi yeniden başlatılır. İlk 12 saniye düşük hızlı açılış yapılır. Yük sabit 8 istek/sn, işlem karışımı önceki Account deneylerindeki gibi %60 transfer, %25 bakiye, %15 geçmiş sorgusudur. Ölçüm 210 saniye sürer. Oturumların tohumları farklıdır. İlk bloktaki koşul sırası ikinci blokta ters çevrilir.

CPU kotası ana ısınma başlamadan doğrulanır, ölçüm boyunca sabit kalır ve oturum sonunda önceki ayar geri yüklenir. Kotasız karşılaştırmalarda da beş servisin aynı sayaçları okunur.

## Önceden belirlenen seçim

Bir koşulun iki tekrarı da teknik kabul almalı ve bütün istekleri HTTP 200 dönmelidir. İstemci p95'i ısınmanın son 30 saniyesinde, ölçümün ilk 30 saniyesinde, sonraki 180 saniyede ve bütün ölçümde en fazla 250 ms olmalıdır. Böylece bütün ölçümün p95'inde görünmeyen bir başlangıç yavaşlığı da seçimde hesaba katılır.

İki kotasız karşılaştırmanın ikisi de bu sınırları sağlamalıdır. Ardından koşulu sağlayan en düşük kota, eşit kota seçenekleri arasında en kısa ısınma aday seçilir. Uygun aday yoksa çıktı `no_qualifying_baseline` olur. Bu sonuçlar geliştirme ön kontrolüdür. Seçilen aday daha sonra yeni arıza ve sağlıklı kontrol kayıtlarıyla karşılaştırılacaktır.

Sayaç kullanılabilirliği servis başına en az %95 olmalıdır. İstek planı, iz kapsamı, saat, servis süreçleri, kota geri yükleme ve veritabanı temizliği denetlenir. Tam kaydedilmiş HTTP 5xx denemeleri karantinaya alınır ve seçimde başarısız sayılır. Teknik bütünlük hataları toplama işlemini durdurur.

## Çalıştırma

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action CapacityCheck -MaxMinutes 110
```

PowerShell ve Docker açık kalsın. Bilgisayar şarjda ve önceki ölçümlerle aynı güç ayarında çalışsın. PowerShell'deki `Paket:` yolunu sakla. Duraklatma için `Stop`, temiz duraklamadan devam için `Resume` aynı paket yoluyla kullanılabilir.

Sonuçlar otomatik hazırlanır. Paket klasöründeki `capacity-report.json`, bütün denemelerin HTTP ve gecikme sonuçlarını, iki tekrarın durumunu ve seçilebilen aday varsa kota/ısınma değerini gösterir. Ham arşivler, Parquet ve sabit r2 puanlaması da saklanır.

Planın 10 ayrı tohum ve istek planı içerdiği, önceki kalibrasyon bağları, yerel Docker başlangıç ayarları, saatler ve veritabanı temizliği doğrulandı. [Ön kontrol kaydı](validation/capacity-check-20261105/preflight.json).

Gerçek kapasite paketi 10/10 oturumla tamamlandı ve 0,60 çekirdek / 72 saniye ısınma seçildi. [Sonuç ve sonraki eşlenmiş deney](account_sabit_baslangic_ariza_deneyi_asama35_2026-11-05.md).
