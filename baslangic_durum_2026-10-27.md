# BankBackend başlangıç doğrulama durumu

**Tarih:** 27 Ekim 2026  
**Sonuç:** Mevcut tek API uygulaması yerel, yalıtılmış ortamda çalışıyor. Mikroservis ayrımı için doğrulanmış bir başlangıç sürümü hazır.

## Çalışma kopyası ve ortam

- Kod: [BankBackend-API](BankBackend-API/)
- Başlangıç commit'i: `1a2f10afc2b421c68d552fb05a2bd403d29e52c9`
- Kaynak seçimi: Öğrenci GitHub sürümüyle ilerlenmesini onayladı.
- Çalıştırma rehberi: [BASELINE.md](BankBackend-API/BASELINE.md)
- Uygulama: [http://localhost:18080](http://localhost:18080)
- API belgeleri: [http://localhost:18080/swagger](http://localhost:18080/swagger)
- Bilgisayar: 15,9 GB RAM, Intel Core i5-8300H, 4 çekirdek / 8 iş parçacığı; başlangıçta yaklaşık 258,4 GB boş disk.
- Yerel SDK: .NET 8.0.422. Docker içindeki API çalışma zamanı: ASP.NET Core / .NET 8.0.33.
- Compose projesi: `mikroservis-ml-baseline`; API 18080, PostgreSQL 15433, Redis 16379. Yayımlanan portlar yalnızca yerel makineye bağlı.

Mevcut diğer Docker projeleri kullanılmadı. Kod değişiklikleri yerel çalışma kopyasında duruyor; GitHub'a commit veya push yapılmadı. İmaj kimlikleri ve ilgili kaynak dosyalarının sağlama toplamları [ortam kaydında](validation/baseline/environment.json) saklandı.

## Doğrulananlar

| Kontrol | Sonuç |
|---|---|
| Paket yükleme ve .NET derlemesi | Başarılı |
| Docker içinde temiz uygulama derlemesi | Başarılı |
| PostgreSQL ve Redis | Çalışıyor; Docker sağlık kontrolleri başarılı |
| API `/health` | HTTP 200; veritabanı ve Redis kontrolü başarılı |
| Yönetici ve müşteri girişi | HTTP ve tarayıcı üzerinden doğrulandı |
| Yönetici istatistikleri, müşteri listesi ve grafik verisi | Yükleniyor |
| Müşteri hesapları, işlem geçmişi ve transfer formu | Tarayıcı üzerinden doğrulandı |
| Başarılı HTTP transferi | İki bakiye beklenen tutarda güncellendi |
| Yetersiz bakiye | Reddedildi; bakiyeler değişmedi |
| Veritabanı hatasında geri alma | Ayrı PostgreSQL test şemasında doğrulandı |
| Büyük tutarlı işlemde risk kaydı | Ayrı PostgreSQL test şemasında doğrulandı |
| Eşzamanlı ve ters yönlü transferler | Kayıp güncelleme olmadan testler geçti |
| Finansal danışmanlık | Demo yanıtı doğrulandı; dış AI anahtarı gerekmiyor |
| Redis bağlantı kullanımı | Son durumda beş okuma isteğinden önce/sonra istemci sayısı 5 / 5 |

## Bulunan sorunlar ve düzeltmeler

1. **Yönetici paneli yanlış müşteri API adreslerini kullanıyordu.** Eski adres HTTP 404 verdi. Ekran istekleri `/api/musteriler` ile eşlendi; arama metni URL için kodlandı.
2. **Otomatik veritabanı kurulumu eksikti.** İstatistik fonksiyonu ve risk tetikleyicisini oluşturan `db_setup.sql` üçüncü başlangıç adımı olarak eklendi. Şema, seed ve fonksiyonlar sıfırdan oluşturulan ayrı demo hacminde doğrulandı.
3. **Eşzamanlı transferlerde kayıp bakiye güncellemesi vardı.** Düzeltme öncesi 20 başarılı transferden sonra beklenen 98.000 yerine 99.900 gönderici bakiyesi görüldü. Her iki hesap sabit sırada kilitlenerek güncellendi. Ters yönlü işlemler de ayrıca sınandı.
4. **Altyapı hataları iş kuralı reddi gibi dönüyordu.** Beklenmeyen veritabanı hataları geri alma işleminden sonra hata middleware'ına iletiliyor. Geçersiz tutar/yetersiz bakiye gibi iş kuralları ayrı yanıt vermeyi sürdürüyor.
5. **Her istekte Redis bağlantısı açılıyordu.** İlk ölçümde beş okumada istemci sayısı 9'dan 19'a çıktı. Bağlantı uygulama ömrü boyunca paylaştırıldı; aynı kontrol son durumda 5 / 5 verdi. Cache hataları da günlükleniyor.
6. **CI gerçek test projesini hedeflemiyordu.** Çözümün tamamı derlenecek, test projesi PostgreSQL hizmetiyle çalışacak biçimde düzeltildi. Bu iş akışı GitHub'da henüz çalıştırılmadı.
7. **Kurulum ve derleme tekrar üretilebilirliği:** Ayrı Compose dosyası ve başlatma/doğrulama betikleri eklendi; yerel SDK .NET 8'e sabitlendi; Docker derlemesinden yerel `bin/obj` dosyaları çıkarıldı. İlgili null başvuru uyarıları giderildi.
8. **Eski JMeter dosyası farklı portu hedefliyordu.** Hedef 18080 ve müşteri adresi güncellendi. Dosya 50 kullanıcılı, 10 döngülü tek müşteri listeleme isteğidir; bu aşamada JMeter çalıştırılmadı ve bu dosya tüm sistem için yük doğrulaması sayılmıyor.

## Test kanıtları

- Mevcut dört müşteri testi ve altı PostgreSQL testi: **10 başarılı, 0 başarısız, 0 atlanan**.
- Tam başlangıç kontrol betiği: **24 kontrol maddesi başarılı**. Bu sayı .NET test grubunu da içerir; 24 ayrı bağımsız deney değildir.
- PostgreSQL testleri kendilerine ait GUID adlı şemalarda çalıştı. HTTP testleri geçici hesaplar oluşturdu ve ilgili kayıtları sonunda temizledi.
- Son ana demo veritabanı: **3 müşteri, 3 hesap, 1 başlangıç hareketi, 0 geçici test şeması**. Seed hesaplarının bakiyeleri korundu.

Dosyalar:

- [İlk müşteri testleri](validation/original/original-tests.trx)
- [Düzeltme öncesi eşzamanlılık hatası](validation/before-fix/postgres-before-fix.trx)
- [Son .NET/PostgreSQL testleri](validation/baseline/baseline-tests.trx)
- [HTTP ve başlangıç kontrol raporu](validation/baseline/http-checks.json)
- [Ortam ve veri temizliği kaydı](validation/baseline/environment.json)
- [Müşteri paneli görüntüsü](validation/baseline/customer-panel.png)

## Sonraki aşama

1. Müşteri, hesap, transfer ve risk sorumluluklarını; veri sahipliğini ve kimlik/yetki aktarımını kesinleştir.
2. İki bakiyenin atomik güncellemesini Hesap servisinde koruyacak tasarımı belirle.
3. İlk çalışan zinciri `Gateway → Transfer → Hesap` olarak kur; aynı aşamada metrik ve dağıtık iz aktarımını ekle.
4. Müşteri ve Risk servislerini bu yapı üzerine ayır; beklenen çağrı grafını belgele.
5. Kontrol edilebilir trafik ve arıza senaryolarını kur; kendi normal kayıtlarını toplamaya başla.

ATM gibi diğer yazma yollarının eşzamanlılığı, bütün uçlarda tutarlı yetkilendirme ve hesap sahipliği kontrolleri ayrıca ele alınacak. Şimdiki test sonucu tüm özelliklerin veya bütün yük koşullarının doğrulandığı anlamına gelmez. OpenTelemetry, mikroservis ayrımı ve ML eğitimi bu aşamada henüz kurulmadı.

Araştırmanın kapsamı ve [veri stratejisi](research/veri_arastirmasi_2026-10-27.md) korunuyor. Sonraki yapay zekâ mevcut kodu yeniden indirmeden önce bu raporu ve çalışma kopyasının yerel değişikliklerini okumalıdır.
