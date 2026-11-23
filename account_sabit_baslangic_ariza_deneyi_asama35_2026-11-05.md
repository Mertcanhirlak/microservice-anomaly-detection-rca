# Aşama 35 · Doğrulanan Account başlangıcından arıza karşılaştırması

5 Kasım 2026

## Kapasite sonucu

`20261105T143933Z-account-capacity-check-79e60253` 10/10 oturumla tamamlandı. Bütün koşullar iki bağımsız tekrarda teknik kabul ve gecikme sınırlarını sağladı. 23.100 isteğin tamamı HTTP 200 döndü. 1.050/1.050 servis penceresi ve sabit r2 değerlendirmesi doğrulandı. Kotasız karşılaştırmanın iki tekrarı da geçti.

Önceden belirlenen seçim kuralı en düşük uygun kota ve ardından en kısa uygun ısınmayı seçti. Sonuç **0,60 çekirdek ve 72 saniye ısınma**. Bu iki oturumda bütün ölçüm p95'i 116,9 ve 105,9 ms idi. Isınmanın son 30 saniyesi, ölçümün ilk 30 saniyesi ve sonraki bölümün p95'leri de 250 ms sınırının altında kaldı.

## Yeni karşılaştırma

Dört eşlenmiş çift, toplam sekiz oturum ölçülecek. İki çiftte Account 0,60'tan 0,38 çekirdeğe, diğer iki çiftte 0,60'tan 0,32 çekirdeğe geçecek. Kontrol oturumları 0,60 çekirdekte kalır. Her çift aynı trafik tohumu, aynı 8 istek/sn hız ve aynı %60 transfer / %25 bakiye / %15 geçmiş karışımıyla çalışır. Her oturumda beş servis taze süreçlerle açılır. İkinci tekrarda kontrol ve müdahale sırası ters çevrilir.

72 saniye ısınmanın ilk 12 saniyesi düşük hızlı açılıştır. Ölçüm 210 saniye sürer. İlk 60 saniye normal kotada, sonraki 90 saniye karşılaştırma aralığında ve son 60 saniye toparlanmada geçer. Müdahale sonunda 0,60 çekirdeğe, ölçüm sonunda deney öncesi ayara dönülür.

Her oturumda ısınmanın son 30 saniyesi ile ölçümün ilk iki 30 saniyelik bölümünün p95'i 250 ms sınırında olmalıdır. Kontrolün bütün ölçümü için de 250 ms sınırı geçerlidir. Müdahale aralığındaki gecikme ve izin verilen 5xx yanıtları arıza sonuçları olarak kaydedilir. Başlangıç koşulu geçmezse teknik kayıt korunur ve paket durur.

Yeni koşul, eşik değiştirmeden geliştirme karşılaştırması olarak değerlendirilecek. Sabit r2 kararları otomatik üretilir. Sonrasında p95/hata ve CPU kanıtı, olay tespiti, yanlış alarm, karar kapsamı ve kaynak sırası birlikte incelenir. Etiketler ve kota makbuzları değerlendirme tarafında kalır.

## PowerShell

Yaklaşık 50–60 dakika ayır. Tek komut yeni paketi kaydeder ve çalıştırır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action StableFaults -CapacityStudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261105T143933Z-account-capacity-check-79e60253" -MaxMinutes 100
```

PowerShell ve Docker açık kalsın. Bilgisayar şarjda ve önceki ölçümlerle aynı güç ayarında olsun. `Paket:` yolunu sakla. `Stop` mevcut çift bitince duraklar, `Resume` aynı paketle devam eder. Tamamlanan veri ve sabit r2 sonuçları otomatik hazırlanır.

6 Kasım koşusunda ikinci oturumun ısınma gecikmesi sınırı aştı. [102 saniyelik yeni ısınma seçeneği ve tanı](account_isinma_durmasi_asama36_2026-11-06.md).
