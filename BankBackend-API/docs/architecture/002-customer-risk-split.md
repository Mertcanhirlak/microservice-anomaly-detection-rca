# Karar 002 — Müşteri/kimlik ve Risk ayrımı

27 Ekim 2026. Karar 001'in üç süreçli dilimini beş uygulama sürecine tamamlar.

- Gateway: statik ekranları ve hesap uçlarını Hesap'a, giriş/müşteri uçlarını Müşteri'ye, risk uçlarını Risk'e, transferi Transfer'e yönlendirir.
- Müşteri/kimlik: kendi PostgreSQL'inde müşteri, parola/rol ve aktiflik bilgisi. Parola genel yanıtlarda/iç dizin sözleşmesinde bulunmaz. Mevcut demo SHA256 parola doğrulaması korunur; bu bir gerçek banka kimlik sistemi değildir.
- Hesap: kendi PostgreSQL'inde hesaplar, bakiyeler, para hareketleri, transfer makbuzları ve teslim kuyruğu. Müşteri adları HTTP dizin sözleşmesinden alınır. Başka servisin tablosuna join/FK yoktur.
- Risk: kendi PostgreSQL'inde işlenen olay kimlikleri ve risk kayıtları. İlk politika mevcut `miktar > 50000` kuralıdır. Transfer ön kontrolü izin kararını döndürür; kalıcı risk kaydı yalnız commit edilmiş hareket olayından üretilir.
- Transfer: aktörün aktifliğini Müşteri'den, izin kararını Risk'ten alır; sonra Hesap'ın atomik transferini çağırır. Bakiyeye erişmez. Aynı anahtarla tekrar Hesap makbuzundan döner.

```mermaid
flowchart LR
  G[Gateway] --> T[Transfer]
  G --> C[Müşteri / Kimlik]
  G --> A[Hesap]
  G --> R[Risk]
  T --> C
  T --> R
  T --> A
  A -->|Ad / aktiflik / rol| C
  A --> AD[(Hesap DB)]
  C --> CD[(Müşteri DB)]
  C --> RED[(Redis)]
  R --> RD[(Risk DB)]
  A -->|Commit sonrası olay teslimi| R
  C -->|Yönetici özeti| A
  C -->|Risk sayısı| R
```

## Silme, yetki ve tutarlılık

Müşteri silme, aktifliği kapatır. Kimlik referansı, hesaplar ve geçmiş korunur. Silinen müşteri giriş yapamaz; eski JWT ile yeni transfer de başlatamaz. Aynı anda başlamış bir işlemin sonradan tamamlanması mümkündür; bu işlem kendi başlangıç kontrolüyle yetkilendirilmiştir. Dağıtık kilit veya müşteriler arasında FK varmış gibi garanti verilmez. Mevcut hesaplar korunarak kimlik referansının kaybolması engellenir.

Yönetici özetleri servislerin HTTP özetlerinden birleştirilir; farklı veritabanları arasında atomik ekran görüntüsü garantisi yoktur. Risk kaydı commit sonrasında kısa gecikmeyle görünebilir. Müşteri/rol kontrolleri güncel dizinden yapılır. İç uçlar hem Gateway'de engellenir hem yerel servis anahtarı ister; iç transfer ayrıca kullanıcının JWT'sini doğrular. Ortam yerel deney ağıdır; üretim mTLS/merkezî kimlik altyapısı bu adımın kapsamı değildir.

## Commit sonrası risk teslimi

Hesap veritabanındaki trigger her yeni para hareketiyle aynı transaction içinde bir `risk_outbox` olayı yazar. Transaction geri alınırsa olay da geri alınır. Uygulamadaki teslim görevi bekleyen olayları HTTP ile Risk'e iletir. Risk, olay kimliğiyle tekrarları tekilleştirir; aynı kimlik farklı içerikle gelirse 409 verir. Görev, başarılı teslimden sonra kuyruğu işaretler. Yanıt kaybında tekrar teslim güvenlidir. Pilot politika olay sırasına bağlı olmadığı için küresel FIFO sırası taahhüt edilmez.

Risk ön kontrolü yapılamazsa transfer başlamaz. Commit sonrası teslim aksarsa para hareketi geri alınmaz; olay kalıcı kuyrukta kalır ve servis toparlanınca yeniden denenir. Bu iki arıza davranışı deneylerde ayrı etiketlenmelidir.

## Veri geçişi

Mevcut yazar süreçler durdurulur, önceki Hesap DB'sinin PostgreSQL yedeği yerel kanıt klasörüne alınır. Eski müşteri/risk satırları kendi yeni DB'lerine kopyalanır ve sayıları doğrulanır. Eski tablolar silinmez: Hesap DB'sinde uygulama rolünün erişemediği `legacy_archive` şemasına alınır. Yeni uygulama modeli bunları haritalamaz. Geçiş sürümü üç DB'de kaydedilir; tamamlanmış geçiş sonraki başlatmada eski kopyayı tekrar içe aktarmaz. Kısmi/kaybolmuş hacim durumunda sessizce seed'e dönmek yerine başlatma durur.

Her uygulamanın sadece kendi DB kullanıcısı/bağlantısı vardır. Üç PostgreSQL ayrı konteynerlerde çalışır; hepsi aynı fiziksel bilgisayar/Docker altyapısını paylaşır. Bu ortak bağımlılık arıza deneylerinde dikkate alınacaktır.

## Kaynaklar

[Transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html) ve [PostgreSQL satır kilitleri / SKIP LOCKED](https://www.postgresql.org/docs/15/sql-select.html). Bu uygulama yerel HTTP teslimi ve tekrar tekilleştirmesiyle desenin pilot uyarlamasıdır.
