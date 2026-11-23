# r2 arıza ve yanlış alarm takip paketi

Kısa arşiv ön koşusu, 10 istek/sn yazma ağırlıklı sağlıklı trafik altında 90 saniye ısınma ve 60 saniye ölçüm yapar. İlk doğrulamada iki Transfer isteği Account yanıtını beklerken 504 aldı. Bu yüzden bütün oturumlara normal ısınmadan önce 0,5 istek/sn hızında 12 saniyelik bir başlangıç eklendi. Model değerlendirmesi altı ayrı geliştirme oturumunu kapsar.

| Sıra | Koşul | Oturum |
| --- | --- | ---: |
| 1 | 10 istek/sn dengeli trafik, Account servisinde 250 ms gecikme | 1 sağlıklı kontrol, 1 arıza |
| 2 ve 3 | 10 istek/sn yazma ağırlıklı trafik, Transfer servisinde HTTP 503 | 2 sağlıklı kontrol, 2 arıza |

Her çift aynı istek planını kullanır. Transfer tekrarları farklı istek planları kullanır ve çift içi sıra terslenir. Uygulama süreçleri her oturumdan önce yenilenir. Altı oturumun her birinde 12 saniye düşük hızlı başlangıç, 90 saniye normal ısınma ve 120 saniye ölçüm vardır. Arıza ölçümün 30–60. saniyeleri arasında uygulanır. Toplam ölçüm isteği 7.200, ısınma dâhil istek 12.636. Arşiv ön koşusu ayrıca 1.506 istek yapar.

Arşiv yazıcısı her oturumdan önce durdurulur. Mevcut `traces` ve `metrics` klasörleri aynı disk üzerindeki `experiments/archive/_retained/<paket>-<oturum>` klasöründe saklanır. Yazıcı tekrar açılır ve yeni dosyalar üretir. Denetim yeni arşivdeki bozuk JSON kayıtlarını ve diğer teknik hataları reddeder. Herhangi bir teknik hata paketi durdurur. Eski dosyalara ihtiyaç varsa saklama klasörü ve oturumun arşiv dizini kullanılabilir.

## PowerShell

`scripts/Collect-R2Followup.ps1` varsayılan olarak yeni bir paket planlar, arşiv ön koşusunu çalıştırır ve altı geliştirme oturumuna geçer. Mevcut Compose konteynerleri ve proje Python ortamı gerekir.

- `-Action Check` yalnız arşiv ön koşusunu çalıştırır ve paketi temiz sınırda duraklatır.
- `-Action Resume -StudyPath <paket>` temiz duraklamadan devam eder.
- `-Action Status -StudyPath <paket>` ve `-Action Stop -StudyPath <paket>` ayrı PowerShell penceresinden kullanılabilir. Duraklatma mevcut çift bitince gerçekleşir.
- `-Action Verify -StudyPath <paket>` toplanan kayıtların mühürlerini denetler. `-Action Recover -StudyPath <paket>` yalnız ölü deney sahibi için kullanılır.

Başarılı çalıştırma paket klasörünü ve model değerlendirmesi klasörünü ekrana yazdırır. `metrics.json` pencere, servis ve arıza öncesi alarm dökümünü içerir. `predictions.jsonl` her alarmı tetikleyen model bileşenlerini gösterir. r2 model ve eşikleri sabittir. Dört yöntem aynı kayıtlarla değerlendirilir. Paket geliştirme kapsamındadır.

## Hazır paket

3 Kasım 2026'da `20261103T110118Z-matched-r2-followup-1b4ed904` arşiv ön koşusunu ve altı geliştirme oturumunu tamamladı. Otomatik model değerlendirmesinin mühürleri doğrulandı. [Aşama 23 sonuçları](../r2_takip_sonuclari_asama23_2026-11-03.md).
