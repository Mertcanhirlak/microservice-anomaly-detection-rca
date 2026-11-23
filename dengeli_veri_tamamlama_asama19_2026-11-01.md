# Aşama 19 — Birinci gün kapsamı tamamlandı

1 Kasım 2026. Yeni tamamlama paketi **8/8 kabul edildi**. Kullanıcının bağımsız
PowerShell çalışması kalan oturumları bitirdi, otomatik hazırlama ve eski
16 + yeni 8 birleştirmesi tamamlandı. Sonuçlar sonradan yeniden doğrulandı.
Birinci günün 24 trafik/karışım/rol koşulu artık eksiksizdir.

## Sonuç ve kullanım

| Kontrol | Sonuç |
|---|---:|
| Yeni tamamlama oturumu | 8/8 |
| Önceki sağlam + yeni kayıt | 16 + 8 = 24 |
| Eğitim / doğrulama oturumu | 12 / 12 |
| Rol başına süreç grubu | 6 / 6 |
| Ölçüm isteği | 35.775; tamamı HTTP 200 |
| Isınmayla toplam istek | 45.225; tamamı HTTP 200 |
| Gönderici kaybı | 0 |
| Normalize metrik / span | 587.060 / 581.175 |
| Servis-pencere / kullanılabilir | 3.600 / 3.531 (%98,08) |
| Fit'e uygun eğitim / kullanılabilir doğrulama | 1.706 / 1.767 |
| Gelecekten gözlem ihlali | 0 |

Yeni sekiz oturumun 1.200 penceresi tamamen kullanılabilir. Kalan 69 eksik
pencere önceki 16 kayıttandır: Risk 31, Transfer 38. Düşük trafikteki gözlem
eksikleri korunur; doldurma veya özellik politikası değişikliği yapılmadı.

Kullanılacak birleşik çıktı:
`BankBackend-API/datasets/collections/20261101T090704Z-collection-balanced-healthy-df8802e2-completed-r1`.
`quality.md` ve `quality.json` kapsam/eksik gözlem raporunu; `prepared/`
Parquet kayıtlarını, `features/` model girdilerini içerir. Veri hazırdır;
bu aşamada yeni model eğitilmedi, puanlanmadı veya eşik değiştirilmedi.

Tamamlama paketi:
`BankBackend-API/experiments/studies/20261101T154614Z-collection-balanced-healthy-completion-726544c1`.
Yeni kayıtlar İstanbul saatiyle yaklaşık 18:49–19:53'te toplandı; birleşik
hazırlama/ilk son denetim 19:58'de bitti. Sonraki bağımsız doğrulama da geçti.
Bu paketi veya sağlam eski 16 kaydı yeniden çalıştırmayın.

## Kayıt bütünlüğü

Orijinal `20261101T090704Z-collection-balanced-healthy-df8802e2` paketi
`failed` olarak korunur. Onun yanlış reddedilen eski 17. kaydı birleştirmeye
alınmadı; eksik gruplar yeni kimlikler ve yeni süreçlerle toplandı. Eski planın
süre, tohum, trafik, karışım ve rol atamaları değişmedi. 24 istek planı birbirinden
farklı; her hücre tam bir kez temsil ediliyor. Aynı süreç grubunda rol karışımı yok.

Kaynak uyumu yalnız bu bağlı tamamlama için mühürlendi. Değişiklikler kalite,
hazırlama/kabul, tamamlama planlaması ve test dosyalarıyla sınırlı; uygulama,
deney motoru/protokol ve özellik kaynakları aynı. Python ortamı ve bütün
çalışma görüntüleri eşleşti. Farklı kaynak kohortlarını genel olarak otomatik
birleştirme kuralı gevşetilmedi. `processing.json` ve `quality.json` içindeki
bağlı kaynak kaydı bu seçkinin gerekçesini içerir.

Ölçüm öncesi 185 test geçti: 102 deney, 38 veri, 45 model. Son incelemede ham
istekler, mühürler, ZIP, Parquet, özellikler ve kayıt ayrımı tekrar doğrulandı.
Önceki 150 kanıt dosyası, V1'in 13 dosyası ve V2 eğitim/değerlendirmesinin
14 dosyası aynı. V2'nin 20 modeli ve değerlendirme sonuçları korunuyor.
Ölçüm sonrası 19:58 canlı kontrolünde 12 konteyner çalışıyor, üç sağlık adresi
200 yanıtlıyor ve veritabanı temizdi. Deney kilitleri bırakılmış.

## Sıradaki iş

Gerçek kayıt tarihleri yalnız **1 Kasım 2026**. Birinci günün kapsamı tamamlandı;
ikinci bağımsız gün henüz yok. Sonraki öncelik, **2 Kasım veya daha sonraki
farklı bir gerçek günde** aynı 24 koşulu `-CollectionDay 2` ile toplamak.
Bu atama her rol × trafik × karışım hücresinin fresh/continuing koşulunu ters
çevirir. Aynı gün yalnız gün numarasını değiştirmek farklı gün tekrarı sayılmaz.
Uygulama/kod/görüntüler bu iki gün arasında korunmalı.

[Bağımsız toplama rehberi](BankBackend-API/BALANCED_DATA_COLLECTION.md) hazır
komutu içerir; yaklaşık 3–4 saat ayırın. Bu incelemede ikinci gün başlatılmadı.
İkinci gün de kabul edilince gün/süreç/kapsam/özellik uyumu incelenerek yeni
eğitim protokolü revizyonu kaydedilecek. Eğitim ve kalibrasyon yeni çıktı
klasöründe yapılacak; mevcut modellerin üzerine yazılmayacak. Nihai kör testler
model dondurulduktan sonra yeni toplanacak. RCA ve diğer deney kapsamı korunuyor.

## Kanıtlar

`validation/balanced-completion-20261101/`:

- `completion.json`: kullanıcının PowerShell çalışmasının tamamlanma kaydı.
- `verification-after-handoff.json`: sonraki bağımsız yeniden doğrulama.
- `analysis.json`, `preflight.json`, `preservation.json`, `final-runtime.json`.
- `evidence.zip`: 287 dosya, kaynaklar/planlar/mühürler ve küçük veri kanıtları.

Arşiv SHA256:
`c96973b69ff6ec8374cf14b1c7a67e979458d031737e134ba7348fc75c65434a`.

Tarihsel devir: kullanıcı ilk dört kayıttan sonra bağımsız komut istedi.
Beşinci başlamış olduğu için 5–6 grubu sonunda temiz duraklandı; kullanıcı
betiği 7–8'i ve son denetimi sürdürdü. Bekleme ekranı bu temiz devir içindi;
veri kaybı ya da oturum tekrarına yol açmadı.
