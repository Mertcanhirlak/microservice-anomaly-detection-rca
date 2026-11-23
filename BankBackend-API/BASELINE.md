# Mezuniyet projesi: çalışan başlangıç ortamı

27 Ekim 2026'da GitHub'daki `1a2f10afc2b421c68d552fb05a2bd403d29e52c9` sürümünden alındı. Bu klasör mevcut uygulamanın yerel çalışma kopyasıdır. Mikroservis ayrımı ve OpenTelemetry kurulumu sonraki aşamadır.

## Çalıştırma

Docker Desktop açıkken bu klasörde:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Baseline.ps1
```

- Uygulama: [http://localhost:18080](http://localhost:18080)
- API belgeleri: [http://localhost:18080/swagger](http://localhost:18080/swagger)
- Sağlık kontrolü: [http://localhost:18080/health](http://localhost:18080/health)

Bu komut mevcut kaynak kodunu Docker içinde derler; API, PostgreSQL ve Redis'i başlatır; API sağlık kontrolünü bekler. Yalnızca önceden derlenmiş imajı başlatmak için `-NoBuild` eklenebilir. Docker Desktop kapalıysa önce uygulamayı açın veya `rtk proxy docker desktop start --detach` kullanın.

## Deneme kullanıcıları

| Rol | Deneme kimliği | Şifre |
|---|---|---|
| Yönetici | `11111111111` | `12345` |
| Müşteri / Ahmet | `22222222222` | `12345` |
| Müşteri / Ayşe | `33333333333` | `12345` |

Bunlar `seed_data.sql` içindeki yapay kayıtlardır. Önceki README'lerdeki farklı örnek giriş bilgileri bu ortamın seed dosyasıyla eşleşmiyordu; bu tabloyu kullanın.

## Yerel ortamın sınırları

Compose proje adı `mikroservis-ml-baseline`. Konteyner ve veri hacmi adları bu projeye aittir; mevcut diğer Docker projeleri kullanılmaz. Portlar yalnızca yerel makineye bağlanır:

| Bileşen | Yerel port |
|---|---:|
| API | 18080 |
| PostgreSQL | 15433 |
| Redis | 16379 |

PostgreSQL kullanıcı/veritabanı `postgres` / `bank_db`; demo parolası `baseline-local-only`. Compose içindeki JWT anahtarı da yalnızca yerel demo içindir. Finansal danışmanlık bölümü demo modundadır; dış AI anahtarı gerekmez. Bu bölüm, ileride geliştireceğimiz anomali modeliyle ayrı işlevlerdir. Günlükler konteyner konsoluna yazılır; başlangıç ortamı Seq sunucusuna bağımlı değildir.

İlk veritabanı açılışında sırasıyla `init_db.sql`, `seed_data.sql` ve `BankBackend/db_setup.sql` çalışır. Son dosya istatistik fonksiyonunu ve yüksek tutarlı işlem tetikleyicisini kurar. `migration.sql` bu başlangıç yolunda ayrıca çalıştırılmaz; ilk şemada zaten bulunan bir sütunu tekrar eklemeye çalışır.

Tek uygulama, ATM ve transfer makbuzlarını saklayan `transfer_requests` tablosunu başlangıçta kontrol eder. Tablo eksikse [ortak SQL dosyasından](BankBackend/Sql/operation_receipts.sql) ekler. İlk ekleme için veritabanı kullanıcısının tablo oluşturma yetkisi gerekir.

`POST /api/Transfer/execute` isteğe bağlı GUID biçiminde `Idempotency-Key` kabul eder. Aynı kullanıcı, anahtar ve içerik ilk transfer yanıtını geri alır. Farklı içerik 409, anahtarın farklı kullanıcıya ait olması 403 döner. Bir işlem anahtarı verilmediğinde her çağrı ayrı işlem olarak değerlendirilir. Panel, önceki sürümden kalan bekleyen transferi `X-Transfer-Legacy-Pending` ile yalnızca makbuzdan sorgular. Makbuz yoksa 412 döner ve panel kullanıcıdan işlem geçmişini kontrol etmesini ister.

## Kontrolleri tekrar çalıştırma

Docker ortamı çalışırken ve .NET 8 SDK kuruluyken:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Test-Baseline.ps1
```

Bu komut:

- Dört mevcut müşteri testini ve altı gerçek PostgreSQL transfer testini çalıştırır.
- Başarılı transferi, yetersiz bakiyeyi, veritabanı hatasında geri almayı, risk kaydını ve eşzamanlı/ters yönlü transferleri doğrular.
- Girişleri, ekran adreslerini, yönetici verilerini ve HTTP üzerinden gerçek transferi kontrol eder.
- Beş müşteri okumasında Redis bağlantı sayısının artmadığını denetler.

PostgreSQL testleri GUID adlı geçici şemalarda çalışır ve bunları kaldırır. HTTP kontrolü kendi geçici hesaplarını oluşturur; ilgili hareketlerle birlikte sonunda temizler. Seed hesaplarının bakiyeleri değiştirilmez. Raporlar çalışma alanındaki `../validation/baseline/` klasörüne yazılır. Yalnızca HTTP kısmını çalıştırmak için `-HttpOnly` kullanılabilir.

Sadece `dotnet test` çalıştırılırsa `BANK_TEST_CONNECTION` verilmediğinde PostgreSQL testleri atlanır; bu tam doğrulama sayılmaz. `Test-Baseline.ps1` değişkeni bu projeye ait yerel veritabanına ayarlar ve işlem sonunda eski değerini geri yükler. CI iş akışı da artık test projesini gerçek PostgreSQL ile hedefliyor; GitHub'da henüz çalıştırılmadı.

## Durdurma ve demo verisini yeniden oluşturma

Verileri koruyarak durdurmak:

```powershell
rtk proxy docker compose -f compose.baseline.yml down
```

**Aşağıdaki komut bu projeye ait demo veritabanı hacmini siler.** Demo kayıtlarını başlangıç seed verisine döndürmek istediğinizde kullanın:

```powershell
rtk proxy docker compose -f compose.baseline.yml down --volumes
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Baseline.ps1 -NoBuild
```

## Bu aşamada düzeltilenler

- Yönetici ekranının müşteri API adresleri gerçek route ile eşlendi.
- İstatistik ve risk fonksiyonları otomatik veritabanı kurulumuna eklendi.
- Eşzamanlı transferlerde kayıp bakiye güncellemeleri, sıralı hesap satırı kilitleriyle giderildi.
- Beklenmeyen transfer/veritabanı hataları hata middleware'ına aktarılır; iş kuralı reddiyle aynı yanıt hâline getirilmez.
- Redis bağlantısı uygulama boyunca yeniden kullanılıyor; her istekte yeni bağlantı oluşturulmuyor. Kaynak: [istemci dokümantasyonu](https://seredis.dev/Basics.html).
- Gerçek test projesi CI'a dahil edildi; yerel SDK .NET 8'e sabitlendi; Docker derlemesine yerel `bin/obj` dosyalarının karışması önlendi.

Yetkilendirme/hesap sahipliği kurallarının bütün uçlarda tutarlı hâle getirilmesi, ATM gibi diğer yazma yollarının eşzamanlılığı ve servis/veri sahipliği tasarımı sonraki mimari kararlar arasındadır. Buradaki test başarısı, tüm bankacılık özelliklerinin ve her yük koşulunun doğrulandığı anlamına gelmez.
