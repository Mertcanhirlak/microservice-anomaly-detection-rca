# Aşama 44 · Canlı pilot sonucu ve performans tekrarı

A ve B paketleri tamamlandı. [Birleşik tekrar sonucu ve eksik telemetri deneyi](canli_tekrar_ve_eksik_telemetri_asama45_2026-11-08.md).

8 Kasım 2026

Kısa kontrol ve dört ana oturumun tamamı teknik kabul aldı. Kısa kontrol dahil 12.350 istek ve beş hazırlıktaki 720 istek HTTP 200 döndü. 94 canlı pencere ham kayıttan yeniden üretildi. Ana oturumlara ait 84 pencerenin teslim gecikmesi 15,08–15,61 saniye arasındaydı. Paket mühürleri, hazırlık kayıtları ve dört ana oturum tekrar denetlendi. Kotalar geri alındı, veritabanı başlangıç durumunda ve deney kilitleri kapalı. [Mühürlü teknik inceleme](BankBackend-API/experiments/studies/20261108T092324Z-live-validation-r2-cfcc806c/review.json).

| Çift | Kontrol p95 | Müdahale p95 | HTTP hata oranı |
| --- | ---: | ---: | ---: |
| Account 0,60 → 0,20 çekirdek | 62,2 ms | 81,5 ms | %0 |
| Transfer 0,20 → 0,08 çekirdek | 71,0 ms | 163,6 ms | %0 |

p95 değerleri eşlenmiş 90 saniyelik istek aralığından gelir. Önceki uygulama etkisi ölçütü iki çiftte de sağlanmadı. Ölçüt p95 ≥250 ms ve kontrolün en az iki katı veya HTTP hata oranı ≥%1 idi.

| Sinyal | Tam müdahale penceresi alarmı | Yakalanan müdahale | Sağlıklı pencerede alarm | Sağlıklı kararsız |
| --- | ---: | ---: | ---: | ---: |
| r2 | 0/16 | 0/2 | 1/54 | 0 |
| Uygulama | 2/16 | 2/2 | 1/54 | 0 |
| Kalibre CPU | 4/16 | 1/2 | 0/53 | 1 |
| Uygulama ve CPU | 0/16 | 0/2 | 0/54 | 0 |
| r2 ve CPU | 0/16 | 0/2 | 0/54 | 0 |

Uygulamanın ilk alarmı iki oturumda da müdahalenin gözlenen başlangıcından yaklaşık 45 saniye sonra teslim edildi. Transfer’de CPU sinyali yaklaşık 55 saniye sonra Transfer’i kaynak adayı gösterdi. Uygulama ve CPU alarmları aynı pencerede buluşmadı. Etiketler kaydedilen kota değişim zamanlarından geldi. Dört sınır ve on toparlanma penceresi ayrı tutuldu. Bu sonuçlar iki pilot müdahaleyi kapsıyor. [Pencere bazında sonuçlar](validation/ml-live-performance-20261108/pilot-evaluation.json).

## Bağımsız tekrar

İki yeni pakette toplam dört eşlenmiş çift hazır. Her hedefin iki çiftinde de ayrı tohum ve bir ters sıra var. Çift içinde istek planı eşit. Her paketin kısa kontrolü ayrı değerlendirilecek. Ölçümler prizde ve Windows işlemci üst sınırı %100 iken alınacak. Toplama mevcut teknik kabulü kullanır. Alarm, zamanlama, kaynak adayı ve istemci etkisi aynı kayıtlı ölçütlerle raporlanacak. Etkisi zayıf kalan kabul edilmiş çiftler de sonuçlara girecek. [Ön kayıt ve plan mühürleri](validation/ml-live-performance-20261108/registration.json).

| Paket | Account sırası | Transfer sırası | Tahmini süre |
| --- | --- | --- | --- |
| A | Kontrol → müdahale | Müdahale → kontrol | 45–60 dk |
| B | Müdahale → kontrol | Kontrol → müdahale | 45–60 dk |

### A paketi tamamlandı

Dört ana oturum ve kısa kontrol geçti. Mühürler, beş hazırlık kaydı ve 94 pencerenin ham veriden eşleşmesi yeniden doğrulandı. Deneydeki 12.350 istek ve hazırlıktaki 720 istek HTTP 200 döndü. 54 sağlıklı pencerede hiçbir sinyal alarm vermedi. [A paketi değerlendirmesi](validation/ml-live-performance-20261108/package-a-evaluation.json).

Account p95 gecikmesi 64,9 ms’den 81,8 ms’ye, Transfer p95 gecikmesi 65,1 ms’den 150,6 ms’ye çıktı. Account müdahalesinde beş sinyal de sessiz kaldı. Transfer’de CPU altı tam müdahale penceresinde alarm verdi ve ilkinde Transfer’i kaynak adayı gösterdi. Uygulama ve CPU bir pencerede birlikte alarm verdi. r2 iki müdahalede de sessiz kaldı.

B paketi için A’nın mühürlü kısa kontrolü devralındı. İkinci komut B’nin ilk ana oturumuyla başlar. Dört ölçüm oturumunun sırası ve istek planları özgün B kaydındakiyle aynıdır. Devralınan kısa kontrol birleşik performans hesabında yer almaz. İlk komut A paketinin geçmiş kaydıdır. [Başlangıç değişikliği kaydı](validation/ml-live-performance-20261108/b-direct-amendment.json).

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-LiveValidation.ps1" -Action Run -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261108T101129Z-live-validation-r2-76ddcf8e" -MaxMinutes 90
```

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-LiveValidation.ps1" -Action Run -StudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261108T101133Z-live-validation-r2-e18e1d71-direct" -MaxMinutes 90
```
