# Aşama 18 — İlk dengeli günün incelemesi

1 Kasım 2026. **24 oturumluk paket tamamlanmamış:** 1–16 kabul edilmiş,
17. oturumdaki yanlış kalite alarmıyla paket `failed` olmuş, 18–24 başlamamış.
Durma nedeni kullanıcı veya servis kesintisi değil, denetim kodundaki sınır
durumu. Sağlam kayıtlar kaybolmadı. Özetteki “tamamlanan 17” ifadesi denenen
oturumları sayıyor; teknik kabul edilen sayı 16, planlanan sayı 24.

Kampanya: `BankBackend-API/experiments/studies/20261101T090704Z-collection-balanced-healthy-df8802e2`.
Çalışma İstanbul saatiyle yaklaşık 12:07–14:20 arasında yürütülmüş.
Orijinal plan, durum, kalite dosyaları ve mühürler değiştirilmedi.

## Yanlış alarmın nedeni

Plan dışı sayılan tek iz `4e2b64decbdf53938cdcce94812f8006`, istemcinin
**899 numaralı son ısınma isteği**. Planlı başlangıcı ölçümden 27,125 ms önce;
HTTP giriş spanı 6,859 ms önce, alt `proxy.forwarder` spanı 0,735 ms sonra.
İstemci/yanıt iz kimliği ve giriş spanının ebeveyni eşleşiyor; yanıt HTTP 200.

Denetim, SERVER türündeki proxy alt spanını HTTP girişinin üzerine yazıyor;
beklenen izler listesine de yalnız ölçüm isteklerini alıyordu. Kayıtlı ısınma
isteği bu yüzden yanlışlıkla dış trafik sayılmış. Ham kayıtlarda bu alarma
konu olan iz için dışarıdan gelmiş istek kanıtı yok.

`experiments/archive.py` düzeltildi: HTTP girişi proxy alt spanından ayrılıyor,
iz sırasından bağımsız ilk HTTP girişi seçiliyor; gönderilmiş ısınma istekleri
bilinen trafik sayılıyor. Gerçek bilinmeyen HTTP isteği hâlâ hata, gönderici
drop kaydı muafiyet sağlamıyor. Beş regresyon testi eklendi. Düzeltilmiş
denetimle 17. kaydın kalite hatası kalmıyor.

**17 eğitim seçkisine alınmadı:** orijinal durum `failed` ve aynı süreç
grubunun ikinci üyesi 18 hiç toplanmamış. Başarısız kayıt başarılı diye yeniden
mühürlenmedi; tek başına eksik grubu model verisine sokmadık.

## Sağlam seçki

İlk 16 kayıt sekiz tam, rolü ayrı süreç grubudur. Mühürler ve ham dosya hashleri,
istek planları, kaynak/görüntü uyumu, bütün 12 konteynerin başlangıçları ve
veritabanı temizliği doğrulandı. Ölçüm içinde ve iki grup üyesi arasında restart
yok. Planlı ölçüm isteklerinin Gateway iz kapsamı her oturumda %100; metrik ve
istemci zamanlama kontrolleri geçti.

Tarif 3'te ilk hatada durmuş mühürlü ön eki **açık teknik inceleme** ile
hazırlama desteği eklendi. Önceki bütün sağlam kayıtlar aynı rollerinde kalır;
yarım süreç grubu, sağlam oturumları keyfî eleme, varsayılan başarısız paket
kabulü ve mühür ihlali reddedilir. İki ek test bu akışı doğruladı. Eski tariflerin
tamamlanmış deneme şartı korunur. Kampanya değiştirilmez.

Ayrı çıktı:
`BankBackend-API/datasets/collections/20261101T090704Z-collection-balanced-healthy-df8802e2-reviewed`.

| Kontrol | Sonuç |
|---|---:|
| Kabul edilen / planlanan oturum | 16 / 24 |
| Eğitim / doğrulama oturumu | 8 / 8 |
| Rol başına süreç grubu | 4 / 4 |
| Ölçüm / ısınma isteği | 20.700 / 5.220 |
| Kabul edilen toplam istek | 25.920; tamamı HTTP 200 |
| Gönderici kaybı / eksik plan isteği | 0 / 0 |
| Normalize metrik / span | 384.173 / 330.903 |
| Servis-pencere / kullanılabilir vektör | 2.400 / 2.331 (%97,125) |
| Fit'e uygun eğitim / kullanılabilir doğrulama | 1.126 / 1.167 |
| Gelecekten gözlem ihlali | 0 |

Parquet ve özellik doğrulamaları geçti; eğitim grafı yalnız sekiz eğitim
oturumundan üretildi. Yeni model eğitilmedi, puanlanmadı veya eşik değiştirilmedi.

## Eksik özellikler

69 eksik vektör var: **Risk 31, Transfer 38**. Diğer üç serviste eksik yok.
Tamamı okuma ağırlıklı koşullarda: değişken trafikli eğitimde 10, 1/sn eğitimde
26, 1/sn doğrulamada 33. 64 vektörde geçmiş 60 saniyenin altı adet 10 saniyelik
aralığının yalnız dört veya beşinde gecikme gözlemi var. Yedi vektörde güncel
aralıkta giriş spanı yok; ikisi iki durumu birden taşıyor. Sayaç bozulması,
karışmış süreç kimliği veya metrik kesintisi bu eksiklerin nedeni değil.
Eksikler doldurulmadı; özellik politikası değiştirilmedi.

Her rol/serviste sağlıklı hata oranı sıfır ve sabit; bu beklenen durum. Diğer
aday özelliklerde değişim var ve aynı istek planı tekrarı yok. Sabit hata
özelliğinin IF/kalibrasyon etkisi yeni model protokolünde ele alınmalı.
Pencere sayısı bağımsız deney tekrarı veya model başarısı sayılmaz.

## Eksik kapsam ve sonraki iş

Eksik kapsam dört iki üyeli süreç grubudur. İlk 16 sağlam kaydı tekrar toplamak
yerine **sekiz oturumluk ayrı bir tamamlama planı** önceliklidir. Orijinal
`failed` paket `Run` ile sürdürülmez. Tablodaki numaralar eski plan yerleridir;
yeni pakette yeni süreçler ve kayıt kimlikleri gerekir.

| Eski üyeler | Rol | Birinci koşul | İkinci koşul |
|---|---|---|---|
| 17–18 | Eğitim | 10/sn, dengeli | 10/sn, okuma ağırlıklı |
| 19–20 | Doğrulama | Değişken, yazma ağırlıklı | Değişken, okuma ağırlıklı |
| 21–22 | Doğrulama | 4/sn, yazma ağırlıklı | 1/sn, dengeli |
| 23–24 | Eğitim | 10/sn, yazma ağırlıklı | Değişken, dengeli |

Tek gerçek gün, 1 Kasım, mevcut; bağımsız ikinci gün toplanmadı. Tamamlamadan
ve kaynak uyumu kontrolünden sonra ikinci günün ters atamalı kapsamı planlanacak.
Yeni denetim/hazırlama kodu kaynak mührünü değiştirdiğinden farklı kohortlar
otomatik birleştirilmez. Kaynak farkı yalnız kalite denetimi, hazırlama kabulü
ve iki test dosyasında; .NET uygulamaları, görüntüler ve ML özellik politikası
bu incelemede değiştirilmedi. Uyumluluk yeni birleştirme/eğitim revizyonunda
açıkça kaydedilmeli. Bu incelemede yeni trafik veya eğitim başlatılmadı.

## Kanıt ve ortam

177 test başarılı: 94 deney, 38 veri, 45 model. V1'in 13 dosyası, V2'nin
20 modeli ve önceki geliştirme değerlendirmesi aynı. Kampanya/oturumlara ait
150 metadata, kalite ve mühür dosyasının önce/sonra hashleri aynı. Yeni seçki
ayrıca mühürlendi, deney kilitleri yok.

Son canlı kontrolde Docker Desktop/motor kapalı ve yerel sağlık adresi
erişilemiyor. İnceleme sırasında servis açılmadı veya yeniden başlatılmadı.
Arşivdeki 17 oturumun süreç sürekliliği ayrıca doğrulandığından güncel kapalı
durum, ölçüm sırasında kesinti olduğu anlamına gelmiyor.

Kanıtlar: [completion.json](validation/balanced-review-20261101/completion.json),
`analysis.json`, `boundary-false-positive.json`, `feature-missing-audit.json`,
`preservation.json`, `final-runtime-state.json` ve `evidence.zip`.
205 dosyalı arşiv SHA256:
`3872967331394d34c61439aeb1820dd151feaddf4d41d21f9f4c9f8628f71302`.
