# Donmuş modeller için ayrı sağlıklı kör test

29 Ekim 2026. Model `models/runs/20261029-bank-repeats-v1` ve eğitim özellikleri sabit kalır. Altı testin trafik/koşul/tohumları tamamlanan sağlıklı tekrar çalışmasının `reserved_healthy_test` alanından aynen alınır. Model veya eşik yeniden öğrenilmez.

## Ön kayıt ve toplama

Referans `experiments/studies/20261029T065158Z-healthy-repeats`. Üç yeni uygulama yaşam döngüsü grubunda sırasıyla **1→4, 4→10, 10→1 istek/sn**. Her çiftin başında beş uygulama yeniden başlatılır; ikinci oturum aynı süreçlerde sürer. Tohumlar 2026102900–2026102905; her oturum 90 saniye ısınma + 180 saniye ölçüm. Toplam 27 dakika trafik, 5.400 ölçüm/8.100 toplam planlı istek. Hazırlık, üç yeniden başlatma ve aktarım ek süredir.

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/healthy_holdout.py plan --reference experiments/studies/20261029T065158Z-healthy-repeats --bundle models/runs/20261029-bank-repeats-v1
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/healthy_holdout.py run --study experiments/studies/YENI_PLAN
```

Başlatılan/tamamlanan çalışmayı tekrar üretmeyin. İlk kalite/kaynak/görüntü/yaşam döngüsü hatasında durulur; kayıtlar korunur ve otomatik retry/atlama yoktur. Model manifesti, ağırlıklar ve bağlı eğitim manifestinin hash'leri ön kayda bağlanır; çalışma öncesi/sonrası eşlenir. Ölçümle aynı anda kod/test/derleme/model analizi yapılmaz.

## Ayrı test girdisi

Değerlendirme komutuna `--test-features` eklendi:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/train_anomaly_models.py evaluate --bundle models/runs/20261029-bank-repeats-v1 --test-features datasets/features/YENI_TEST --output models/runs/YENI_DEGERLENDIRME
```

Giriş yalnız Bank/test oturumları içermelidir. Eğitim ve testin özellik şeması, politikası, sırası ve özellik hesaplama kodu aynı olmalıdır. Eğitim özellik manifesti korunur. Kaynak süreç başlama zamanları hazırlanmış verinin kaydettiği run-manifest hash'lerine bağlanır; test oturum/yaşam döngüsü/ölçüm aralıkları eğitim-doğrulamayla çakışamaz, uygulama görüntüleri aynı olmalıdır. Testin ön kaydı dahil bütün telemetri yakalaması model dondurulduktan sonra olmalıdır. Puanlayan `detectors.py` kodu donmuş paket kopyasıyla eşlenir.

Bu kontroller etiketleri okumaz. Tahminler yazıldıktan sonra ayrı etiketler birleştirilir. Yeni değerlendirme kodu ZIP/hash ile ayrıca sürümlenir; eski model ZIP'i veya model dosyaları değiştirilmez. Boş test penceresi artık hata verir; başarılı boş değerlendirme üretilmez. Eksik özellik/geçmişte `alarm=null` korunur.

Tam altı oturumdan sonra yalnız bu yeni çalışma seçilerek:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe scripts/process_healthy_holdout.py --study experiments/studies/YENI_PLAN --prepared datasets/prepared/YENI_TEST --features datasets/features/YENI_TEST --evaluation models/runs/YENI_DEGERLENDIRME --report ../validation/healthy-holdout/YENI_KABUL.json
```

İşlemci önce tamamlanmış ön kaydı/ham kayıtları/gerçek süreç gruplarını doğrular, yalnız testten ortak veri ve özellik üretir; **fit/calibrate çağırmaz**. Özet, servis/sistem yanlış alarm sayısını ve karar kapsamını, herhangi bir alarm üreten oturum ve yaşam döngüsü grubu sayısını verir. Pencereler ilişkili olduğundan bunlardan bağımsız örnek güven aralığı üretilmez. Teknik kabulün geçmesi model başarımının geçtiği anlamına gelmez; bütün sonuçlar raporlanır. Bu aşama arıza yakalama veya kaynak sıralaması doğruluğunu ölçmez.

## Tamamlanan çalışma

`experiments/studies/20261029T085741Z-healthy-holdout` 6/6 tamamlandı; 5.400 ölçüm isteği başarılı, gönderici kaybı yok. **Tekrar toplamayın.** Ortak veri/özellik `datasets/{prepared,features}/20261029-holdout-v1`; değerlendirme `models/runs/20261029-healthy-holdout-v1`. Model `models/runs/20261029-bank-repeats-v1` değişmedi. IF 108 sistem penceresinde 0, temel yöntem 16 yanlış alarm verdi; bütün kararlar mevcut. Ayrıntı ve sınırlar [aşama 8 raporunda](../kor_test_asama8_2026-10-29.md). Sırada aynı donmuş modellerle yeni arıza testleri var; bu sağlıklı test artık açılmış kanıttır.
