# Aşama 42 · Canlı OTLP → özellik → ML API

6 Kasım 2026

## Tamamlanan iş

Collector dosyalarından artımlı okuyan canlı adaptör kuruldu. Ham OTLP mevcut ortak semantiğe çevriliyor. Donmuş özellik fonksiyonlarıyla yedi özellik, 10 saniyelik pencere ve önceki 60 saniye bağlam üretiliyor. Salt okunur CPU sayaçları ayrı süreçten geliyor. Etiketsiz pencere ML API'sine otomatik gönderiliyor.

Canlı durum, son pencere, servis kararları ve son 30 sonuç panelde güncelleniyor. Girdiler/yanıtlar/olaylar kaydediliyor. Model, uygulama politikası, CPU kalibrasyonu ve eşikler aynı kaldı. Yeni model eğitilmedi.

15 saniyelik geliş payı, geç/tekrar/çelişen kayıt, kaynak kesilmesi ve yeni süreç nesli ele alınıyor. Bellek/disk tamponları sınırlı. Durdurmada CPU okuyucusu da kapanıyor. Araştırma toplama kilidi görülürse izleyici duruyor.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| Akış, zaman, tekrar, dosya, bellek ve taşıma testleri | 16/16 geçti |
| API, HTTP ve canlı önbellek testleri | 24/24 geçti |
| Ham OTLP/sayaç → API girdisi | 4 kayıt, 84 pencere, bütün girdiler ve çıkarımlar eşleşti |
| Güncel HTTP API regresyonu | 798 pencere, 3.990 servis tahmini önceki sonuçla eşleşti |
| Gerçek canlı işlev kontrolü | 304 HTTP 200, doğrulamada reddedilen 8 HTTP 400 |
| Hata döneminde uygulama alarmı | Gözlendi |
| Durdurmadan sonra kalan CPU okuyucusu | 0 |
| Yeni çalışmayla yeniden başlatma | Başarılı, açık bırakıldı |

Ham eşdeğerlik Account kontrol/müdahalesi, değişken trafikli Transfer ve önceki enjeksiyonsuz gün örneğini kapsıyor. Burada olayların kapanıştan önce tamamen teslim edildiği kabul ediliyor. Geçmiş ham arşivden gerçek geliş gecikmesi uydurulmadı. Gerçek teslim zamanı canlı kontrolde ölçüldü.

Canlı kontrol, araştırma başarısı deneyi değil. Bakiye/geçmiş/risk özeti okumaları ile bilerek geçersiz transferler kullanıldı. Hesap kimlikleri 0, tutar −1 olduğundan Transfer doğrulaması bunları veri işlemeden önce 400 ile reddediyor. Hesap, hareket, receipt, outbox ve risk kayıt sayıları test başı/sonunda aynı kaldı.

Ek finansal içerik SHA256 karşılaştırmasında da fark yok. Bu tam içerik kontrolünün ilk görüntüsü geçersiz isteklerden sonra alındığı için bütün test öncesi/sonrası kanıtı sayılmıyor. Gerçek zaman damgaları kabul kaydında açık. Test başı/sonu sayım kontrolü ayrıca kayıtlı.

Saklanan canlı dosya öneki 39 pencere içeriyor. Bunların 13'ü zamanlı trafikle örtüşüyor. Diğerleri öncesindeki düşük/boş trafik gözlemleri. En yüksek ML kapsamı 4/5 servis. Transfer'e yalnız kısa süreli geçersiz istek geldiğinden altı dolu geçmiş penceresi oluşmadı. Eksik servis normalmiş gibi doldurulmadı. Bu kayıtlar bağımsız eğitim örneği sayılmıyor.

Pencere bitiminden API yanıtının kayda ulaşmasına kadar gecikme **15,10–15,50 saniye**. Bu, seçilen 15 saniyelik geliş payını içeriyor. API çağrısının kendi süresi ayrı kayıtlı. Tarayıcı yenilemesi bu ölçüme dahil değil.

İlk yardımcı test hesap listeleme ön kontrolünde bitti, zamanlı trafik başlamadı. Mevcut hesabı salt okunur SQL ile seçen ikinci girişim başarılı. İlk girişim `live-smoke-v1/preflight-failure.json` olarak korunuyor.

Uzayan izleme sırasında yerel Docker HTTP okumasında iki `IncompleteRead(0 bytes read)` gözlendi. Sonraki okumalar veri üretmeye devam etti. Bunun üzerine yalnız canlı okuyucuya taşıma hataları için en fazla üç taze okuma eklendi. Kalıcı hata bilinmeyen kalır, şema hatası tekrar edilmez. Bu üç davranışın testleri geçti. Toplam test sayısı 40 oldu. Donmuş deney okuyucusu ve model kuralları değiştirilmedi. İlk işlev kontrolü ve kaynakları korunuyor. Son okuyucu yeni çalışmada başlatılıp sayaç kaynağının kullanılabilir olduğu doğrulandı.

## Kanıtlar

- [Son kabul kaydı](validation/ml-live-20261106/acceptance-v2.json) ve ayrı SHA256 mührü. İlk kabul de korunuyor.
- [Ham akış eşdeğerliği](validation/ml-live-20261106/raw-parity-v2/summary.json).
- [HTTP API karşılaştırması](validation/ml-live-20261106/api-parity-v1/summary.json).
- [Canlı kontrol](validation/ml-live-20261106/live-smoke-v2/summary.json). Tamamlanmış satır önekleri, kaynak kopyaları, manifest ve mühür saklı.
- [Durdurma temizliği](validation/ml-live-20261106/stop-cleanup.json).
- [Ekran görüntüsü](validation/ml-live-20261106/panel-live.png).

Operasyonel dosyalar `BankBackend-API/observability/runs/<UTC-live-kimlik>` altında. Çalışan dosyalara eklenir. Doğrulama klasörüne kopyalanan tamamlanmış önekler mühürlüdür. Kaynak kimlikleri ve API sürümleri kaydedilir. Bu dizin otomatik ML veri seçimine alınmadı ve ham izleme dosyaları Git dışında.

## Kullanım

[Paneli aç](http://127.0.0.1:18100/), **Canlı sonuçları göster** açık olsun. Bankaya istek geldikçe pencereler güncellenir. Kullanılmayan servisin sonucu belirsiz kalabilir.

Yeniden açma.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Start-LiveMonitor.ps1" -Background -MaxMinutes 60
```

Durdurma.

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Stop-LiveMonitor.ps1"
```

Yeni başlangıç geçmişi yeniden hazırlar. İlk pencere yaklaşık 25–35 saniye, geçmiş en erken 85–95 saniye. Bütçe, uyku/saat boşluğu gibi durma gerekçesi kaydedilir. [Teknik rehber](BankBackend-API/LIVE_MONITOR.md).

## Sıradaki aşama

Canlı hattın ön kayıtlı kontrol/arıza deneyine katılması tanımlanacak. Eski toplamalarda izleyicinin varsayılan durması korunuyor. Yeni birleşik modda şunlar gerekiyor.

1. İzleyici yalnız açıkça kaydedilmiş deneyle eşleşsin. Genel deney kilidi koruması kaldırılmasın.
2. Pencere referansı, ısınma ve 60 saniye bağlam geçişi araştırma oturumuyla hizalansın. Müdahale zamanı ML girdisi olmasın.
3. Kontrol ve müdahale aynı izleme süreçlerini kullansın. API/izleyici kaynak tüketimi ve gerçek teslim gecikmesi ölçülsün.
4. Önce kısa teknik pilotta hizalama, kota geri alma, API çıktısı ve ham tekrar üretim birlikte doğrulansın.
5. Sonra yeni gün/tohum ve önceden ilan edilmiş koşullarla bağımsız değerlendirme toplansın. Önceki genelleme/yanlış alarm sorunları ve r2 iyileştirmesi açık kalsın.

Bu aşama canlı hattın mühendislik kabulünü tamamlar. Genel arıza tespiti veya RCA doğruluğu iddiası içermez.
