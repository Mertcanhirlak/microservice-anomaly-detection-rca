# Aşama 8 — Ayrı sağlıklı kör test

29 Ekim 2026. **Aşama tamamlandı:** altı sağlıklı kör test toplandı ve donmuş modellerle değerlendirildi. Isolation Forest 108 sistem penceresinde **0**, temel yöntem **16** yanlış alarm üretti. Karar kapsamı tam; model/ölçek/eşik dosyaları değişmedi. Bu sonuç yalnız sağlıklı test koşulları içindir; arıza yakalama ve kaynak sıralaması henüz bu modellerde test edilmedi.

- Model: `BankBackend-API/models/runs/20261029-bank-repeats-v1`; 10 donmuş model/eşik korunacak.
- Eğitim özellikleri: `datasets/features/20261029-repeats-v1`; değiştirilmez.
- Referans çalışma: `experiments/studies/20261029T065158Z-healthy-repeats`; ayrılan test tasarımı aynen kullanılır.
- Yeni ön kayıt: `experiments/studies/20261029T085741Z-healthy-holdout`.
- Altı sağlıklı test, üç yeni süreç grubu; 1→4, 4→10, 10→1 istek/sn. 90 saniye ısınma/180 saniye ölçüm. 5.400 ölçüm, 8.100 toplam planlı istek; trafik 27 dakika.
- [Uygulama rehberi](BankBackend-API/HEALTHY_HOLDOUT.md).

Değerlendirmeye ayrı `--test-features` girişi eklendi. Şema/politika/özellik kodu, kaynak hash'i, farklı oturum/gerçek süreç grubu, aynı uygulama görüntüleri ve dondurma sonrası zaman kontrolleri yapılır. Model puanlama kodu donmuş kopyayla eşlenir. Etiketler tahminden sonra okunur; boş değerlendirme reddedilir. Eğitim/ölçek/eşik öğrenimi bu aşamada yapılmaz. Değerlendirme kaynakları ayrı ZIP ile kaydedilir; model paketi değiştirilmez.

Hedef, sağlıklı sistemde servis ve sistem yanlış alarmlarını, karar kapsamını ve alarm üreten oturum/yaşam döngüsü gruplarını ölçmektir. Yanlış alarm oranına bakılarak test üstünde eşik ayarlanmayacak; teknik bütünlük başarısı model başarısı olarak sunulmayacak. Arıza testleri ayrı sonraki aşamadır.

Toplama öncesi 21 model/değerlendirme, 18 deney/tasarım ve 37 veri testi geçti (toplam 76). Değerlendirmenin tekrar fit/calibrate çağırmadığı, ayrı testten yalnız X okuduğu, model paketini değiştirmediği; özellik kodu/politikası, eski süreç, önceki zaman ve kaynak hash'i uyuşmazlıklarının reddi test edildi. Deney tasarım testleri ML paketleri olmayan standart Python'da da geçti. Hedef yeni çıktılar `datasets/prepared/20261029-holdout-v1`, `datasets/features/20261029-holdout-v1`, `models/runs/20261029-healthy-holdout-v1` ve `validation/healthy-holdout/acceptance-20261029-v1.json`.

## Gerçek toplama

Çalışma **29 Ekim 12:01–12:33 Türkiye saati** arasında tamamlandı; trafik 27 dakika, hazırlık/yeniden başlatma/aktarımla yaklaşık 32 dakika. 6/6 oturumun bütünlük ve kalite kontrolleri geçti: **5.400 ölçüm isteği HTTP 200**, sıfır gönderici kaybı. Isınmayla toplam 8.100 planlı istek. Mutabakat, telemetri kapsamı, kaynak/görüntü ve temizleme kontrolü başarılı.

| Oturum | İstek/sn | Koşul | Ölçüm isteği | HTTP p95 | Temel yöntem yanlış alarmı | IF yanlış alarmı |
|---|---:|---|---:|---:|---:|---:|
| 1 | 1 | Yeni süreçler | 180 | 78 ms | 12/18 | 0/18 |
| 2 | 4 | Aynı süreçler | 720 | 78 ms | 0/18 | 0/18 |
| 3 | 4 | Yeni süreçler | 720 | 78 ms | 0/18 | 0/18 |
| 4 | 10 | Aynı süreçler | 1.800 | 79 ms | 0/18 | 0/18 |
| 5 | 10 | Yeni süreçler | 1.800 | 93 ms | 0/18 | 0/18 |
| 6 | 1 | Aynı süreçler | 180 | 78 ms | 4/18 | 0/18 |

HTTP p95 istemci süresidir; model puanı veya servis p50'si değildir. Her oturumun 18 tamamlanmış 10 saniyelik sistem penceresi var. Sistem alarmı, beş servisten herhangi birinde alarm olmasıdır.

## Sonuç ve kapsam

| Ölçüt | Temel yöntem | Isolation Forest |
|---|---:|---:|
| Yanlış alarm veren sistem penceresi | **16/108 (%14,81)** | **0/108 (gözlenen %0)** |
| Alarm olmayan sistem penceresi | 92/108 | 108/108 |
| Herhangi bir alarm görülen oturum | 2/6 | 0/6 |
| Herhangi bir alarm görülen yaşam döngüsü grubu | 2/3 | 0/3 |
| Karar verilmeyen sistem penceresi | 0 | 0 |

Beş servisin her birinde 108 test penceresi var. Temel yöntemin 16 yanlış alarmı **yalnız Risk servisinde**; Hesap, Müşteri, Gateway ve Transfer'de sıfır. IF'de beş servisin tamamında sıfır. Toplam 540 ayrı servis-pencere vektörü iki yöntemle puanlanarak 1.080 tahmin satırı üretildi; hepsi skorlandı, null/karar dışı satır yok. Bu, örnek sayısını iki katına çıkarmaz.

Bu altı oturum **üç gerçek uygulama yaşam döngüsü grubudur**. Üç yeni başlangıç ve üç aynı süreç devamı doğrulandı. Oturumlar/zaman aralıkları ve gerçek süreç başlama kimlikleri eğitim/doğrulamadan ayrı; bütün test yakalaması model dondurulduktan sonra; uygulama görüntüleri ile özellik politikası/kodu aynı. 12 Windows/Docker anlık bağlam kaydı mevcut; CPU yükü bu noktalarda %6–30. Bunlar sürekli yük ölçümü değildir. Tek bilgisayar/gün, ortak DB/Redis ve grup içi ilişkiler sürer.

**IF için gözlenen sıfır yanlış alarm, gelecekte sıfır yanlış alarm garantisi veya %100 genel doğruluk değildir.** Bu seçkide pozitif arıza örneği yoktur; duyarlılık, kaçırılan arıza ve kök neden doğruluğu bu sonuçtan hesaplanamaz. Önceki 8 pencerelik tek sağlıklı pilotla koşullar/süre/veri kapsamı aynı değildir; sonuçlar kontrollü bir önce/sonra üstünlük deneyi veya nihai bilimsel yeterlilik olarak sunulmaz. Komşu pencerelerden bağımsız örnek güven aralığı üretilmedi.

## Temel yöntemin alarm incelemesi

16 alarmın tümünde en büyük mutlak ölçekli sapma `history_trace_latency_p50_seconds`: Risk servisinin önceki altı pencereye ait gecikme özetlerinin ortalaması. Eğitim merkezi **11,0821 ms**, eğitim ölçeği **2,0640 ms**, doğrulamadan donmuş puan eşiği **2,9855**. Alarm pencerelerindeki gözlem **3,9503–4,9133 ms**; hepsi eğitim merkezinin altında.

Temel yöntem iki yöndeki sapmanın mutlak değerini aldığı için bu sağlıklı hızlanmayı da anormal buluyor. Bu, kaydedilen puanın doğrudan açıklamasıdır; hızlanmanın donanım/GC/bağımlılık gibi teknik sebebi ölçülmüş değildir. Bu bulguya göre eşiği yükseltmek, yön kuralı eklemek veya modeli testte yeniden eğitmek yapılmadı. Böyle bir yöntem değişikliği gerekirse yeni sürüm ve eğitim/doğrulama politikasıyla geliştirilip yeni, dokunulmamış testte değerlendirilmelidir.

## Çıktılar ve doğrulama

- **Ortak test verisi:** `BankBackend-API/datasets/prepared/20261029-holdout-v1`; yalnız altı Bank/test oturumu, **101.479 metrik noktası, 108.144 span**.
- **Test özellikleri:** `datasets/features/20261029-holdout-v1`; **5.940 uzun özellik satırı, 540 servis-pencere/matris satırı**; eğitim uygunluğu sıfır. Testten eğitim grafı kurulmadı; graf kaynağı sıfır oturum.
- **Değerlendirme:** `models/runs/20261029-healthy-holdout-v1`; [evaluation.json](BankBackend-API/models/runs/20261029-healthy-holdout-v1/evaluation.json), tahminler, değerlendirme kodu ZIP'i ve hash'li manifest. Model paketi `models/runs/20261029-bank-repeats-v1` olarak aynı kaldı.
- **Kabul kanıtı:** [acceptance-20261029-v1.json](validation/healthy-holdout/acceptance-20261029-v1.json) geçti. Değerlendirme kabulü teknik bütünlük/kapsam/model değişmezliğini gösterir; temel yöntemin %14,81 yanlış alarmının kabul edilebilir olduğuna dair karar değildir. İşleme kodu ayrıca `.sources.zip` ve hash ile saklandı.
- **Kod kontrolleri:** toplama öncesi 76 Python testi geçti; boş testin reddi, kaynak/politika/zaman/grup ayrımı, yeniden fit/kalibrasyonun çağrılmaması ve eski değerlendirme davranışı sınandı. Yeni ve eski model paketlerinin hash'leri korunur. `git diff --check` geçti; uygulama C# kodu ve görüntüler değişmedi, .NET/HTTP kabul paketi tekrar çalıştırılmadı. Commit/push yapılmadı.

Son DB durumu: 3 hesap/1 seed hareketi/0 makbuz/0 outbox; 3 aktif müşteri; 0 risk alarmı ve işlenmiş olay. Deney kilidi yok.

## Sonraki aşama

**Aynı donmuş iki yöntemi gerçek arıza örnekleriyle sınamak:** farklı trafiklerde Hesap gecikmesi ve Transfer hata yanıtı için yeni, önceden kaydedilmiş test oturumları; sağlıklı ön bölüm, enjeksiyon ve toparlanma kayıtları. Eşik/model değiştirilmeden tespit edilen, kaçırılan ve karar verilmeyen pozitif pencereler, ilk alarm ve ilk skorlama fırsatı ayrı ölçülecek. Sağlıklı bölümdeki yanlış alarmlar da raporlanacak. Mevcut altı sağlıklı test yeniden toplanmayacak; bunlar artık açılmış test kanıtıdır ve sonraki yöntem seçimi için kör test sayılmaz.

Ardından kaynak baskısı/gerçek bağımlılık arızaları, kaynak servis sıralaması ve eksik telemetri deneyleri tamamlanacak. Sağlıklı testte sessiz kalmak tek başına arızayı yakalayan veya doğru kaynağı bulan bir yöntem göstermez.
