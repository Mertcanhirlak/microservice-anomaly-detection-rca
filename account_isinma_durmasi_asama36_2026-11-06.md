# Aşama 36 · Isınma denetimi durması ve sistem yükü gözlemi

6 Kasım 2026

`20261106T101850Z-stable-account-faults-e4bab147` ilk kontrolde kabul aldı. İkinci, müdahale oturumunda paket `stable_account_baseline_latency_failed` nedeniyle durdu.

İki oturumun her birindeki 2.166 isteğin tamamı HTTP 200 döndü. Gönderici kaybı sıfır, iz kapsamı %100, saat ve sayaç denetimleri geçti. Deney veritabanı temizlendi ve kota geri yüklendi.

İkinci oturumun ısınmasının son 30 saniyesinde istemci p95'i 394,0 ms oldu. Önceden seçilmiş kabul sınırı 250 ms idi. Ölçüm başladıktan sonraki ilk iki 30 saniyede 122,1 ve 121,7 ms ölçüldü. Dolayısıyla durma, başlangıç denetiminin geçmemesinden kaynaklandı. Bu kayıtta HTTP 504 bulunmuyor.

## Bilgisayar gözlemi

Kontrol anında bilgisayarda Intel i5-8300H, sekiz mantıksal işlemci ve yaklaşık 15,9 GiB kullanılabilir fiziksel bellek görüldü. Docker'a sekiz mantıksal işlemci ve yaklaşık 7,7 GiB bellek ayrılmıştı. İki anlık sorguda CPU yükü %51 ve %31, boş bellek yaklaşık 2,4 ve 3,0 GiB oldu. Kontrol edilen uygulama konteynerlerinde OOM işareti ve otomatik yeniden başlama sayısı yoktu.

Bu değerler kontrol anına aittir. Hata anında genel Windows CPU ve bellek yükü kaydedilmediği için durmayı o andaki genel sistem yüküne kesin olarak bağlayamayız. Başlangıç gecikmesinin ölçüm başladıktan sonra düşmesi, mevcut 72 saniyelik ısınmanın bu süreç başlangıcında yeterince kararlı olmadığını gösteriyor.

## Uygulanan düzenleme

Yeni eşlenmiş deney, kapasite raporunda aynı 0,60 çekirdek kotasıyla iki tekrarda geçmiş **102 saniyelik ısınmayı** kullanır. Kapasite raporundaki iki 102 saniyelik koşulda ölçüm p95'i yaklaşık 90 ms, son 30 saniyelik ısınma p95'i yaklaşık 86–88 ms idi. Her iki taraf aynı yeni ısınmayla hazırlanır ve 250 ms başlangıç denetiminden geçer.

Her yeni çift başlamadan önce genel Windows CPU yükü ve boş/toplam bellek bir JSON gözlemi olarak kaydedilir. Bu okuma ölçüm aralığının dışında yapılır. Gözlem okunamazsa bu durum ayrıca kaydedilir. Bu metadata bir model girdisi değildir.

Önceki iki oturum ilk koşunun kanıtı olarak korunur. Yeni 102 saniyelik oturumlar ayrı paket ve tohumlarla ölçülür. Ağır arka plan işleri, derlemeler ve oyunlar toplama süresince kapalı tutulmalı. Bilgisayar şarjda ve aynı güç ayarında çalışmalı. 102 saniye daha önce geçmiş bir seçenek olup her gelecekteki başlangıç için başarı garantisi değildir.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action StableFaults -CapacityStudyPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261105T143933Z-account-capacity-check-79e60253" -WarmupSeconds 102 -MaxMinutes 110
```

Toplam sekiz oturum yaklaşık 55–65 dakika sürer. [Yeni plan ön kontrolü](validation/stable-account-faults-20261106/preflight.json).

102 saniyelik gerçek paket 8/8 oturumla tamamlandı. [Sabit eşikli sonuçlar ve sonraki kısa pilot](account_sabit_baslangic_sonuclari_asama37_2026-11-06.md).
