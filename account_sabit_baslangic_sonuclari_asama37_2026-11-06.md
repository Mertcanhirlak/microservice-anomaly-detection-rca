# Aşama 37 · Kararlı başlangıç sonuçları ve kısa doz pilotu

6 Kasım 2026

## Tamamlanan karşılaştırma

`20261106T104634Z-stable-account-faults-1c8ea55a` sekiz oturum ve dört çiftle tamamlandı. 19.248 isteğin tamamı HTTP 200 döndü. 4.200 ham sayaç noktası ve 840 kullanılabilir servis penceresi doğrulandı. Donmuş r2 çıktıları ve ham kayıtlardan hesaplanan sayaç özetleri eşleşti. Başlangıç denetimleri geçti. Çiftlerden önce kaydedilen Windows CPU yükü %22–36, boş bellek yaklaşık 2,35–3,58 GiB aralığındaydı.

Normal başlangıç 0,60 çekirdek, 102 saniye ısınma, sabit 8 istek/sn ve dengeli işlem karışımıydı. Dört kontrolün bütün ölçüm p95'i yaklaşık 96–101 ms oldu. Müdahalelerin eşlenmiş kontrole göre istemci p95 farkları 0,38 çekirdekte +7,5 ve +0,5 ms, 0,32 çekirdekte +16,8 ve −0,7 ms idi.

| Sabit karar kuralı | Alarmlı tam müdahale penceresi | Negatif pencerede alarm | Negatif kararsız |
| --- | ---: | ---: | ---: |
| r2 | 0/32 | 0/108 | 0 |
| p95 veya hata | 0/32 | 0/108 | 0 |
| İki ardışık pencerede sıfır üstü kısıtlanma | 32/32 | 13/106 | 2 |
| Birinci günden kalibre CPU sayacı | 0/32 | 0/103 | 5 |

Ham sayaç kuralı dört müdahalede Account'u kaynak olarak gösterdi, ancak müdahale öncesinde de alarm verdi. Müdahale etkisi kayıtlı olsa da mevcut dozlarda kullanıcıya yansıyan gecikme farkı küçüktü ve hata yanıtı oluşmadı. Bu kayıtlar, düşük etkili kaynak müdahalesi ve normal uygulama davranışını karşılaştırmak için kullanılabilir. Model başarısı yalnız enjeksiyon sayısına göre yorumlanmaz. [Ayrıntılı sabit eşikli sonuçlar](validation/stable-account-faults-20261106/results.json) · [Yeniden üretim betiği](validation/stable-account-faults-20261106/assess.py).

## Sıradaki pilot

Dört oturumda iki eşlenmiş çift çalışır. Normal kota 0,60 çekirdek ve ısınma 102 saniye kalır. Müdahaleler 0,24 ve 0,20 çekirdektir. Her çift aynı trafik tohumu ve iş yükünü kullanır. Her oturum taze süreçlerle başlar. İlk 60 ölçüm saniyesi normal, sonraki 90 saniye karşılaştırma, son 60 saniye toparlanmadır.

Bu pilot uygulamada gözlenebilir etki veren dozu seçer. Model tahminleri doz seçimine girmez. Önceden tanımlanan etki, planlanan müdahale aralığında şu iki koşuldan en az biridir.

- İstemci p95'i en az 250 ms ve eşlenmiş kontrolün en az iki katı.
- HTTP hata oranı en az %1.

Teknik olarak kabul edilen çiftler arasında bu etkiyi sağlayan en yüksek CPU kotası seçilir. Böylece yeterli etkiyi oluşturan daha hafif müdahale sonraki bağımsız tekrarlarda kullanılabilir. İki doz da koşulu sağlamazsa `no_qualified_dose` kaydedilir. Pilot tek başına nihai model başarısını ölçmez.

Sağlıklı kontrol ve arıza öncesi başlangıç gecikme denetimleri, istek/iz/sayaç bütünlüğü, kota geri yükleme ve veritabanı temizliği uygulanır. Müdahale aralığına giren izinli 5xx yanıtları sonuç olarak saklanır. Teknik bütünlük veya sağlıklı başlangıç bozulursa kayıt korunur ve işlem durur.

## PowerShell

Yaklaşık 25–30 dakika ayır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action DoseCheck -CapacityStudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261105T143933Z-account-capacity-check-79e60253" -WarmupSeconds 102 -MaxMinutes 50
```

Paketin `dose-report.json` dosyası kontrol ve müdahale gecikmelerini, hata oranlarını ve seçilebilen dozu gösterir. Parquet, sayaçlar ve r2 değerlendirmesi otomatik hazırlanır. Docker ve PowerShell açık kalsın. Önceki ölçümlerdeki şarj ve güç ayarı kullanılsın.
