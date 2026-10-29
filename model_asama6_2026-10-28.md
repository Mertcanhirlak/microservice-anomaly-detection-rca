# Aşama 6 — İlk anomali modelleri ve sabit test

28 Ekim 2026. **Teknik prototip tamamlandı:** istatistiksel temel yöntem ve beş servis için ayrı Isolation Forest eğitildi; doğrulama eşikleri donduruldu; ayrı üç test oturumu değerlendirildi. **Yanlış alarm sorunu var; nihai başarı iddiası yok.** Sıradaki öncelik bağımsız sağlıklı tekrarlar ve oturumlar arası değişkenliğin kontrolüdür. Araştırmanın kaynak sıralaması, eksik telemetri ve farklı trafik kapsamı korunur.

## Nereden devam edildi?

[plan1.0](plan1.0.md), [beşinci aşama raporu](ozellik_asama5_2026-10-28.md), [FEATURES.md](BankBackend-API/FEATURES.md), [DATA.md](BankBackend-API/DATA.md) ve Karar 005 okundu. Güncel özellik girdisi `BankBackend-API/datasets/features/20261028-v2`, ortak kaynak `datasets/prepared/20261028-v3` olarak korundu. Servisler, veritabanları ve veri toplama oturumları bu adımda yeniden kurulmadı/toplanmadı. Docker gerektirmeyen çevrimdışı çalışma yapıldı.

## Uygulanan yöntem

[Kullanım rehberi](BankBackend-API/MODELS.md), [Karar 006](BankBackend-API/docs/architecture/006-anomaly-prototype.md) ve [önceden yazılan politika](BankBackend-API/ml_models/policy.json).

- Her serviste **39 eğitim penceresi, 8 ayrı doğrulama penceresi**; üç sağlıklı eğitim oturumu ve bir sağlıklı doğrulama oturumu. Yalnız açık yedi sayısal sütun kullanıldı.
- Eğitimden medyan/MAD/IQR ve sabit fiziksel ölçek alt sınırı. **robust_deviation**, en büyük mutlak ölçekli sapmayı kullanır; sabit özellikteki değişimi de izler.
- **Isolation Forest:** servis başına 200 ağaç, sabit tohum, tek iş parçacığı; yalnız eğitimde sabit sütun seçimi. Beş serviste de sağlıklı eğitimde sıfır kalan `trace_error_fraction` IF girdisinden çıkarıldı; diğer altı özellik kullanıldı. Temel yöntemde bu sütun korunur.
- Her yöntem/servis için alarm, sağlıklı doğrulamanın maksimum puanını kesin aşma kuralıdır. Doğrulama sekiz ilişkili pencere olduğu için yanlış alarm garantisi vermez. Ham puanlar servisler arası kaynak sırası veya arıza olasılığı yapılmadı.
- Bütün **10 model**, kaynak/politika kopyası, paket sürümleri, train/validation anahtarları ve SHA256 ile önce `frozen` durumuna getirildi. Sonra ayrı test komutu çalıştırıldı. Test X ve etiketleri eğitim komutu okumaz; etiketler tahminler yazıldıktan sonra değerlendirmeye katılır.

Python 3.12 için `tmp/ml_venv` ayrı ortamı kuruldu. [requirements-ml.txt](BankBackend-API/requirements-ml.txt): NumPy 2.3.5, PyArrow 26.0.0, scikit-learn 1.9.1, SciPy 1.18.1 ve bağımlılıkları sabit. `pip check` geçti. Önceki Python ortamları değiştirilmedi.

## Gerçek ilk sonuçlar

Aşağıdaki sayılar **sistem alarmı ile enjeksiyon aralığının örtüşmesini** karşılaştırır. Kök nedeni doğru bulma veya gözlenen kullanıcı etkisinin tam etiketi değildir. Arızalı oturumlarda enjeksiyon sonrası toparlanma pencereleri `recovery_unknown`; başarı/yanlış alarm hesabına katılmaz. Kaynak olmayan serviste belirti görülmesi otomatik yanlış alarm sayılmaz.

| Test oturumu | Temel yöntem | Isolation Forest |
|---|---|---|
| Sağlıklı kontrol | Karar verilebilen 8 pencerenin **2'sinde yanlış alarm**, 6'sında alarm yok; başlangıçta 4 karar yok | Karar verilebilen 8 pencerenin **8'inde yanlış alarm**; başlangıçta 4 karar yok |
| Hesap 700 ms gecikme | Enjeksiyonla örtüşen 3/3 pencerede sistem alarmı | Enjeksiyonla örtüşen 3/3 pencerede sistem alarmı |
| Transfer hata yanıtı | Enjeksiyonla örtüşen 3/3 pencerede sistem alarmı | 2/3 pencerede sistem alarmı; 1/3 pencerede yetersiz kapsam nedeniyle karar yok |

Her iki yöntem için arızalı oturumlardaki ilk alarm enjeksiyondan **10 saniye sonra**, ilk skorlama fırsatında geldi. Bu, olay zamanı pencere bitişidir; gerçek zamanlı teslim/çalıştırma gecikmesi veya güçlü bir başarı kanıtı değildir. Sağlıklı oturumda da sık alarm veren bir yöntem için yalnız arızadaki alarmı öne çıkarmak yanıltıcı olur.

Her yöntem için 3 × 12 × 5 = **180 servis-pencere** muhasebeleştirildi: **113 skorlandı, 67 karar dışı**. İki yöntem toplamında 360 karar kaydı; 226 skor, 134 karar yok. Aynı verinin iki yöntemce değerlendirilmesi bağımsız örnek sayısını artırmaz. İlk dört pencere geçmiş yetersizliğinden kapsam dışı; Transfer hatası sırasında Risk'teki yedi ilave pencere de eksik gözlem nedeniyle skorlanamadı. Eksik değerler sıfır/sağlıklı doldurulmadı.

## Yanlış alarm incelemesi ve yorumu

Sağlıklı testte IF'nin Hesap servisi 8/8, Transfer servisi 1/8 alarm üretti; sistemdeki 8/8 yanlış alarmın tamamında Hesap alarmı var. Temel yöntemde Müşteri ve Transfer servisinde birer yanlış alarm var; sistemde iki ayrı pencereye karşılık geliyor.

Hesap servisinin mevcut pencere medyan gecikmesi eğitimde **22,25–30,39 ms**, sağlıklı doğrulamada **43,01–65,06 ms**, sağlıklı testte **31,52–61,24 ms**. Bu, kayıtlı sağlıklı oturumlar arasında özellik dağılımının değiştiğini gösteriyor. Temel sapma özetlerinde mevcut/geçmiş gecikmeler öne çıkıyor; bunlar IF'nin kesin özellik katkısı veya değişimin teknik kök nedeni değildir. Bilgisayar yükü, ısınma/JIT/GC, çalışma süresi ve trafik etkileri ayrı kontrol edilmeden sebep ilan edilmeyecek.

**Sonuç:** İlk veri sayım kapısı modeli çalıştırmaya yetti; kararlı anomali tespitine yettiği gösterilmedi. Testi gördükten sonra aynı test üzerinde eşik/özellik/ağaç sayısı değiştirilmedi, iyi sonuç veren pencere seçilmedi. Bu üç test artık geliştirme bulgusu olarak açıktır; sonraki yöntemlerin nihai kör testi olarak sunulmayacak.

## Çıktılar ve doğrulama

- Donmuş modeller: `BankBackend-API/models/runs/20261028-bank-v1/`.
- Ayrı test: `BankBackend-API/models/runs/20261028-bank-test-v1/`; [değerlendirme JSON'u](BankBackend-API/models/runs/20261028-bank-test-v1/evaluation.json).
- [Birleşik teknik kabul](validation/model-layer/acceptance.json): geçti; ihlal listesi boş. Beş servis/10 model, üç eğitim/bir doğrulama/üç test oturumu; giriş hash'leri, ön işleme/eşik metadata'sı, rol ayrımı, tüm tahmin anahtarları, eksik kararlar, yeniden hesaplanan özet ve donmuş kaynak kopyası doğrulandı.
- **59 Python testi geçti:** 12 yeni model/kalibrasyon/değerlendirme testi, 33 veri/özellik testi, 14 deney motoru testi. Testler etiket değişiminin tahmini değiştirmemesini, test X'in eğitimde okunmamasını, değiştirilen dosyanın yükleme öncesi reddini, sabit sütun davranışını ve eksik kapsam muhasebesini içerir.
- `git diff --check` ve paket bağımlılığı kontrolü geçti. Uygulama C# kodu değişmedi; .NET/HTTP kabul testleri bu adımda tekrar çalıştırılmadı. Teknik kabul, modelin yanlış alarm başarımının kabul edildiği anlamına gelmez.

Ham/ortak/özellik kayıtları ve önceki başarısız çıktılar korundu. Commit/push yapılmadı. Model kaynakları, testten sonra değiştirilmeden kopyasıyla eşlendi.

## Sonraki somut iş

1. **Sağlıklı tekrar protokolünü genişlet:** 1/4/10 istek/sn seviyelerinin her biri için birden fazla bağımsız eğitim ve doğrulama oturumu; kayıt sırasını, konteyner çalışma süresini/yeniden başlatma koşulunu ve bilgisayarın arka plan yükünü kaydet. Eğitim ve doğrulamanın trafik/çalışma koşulu kapsamını dengele. Kesin tekrar sayısı ve zaman maliyeti çalıştırmadan önce yazılacak.
2. **Geçmişin hazır olmasını sağla:** özellik sözleşmesinin 70 saniyelik ihtiyacını karşılayan ısınma/ön kayıt kullan. Böylece ölçüm başlangıcındaki dört kararsız pencere gizlenmeden azaltılabilir. Mevcut kayıtların sınırlarını sonradan oynatma.
3. Yeni sağlıklı veride oturumlar arası değişimi incele. Ölçek/özellik/eşik veya alarm sürekliliği kuralında değişiklik gerekirse yeni politika ve yeni model sürümü yap; kararları yalnız yeni eğitim/doğrulama ile al. Mevcut testlere uydurma yapma.
4. Sonraki politika için **yeni ve dokunulmamış test** ayır; gecikme/hata tekrarlarına ek olarak kaynak baskısı/bağımlılık arızaları ve farklı trafik deneylerini genişlet. Sağlıklı yanlış alarm ve karar kapsamı kararlı olmadan kaynak sıralaması başarısı iddia etme.
5. Ardından eğitim grafı/zaman/kaliteye dayalı kaynak sıralaması, eksik telemetri karşılaştırmaları ve teşhis paneli tamamlanacak. Hazır RCAEval verisi kendi birim/model düzeninde ayrıca kullanılacak.
