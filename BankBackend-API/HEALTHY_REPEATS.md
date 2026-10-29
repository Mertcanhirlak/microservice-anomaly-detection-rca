# Sağlıklı oturum tekrarları

28 Ekim 2026. Aşama 6'daki sağlıklı yanlış alarmlardan sonra yeni eğitim/doğrulama verisi toplanır. İlk model/test çıktıları değişmez. Bu çalışma tek bilgisayar ve gündedir; bütün çalışma koşullarını veya istatistiksel bağımsızlığı kanıtlamaz.

## Önceden belirlenen tasarım

12 oturum, her birinde 90 saniye ısınma ve 180 saniye ölçüm. 1/4/10 istek/sn seviyelerinin her birinde iki eğitim ve iki doğrulama oturumu. Toplam 54 dakika trafik; 10.800 ölçüm, 5.400 ısınma isteği planlanır. Hazırlık/aktarım ve altı yeniden başlatma ek süredir.

| Yaşam döngüsü grubu | Bölme | Yeni başlatıldıktan sonraki ilk oturum | Aynı süreçlerde ikinci oturum |
|---|---|---:|---:|
| 1 | Eğitim | 1 istek/sn | 4 istek/sn |
| 2 | Doğrulama | 4 istek/sn | 10 istek/sn |
| 3 | Eğitim | 10 istek/sn | 1 istek/sn |
| 4 | Doğrulama | 1 istek/sn | 4 istek/sn |
| 5 | Eğitim | 4 istek/sn | 10 istek/sn |
| 6 | Doğrulama | 10 istek/sn | 1 istek/sn |

Her bölmede her trafik seviyesi hem ilk hem ikinci oturum konumunda bir kez bulunur. Beş uygulama süreci grup başında yeniden başlatılır; DB/Redis/telemetri süreçleri ve hacimleri korunur. Eğitim ve doğrulama aynı uygulama yaşam döngüsünü paylaşmaz. İki oturum bir grup içinde ilişkili olabilir; toplam altı grup, eğitimde üç/doğrulamada üç grup vardır. Aynı bilgisayar, gün, DB/Redis durumu ve sıralı takvim ortak etkilerdir. Bu tasarım başlatma/yeniden kullanım etkisini tek başına nedensel olarak ayırmaz.

Plan, tohumlar ve istek planı hash'leri çalışmadan önce `study.json` ve `session-XX.json` dosyalarına yazılır. İlk test sonuçlarından sonra algoritma/eşik kuralı veya özellik listesi değiştirilmez; yeni veride aynı yöntemler tekrar eğitilir. Yeni kör test bu toplamada yoktur. Sonraki model dondurulduktan sonra farklı süreç gruplarında toplanacak altı sağlıklı testin trafik/koşul/tohumları da plan dosyasında ayrılır; arıza test matrisi ayrıca genişletilecek.

## Koşul kaydı ve durma kuralı

Her oturumun öncesi/sonrası Windows CPU yükü/bellek ve kümülatif CPU süresine göre ilk süreç adları, Docker kaynak anlık görüntüsü, image ID ve başlama zamanları kaydedilir. Parola, JWT, süreç komut satırı veya kullanıcı dosyası içeriği alınmaz. Bunlar sürekli arka plan yük ölçümü değildir. Ölçüm sırasında ek derleme/test/model analizi çalıştırılmaz.

İlk kalite, kaynak/görüntü değişimi veya beklenmeyen süreç yeniden başlatma hatasında çalışma durur. Başarısız oturum korunur; otomatik retry, seçerek atlama veya eksik grubu sessiz tamamlama yoktur. Çökmüş oturumda önce [Recover](EXPERIMENTS.md) değerlendirilir. Yarım çalışma kaldığı yerden otomatik sürdürülmez; yeni tasarım/sürüm gerekir.

Deney motorunun ısınma üst sınırı 60'tan 120 saniyeye çıkarıldı; toplam istek üst sınırı 10.000 ve eski yapılandırmalar korunur. 90 saniyelik ısınma, 70 saniyelik özellik geçmişi ihtiyacını karşılamak içindir. Mevcut kayıtlara geçmiş eklenmez veya ölçüm sınırları değiştirilmez.

## Kullanım

Depo klasöründen:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/healthy_repeats.py plan
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/healthy_repeats.py run --study experiments/studies/PLAN_KLASORU
```

Mevcut plan/başarılı çalışmayı gereksiz tekrar üretmeyin. Docker Desktop ve mikroservis ortamı açık olmalı. Çalıştırıcı planı değiştirmeyi ve mevcut deney kilidini reddeder. Her alt oturum normal deney kilidi, kendi iki hesabı, kaynak/görüntü hash'leri, arşiv, kalite, mutabakat ve temizlemeyi kullanır.

Tamamlanan 12 oturumdan sonra, mevcut olmayan çıktı yollarıyla:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/process_healthy_repeats.py --study experiments/studies/PLAN_KLASORU --prepared datasets/prepared/YENI_TEKRAR --features datasets/features/YENI_TEKRAR --model models/runs/YENI_TEKRAR --report ../validation/healthy-repeats/YENI_KABUL.json
```

Bu işlem açıkça yalnız bu 12 Bank oturumunu seçer; eski üç pilot test ve eski eğitimler yeni modele katılmaz. RCAEval'in hazır telemetrisi bu Bank tekrarına eklenmez; katalog erişimi doğrulanmaya devam eder. Ortak okuyucu `lifecycle_group` bilgisini bölme grubu olarak korur. Özellikler aynı 10 saniye/önceki 60 saniye politikasıyla üretilir. Yeni modeller yalnız eğitim ve doğrulama ile dondurulur. Test başarısı/yanlış alarm iyileşmesi, yeni test çalıştırılmadan iddia edilmez.

## 29 Ekim tamamlanan çalışma

`experiments/studies/20261029T065158Z-healthy-repeats` tamamlandı: 12/12 oturum, 10.800 başarılı ölçüm isteği, gönderici kaybı yok. **Bu çalışma tekrar çalıştırılmamalı.** Yeni veri `datasets/prepared/20261029-repeats-v1`, özellik `datasets/features/20261029-repeats-v1`, donmuş model `models/runs/20261029-bank-repeats-v1`. Her serviste 102 eğitim/108 doğrulama penceresi, toplam 1.080 kullanılabilir servis-pencere var. Tam sonuçlar [aşama 7 raporunda](../saglikli_tekrar_asama7_2026-10-28.md).

İşlemci ayrıca kayıtlı gerçek başlama zamanlarıyla yeni/aynı süreç koşulunu, ölçüm öncesi-sırası-sonrası kararlılığı ve grup/rol ayrımını denetler. Denetim kaynağı ve hash'i kabul raporuyla birlikte saklanır. Sonraki [altı sağlıklı kör test](HEALTHY_HOLDOUT.md) de tamamlandı; `--test-features` arayüzüyle modeller değiştirilmeden değerlendirildi. Sonraki iş yeni arıza testleridir; tamamlanan sağlıklı toplama yeniden çalıştırılmaz.
