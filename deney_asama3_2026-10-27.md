# Aşama 3 — Kalıcı telemetri ve tekrarlanabilir deney temeli

27 Ekim 2026. **Bu aşama tamamlandı:** Bank ortamında trafik üretme, süreli gecikme/hata uygulama, ham ölçümleri saklama ve oturum kalitesini doğrulama çalışıyor. Kısa pilotlar veri hattını sınar; ML eğitimi veya araştırmanın tam deney seti tamamlanmış değildir.

## Kurulanlar

- Collector, beş servisin iz/metriklerini canlı Jaeger/Prometheus yanında host dosyalarına yazıyor. Servis/sinyal başına 32 MB ve 4 yedekle dönen spool var; tamamlanan oturum kendi kayıtlarını ayrı klasöre kopyalıyor.
- Sabit tohumla eylem, yön, tutar ve gönderim zamanı önceden belirleniyor. Gönderici cevap bekleyerek yükü azaltmıyor; gecikme/eşzamanlılık sınırı aşılırsa kayıp açıkça kaydediliyor.
- Beş servis için seçili iş uçlarına süreli gecikme veya 503 uygulanabiliyor. En çok 180 saniye arıza, 15 saniye kalp atışı geçerliliği var. Gerçek uygulanma zamanları ve isabet sayısı telemetriden ayrı receipt dosyasında.
- Her oturum manifest, trafik planı, gerçek HTTP sonuçları, ham OTLP, gerçek Prometheus scrape örnekleri, normalize span/metrik noktaları, kalite raporu ve SHA256 bütünlük bilgisi taşıyor. Sonraki oturumlar hash'lenen kaynakların aynı baytlarından ZIP de saklıyor.
- Isınma/ölçüm ayrımı, Unix nanosaniye ve monotonic saat ankrajı var. Eksik ölçüm sıfırla veya önceki değerle doldurulmuyor. Sayaç temporality/başlangıcı ve histogram kovaları korunuyor.
- Oturum iki geçici hesap kullanıyor; transfer/olay sonuçları uzlaştırılıp yalnız kendi verisi temizleniyor. Etkin kilit varken başlatma, kabul testi, geçiş ve elle arıza ayarı reddediliyor.
- İptal ve ölü süreç kurtarması veriyi saklıyor; çıktılar tamamlanmış/eğitime uygun sayılmıyor. Canlı sürecin kilidini kurtarma komutuyla devralmak reddediliyor.

Kullanım: [EXPERIMENTS.md](BankBackend-API/EXPERIMENTS.md). Gerekçe/veri sözleşmesi: [Karar 003](BankBackend-API/docs/architecture/003-experiment-data-pipeline.md).

## Gerçek pilot sonuçları

| Oturum | Ölçülen istek | HTTP sonuçları | İz kökü kapsamı | p95 yanıt süresi | Kalite |
|---|---:|---|---:|---:|---|
| Sağlıklı, 60 sn / 1 istek/sn | 60 | 60 × 200 | %100 | 109 ms | Geçti |
| Hesapta 700 ms gecikme, 20–35. sn | 60 | 60 × 200 | %100 | 797 ms | Geçti |
| Transfer'de hata, 20–35. sn | 60 | 52 × 200, 8 × 503 | %100 | 109 ms | Geçti |
| Kısa değişken trafik, 30 sn / 1→2→1 | 40 | 40 × 200 | %100 | 109 ms | Geçti |

Isınma istekleri tabloda sayılmadı. Dört oturumda gönderici kaybı yok; başarılı transfer izlerinde beş servis var. Sağlıklı ve gecikmeli oturumda 893'er span, hata oturumunda 789, kısa değişken trafikte 585 span saklandı. Gecikme receipt'i 15 uygulamayı doğruladı. Hata yalnız Transfer ucuna uygulanır; bakiye/geçmiş okumalarının başarılı kalması beklenir. Hata oturumunun p95 süresinin düşük olması hizmetin sağlıklı olduğu anlamına gelmez.

İlk üç oturumun 70 istekli plan hash'i aynı:
`c2063f55c549df973b3c09da1f2791f1e31b176fc6ed365785cd9a3ca9234f60`.
Beş uygulamanın çalışan görüntü kimlikleri dört pilotta aynı. Gönderici düzeltmeleri nedeniyle bütün depo kaynak parmak izleri aynı değildir; her oturum kendi sürüm kaydını taşır. Bu tekil ölçümler istatistiksel performans karşılaştırması veya model başarısı değildir.

Kayıtlar `BankBackend-API/experiments/runs/` altında:

- `20261027T181153Z-pilot-healthy-b7c5f117`
- `20261027T181536Z-pilot-account-delay-63b644cb`
- `20261027T182643Z-pilot-transfer-error-32cfa7ae`
- `20261027T182922Z-probe-variable-traffic-5a140d91`

## Doğrulama ve giderilen sorunlar

- **33 .NET/PostgreSQL testi** geçti, atlanan yok. Önceki 21 teste servis hedefi, süre, kalp atışı ve kapsam davranışlarını sınayan 12 vaka eklendi.
- **61 transfer/telemetri + 57 servis sahipliği/toparlanma kontrolü** yeniden geçti. Bunlar hata enjeksiyonu, atomiklik, tekrar önleme, yetkiler ve gerçek Müşteri/Risk kesintilerini de içerir.
- **14 Python veri hattı testi** geçti: deterministik plan, açık döngü sınırları, kimlik ayrımı, zaman/ID hassasiyeti, eksik veri, sayaç/histogram, rotasyon/yarım satır, bütünlük ve Windows dosya kilidi davranışları.
- Arıza etkinken 12. saniyede iptal edilen oturum `aborted` olarak saklandı, kendi hesapları temizlendi. Kalite başarısızlığı bu kontrolde beklenen sonuçtur.
- Ayrı kontrolün başlattığı deneyin Python süreci arıza uygulanırken zorla kapatıldı. Canlı sahip için kurtarma reddi, ölü sahip için `recovered_partial`, arıza kapatma ve temizleme doğrulandı. Yarım son satır ayrıca bilinçli eklenerek kurtarma sınandı; özgün dosya baytları korundu. Bu kayıt araştırma oturumu değildir.
- Collector ve Jaeger yeniden başlatıldı; 10 sürekli ham dosyanın önceki bayt önekleri aynı kaldı. Dört başarılı oturum HTTP erişimi yasaklanmış doğrulayıcıyla dosyalardan yeniden kontrol edildi. Canlı Jaeger geçmişi yeniden başlatmada silinir; oturum dosyaları korunur.
- İki başarısız geliştirme oturumu silinmedi: Windows/Docker geçici dosya kilidi ve süresi dolmuş eski arıza sahibinin tekrar kullanımını engelleyen kontrol. Atomik değiştirmeye sınırlı tekrar ve yalnız ilk sahiplenmede süresi dolmuş kontrolü devralma eklendi; ilgili testler ve sonraki hata pilotu geçti.
- Kalıcılık kontrolünün ilk denemesinde Jaeger'in kaldırılmış `/api/services` adresi 404 verdi. Hazır olma denetimi çalışan `/api/v3/services` adresine düzeltildi; kontrol tekrar çalıştırılıp geçti. Bu bir veri kaybı değildi.

Toplam sekiz kayıt korunur: dört başarılı pilot, iki başarısız geliştirme denemesi, bir iptal ve bir kısmi kurtarma. Hepsinin dosya bütünlüğü geçti. Son durumda üç müşteri/üç hesap/bir seed hareketi var; deneme makbuzu, outbox, risk/işlenmiş olay ve geçici test şeması yok. Arıza kontrolleri kapalı, oturum kilidi yok, 12 konteyner çalışıyor.

Kanıtlar:

- [Birleşik kabul raporu](validation/experiment-pipeline/acceptance.json)
- [Yeniden başlatma ve çevrimdışı doğrulama](validation/experiment-pipeline/persistence.json)
- [Süreç kapanması/kurtarma](validation/experiment-pipeline/crash-recovery.json)
- [Etkin deneyde değişiklik koruması](validation/experiment-pipeline/active-run-guard.json)
- [33 testin sonucu](validation/service-split/service-split-tests.trx)
- [61 kontrol](validation/service-split/acceptance.json), [57 kontrol](validation/service-split/service-ownership-acceptance.json)

İlk iki pilot ZIP özelliğinden önce üretildi. Sağlıklı oturumun 104 kaynak dosyası tam hash eşleşmesiyle dış ZIP'e alındı. Gecikmeli oturumun 102 çalışma zamanı/ayar dosyası eşleşti; sonradan değişen iki test dosyası dışarıda bırakıldı ve bu sınır ZIP içindeki `provenance.json` içinde yazıldı. Dış kopyalar `validation/experiment-pipeline/source-snapshots/` altında; mühürlenmiş oturum dosyaları sonradan değiştirilmedi.

## Sınırlar ve sonraki başlangıç

File exporter güç kesilmesinde son tamponları garanti etmez; spool sonsuz süreli değildir. Oturum kopyalarının ayrıca yedeği alınmalıdır. Aynı bilgisayardaki DB/servisler ortak fiziksel kaynağı paylaşır. Uzak CI, tam yük kapasitesi, kaynak baskısı, gerçek bağımlılık kesintilerinin deney otomasyonu ve telemetri kaybı bu adımda tamamlanmadı. Kaynak kodu/ham veri üzerinde yerel değişiklikler var; commit/push yapılmadı.

Sonraki aşama şu sırayla ilerlemeli:

1. Bu bilgisayarda trafik kapasitesini ölçüp sağlıklı düşük/orta/yüksek yük ile aşırı yükü ayır; uzun sağlıklı kayıt ve bağımsız tekrar sayısını gerekçelendir.
2. Bank ve seçilmiş RCAEval örneklerini ortak zaman/servis sözleşmesiyle okuyan veri okuyucusunu kur; eksik veri ve zaman çakışması kalite raporunu üret.
3. Eğitim/doğrulama/test oturumlarını önceden ayır; pencere/özellik ve eşik seçiminde test verisini kullanma. Etiketler/kimlikler model girdisine girmesin.
4. Kaynak baskısı, bağımlılık arızası ve veri kaybı koşullarını deney motoruna ekle; maskeleme ile gerçek toplama kaybını ayrı değerlendir.
5. Bu temel üzerinde Isolation Forest, basit eşik ve servis sıralaması karşılaştırmalarına geç.

Araştırma kapsamı korunuyor. Öğrencinin teslim takvimi, ayırabileceği süre ve danışmanın katkı beklentileri hâlâ netleştirilecek.
