# Aşama 12 — Veri toplama tasarımının eleştirisi ve kullanıcı sürümü 2

30 Ekim 2026. **Sonuç:** Çalışan sistemden kullanılabilir geliştirme verisi
toplayabiliyoruz. İlk düzenek teknik kayıt güvenliği sağlıyordu; farklı iş
yüklerinin temsili, eşlenmiş kontroller ve otomatik ML girdisi hazırlığı
güçlendirildi. Nihai model başarısı/veri yeterliliği bu aşamada kanıtlanmadı.

Kullanıcının başlangıç noktası [DATA_COLLECTION.md](BankBackend-API/DATA_COLLECTION.md).
Varsayılan `Collect-Data.ps1` artık yaklaşık 2–2,5 saatlik `development`
paketidir; tam toplama sonunda Parquet, özellikler ve kalite raporu üretir.

## 1. İlk düzeneğin sınırları ve yapılan revizyonlar

| Bulgu | Önemi | Son durum |
|---|---|---|
| Rastgelelik ağırlıkla işlem sırası/tutarlardaydı; geliş zamanları düzenliydi | Yeni kimlikler yeni davranış çeşitliliği sayılmaz | İstek dilimi içinde tohumla üretilen zaman sapması eklendi; toplam hız sınırları korundu |
| İşlem karışımı hep %60/%25/%15 idi | Farklı normal davranışlar temsil edilmiyordu | Dengeli, okuma ağırlıklı ve yazma ağırlıklı üç karışım |
| Değişken trafik hep aynı basamak dizisiydi | Tek deseni öğrenme riski | Yükselme/düşme, rampa ve patlama dizilerinden seçim |
| Arıza başlangıcı/süresi sabitti | Zaman düzeni ile müdahale etkisi karışabilirdi | Uzun paketlerde önceden seçilen farklı başlangıç/süreler |
| Arızalı oturumun birebir sağlıklı kontrolü yoktu | Yükün etkisini arızanın etkisinden ayırmak güçtü | Aynı istek planına sahip kontrol/arıza çiftleri; sıraları rastgele, süreçleri ayrı |
| Roller ayrı saat/günlere bırakılabiliyordu | Gün/sıra etkisi rolle karışabilirdi | Günlük pakette eğitim/doğrulama ve geliştirme grupları önceden karıştırılıyor |
| Çıktı ham kayıt olarak kalıyordu | Her toplama sonunda elle hazırlama gerekiyordu | Otomatik Bank-only Parquet, nedensel özellik ve kalite raporu |
| Bank-only hazırlık dış katalog dosyalarını da arıyordu | Gereksiz indirme/dosya bağımlılığı | `include_rcaeval=False` durumunda dış veri/katalog okunmuyor |
| İlk gerçek denemede Windows otomatik uyudu | Uzun süreli bağımsız toplama kesilebiliyordu | Sürece bağlı geçici uyku önleme; bozuk çalışma başarıya dahil edilmedi |
| Python 3.12 istemci sayacı bu makinede düşük çözünürlüklüydü | Kısa istemci gecikmeleri basamaklı ölçülüyordu | Zamanlama ve istemci süreleri aynı `perf_counter_ns` saat alanına geçirildi |

Bu değişiklikler rastgele sayısal telemetri uydurmaz. Trafik ve müdahaleler
kontrollüdür; CPU, bellek, gecikme ve izler çalışan uygulamadan ölçülür.
İki deneyin aynı dağılımdan gelmesi beklenebilir; farklı tohum her özelliğin
mutlaka farklı değer almasını veya yeni bir arıza türünü temsil etmesini sağlamaz.

## 2. Aynı veri ve bağımsızlık

Her yeni paket varsayılan yeni bir tohum alır. Aynı tohum açıkça verilirse
aynı tarifin iş yükü tekrarlanabilir. Bu davranış yeniden üretilebilirlik için
korundu; otomatik olarak yeni çeşitlilik sayılmaz.

Kontrol ve arıza eşlerinin istek planı özellikle **aynıdır**. Kimlikleri ve
servis süreçleri farklıdır; arıza müdahalesi farklıdır. Plan hash'leri gerçek
istek zamanı/işlem/yön/tutar içeriğinden hesaplanır. Planlama, amaçlı eşleri
beklenmeyen tekrarlardan ayırır; hazırlama, aynı iş yükünün eğitim/doğrulama
rollerini kesmesini reddeder. Aynı rol içindeki ek tekrarlar işaretlenir,
gizlice silinmez. Çiftler geliştirme rolündedir ve sağlıklı kontrolleri de
eğitime otomatik katılmaz.

Her oturum yeni uygulama süreçleriyle başlar; DB/cache/host ortak etkileri
tamamen sıfırlanmaz. Çiftler aynı iş yükünü paylaşır. Zaman pencereleri aynı
oturum içinde bağımlıdır. Güven aralıkları için ileride oturum/çift/gün
grupları dikkate alınmalı; pencere sayısı bağımsız deney sayısı yapılmamalıdır.

## 3. Kullanılabilir veri ile model başarısını ayırma

Üç ayrı soru vardır:

1. **Kayıt doğru mu?** Mühür, istek planı, beklenen HTTP, receipt, süreç/kaynak/
   görüntü, telemetri kapsamı ve DB temizliği kontrol edilir. İlk teknik hatada
   durulur; başarısız denemeler korunur.
2. **Model girdisi mevcut mu?** Ortak Parquet ve sayısal özellikler otomatik
   hazırlanır. Eksik değerler, sabit normal özellikler ve rol/servis başına
   kullanılabilirlik raporlanır. Her satır zorunlu olarak tam vektör değildir.
3. **Yöntem işe yarıyor mu?** Ayrı model geliştirme/doğrulama ve sonrasında
   yeni kör test gerekir. Daha fazla veri, V1 IF'nin alarm sorununu otomatik
   çözdüğünü göstermiyor.

Eşik/ön işleme yalnız uygun eğitim/doğrulamadan öğrenilir; nihai test model
seçiminde kullanılmaz. [scikit-learn'in veri sızıntısı rehberi](https://scikit-learn.org/stable/common_pitfalls.html).
Kontrollü mikroservis veri üretimi bir araştırma yaklaşımıdır; örneğin
[RCAEval](https://github.com/phamquiluan/RCAEval) etiketli farklı sistem/arızalar
sunar. Kontrollü veri yine kapsamını aşan genelleme iddiası sağlamaz.
[Gerçekçi arıza değerlendirmesi çalışması](https://arxiv.org/abs/2510.04711),
iş yükü, arıza çeşitliliği ve gözlenen etkiyi değerlendirmenin önemini araştırır.
Bizim eşlenmiş tasarım tercihimiz bu projeye ait uygulama kararıdır.

## 4. Hazır paketlerin kapsamı

Varsayılan günlük pakette dört eğitim adayı, dört doğrulama ve dört
kontrol/arıza çifti, toplam **16 oturum/12 ayrı istek planı** vardır. Üç işlem
karışımı ve dört trafik ailesi kapsanır. Her arıza türü o gün bir trafik
ailesinde görülür; tam arıza×trafik çarpımı kapsanmış sayılmaz.

`fault-development`, dört arıza × dört trafik ailesinde 16 çift/32 oturum
sunar. `healthy-train` ve `healthy-validation` özel paketleri de korunur.
Yeni paketler farklı günlerde varsayılan yeni tohumlarla toplanabilir;
sonrasında kapsam tablosundan eksik hücreler ve tekrar ihtiyacı belirlenir.

Tek host, beş servis ve iki deney hesabı temsil ediliyor. Kaynak baskısı,
gerçek bağımlılık arızaları, telemetri maskeleme ve kaynak servis sıralaması
bu pakette tamamlanmadı; ana araştırma kapsamındaki sonraki işlerdir. Nihai
veri sayısı bu aşamada sabit bir başarı garantisiyle belirlenmedi.

## 5. Başarısız deneme ve uyku koruması

İlk V2 pilotu `20261030T131153Z-collection-pilot-2ea4059a`: iki oturum geçti,
üçüncüsü Windows otomatik uykusuyla kesildi. **480 ölçüm isteği gönderilemedi**;
teknik kabul reddetti, dördüncü oturum başlatılmadı ve otomatik hazırlama
yapılmadı. Paket `failed` kaldı, ham kayıt ve mühürler korundu.

Sistem günlüğünde `System Idle` uyku nedeni ve **16:25:07–16:36:07 Türkiye
saati** aralığı doğrulandı. [Sistem olayı kanıtı](validation/collection-campaign-v2/idle-sleep-20261030.json).
Bu başarısız paket sonraki başarılı seçkiye dahil edilmedi; yeni pilot aynı
iş yükü tohumu ile teknik düzeltmeyi sınamak için tekrarlandı. Bu yeniden
çalıştırma yeni iş yükü çeşitliliği veya bağımsız araştırma tekrarı sayılmadı.

`SetThreadExecutionState` ile yalnız toplama/hazırlama süresince otomatik
uyku isteği engellenir; çıkışta bırakılır, kayıtlı güç planı değişmez. Ekran
kapanabilir; elle uyutma ve elektrik kesintisi önlenmez.
[Microsoft API belgesi](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-setthreadexecutionstate).

## 6. Tam pilot ve otomatik hazırlama sonucu

Tam çalışma: `experiments/studies/20261030T134456Z-collection-pilot-06ae7291`.
**16:45:14–17:06:05 Türkiye saati**, yaklaşık 20 dakika 51 saniye; dört oturum
geçti. Toplama bittiğinde aynı PowerShell komutu otomatik hazırlamayı çalıştırdı
ve sıfır çıkış koduyla tamamlandı. Sonradan `Prepare` yeniden çağrıldığında
mevcut çıktı doğrulandı; yeni kayıt/özellik üretimi yapılmadı.

| Oturum | Koşul | Ölçüm | HTTP 200 | Planlı 503 | Gönderici kaybı |
|---|---|---:|---:|---:|---:|
| 1 | Okuma ağırlıklı değişken trafik, kontrol | 600 | 600 | 0 | 0 |
| 2 | Aynı plan, Hesap +250 ms | 600 | 600 | 0 | 0 |
| 3 | Yazma ağırlıklı 4 istek/sn, kontrol | 480 | 480 | 0 | 0 |
| 4 | Aynı plan, Transfer 503 | 480 | 378 | 102 | 0 |

Toplam **2.160 ölçüm: 2.058 HTTP 200 + 102 planlı HTTP 503**. Isınmayla
**3.600 istek: 3.498 HTTP 200 + 102 planlı 503**; beklenmeyen HTTP veya drop yok.
İki ayrı istek planı, amaçlı iki kontrol/arıza çifti vardır; dört ayrı iş yükü
veya 240 bağımsız deney değildir.

Çıktı `datasets/collections/20261030T134456Z-collection-pilot-06ae7291/`:

- 49.860 metrik noktası, 44.538 span; ortak şema 1.1.
- 2.640 uzun özellik, **240 servis-zaman vektörü**, gelecek gözlem ihlali sıfır.
- **232/240** vektör mevcut özelliklerle skorlamaya uygun; eksik sekizi Risk'te.
  İki pencerede güncel p50/hata oranı, yedisinde geçmiş p50 yok; bir pencere
  çakıştığı için birleşim sekizdir. Eksikler doldurulmadı veya gizlenmedi.
- Pilot bütünüyle `development_only`; **fit'e uygun pencere/eğitim grafı sıfır**
  olması beklenen davranıştır. Eğitim için günlük/sağlıklı eğitim paketi gerekir.
- Model eğitimi, model puanlama veya eşik değişikliği yapılmadı.

Eşlenmiş 30 saniyelik **planlı karşılaştırma aralığında**, gecikmede istemci
p50 yaklaşık 47→328 ms, hata çiftinde 120 isteğin hata oranı %0→%85 oldu.
Bunlar betimleyici yanıt farklarıdır; istatistiksel anlamlılık, çevrimiçi
algılama gecikmesi veya doğru kök neden sıralaması değildir. Veri seçimi bu
farkları büyütmek için yapılmadı; zayıf/ters fark olsaydı da korunacaktı.

## 7. İstemci saati düzeltmesi ve son kod doğrulaması

Yukarıdaki tam pilotun istemci süreleri eski sayaçla ölçüldü; değiştirilmeyen
raporda bu sınırlılık korunur. Bu Windows/Python 3.12 ortamında `monotonic`
GetTickCount64 ve 15,625 ms, `perf_counter` QueryPerformanceCounter ve 100 ns
bildiriyor. Son sürüm planlama/dispatch/istemci gecikmesini aynı yüksek
çözünürlüklü alana geçirdi; saat bilgisi her yeni manifestte kaydediliyor.
[Python saat belgesi](https://docs.python.org/3.12/library/time.html#time.perf_counter_ns).
Servis içi OpenTelemetry süreleri bu istemci sayacından ayrı ölçümlerdir.

Son kodla ayrı 30 saniyelik ölçüm/10 saniye ısınma kontrolü geçti:
**120 ölçüm/160 toplam istek, bütün yanıtlar 200, sıfır drop**. Sürelerin
milisaniye altı basamakları korundu. Bu kayıt eğitim/test veya bağımsız araştırma tekrarı
sayılmadı. [Sayaç kontrolü](validation/collection-campaign-v2/clock-probe-20261030.json).

**133 test geçti:** deney 71, veri 38, model/işlemci 24. Eski istek planı hash'i,
eski pilot doğrulaması, yeni çift/çeşitlilik/rol kuralları, boşta uyku koruması,
yüksek çözünürlüklü sayaç ve dış veri olmadan Bank hazırlığı sınandı. Tam pilot
sırasındaki kod ile son sayaç düzeltmesinin kaynakları ayrı arşivlerde kayıtlı;
eski ölçümler son kodla alınmış gibi sunulmadı.

## 8. Kullanıcıya teslim ve sonraki iş

[Tamamlanma kaydı](validation/collection-campaign-v2/completion-20261030-v2.json)
ve [küçük kanıt arşivi](validation/collection-campaign-v2/evidence-20261030-v2.zip)
teknik kabulü, kaynakları ve korunmuş V1 dosyalarını kaydeder. Büyük ham veri
Git/ZIP dışında yerelde kalır. Önceki V1 model/değerlendirme dosyaları aynı.

Kullanıcı rehberdeki tek komutla günlük paketi çalıştırabilir. Bittiğinde paket
klasörü yeterlidir; teknik kalite, rol/servis kapsamı, eksikler, tekrarlar ve
günler arası değişim incelenerek V2 için veri seçkisi belirlenir. Hazırlanmış
sayısal girdiler var; her satırın her yöntem için kullanılabilir olduğu veya
yeni verinin modeli mutlaka iyileştireceği söylenmez. V2 yöntem/kalibrasyon
protokolü ve model dondurulduktan sonra yeni kör sağlıklı/arıza testleri gerekir.
