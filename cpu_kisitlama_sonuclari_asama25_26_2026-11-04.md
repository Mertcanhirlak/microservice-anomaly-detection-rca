# CPU kısıtlama deneyi ve çevrimdışı adaylar

4 Kasım 2026 · Aşama 25 ve 26

## Veri kabulü

`20261103T135030Z-cpu-continuation-44292b0c` paketinin 32 oturumu ve 16 çifti doğrulandı. İlk paketten 10 kayıt devralındı. Saat uyuşmazlığı yaşayan eski 11. kayıt karantinada, bağlı paketin yeni 11. kaydı kabul edildi. Son sekiz oturum temiz duraklamanın ardından tamamlandı. Ham kayıt, hazırlanan Parquet, değerlendirme ve dondurulmuş r2 modelinin mühürleri eşleşti. Her iki deney kilidi bırakılmıştı.

Planlanan 60.480 ölçüm isteğinin ve ısınma dahil 86.592 isteğin tümü HTTP 200 döndü. On altı müdahalenin tamamında çekirdek sayaçları kısıtlanmayı ve teknik denetim sınırın geri alındığını doğruladı. 672 sistem penceresinde beş servisin tümü puanlandı. Model değerlendirmesi için 128 tam müdahale ve 432 negatif pencere kullanıldı. Geçiş ve toparlanmadaki 112 pencere ayrı tutuldu. Kayıtlar geliştirme rolünde saklanır.

Otomatik kalite raporunun sonundaki CPU kapsamı uyarısı genel kampanya şablonundan geliyor. Bu paketin CPU kapsamı, 16 müdahale makbuzu ve arıza etiketleriyle doğrulandı. [Sayısal kanıt](validation/cpu-study-review-20261104/review.json).

## Sabit r2 sonucu

| Hedef ve doz | Yakalanan olay | Alarmlı arıza penceresi | Yanlış alarm | Eşlenmiş istemci p95 farkı, medyan |
| --- | ---: | ---: | ---: | ---: |
| Account orta | 0/4 | 0/32 | 1/108 | +8,9 ms |
| Account güçlü | 0/4 | 0/32 | 0/108 | +25,1 ms |
| Transfer orta | 4/4 | 26/32 | 25/108 | +804,9 ms |
| Transfer güçlü | 4/4 | 32/32 | 31/108 | +1.865,2 ms |
| **Toplam** | **8/16** | **58/128** | **57/432 (%13,2)** | |

Transfer'deki ilk alarmlar gözlenen müdahale başlangıcından 18,9–19,4 saniye sonra oluştu. Bu süre olay zamanında ölçüldü. Yakalanan sekiz olayın dördünde müdahale öncesi alarm vardı. Negatif pencerelerde 57 yanlış alarmın 49'unda Transfer'in en büyük puan katkısı güncel veya geçmiş CPU tüketimiydi.

Account'ta orta dozda periyotların %3,2–8,7'si, güçlü dozda %14,3–20,2'si kısıtlandı. Transfer'de bu oranlar %58,6–91,1 ve %85,7–98,0 oldu. Account'un istemci gecikmesindeki farkı da daha küçük ve çiftler arasında değişkendi. Gözlem, Account'taki kota müdahalesinin etkisiyle r2'nin kullandığı süreç CPU tüketimi ve medyan gecikme sinyalleri arasında bir boşluk olduğunu gösteriyor. İki servisin trafik profilleri farklı olduğundan her etki kendi kontrolüyle karşılaştırıldı.

## Aşama 26 · İki çevrimdışı karşılaştırma

**p95 gecikme.** Her servis için eşik, r2'nin daha önce ayrılmış 24 sağlıklı doğrulama oturumunda gözlenen en yüksek 10 saniyelik sunucu izi p95 değeridir. Hesapta CPU paketinden eşik, hedef veya müdahale bilgisi kullanılmadı. Ölçüm, mevcut özellik üreticisinin asgari örnek ve gözlem zamanı kurallarını kullanır.

| CPU tespit yöntemi | Yakalanan olay | Alarmlı arıza penceresi | Yanlış alarm |
| --- | ---: | ---: | ---: |
| Sabit r2 | 8/16 | 58/128 | 57/432 |
| Yalnız p95 | 10/16 | 57/128 | 11/432 (%2,5) |
| r2 veya p95 | 10/16 | 62/128 | 61/432 |

Yalnız p95, sekiz Transfer ve iki Account olayında alarm verdi. Önceki üç arıza çiftinde Account gecikme olayını yakaladı. İki Transfer HTTP 503 olayında alarm vermedi ve altı müdahale penceresinin beşinde karar için gerekli p95 gözlemi eksikti. p95, gecikme için değerlendirilecek ayrı bir sinyal olarak kalır. Sonraki adayda hata oranının p95'ten bağımsız kararı ayrıca sınanacak.

**Çağrı grafiğiyle sıralama.** Yalnız sağlıklı eğitim grafiği kullanıldı. İlk sistem alarmında, kendisinden aşağıda alarm veren başka servis bulunmayan alarm servisleri öne alındı. Ardından aynı r2 puan/eşik oranı kullanıldı. CPU paketindeki sekiz sıralanabilir olayda birinci sıra 3/8 olarak kaldı, ilk iki sıra 8/8'den 5/8'e düştü. Önceki takip paketinin üç olayında iki yöntem de kaynağı ilk sırada verdi. CPU deneyi bu öncelik kuralının r2 sıralamasına eklenmesini desteklemiyor.

## Sonraki çalışma

1. Mevcut kayıtlarla gecikme ve hata oranını ayrı değerlendiren adayı, sabit r2 ile aynı olay ve pencere ölçütlerinde karşılaştır. Transfer CPU yanlış alarmları, Account CPU kaçırmaları ve önceki HTTP 503 olayları ayrı raporlansın.
2. Account için küçük bir pilotta bütün servislerden zaman damgalı CPU kısıtlanma oranı topla. Mevcut makbuzlar teknik doğrulama sağlıyor. Yeni adayın girdisi olarak kullanılacak ölçümün sağlıklı kontrollerde ve bütün servislerde aynı şekilde gözlenmesi gerekir. Kota hedefi, enjeksiyon zamanları ve makbuzlar değerlendirme tarafında kalır.
3. Geliştirme sonuçları üzerinden karar verildikten sonra yöntem ve eşikleri sabitle. Nihai başarıyı yeni, bağımsız kontrol ve arıza oturumlarıyla ölç.

[Yeniden üretim betiği](validation/cpu-study-review-20261104/review.py) · [Ayrıntılı sayısal sonuçlar ve girdi özetleri](validation/cpu-study-review-20261104/review.json).
