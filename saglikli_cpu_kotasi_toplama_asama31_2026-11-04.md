# Aşama 31 · Sağlıklı normal kota toplama planı

4 Kasım 2026

Normal kota pilotunda, Account'un sağlıklı başlangıcındaki iki yüksek değer sayaç eşiğini yukarı çekti. Değişken trafikteki Account müdahalesi de p95/hata kuralında yalnız bir tam pencerede alarm verdi. Bu paket önce normal koşulun hangi değerleri üretebildiğini ölçer. Başlangıçta ve yük değişiminde oluşan davranışı ayrı incelemeye olanak verir.

## Tasarım

| Koşul | Account | Transfer |
| --- | --- | --- |
| Normal CPU kotası | 0,380 çekirdek | 0,200 çekirdek |
| Sabit yük | 8 istek/sn | 10 istek/sn |
| Basamaklı yük | 6–8 istek/sn | 6–10 istek/sn |
| İşlem karışımı | Dengeli | Yazma ağırlıklı |
| Günlük oturum | 8 | 4 |

İki trafik biçimi ile iki ısınma süresinin bütün birleşimleri her gün gözlenir. Her birleşim Account'ta iki, Transfer'de bir kez ölçülür. Gün içindeki iki blok koşulları karışık sırada çalıştırır. Tohumlar bütün oturumlarda farklıdır. Beş uygulama servisi her oturumdan önce yeniden başlatılır. Isınma, ilk 12 saniyelik düşük hız dahil 72 veya 102 saniyedir. Ölçüm 210 saniyedir. Basamaklı profilde hız 30 saniyelik bölümlerde değişir. Hedefteki normal kota ısınmadan sonra da ölçüm sonuna kadar sabit kalır. Ölçüm bittiğinde deney öncesi ayar geri yüklenir.

- **Gün 1, kalibrasyon.** 12 oturum, yaklaşık 75–90 dakika. Çıktılar teknik kalite ve kullanım kapsamı için incelenir.
- **Gün 2, doğrulama.** Aynı tasarımda 12 yeni oturum. İlk günün son ölçümünden sonraki bir İstanbul takvim gününde açılır. İlk günün mühürleri ve kaynak sürümü doğrulanır. Tohumlar ilk günün tohumlarından ayrı bir aralıktan seçilir.

Toplam 24 oturumun tamamı sağlıklıdır ve geliştirme rolünde saklanır. Nihai kör test için sonradan bağımsız yeni kayıt gerekir.

## Kalite ve kullanılabilirlik

Her oturumda aynı yöntemle beş servisin izleri, metrikleri ve CPU sayaçları toplanır. 10 saniyelik pencere özeti ve 2 saniye aralıklı ham sayaçlar saklanır. İstek planı, HTTP 200, istek kaybı, saat uyumu, iz kapsamı, kota geri yükleme ve veritabanı temizliği denetlenir. Sayaç kullanılabilirliği servis başına en az %95, yani 21 pencerenin en az 20'sidir. Eksik değerler boş kalır. Saat veya disk sınırı oturum başlamadan önce aşılırsa paket temiz duraklar. Teknik hata varsa kısmi deneme ayrı saklanır.

İstemci p95'i Account'ta 250 ms, Transfer'de 600 ms üzerindeyse oturum teknik olarak tam olsa bile inceleme için işaretlenir. Bu örneklerin nedenini ayırmadan eşik kalibrasyonuna katılmasına karar verilmez. Böylece başlangıç ve sağlıklı yük değişimindeki gerçek gecikme gözlemleri görülebilir.

Ham paket `experiments/studies` altında kaydedilir. `counter-review.json` sağlıklı inceleme durumunu, normal kotayı, trafik zaman planını, ısınma süresini ve ortak oturum kimliğini içerir. Parquet özellikleri ile sabit r2 puanları ayrı klasörlerde hazırlanır. Karşılaştırma için başlangıç, yük geçişi ve diğer pencereler ayrıca incelenebilir. Yapay yük planı ve kota bilgileri veri denetimi metadatasıdır. Canlı bir adayın girdisi, karar anında gözlenebilen sinyallerden seçilecektir.

Kalibrasyondan sonra 2. gün sonucu eşik değiştirmeden ölçülür. Pozitif tespit ve kaynak sıralaması daha sonra yeni eşlenmiş arıza oturumlarında sınanır.

## Çalıştırma

PowerShell ve Docker açık kalsın. Bilgisayar önceki ölçümlerdeki gibi şarjda ve aynı işlemci güç ayarında olsun. Her gün için bir kez başlangıç komutu kullan. Çıktıdaki `Paket:` yolunu sakla.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action HealthyQuota -CollectionDay 1 -MaxMinutes 125
```

Sonraki bir gün, birinci günün kabul edilen paket yoluyla doğrulama açılır.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-CpuStudy.ps1" -Action HealthyQuota -CollectionDay 2 -CalibrationStudyPath "<Gün 1 Paket yolu>" -MaxMinutes 125
```

`Stop` mevcut oturumun güvenle bitmesini bekleyen bir istek bırakır. Paket `paused` olduğunda `Resume` aynı paketle sıradaki oturumdan devam eder. Teknik hata sonrası `Continuation` sağlam tekil oturumları koruyan bağlı paket açar. `Finish` tam toplama sonrası otomatik hazırlama kesilmişse kullanılabilir. [Ortak çalıştırma kılavuzu](BankBackend-API/CPU_STUDY.md).

Birinci gün devam paketi 12/12 oturumla tamamlandı. [Kalite incelemesi ve sabitlenen karşılaştırma](saglikli_cpu_kotasi_gun1_sonuclari_asama32_2026-11-04.md).
