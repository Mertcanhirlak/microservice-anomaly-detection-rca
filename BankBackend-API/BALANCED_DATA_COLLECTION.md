# Dengeli sağlıklı veri toplama — tarif 3

**Güncel durum — 2 Kasım:** Birinci günün 24 koşulu tamamlandı ve doğrulandı.
İkinci gün `20261102T064638Z-collection-balanced-healthy-c85c882e` paketi
**24/24 tamamlandı**; temiz 18 sonrası devam ve otomatik Parquet/özellik
hazırlaması başarılı. İki gerçek günde toplam 48 oturum, 71.250 başarılı ölçüm
isteği ve 7.117/7.200 kullanılabilir vektör var. Kaynak/görüntü ve karşılıklı
süreç atamaları doğrulandı. Yeni r2 eğitim ve ayrı günler arası deneme de
tamamlandı; sırada hedefli kontrol/arıza pilotu var.
Tamamlanmış paketleri `Start`/`Run` ile yeniden çalıştırmayın; üçüncü aynı
sağlıklı paket şu anda önerilmiyor. Deney kilitleri yok.
[İki günlük kabul raporu](../dengeli_veri_ikinci_gun_asama20_2026-11-02.md).
[Yeni eğitim sonuçları](../iki_gun_egitim_asama21_2026-11-02.md).

1 Kasım 2026. Bu paket, önceki geliştirme deneylerinde görülen normal trafik
kapsamı eksiklerini tamamlar. Yapay zekâ/API açık olmadan bağımsız çalışır.
Model eğitmez veya eşik değiştirmez. Önceki 15 sağlam oturum ve bütün V1/V2
sonuçları korunur. Eski tarif 1/2 planları kendi kurallarıyla doğrulanır.

## Çalıştırma

Şu anda yeni toplama komutu çalıştırmanız gerekmiyor. Tamamlanmış ikinci
paketin durumunu herhangi bir PowerShell penceresinden görmek için:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-BalancedData.ps1" -Action Status -CampaignPath "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\experiments\studies\20261102T064638Z-collection-balanced-healthy-c85c882e"
```

Beklenen durum `completed`, kabul edilen oturum 24'tür. Önceki
`-CollectionDay 2` başlangıç komutu yeni paket oluşturur; yeniden vermeyin.

Her paket **24 oturum**, yaklaşık **3–4 saat** sürer; dönüşüm için ek birkaç
dakika gerekebilir. Bilgisayarın hızına göre süre değişir. İki günü arka
arkaya aynı gün çalıştırmak farklı gün tekrarı sayılmaz. Gün numarası
planlı tekrar indeksidir; gerçek İstanbul tarihleri kalite raporunda ayrıca
görünür. Başlangıç hedefi iki farklı gündür; nihai veri yeterliliği taahhüdü değildir.

Başlatıcı, gerekirse kurulu Docker Desktop'ı arka planda açar ve mevcut
görüntülerle servisleri hazırlar. Görüntü derlemez. Motor 120 saniyede
hazır olmazsa veri planı oluşturulmadan durur. Böyle bir hata durumunda
Docker hatasını incelemek gerekir; komutu tekrar tekrar başlatmayın.

İlk teknik deneme için `-Pilot` eklenebilir: dört kısa, yalnız geliştirme
rolünde kayıt üretir. Tam günlük paketin veya eğitim verisinin yerine geçmez.
Yalnız plan görmek için `-Action Plan`; bu işlem Docker'ı açmaz ve trafik başlatmaz.

1 Kasım'da dört oturumluk gerçek pilot tamamlandı: 660 ölçüm, ısınmayla
2.640 başarılı istek, sıfır gönderici kaybı. İkinci oturum sonunda temiz
duraklama, üçüncüden tekrarsız devam ve otomatik hazırlama geçti. 60 servis
penceresinin 50'si kullanılabilir; Risk ve Transfer'deki beşer eksik korundu.
Pilot yaklaşık 18,5 dakika sürdü; planın kaba 11–16 dakika tahmini bu makinedeki
arşivleme ve duraklatma/devam süresini düşük öngördü. Günlük paket için 3–4 saat
ayırın; yavaş arşivleme süreyi uzatabilir. Birinci günün uzun paketi sonradan
16 sağlam + 8 tamamlama kaydıyla tamamlandı.

## Önceki 17. oturum neden durmuştu?

1 Kasım'daki eski pakette son ısınma isteğinin HTTP girişi ölçüm başlamadan
6,859 ms önce, proxy alt kaydı ise 0,735 ms sonra oluştu. Eski denetim bu
alt kaydı HTTP girişi yerine seçiyor, kayıtlı ısınma isteklerini de bilinen
trafik listesine almıyordu. Böylece planlı ve HTTP 200 dönen isteği dış
trafik sayıp paketi durdurdu. Oturum sayısına bağlı bir sınır veya bu kayıtta
bilgisayar/servis kesintisi kanıtı yok.

Düzeltme Aşama 18'de uygulandı ve Aşama 19'un sekiz gerçek tamamlama oturumu
bu kodla geçti. Denetim ilk HTTP girişini seçer ve gönderilmiş ısınma
isteklerini tanır. Gerçek bilinmeyen trafik ve gönderici kaybı hâlâ reddedilir.
Başarısız eski 17. kayıt korunur ve eğitim seçkisine alınmaz.

2 Kasım'daki yeniden kontrol, eski ham kayıt üzerinde önceki yanlış alarmı
tekrar üretip mevcut denetimin geçtiğini doğruladı; 37 ilgili test geçti.
Güncel ölçüm kaynakları
başarılı tamamlama paketindekilerle aynıdır. İkinci gün çalıştırıcısının
24 oturumluk akışı ayrıca sahte ortamda tamamlandı; bu sınama yeni gerçek veri
toplama veya ikinci günün tamamlandığı anlamına gelmez.
[Yeniden kontrol kaydı](../validation/balanced-boundary-recheck-20261102/verification.json).

## Her paketin kapsamı

| Boyut | Kapsam |
|---|---|
| Trafik | Sabit 1, 4, 10 istek/sn; değişken trafik |
| İşlem karışımı | Dengeli; okuma ağırlıklı; yazma ağırlıklı |
| Eğitim | 4 × 3 = 12 sağlıklı oturum |
| Ayrı doğrulama | Aynı 12 koşul, farklı istek planları ve süreç grupları |
| Isınma / ölçüm | Her oturumda 90 / 300 saniye |
| Süreç grubu | Aynı rolde arka arkaya iki oturum; günde toplam 12 grup |
| Süreç koşulları | Her rolde altı `fresh`, altı `continuing` |

Bir grupta önce uygulamalar yeniden başlatılır. İlk oturum tamamlanıp
temizlendikten sonra ikinci oturumda aynı süreçler çalışmaya devam eder.
İkinci oturumun da kendi 90 saniye ısınması vardır. Bütün uygulama ve altyapı
başlangıç zamanları ölçüm içinde ve grup üyeleri arasında denetlenir.
Beklenmeyen restart teknik başarısızlıktır.

`continuing`, süreçlerin önceki oturumdan beri çalıştığı anlamına gelir;
saatlerce çalışmış sistem anlamına gelmez. İki grup üyesinin trafik/karışımı
farklıdır; önceki iş yükünün etkisi de bulunur. Süreç yaşının tek başına
nedensel etkisi iddia edilmez. İki gözlem aynı süreç grubunu paylaşır;
24 oturum 24 bağımsız süreç tekrarı sayılmaz. Her rolde altı süreç grubu vardır.

Gün 2'de her trafik × karışım × rol hücresinin fresh/continuing ataması
Gün 1'e göre ters döner. Her gün yeni varsayılan tohum üretilir; zamanlama,
işlem sırası ve tutarlar yeniden belirlenir. Grup sırası rastgeleleşir,
eğitim ve doğrulama gün içine karışık yerleştirilir; aynı süreç grubunda
eğitim ve doğrulama birleştirilmez. İki gün boyunca aynı kod/ortamı koruyun.

Bu pakette arıza enjekte edilmez. Öncelik, normal davranış ve sağlıklı
kalibrasyon kapsamıdır. Arıza geliştirme, kaynak baskısı/bağımlılık/telemetri
deneyleri ve nihai kör testler ayrı kalır.

## Durum, duraklatma ve devam

Başta yazılan `Kampanya:` yolunu saklayın. Başka PowerShell penceresinde,
`PAKET_KLASORU` yerine bu tam yolu kullanın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-BalancedData.ps1" -Action Status -CampaignPath "PAKET_KLASORU"
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-BalancedData.ps1" -Action Stop -CampaignPath "PAKET_KLASORU"
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\ramze\OneDrive\Desktop\mikroservis_ml\BankBackend-API\scripts\Collect-BalancedData.ps1" -Action Run -CampaignPath "PAKET_KLASORU"
```

Duraklatma, **mevcut iki oturumluk süreç grubu bitince** uygulanır. Böylece
sürdürürken açık kalmış aynı süreç grubuna güvenmek gerekmez. `-MaxSessions 1`
de iki üyeyi tamamlayıp duraklar; bir sınırdır, zorla kesme sayacı değildir.
Zaman bütçesi de sonraki iki oturum ve hazırlık payı sığmadan grup başlatmaz.
Varsayılan `-MaxMinutes 240`; gerektiğinde grup sınırında temiz duraklama olur.
Duraklayan pakette `Run` kullanın; biten oturumlar tekrar çalışmaz.

`Start` komutunu tekrar vermek yeni paket oluşturur. Tamamlanmış/basarisız
paket `Run` ile tekrar başlatılmaz. Ctrl+C, terminal kapanması, Docker'ın
kapanması veya uyku normal duraklatma değildir; kısmi kayıtlar korunur ve
teknik inceleme gerekir. Kilit dosyalarını elle silmeyin. Eski paketler için
[genel kurtarma/kalite kuralları](DATA_COLLECTION.md) geçerlidir.

## Sonuçlar ve çalışma koşulları

Her şey proje içinde kalır:

- `experiments/studies/TARIH-collection-balanced-healthy-.../`: plan, durum,
  süreç bağlamları ve denetimler.
- `experiments/runs/`: her ölçümün ham arşivi ve mühürleri.
- `datasets/collections/AYNI_PAKET_ADI/`: otomatik Parquet, özellikler ve
  `quality.md`/`quality.json`.

Kalite raporu bütün 24 hücreyi, süreç koşullarını, gerçek tarihleri,
rol başına süreç gruplarını ve özellik eksiklerini gösterir. Gün etiketi
değiştirilmesi kendi başına bağımsız tekrar veya yeni araştırma koşulu değildir.
Hazırlanan veri mevcut modele otomatik eklenmez. Kaynak/görüntü uyumu
incelenerek yeni eğitim protokolü hazırlanacaktır; farklı kohortlar otomatik
birleştirilmez. Önceki sonuçlar yeniden kör test sayılmaz.

Bilgisayarı prizde tutun; terminal ve Docker açık kalsın. Ekran kapanabilir;
Windows boşta uyku koruması çalışma boyunca geçici olarak etkinleşir. Elle
uyutma/kapağı kapatma ve yeniden başlatma koruma dışındadır. Ölçüm sırasında
derleme, model eğitimi, test, ağır oyun/indirme çalıştırmayın veya kodu değiştirmeyin.

Varsayılan en az 10 GiB serbest alan ve 8 GiB büyüme bütçesi var; yeni süreç
grubu için 1 GiB rezerv, ikinci üye için 512 MiB rezerv kontrol edilir.
Kontrol oturum sınırlarındadır, kesin disk kotası değildir. Otomatik veri
silme yapılmaz. Yeni veri, modelin mutlaka iyileşeceği anlamına gelmez;
sonrasında oturum bazında yanlış alarm/yakalama ve karar kapsamı yeniden ölçülür.
