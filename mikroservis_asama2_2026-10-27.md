# Beş servis ve veri sahipliği — durum ve devir notu

27 Ekim 2026. [Ana plan](plan1.0.md), [çalıştırma rehberi](BankBackend-API/MICROSERVICES.md), [Karar 002](BankBackend-API/docs/architecture/002-customer-risk-split.md).

## Sonuç

Gateway, Transfer, Hesap, Müşteri/kimlik ve Risk beş ayrı uygulama sürecinde çalışıyor. Hesap/Müşteri/Risk kendi PostgreSQL ve uygulama kullanıcısına sahip. Gateway/Transfer'de DB bağlantısı yok. Toplam 12 konteyner; kullanıcı adresi `http://localhost:18081`. Mevcut ekranlar korunuyor.

Transfer önce Müşteri aktifliğini ve Risk izin kararını alır; Hesap iki bakiye/hareket/makbuzu atomik kaydeder. Hesap müşteri adlarını HTTP dizininden alır; yönetici özetleri HTTP ile birleştirilir. Başka servisin tablosuna join/FK yapılmaz. Hesap uygulamasındaki eski giriş/müşteri/risk controller'ları mikroservis modunda çıkarılır.

Müşteri silme pasifleştirmedir; hesap ve geçmiş korunur. Eski JWT yeni transfer/ATM işleminde reddedilir. Hesap kapatma sıfır bakiye ister. Genel hesap güncellemesi bakiye/sahip değiştirmez. Yeni hesap/işlem geçmişi/ATM/yönetim uçları temel rol ve sahiplik kontrolünden geçer. Yeni Müşteri yanıtları ve Hesap müşteri projeksiyonu parola döndürmez.

Commit edilen her para hareketi aynı transaction içinde `risk_outbox` olayı üretir. Teslim görevi HTTP ile Risk'e iletir; Risk işlenen olay kimliğini kaydedip 50.000 üzerindeki hareket için tek kayıt üretir. Yanıt kaybında tekrar güvenlidir. Risk kesintisinde yeni transfer ön kontrolü başarısız olur; önceden commit edilmiş hareketlerin olayları kalıcı kuyrukta bekler. Sıra bağımsız pilot politika kullanılır; küresel FIFO taahhüdü yoktur.

## Geçiş ve verinin korunması

Eski yazarlar durduruldu. Hesap DB'sinin 14.972 baytlık PostgreSQL custom-format yedeği alındı; içindekiler `pg_restore --list` ile okundu. Tam geri yükleme provası yapılmadı. Yedek yolu ve SHA256 kanıtta kayıtlı.

Üç müşteri ve mevcut risk satırları (0) kendi DB'lerine kopyalandı; sayılar doğrulandı. Önceki tablolar Hesap DB'sinde `legacy_archive` şemasında korunuyor, `account_app` erişemiyor. Üç DB'ye geçiş sürümü 2 yazıldı. Tekrar çalıştırmada içe aktarma yapılmadığı gözlendi. Boş hacimden başlangıç, ayrı GUID adlı geçici projede test edildi ve yalnız o test projesi/volümleri temizlendi.

## Kanıtlar

Güncel klasör: `validation/service-split/`. Eski `validation/microservices/` ilk üç süreçli aşamanın kanıtı olarak korundu.

| Dosya | Doğrulama |
|---|---|
| `service-split-tests.trx` | 21 başarılı, 0 başarısız, 0 atlanan .NET testi |
| `acceptance.json` | 61 HTTP/telemetri kontrolü; beş servisli izler, temel transfer/hata/toparlanma |
| `service-ownership-acceptance.json` | 57 kontrol: veri sahipliği, iç servis anahtarı, parola sızıntısının olmaması, müşteri yönetimi, yetki, Risk tekrarları ve kesintiden toparlanma |
| Altı `*-trace.json` | Normal, gecikme, hata ve zaman aşımı izleri; beş servis |
| `prometheus-queries.json` | Beş serviste HTTP süresi, süreç CPU zamanı ve bellek |
| `five-service-trace.png` | Gerçek transferde Jaeger 5 servis / 14 span gösteriyor |
| `five-service-transfer-trace.json` | Aynı beş servisli büyük transferin diske aktarılmış ham izi |
| `admin-panel.png` | Yeni kimlik servisiyle yönetici girişi ve HTTP ile birleşen özet ekranı |
| `migration.json`, `backups/` | Geçiş sürümü, sayılar ve orijinal DB yedeği |
| `fresh-bootstrap/acceptance.json` | Boş DB kurulumu, sahiplik ve ikinci geçişin uygulanmaması; geçici ortam temizliği |
| `environment.json` | Kaynak/görüntü kimlikleri, DB hedefleri/kullanıcıları, yedek hash'leri ve son DB sayıları |

Yeni üç DB testi: commit/replay için tek olay; dış transaction rollback'inde olayın silinmesi; eşzamanlı 10 transfer ve 10 ATM yatırmanın her yazmayı koruması. Önceki 18 test de geçiyor.

Tarayıcıdan yeni Müşteri/kimlik servisiyle yönetici girişi, 3 müşterilik liste, toplam 117.500,50 bakiye/1 hareket/0 risk özeti ve Risk ekranının yüklenmesi doğrulandı. Jaeger aynı transferde beş servis ve 14 span gösterdi.

Kesinti kontrolünde Risk/Müşteri durdurulduğunda bağlantı 3 saniye sınırında 504 ile sonuçlandı; hiçbir transfer bakiyesi değişmedi. Risk kapalıyken commit edilen ATM hareketinin olayı bekledi, toparlanmada tek kayıt üretildi. Aynı olayın tekrar teslimi 204, değişik içerikle aynı olay kimliği 409 verdi. Bunlar tekil kabul senaryolarıdır; ML başarısı/yük kapasitesi ölçümü değildir.

Temizlik sonrası ana DB'ler: 3 müşteri (hepsi aktif), 3 hesap, 1 seed hareketi; 0 transfer makbuzu, 0 outbox, 0 Risk olayı/kaydı ve 0 geçici test şeması. Test müşterileri/hesapları yalnız kendi ID/ad eşleşmeleriyle temizlendi. Kaynak üzerinde commit/push ve uzak CI çalıştırması yapılmadı.

## Sonraki aşama

1. Kalıcı ham telemetri arşivi: Jaeger pilotta hâlâ bellekte; Prometheus 24 saat saklıyor. Seçilmiş kabul izlerini bütün deney verisi sayma.
2. Oturum manifesti: servis/görünür bağımlılık şeması, zaman birimleri, kod/ayar sürümü, tohum, sağlıklı bölüm, arıza ve trafik başlangıç/bitişi, eksik veri durumu.
3. Tekrarlanabilir trafik: kapasite pilotundan düşük/orta/yüksek seviyeler; aynı istek karışımı ve tohum. ATM uçlarında transferdeki işlem anahtarı olmadığı için otomatik tekrarları ayrı mantıksal hareket sayma konusu netleştirilmeli.
4. Gecikme/hata dışındaki kaynak baskısı ve bağımlılık arızaları; asenkron Risk teslimi ile senkron ön kontrol arızaları ayrı etiketlenmeli.
5. Veri kalite kontrolü ve hazır RCAEval okuyucusu; sonra Bank sağlıklı verisiyle model/karşılaştırmalar. Eksik telemetri ve değişken trafik kapsamı korunur.

Servisler ortak fiziksel bilgisayar/Docker altyapısını paylaşır. Dağıtık anlık yetki iptali ve servisler arası atomik istatistik görüntüsü garanti edilmez; başlamış yetkili istek pasifleştirmeyle yarışabilir. Kimlik/parola altyapısı demo başlangıç davranışıdır. Bu sınırlar araştırma protokolünde gizlenmemeli.

Sonraki yapay zekâ kaynak kodunu yeniden klonlamamalı veya servis ayrımını yeniden yapmamalı. Mevcut yerel değişiklikleri koruyarak veri toplama hattından devam etmeli. `Test-Microservices.ps1` Risk/Müşteri'yi kısa süre durdurur; veri toplama oturumuyla aynı anda çalıştırılmamalı.
