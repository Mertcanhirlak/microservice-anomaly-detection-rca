# Aşama 17 — Dengeli sağlıklı veri toplama

1 Kasım 2026. Kullanıcının onayıyla mevcut toplama düzeneği tarif 3 ile
genişletildi. Amaç, eksik 1 istek/sn sağlıklı eğitimini ve normal davranışın
koşul/gün tekrarlarını tamamlamak. Uzun günlük toplama kullanıcıya bırakıldı;
bu aşamada yalnız teknik pilot çalıştırıldı. Model eğitilmedi veya puanlanmadı.

## Toplanacak veri

Yeni `balanced-healthy` paketinde her rol için tam **4 trafik × 3 karışım**
kapsamı vardır. Trafik 1/4/10 istek/sn ve değişken; karışımlar dengeli,
okuma ağırlıklı ve yazma ağırlıklıdır. Günde 12 eğitim adayı ve 12 ayrı
doğrulama oturumu toplanır. Her oturum 90 saniye ısınma ve 300 saniye ölçümdür.
Başlangıç hedefi aynı kaynak/görüntülerle iki farklı gerçek gündür.

Her süreç grubunda aynı rolde iki ardışık oturum vardır. Birinciden önce beş
uygulama yeniden başlatılır (`fresh`); ikinci aynı uygulama ve altyapı
süreçleriyle sürer (`continuing`). Bütün 12 konteynerin başlangıçları kontrol
edilir. Her rolde günde altı süreç grubu bulunur: **24 oturum, 24 bağımsız
süreç tekrarı değildir**. İki üyenin iş yükleri farklıdır; süreç yaşının tek
başına nedensel etkisini ölçen eşlenmiş deney değildir. Saatlerce çalışmış
sistem kapsamı da bu adımla tamamlanmış sayılmaz.

Gün indeksi 2 olduğunda her rol × trafik × karışım hücresinin süreç koşulu
ters döner. Yeni tohumlar, istek sırası, tutarlar ve zaman sapmaları çeşitlilik
sağlar. Gün indeksi gerçek tarih kanıtı sayılmaz; İstanbul tarihleri raporlanır.
Bu paket sağlıklıdır; arıza geliştirme ve nihai testler ayrı kalır.

## Hazır kullanım

[Çalıştırma, duraklatma ve devam rehberi](BankBackend-API/BALANCED_DATA_COLLECTION.md)
tam komutları içerir. Windows Başlat menüsünden bağımsız PowerShell açıp:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-BalancedData.ps1" -CollectionDay 1
```

Başka bir gerçek gün aynı komutta `-CollectionDay 2` kullanılır. Günlük paket
için yaklaşık 3–4 saat ve dönüşüm payı ayırın. Isınma/ölçüm toplamı 156 dakika;
arşivleme süresi makineye göre değişir. Kaba plan tahmini 174–204 dakikadır,
gerçek pilotta arşivleme bu tahmini aşabildi. Varsayılan 240 dakika bütçe yeni
iki üyeli grup sığmazsa temiz duraklar; rehberdeki `Run` komutuyla sürdürülür.

Başlatıcı gerektiğinde Docker Desktop'ı açar, mevcut servis ortamını hazırlar
ve tamamlanan paketi otomatik Parquet/özellik/kalite raporuna dönüştürür.
İki üyeli grup yarıda bırakılmadan duraklatılır; ilk üye öncesinde iki oturumluk
disk ve süre payı aranır. Beklenmeyen restart teknik başarısızlıktır. Otomatik
tekrar/silme yapılmaz. Biten paket yeniden çalıştırılmaz; `Start` yeni paket açar.

## Gerçek pilot ve kontroller

Pilot: `BankBackend-API/experiments/studies/20261101T084154Z-collection-balanced-pilot-d6cf8bf9`.
Hazırlanan veri: `BankBackend-API/datasets/collections/AYNI_PAKET_ADI`.

| Kontrol | Sonuç |
|---|---:|
| Kabul edilen kısa oturum | 4/4, yalnız `development_only` |
| Ölçüm isteği | 660 |
| Isınmayla toplam istek | 2.640 |
| HTTP yanıtları / gönderici kaybı | Tamamı 200 / 0 |
| Temiz duraklama | `MaxSessions 1` isteğiyle tam iki üyeli grup sonunda |
| Devam | Üçüncüden başladı, ilk iki kayıt aynı kaldı |
| Normalize metrik / span | 32.248 / 38.913 |
| Servis-pencere / kullanılabilir | 60 / 50 |
| Eksik vektörler | Risk 5, Transfer 5; doldurulmadı |
| Gelecekten gözlem ihlali | 0 |
| Deney / veri / model testleri | 87 / 38 / 45, toplam 170 başarılı |

İki süreç grubu, oturum içi ve üyeler arası süreklilik, aynı görüntü/kaynak,
veritabanı temizliği, mühürler ve otomatik hazırlama geçti. Pilot yaklaşık
18,5 dakika sürdü; kısa ölçüm eğitim verisi yeterliliği olarak sunulmaz.
Günlük planların kapsamı ve ikinci gün ters ataması ayrıca denetlendi;
plan oluşturmak trafik başlatmaz. İlk plan önizlemelerinden sonra başlatıcıya
bir hata düzeltmesi geldiği için eski önizlemeler çalıştırılmayacak. Son
kanıttaki iki plan güncel kaynakla oluşturuldu; kullanıcı komutu yeni plan açar.

Docker başlangıçta önceki kapanıştan kalan erişilemeyen `engine.sock`
nedeniyle açılamıyordu. Yalnız geçici soket dizini korunarak yeniden adlandırıldı:
`C:\Users\ramze\AppData\Local\docker-secrets-engine.preserved-20261101T083043Z`.
Docker 29.8.0 açıldı; veritabanı hacimleri sıfırlanmadı. Başlatıcıdaki RTK stderr
tanısının başarı çıkışını hata sayması da ölçüm öncesinde düzeltildi ve testlendi.
Bu soket müdahalesi normal toplama komutuna otomatik onarım olarak eklenmedi.

## Koruma ve sonraki iş

Önceki günlük kampanya ve 16. oturumun dışlanması korunur. V1'in 13 dosyası,
V2'nin 20 modeli ve önceki geliştirme değerlendirmesi değişmedi. Yeni pilotta
model eğitimi, eşik değişikliği, puanlama veya kör test yoktur.

Kanıtlar [completion.json](validation/balanced-collection-20261101/completion.json),
`pilot-audit.json`, `daily-plan-audit.json`, `preservation.json`, `tests.json`
ve kaynak/bağlam/mühürleri içeren `evidence.zip` altında saklanır.
Arşiv 118 dosyadır; SHA256:
`8a2615e54ac0b44e5014239aba17e6d7658600c2d3cba38e49b83db47214e03c`.
Son canlı kontrol `final-health.json` içinde ayrıca kayıtlıdır: 12 konteyner
çalışıyor; Gateway, Prometheus ve Jaeger 200 yanıtlıyor. Deney kilitleri yok.

Öğrenci iki farklı gün paketi çalıştıracak ve `Kampanya:` klasörlerini bildirecek.
Sonraki çalışma bu verilerin bütünlüğü, gerçek gün/süreç ayrımı, kaynak/görüntü
kohortu, her koşulda kullanılabilir pencere ve sabit/eksik özellikleri inceleyecek.
Farklı kaynak kohortları otomatik birleştirilmeyecek. Yeterli görülürse yeni
protokol revizyonu ve yeni çıktı klasörüyle eğitim/kalibrasyon yapılacak.
Veri sayısındaki artış model iyileşmesi taahhüdü değildir. Eski sonuçlar tekrar
kör test sayılmayacak; RCA, kaynak/bağımlılık arızaları, telemetri maskeleme ve
nihai yeni kör testler kapsamda kalıyor.
