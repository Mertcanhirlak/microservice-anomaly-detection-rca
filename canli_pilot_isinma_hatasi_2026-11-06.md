# Canlı pilot · İlk kontrolün ısınma hatası

6 Kasım 2026

`20261106T164945Z-live-validation-085711dd` paketi ilk Account kontrolünün sonundaki teknik kabulde durdu. Dört oturumun yalnız ilki çalıştı; başarılı kabul edilen oturum yok. `state.json` içindeki tek kayıt `audit.passed=false` taşıyor; liste uzunluğu kabul sayısı değildir.

## Doğrulanan neden

2.406 planlı isteğin 54'ü HTTP 504, biri gönderim gecikmesi nedeniyle `generator_drop`. Hepsi ısınmada, hepsi transfer. 504 dönen istekler gözlem başlangıcından yaklaşık 20,6–33,9 saniye sonra gönderilmiş. Atlanan isteğin gönderim gecikmesi 269,5 ms; sınır 250 ms idi.

Dağıtık izlerde Transfer → Account çağrılarında `TaskCanceledException` görülüyor. Account HTTP istemcisinin sabit 5 saniyelik süresi aşılınca Transfer 504 üretiyor. Bu yüzden durma internet kesintisi veya ML API bağlantı kaybı olarak açıklanmıyor. Account başlangıçta normal 0,60 çekirdek kotası altında yoğun kısıtlanmış: 20–40. saniyelerde örneklenen CPU dönemlerinin yaklaşık %97–99'u kısıtlanmış. Bu, soğuk başlangıç yüküyle uyumlu. JIT, ilk sorgu hazırlığı ve kuyruk/kilit beklemesinin ayrı katkıları mevcut kanıttan kesinleştirilemez.

Ölçümdeki 1.680 isteğin tamamı HTTP 200; istemci p95'i 127,8 ms. Canlı 21 pencere, 105/105 ML servis kararı ve hem geliş günlüğünden hem bağımsız Collector arşivinden 21/21 eşdeğerlik var. Teslim gecikmesi 15,24–15,84 saniye. Bunlar mühendislik hattının çalıştığını gösterir; reddedilen kontrolü sonradan kabul edilmiş performans verisine dönüştürmez. R2 kontrol pencerelerinin altısında alarm verdi; bu sonuç da saklıdır, başarısızlığın nedeni değildir.

## Sistem ve veri durumu

- Kayıtlar ve mühürler mevcut; başarısız kayıt değiştirilmedi veya başarılı sayılmadı.
- Deney hesapları temizlendi; bakiye mutabakatı geçti. İstemci başarılı yanıt alamasa da tamamlanan iki transfer mutabakatla tespit edildi; kör HTTP tekrarı yapılmadı.
- İncelemede veritabanı beklenen başlangıca dönmüş, Account/Transfer CPU kotaları sınırsız, deney kilitleri ve canlı izin dosyası yoktu. API ve banka servisleri ayaktaydı.
- Beş uygulama konteynerinde `OOMKilled=false`, otomatik yeniden başlama sayısı 0. Bu bulgular genel bilgisayar yetersizliği kanıtı değildir. Hata anındaki bütün Windows kaynak kullanımı ayrıca ölçülmedi.
- Uygulama günlüklerini zaman aralığıyla okuyan ek sorgu 60 saniyede zaman aşımına uğradı. Tanı, mühürlü istekler, dağıtık izler ve ham CPU sayaçlarına dayanıyor; görülmeyen günlüklerden hata nedeni uydurulmadı.

## Sıradaki işlem

Aynı başarısız `Run` komutu yeniden çalıştırılmamalı. Kalite denetimini gevşetmek veya 504 süresini uzatarak kontrolü geçirmek uygun değil.

Yeni bir protokolde, normal kotayla ölçümlü ısınmaya geçmeden önce sabit ve kayıtlı bir tam çağrı yolu hazırlığı yapılmalı: oturuma ait hesaplarla Transfer → Customer/Risk → Account işlem yolunun hazırlanması, bekleyen işlemlerin bitmesi ve telemetrinin boşalması. İki koşulda da aynı hazırlık uygulanmalı. Daha sonra aynı normal kota/ısınmayla kısa bir teknik kontrol çalıştırılmalı; başlangıç hatası tekrarlarsa tam paket yerine o kaydın nedeni incelenmeli. Hazırlık başarılıysa yeni paket/tohumlarla dört oturum yeniden kaydedilebilir.

Bu incelemede yeni trafik, arıza veya eğitim başlatılmadı; çalışma kodu ve eşikler değiştirilmedi. [Makinece okunur tanı ve girdi özetleri](validation/ml-live-pilot-failure-20261106/diagnosis.json).
