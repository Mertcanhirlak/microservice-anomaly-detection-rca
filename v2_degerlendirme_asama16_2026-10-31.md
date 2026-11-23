# Aşama 16: Dört yöntemin geliştirme karşılaştırması

31 Ekim 2026. `20261031-v2-development-r1` aday paketi değiştirilmeden,
kayıtlı dört kontrol/arıza çiftinde karşılaştırıldı. **Geliştirmede ilerlemek
için `directional_robust` seçildi. Mevcut istatistiksel referansla aynı sistem
kararlarını verdi; üstünlük veya nihai ML başarısı gösterilmiş değildir.**

Birleşik IF + kontroller arıza aralığı alarmını artırdı fakat fazla yanlış
alarm verdiği için kayıtlı hedefi geçemedi. Bu sonuçları görmek için hiçbir
model yeniden eğitilmedi, eşik değiştirilmedi veya pencere gizlenmedi.

## 1. Çalıştırılan seçki ve teknik kabul

- Kontrol/arıza çiftleri: 3–4, 9–10, 11–12, 13–14. Eğitim/doğrulama oturumları
  değerlendirmeye karıştırılmadı; kesintili 16 dışarıda kaldı.
- Sekiz oturum, beş servis ve oturum başına 30 pencere: **1.200 servis-penceresi**.
  Dört yöntemle **4.800 tahmin** yazıldı; bunların 4.677'si karar, 123'ü `null`.
- Her yöntem için 240 sistem-penceresi: **17 enjeksiyon örtüşmesi, 142 sağlıklı
  referans, 81 toparlanma**. Sağlıklı referans 120 kontrol + 22 enjeksiyon
  öncesi pencereden oluşur. Toparlanma ikili sonuçlara katılmadı.
- Bütün tahminler `predictions.json` ve `predictions-seal.json` ile kaydedildikten
  sonra değerlendirme etiketleri okundu. Kaynak/runtime/model hash'leri
  deserialize etmeden doğrulandı; yalnız güvenilir yerel joblib yüklendi.
- Önceki 20 modelin bütün dosya hash'leri ve metadata'sı aynı. V1'in 13
  model/değerlendirme dosyası da aynı. Ortam kilidi çıkışta bırakıldı.
- Dokuz yeni değerlendirme testi dahil **45 model/değerlendirme testi geçti**.
  Testler; etiket değiştirilince tahminlerin değişmemesi, inference sırasında
  fit/kalibrasyon yasağı, eksik kararların paydada kalması, ön alarm, hedef
  sınırları ve bozuk paketin yüklenmeden reddini kapsar.

Çıktı: `BankBackend-API/models/runs/20261031-v2-development-evaluation-r1/`.
Yeni CLI `scripts/evaluate_anomaly_v2.py`; uygulama `ml_models/v2_evaluation.py`.
Eğitim paketi tarihsel olarak `development_scored=false` kaydını korur;
sonraki değerlendirmenin varlığı ayrı çıktıdan anlaşılır. Donmuş manifest
durumunu güncellemek için eğitim paketi düzenlenmedi.

## 2. Sistem sonuçları

Yanlış alarm oranı **karar verilebilen sağlıklı pencereler** üzerindendir.
Arıza alarmının paydasında karar verilemeyen pozitifler de kalır.

| Yöntem | Arıza aralığında alarm | Pozitifte negatif / kararsız | Yanlış alarm | Sağlıklıda kararsız | Negatif karar kapsamı | Pozitif karar kapsamı |
|---|---:|---:|---:|---:|---:|---:|
| İstatistiksel referans | 17/17 | 0 / 0 | 6/136 = %4,41 | 6/142 | %95,77 | %100 |
| IF referans | 11/17 | 4 / 2 | 7/133 = %5,26 | 9/142 | %93,66 | %88,24 |
| Yönlü istatistiksel aday | 17/17 | 0 / 0 | 6/136 = %4,41 | 6/142 | %95,77 | %100 |
| IF + güncel kontroller | 17/17 | 0 / 0 | 21/136 = %15,44 | 6/142 | %95,77 | %100 |

Tüm sağlıklı pencereler üzerinden yanlış alarm sayısı/oranı da saklanır:
istatistiksel yöntemler 6/142 (%4,23), IF 7/142 (%4,93), birleşik 21/142
(%14,79). Bunlar karar kapsamını ayrıca göstermeden daha düşük yanlış alarm
oranı diye sunulmayacak. Seçim kuralındaki oran ilk tablodaki kararlı paydadır.

İstatistiksel yöntemlerde 1.168/1.200 servis kararı; IF'de de 1.168;
birleşikte 1.173 karar var. Birleşik yöntemin güncel başlıkları 1.198'er
pencerede kullanılabilirken IF omurgası 1.168'inde kullanılabilir. Kısmi
başlıklar susunca eksik servis otomatik sağlıklıya çevrilmedi.

## 3. Dört arızanın ayrı sonucu

| Arıza oturumu | Aralık penceresi | İstatistiksel / yönlü | IF | Birleşik |
|---|---:|---:|---:|---:|
| 3: Transfer +700 ms | 5 | 5 alarm | 2 alarm, 3 negatif | 5 alarm |
| 10: Transfer 503 | 3 | 3 alarm | 1 negatif, 2 kararsız | 3 alarm |
| 11: Account +250 ms | 3 | 3 alarm | 3 alarm | 3 alarm |
| 14: Account +700 ms | 6 | 6 alarm | 6 alarm | 6 alarm |

**Arıza sırasında alarm olması, arızanın başlangıcını doğru ayırmakla aynı
değildir.** Account +700 ms oturumunda istatistiksel/yönlü yöntemler 4/4
enjeksiyon öncesi pencerede zaten alarm veriyordu. Bu olay temiz tespit
sayılmadı. Yönlü aday ve referans için dört olayın üçü ön alarm olmadan
yakalandı; IF ve birleşik için yalnız biri. IF ayrıca Account +250 ms
öncesinde, birleşik ise Transfer 503 öncesinde de alarm verdi.

Yönlü adayın arıza aralıklarındaki ilk alarmı dört olayda da başlangıçtan
10 saniye sonraki ilk pencere bitişinde. IF, Transfer +700 ms'de ilk 10
saniyelik fırsatı kullanamadı, 20 saniyede alarm verdi; 503'te alarm yok.
Bunlar olay zamanı/pencere bitişidir; gerçek çevrimiçi teslim gecikmesi
değildir. Önceden zaten alarm veren olaylar için temiz 10 saniyelik tespit
başarısı iddiası kurulmaz.

## 4. Ne öğrendik?

### Yönlü adayın bu seçkide ek faydası görülmedi

Referans ve yönlü adayın **240 sistem kararının tamamı aynı**. İlk fikir,
gecikme düşüşlerinden gelen alarmları azaltmaktı; mevcut geliştirme seçkisinde
bu değişikliğin faydası gözlenmedi. Mevcut yanlış alarmlarda artmış güncel
gecikme, artmış geçmiş gecikme ve bellek sapmaları rol alıyor. Azalmayı
dışlamak bunları gidermiyor.

Altı yanlış sistem alarmı yedi servis alarmı içeriyor: Account dört,
Customer bir, Gateway iki. Eşiği aşan özellik katkıları güncel gecikme iki,
geçmiş gecikme dört ve bellek üç kez görüldü. Bir servis/pencerede birden
fazla özellik eşiği aşabildiği için bu sayılar toplanıp yeni bir alarm
paydası yapılmaz. Bunlar istatistiksel puan katkılarıdır; nedensel açıklama
veya IF özellik atfı değildir.

### Birleşik yaklaşımın duyarlılık/yanlış alarm dengesi yetersiz

IF'ye kontroller eklemek altı pozitif sistem penceresini alarm durumuna
geçirdi: önceden dört negatif ve iki kararsızdı. Böylece 11/17 → 17/17 oldu.
Fakat sağlıklı aralıklarda da dokuz kontrol penceresi ve beş enjeksiyon öncesi
pencere ek alarm oldu; üçü önceden kararsızdı. Yanlış alarm 7 → 21'e çıktı.

Negatif servis alarmlarında IF başlığı yedi, güncel gecikme kontrolü 25 kez
tetiklendi; hata kontrolü sağlıklı kısımlarda tetiklenmedi. Başlıkların aynı
pencerede birlikte tetiklenebilmesi nedeniyle bunlar sistem alarm sayısına
eşit değildir. Bu bulgu, birleşik yöntemin bu sürümde özellikle gecikme
kontrolünde fazla hassas kaldığını gösterir. Sorunu gördükten sonra eşiği
yükseltip aynı raporu başarıya çevirmedik.

## 5. Kayıtlı seçim kuralının sonucu

Önceden kayıtlı aday hedefleri: karar verilen sağlıklıda en çok %5 yanlış
alarm; negatif ve pozitiflerde en az %90 karar kapsamı.

- `directional_robust`: üç koşulu da geçti ve tek uygun aday olarak seçildi.
- `hybrid_if_guards`: %15,44 yanlış alarmla elendi.
- İstatistiksel referans da sayısal hedefleri sağlıyor; protokol gereği aday
  havuzunda olmadığı için seçilmiş yeni aday diye adlandırılmadı.
- IF referansın %5,26 yanlış alarmı ve %88,24 pozitif kapsamı hedefin dışında.

Bu seçim **yönlü adayın referansı geçtiğini, saf ML'nin başarılı olduğunu
veya üretime hazır olduğumuzu göstermez**. Yönlü aday istatistiksel yöntemdir.
17 ilişkili pencere yalnız dört müdahale olayıdır; güvenilir %100 doğruluk
veya genelleme sonucu çıkarılmaz. Tek host/gün ve az tekrar sınırlamaları var.
Kök-neden Top-1/Top-3/MRR henüz ölçülmedi.

## 6. Sıradaki karar

Bu model ve sonuç paketleri korunacak; bu seçkide tekrar eşik ayarlama
yapılmayacak. İlk sonraki iş, eksik **1/sn okuma ağırlıklı sağlıklı eğitim**
ve farklı günlerden bağımsız sağlıklı tekrarları tamamlamak. Yeni kaynak ve
görüntü kohortlarının uyumu incelenmeden eski/yeni veriler birleştirilmeyecek.

Ardından yeni isimli V2 geliştirme revizyonunda ML ve kalibrasyon dengesi
yeniden ele alınabilir. Mevcut yönlü istatistiksel yöntem karşılaştırma
referansı olarak değerli; ML araştırmasının tamamlandığı sayılmayacak.
Yeni eğitim verisi eklenecekse yeni paketle fit ve kalibrasyon yapılır.
Nihai model dondurulduktan sonra yeni kör testler toplanır. Kaynak sıralaması,
kaynak/bağımlılık arızaları ve telemetri maskeleme kapsamı korunur.

## 7. Dosyalar ve kanıt

Değerlendirme klasörü tahminler, tahmin mührü, tüm oturum/servis sonuçları,
seçim kararı, kaynak ZIP'i, manifest ve değerlendirme mührünü içerir.
Tekrar puanlama yapmadan doğrulamak için uygulama klasöründe:

```powershell
rtk proxy ../tmp/ml_venv/Scripts/python.exe -X utf8 scripts/evaluate_anomaly_v2.py verify --output models/runs/20261031-v2-development-evaluation-r1
```

- [Ayrıntılı geliştirme tanısı](validation/v2-development-evaluation-20261031/analysis.json)
- [Son bütünlük doğrulaması](validation/v2-development-evaluation-20261031/completion.json)
- [Tahmin ve sonuçları içeren kanıt paketi](validation/v2-development-evaluation-20261031/evidence.zip)

Paket yeni kör test değildir. Bu adımda Git commit/push veya yeni uzun veri
toplama başlatılmadı. Önceki eğitim/kanıt arşivleri değiştirilmedi.
